from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import UUID

from workers.celery_app import celery_app


def _task(name: str):
    if celery_app is not None:
        return celery_app.task(name=name, bind=True, max_retries=3, default_retry_delay=15)
    def decorator(fn):
        return fn
    return decorator


@_task("workers.tasks.run_prospect_pipeline_task")
def run_prospect_pipeline_task(self_or_lead_id, lead_id: str | None = None, campaign_id: str | None = None):
    """Background task executing the stateful multi-node prospect intelligence pipeline."""
    target_id = lead_id if lead_id is not None else str(self_or_lead_id)
    from ai.graphs.prospect_pipeline import run_prospect_pipeline
    from database.session import SessionLocal

    with SessionLocal() as db:
        return asyncio.run(
            run_prospect_pipeline(
                db,
                lead_id=UUID(target_id),
                campaign_id=UUID(campaign_id) if campaign_id else None,
            )
        )


@_task("workers.tasks.publish_pending_outbox_events")
def publish_pending_outbox_events(self=None):
    """Publishes unpublished transactional outbox records safely."""
    from database.session import SessionLocal
    from events.outbox import publish_unpublished_events

    with SessionLocal() as db:
        count = publish_unpublished_events(db)
        return {"published": count, "checked_at": datetime.now(timezone.utc).isoformat()}


def run_campaign_batch(
    db,
    campaign_id: UUID,
    *,
    max_leads: int | None = None,
    skip_live_crawl: bool = False,
) -> dict:
    """
    Execute the prospect pipeline for eligible leads in an active campaign,
    strictly respecting campaign.daily_limit and skipping suppressed or already-queued leads.
    Never auto-sends outbound email; all drafts land in the Approval Center.
    """
    from sqlalchemy import func, select
    from ai.graphs.prospect_pipeline import run_prospect_pipeline
    from database.models import AgentRun, Approval, Campaign, CampaignLead, Lead

    camp = db.get(Campaign, campaign_id)
    if not camp:
        return {"campaign_id": str(campaign_id), "status": "not_found", "processed": 0, "skipped": 0, "results": []}
    if camp.status != "active":
        return {"campaign_id": str(campaign_id), "status": f"ignored_{camp.status}", "processed": 0, "skipped": 0, "results": []}

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    runs_today = db.scalar(
        select(func.count(AgentRun.id)).where(
            AgentRun.campaign_id == camp.id,
            AgentRun.created_at >= today_start,
            AgentRun.status != "failed",
        )
    ) or 0
    remaining = max(0, int(camp.daily_limit) - int(runs_today))
    effective_limit = min(remaining, max_leads) if max_leads is not None else remaining
    if effective_limit <= 0:
        return {"campaign_id": str(campaign_id), "status": "daily_limit_reached", "processed": 0, "skipped": 0, "remaining_quota": 0, "results": []}

    assigned = db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all()
    excluded_statuses = {"suppressed", "duplicate", "invalid", "archived", "won", "lost"}
    criteria = camp.qualification_criteria or {}
    website_filter = str(criteria.get("website_filter") or "any").lower().strip()

    # Prioritize no-website leads first when campaign sets website_filter='prefer_no_website' or 'no_website_only'
    candidates: list[Lead] = []
    skipped = 0
    for cl in assigned:
        lead = db.get(Lead, cl.lead_id)
        if not lead or lead.status in excluded_statuses:
            skipped += 1
            continue
        has_web = bool((lead.website_url or "").strip())
        if website_filter == "no_website_only" and has_web:
            skipped += 1
            continue
        candidates.append(lead)
    if website_filter in {"prefer_no_website", "no_website_only"}:
        candidates.sort(key=lambda l: (0 if not (l.website_url or "").strip() else 1, -(float(l.opportunity_score or 0.0))))

    processed = 0
    results: list[dict] = []
    for lead in candidates:
        if processed >= effective_limit:
            break
        existing_approval = db.scalar(
            select(Approval.id).where(
                Approval.lead_id == lead.id,
                Approval.campaign_id == camp.id,
                Approval.status.in_(["pending", "approved", "sent"]),
            )
        )
        if existing_approval:
            skipped += 1
            continue
        existing_run = db.scalar(
            select(AgentRun.id).where(
                AgentRun.lead_id == lead.id,
                AgentRun.campaign_id == camp.id,
                AgentRun.status.in_(["running", "waiting_approval"]),
            )
        )
        if existing_run:
            skipped += 1
            continue
        try:
            try:
                asyncio.get_running_loop()
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    res = pool.submit(
                        asyncio.run,
                        run_prospect_pipeline(
                            db,
                            lead_id=lead.id,
                            campaign_id=camp.id,
                            actor_name=f"Campaign Batch ({camp.name})",
                            skip_live_crawl=skip_live_crawl,
                        ),
                    ).result()
            except RuntimeError:
                res = asyncio.run(
                    run_prospect_pipeline(
                        db,
                        lead_id=lead.id,
                        campaign_id=camp.id,
                        actor_name=f"Campaign Batch ({camp.name})",
                        skip_live_crawl=skip_live_crawl,
                    )
                )
            processed += 1
            results.append(res)
        except Exception as exc:
            db.rollback()
            skipped += 1
            results.append({"lead_id": str(lead.id), "status": "error", "error_type": type(exc).__name__})

    return {
        "campaign_id": str(camp.id),
        "status": "completed",
        "processed": processed,
        "skipped": skipped,
        "remaining_quota": max(0, remaining - processed),
        "results": results,
    }


@_task("workers.tasks.run_campaign_batch_task")
def run_campaign_batch_task(self_or_campaign_id, campaign_id: str | None = None, max_leads: int | None = None):
    target_id = campaign_id if campaign_id is not None else str(self_or_campaign_id)
    from database.session import SessionLocal

    with SessionLocal() as db:
        return run_campaign_batch(db, UUID(target_id), max_leads=max_leads)


@_task("workers.tasks.process_active_campaigns_task")
def process_active_campaigns_task(self=None):
    """Periodic beat task that advances all active campaigns within their daily_limit."""
    from sqlalchemy import select
    from database.models import Campaign
    from database.session import SessionLocal

    summaries = []
    with SessionLocal() as db:
        active_campaigns = db.scalars(select(Campaign).where(Campaign.status == "active")).all()
        for camp in active_campaigns:
            summaries.append(run_campaign_batch(db, camp.id))
    return {"campaigns_checked": len(summaries), "summaries": summaries}


def _build_campaign_discovery_prompt(camp, *, rotation_index: int = 0) -> tuple[str, str, str]:
    cities = list(camp.target_cities or ["Lucknow"])
    city = cities[rotation_index % len(cities)]
    industry_raw = (camp.target_industry or "general").strip().lower().replace("_", " ")
    specs = list(camp.specialties or [industry_raw or "general"])
    spec = specs[rotation_index % len(specs)]
    spec_label = spec.replace("_", " ").strip()
    if spec_label == "pharmacy":
        target_phrase = "pharmacies and medical stores"
    elif spec_label in ("general", "", "business", "all"):
        target_phrase = industry_raw if industry_raw not in ("general", "", "all") else "businesses"
    elif industry_raw and industry_raw not in ("general", "all", "business", "other") and industry_raw not in spec_label:
        target_phrase = f"{spec_label} ({industry_raw})"
    else:
        target_phrase = spec_label
    prompt = f"Find {target_phrase} in {city} that need {camp.service_offering}"
    return prompt, city, spec


def discover_for_campaign(db, campaign_id: UUID, *, max_discovery: int = 6) -> dict:
    """
    Run multi-provider LangGraph Discovery for a specific campaign, deduplicate,
    score, and attach both newly created and matching existing leads to CampaignLead.
    Rotates across target_cities and specialties using prior DiscoveryJob count.
    """
    from sqlalchemy import func, select
    from ai.graphs.discovery_graph import run_discovery_orchestrator
    from ai.services.scoring import calculate_opportunity_score
    from database.models import Campaign, CampaignLead, DiscoveryJob, Lead, LeadSource
    from integrations.business_data.normalizer import clean_brand_name, extract_domain, normalize_business_name, normalize_phone, normalize_url

    camp = db.get(Campaign, campaign_id)
    if not camp:
        return {"campaign_id": str(campaign_id), "status": "not_found", "discovered_added": 0, "assigned_to_campaign": 0, "raw_count": 0}

    prior_jobs = int(db.scalar(select(func.count(DiscoveryJob.id)).where(DiscoveryJob.campaign_id == camp.id)) or 0)
    prompt, city, spec = _build_campaign_discovery_prompt(camp, rotation_index=prior_jobs)
    disc = run_discovery_orchestrator(
        prompt,
        requested_provider="auto",
        limit_per_query=max_discovery,
        campaign_id=str(camp.id),
    )

    discovered_added = 0
    assigned = 0
    for rec in disc["records"]:
        url = normalize_url(rec.get("website_url") or "")
        domain = extract_domain(url)
        cleaned_name = clean_brand_name(rec.get("business_name") or "", url, rec.get("city", city))
        norm = normalize_business_name(cleaned_name)
        phone = normalize_phone(rec.get("phone") or "")
        rec_city = (rec.get("city") or city).strip()
        dup = db.scalar(select(Lead).where(Lead.normalized_name == norm, func.lower(Lead.city) == rec_city.lower()))
        if not dup and domain:
            dup = db.scalar(select(Lead).where(func.lower(Lead.website_domain) == domain.lower()))
        if not dup and len(phone) >= 10:
            for cand in db.scalars(select(Lead).where(Lead.phone.is_not(None), Lead.phone != "")).all():
                if normalize_phone(cand.phone) == phone:
                    dup = cand
                    break
        if dup:
            link = db.scalar(
                select(CampaignLead.id).where(CampaignLead.campaign_id == camp.id, CampaignLead.lead_id == dup.id)
            )
            if not link and dup.status not in {"suppressed", "duplicate", "invalid", "archived"}:
                db.add(CampaignLead(campaign_id=camp.id, lead_id=dup.id, stage=dup.status))
                assigned += 1
            continue
        opp, brk = calculate_opportunity_score(
            specialty=rec.get("specialty", spec),
            city=rec_city,
            website_url=url,
            has_email=bool(rec.get("email")),
            has_phone=bool(rec.get("phone")),
            business_name=cleaned_name,
        )
        lead = Lead(
            business_name=cleaned_name,
            normalized_name=norm,
            business_type=rec.get("business_type", "business"),
            specialty=rec.get("specialty", spec),
            city=rec_city,
            state=rec.get("state", ""),
            country=rec.get("country", "India"),
            address=rec.get("address", ""),
            phone=rec.get("phone", ""),
            email=rec.get("email", ""),
            website_url=url,
            website_domain=domain,
            source=rec.get("provider", "openstreetmap"),
            status="discovered",
            opportunity_score=opp,
            score_breakdown=brk,
            confidence_score=0.65,
        )
        db.add(lead)
        db.flush()
        db.add(
            LeadSource(
                lead_id=lead.id,
                provider=rec.get("provider", "openstreetmap"),
                external_id=rec.get("external_id") or f"auto-{lead.id}",
                source_url=rec.get("source_url", ""),
                raw_reference=rec.get("raw_reference") or {},
            )
        )
        db.add(CampaignLead(campaign_id=camp.id, lead_id=lead.id, stage="discovered"))
        discovered_added += 1
        assigned += 1

    db.add(
        DiscoveryJob(
            provider=",".join(disc["providers_used"]) or "auto",
            query=prompt[:200],
            location=city,
            specialty=spec,
            limit_count=max_discovery,
            status="completed",
            discovered_count=disc["raw_count"],
            created_count=discovered_added,
            duplicate_count=max(0, disc["raw_count"] - discovered_added),
            campaign_id=camp.id,
        )
    )
    db.commit()
    return {
        "campaign_id": str(camp.id),
        "status": "completed",
        "prompt": prompt,
        "providers_used": disc["providers_used"],
        "raw_count": disc["raw_count"],
        "discovered_added": discovered_added,
        "assigned_to_campaign": assigned,
    }


def run_autonomous_growth_cycle(db, *, max_discovery_per_campaign: int | None = None) -> dict:
    """
    Self-running Explee-style growth cycle orchestrated by LangGraph:
    Reads global defaults (discovery_per_cycle, max_total_leads_per_campaign) from
    ProviderAccount('workspace_config') set in Settings -> Integrations & Settings.
    For each active campaign:
      1) Count unprocessed eligible leads (NOT already queued/approved/sent/rejected)
         and today's remaining daily_limit quota.
      2) When remaining_quota > 0 and unprocessed pool < remaining_quota (and under
         campaign max_total_leads or global cap), run multi-provider LangGraph Discovery
         rotating across target_cities & specialties.
      3) Run checkpointed LangGraph prospect_intelligence_pipeline up to campaign.daily_limit,
         pausing at interrupt() in the Approval Center (never auto-sends).
    """
    from sqlalchemy import func, select
    from database.models import AgentRun, Approval, Campaign, CampaignLead, Lead, ProviderAccount

    ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
    ws_cfg = (ws_row.config_summary or {}) if ws_row else {}
    effective_discovery_cap = max(
        1, min(50, int(max_discovery_per_campaign if max_discovery_per_campaign is not None else ws_cfg.get("discovery_per_cycle", 10)))
    )
    global_max_total = max(10, min(5000, int(ws_cfg.get("max_total_leads_per_campaign", 200))))

    active_campaigns = db.scalars(select(Campaign).where(Campaign.status == "active")).all()
    cycle_summaries: list[dict] = []
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    excluded_statuses = {"suppressed", "duplicate", "invalid", "archived", "won", "lost", "rejected"}

    for camp in active_campaigns:
        total_assigned = int(
            db.scalar(select(func.count(CampaignLead.id)).where(CampaignLead.campaign_id == camp.id)) or 0
        )
        max_total_leads = int((camp.qualification_criteria or {}).get("max_total_leads") or global_max_total)
        runs_today = int(
            db.scalar(
                select(func.count(AgentRun.id)).where(
                    AgentRun.campaign_id == camp.id,
                    AgentRun.created_at >= today_start,
                    AgentRun.status != "failed",
                )
            ) or 0
        )
        remaining_quota = max(0, int(camp.daily_limit) - runs_today)

        # Count only leads that still need processing (no active/past approval or in-flight run)
        unprocessed_count = 0
        for cl in db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all():
            lead = db.get(Lead, cl.lead_id)
            if not lead or lead.status in excluded_statuses:
                continue
            has_appr = db.scalar(
                select(Approval.id).where(
                    Approval.lead_id == lead.id,
                    Approval.campaign_id == camp.id,
                    Approval.status.in_(["pending", "approved", "sent", "rejected"]),
                )
            )
            if has_appr:
                continue
            has_run = db.scalar(
                select(AgentRun.id).where(
                    AgentRun.lead_id == lead.id,
                    AgentRun.campaign_id == camp.id,
                    AgentRun.status.in_(["running", "waiting_approval"]),
                )
            )
            if has_run:
                continue
            unprocessed_count += 1

        discovered_added = 0
        discovery_ran = False
        if remaining_quota > 0 and unprocessed_count < remaining_quota and total_assigned < max_total_leads:
            discovery_ran = True
            disc_summary = discover_for_campaign(db, camp.id, max_discovery=effective_discovery_cap)
            discovered_added = disc_summary["discovered_added"]

        batch_res = run_campaign_batch(db, camp.id)
        cycle_summaries.append({
            "campaign_id": str(camp.id),
            "name": camp.name,
            "total_assigned": total_assigned + discovered_added,
            "unprocessed_before": unprocessed_count,
            "discovery_ran": discovery_ran,
            "discovered_added": discovered_added,
            "pipeline_processed": batch_res["processed"],
            "status": batch_res["status"],
        })

    return {"campaigns_processed": len(cycle_summaries), "cycles": cycle_summaries}


@_task("workers.tasks.autonomous_growth_cycle_task")
def autonomous_growth_cycle_task(self=None):
    """Scheduled 24/7 autonomous discovery + audit + research + draft cycle (pauses for approval)."""
    from database.session import SessionLocal

    with SessionLocal() as db:
        return run_autonomous_growth_cycle(db)


@_task("workers.tasks.queue_followups_task")
def queue_followups_task(self=None):
    """Queues eligible follow-ups into the Approval Center (never auto-sends)."""
    from database.session import SessionLocal
    from workers.followup_scheduler import queue_eligible_followups

    with SessionLocal() as db:
        return queue_eligible_followups(db, enforce_quiet_hours=True)
