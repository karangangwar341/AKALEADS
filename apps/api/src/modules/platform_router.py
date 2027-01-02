from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ai.graphs.checkpointer import get_checkpointer
from ai.graphs.discovery_graph import get_discovery_graph_topology
from ai.graphs.prospect_pipeline import get_prospect_graph_topology
from ai.model_gateway.gateway import ModelGateway
from ai.services.market_researcher import run_market_research_agent
from config import get_settings
from integrations.crawling.crawl4ai_crawler import is_crawl4ai_available
from integrations.search.duckduckgo import is_ddgs_available
from core.exceptions import ConflictError, NotFoundError
from core.responses import success_response
from database.models import (
    AgentRun,
    AgentStep,
    AnalyticsEvent,
    Approval,
    AuditLog,
    Campaign,
    Conversation,
    Lead,
    Meeting,
    Opportunity,
    PromptVersion,
    ProviderAccount,
    ProviderUsage,
    SuppressionEntry,
    SystemEvent,
    User,
    WebsiteAudit,
)
from database.session import get_db
from dependencies import get_current_user, require_roles

router = APIRouter(tags=["platform"])


class WorkspaceSettingsPayload(BaseModel):
    booking_url: str = ""
    sender_name: str = "AKA Innovations"
    email_signature: str = "Best regards,\nAKA Innovations"
    default_daily_limit: int = Field(default=15, ge=1, le=500)
    discovery_per_cycle: int = Field(default=10, ge=1, le=50)
    max_total_leads_per_campaign: int = Field(default=200, ge=10, le=5000)
    auto_send_enabled: bool = False
    auto_send_min_score: int = Field(default=75, ge=0, le=100)
    auto_send_daily_cap: int = Field(default=10, ge=1, le=100)
    apply_to_existing_campaigns: bool = False


@router.get("/settings/workspace")
def get_workspace_settings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    from integrations.email.auto_send import count_auto_sent_today

    row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
    cfg = (row.config_summary or {}) if row else {}
    return success_response({
        "booking_url": cfg.get("booking_url", ""),
        "sender_name": cfg.get("sender_name", "AKA Innovations"),
        "email_signature": cfg.get("email_signature", "Best regards,\nAKA Innovations"),
        "default_daily_limit": int(cfg.get("default_daily_limit", 15)),
        "discovery_per_cycle": int(cfg.get("discovery_per_cycle", 10)),
        "max_total_leads_per_campaign": int(cfg.get("max_total_leads_per_campaign", 200)),
        "auto_send_enabled": bool(cfg.get("auto_send_enabled", False)),
        "auto_send_min_score": int(cfg.get("auto_send_min_score", 75)),
        "auto_send_daily_cap": int(cfg.get("auto_send_daily_cap", 10)),
        "auto_sent_today": count_auto_sent_today(db),
    })


@router.put("/settings/workspace")
def update_workspace_settings(
    payload: WorkspaceSettingsPayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    from integrations.email.auto_send import count_auto_sent_today

    row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
    booking_url = payload.booking_url.strip()[:300]
    if booking_url and not booking_url.lower().startswith(("http://", "https://")):
        from core.exceptions import AppError
        raise AppError("INVALID_URL", "Booking URL must start with http:// or https://", 400)
    cfg = {
        "booking_url": booking_url,
        "sender_name": payload.sender_name.strip()[:120] or "AKA Innovations",
        "email_signature": payload.email_signature.strip()[:800],
        "default_daily_limit": payload.default_daily_limit,
        "discovery_per_cycle": payload.discovery_per_cycle,
        "max_total_leads_per_campaign": payload.max_total_leads_per_campaign,
        "auto_send_enabled": bool(payload.auto_send_enabled),
        "auto_send_min_score": int(payload.auto_send_min_score),
        "auto_send_daily_cap": int(payload.auto_send_daily_cap),
    }
    if not row:
        row = ProviderAccount(
            provider_name="workspace_config",
            category="system",
            display_name="Workspace Preferences",
            status="configured",
            config_summary=cfg,
        )
        db.add(row)
    else:
        row.config_summary = cfg
    campaigns_updated = 0
    if payload.apply_to_existing_campaigns:
        existing_camps = db.scalars(select(Campaign).where(Campaign.status.in_(["active", "draft", "paused"]))).all()
        for c in existing_camps:
            c.daily_limit = payload.default_daily_limit
            campaigns_updated += 1
    db.add(AuditLog(
        actor_email=user.email,
        action="workspace.settings_updated",
        resource_type="workspace",
        details={
            "booking_url": bool(cfg["booking_url"]),
            "default_daily_limit": cfg["default_daily_limit"],
            "discovery_per_cycle": cfg["discovery_per_cycle"],
            "max_total_leads_per_campaign": cfg["max_total_leads_per_campaign"],
            "auto_send_enabled": cfg["auto_send_enabled"],
            "auto_send_min_score": cfg["auto_send_min_score"],
            "auto_send_daily_cap": cfg["auto_send_daily_cap"],
            "campaigns_updated": campaigns_updated,
        },
    ))
    db.commit()
    return success_response({**cfg, "campaigns_updated": campaigns_updated, "auto_sent_today": count_auto_sent_today(db)})


class CompanyProfileScanPayload(BaseModel):
    website_url: str = Field(min_length=4, max_length=300)
    max_subpages: int = Field(default=10, ge=1, le=12)


@router.get("/settings/company-profile")
def get_company_profile(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    from ai.services.company_profile import load_company_profile

    return success_response(load_company_profile(db))


@router.put("/settings/company-profile")
def update_company_profile(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    from ai.services.company_profile import save_company_profile

    saved = save_company_profile(db, payload, actor_email=user.email)
    return success_response(saved)


@router.post("/settings/company-profile/scan")
async def scan_company_profile(
    payload: CompanyProfileScanPayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    """Crawl any company website URL (e.g. akainnovations.com) and extract its offerings catalog via Agent."""
    from ai.services.company_profile import build_company_profile_from_url, save_company_profile
    from core.exceptions import AppError
    from integrations.crawling.ssrf import UnsafeURLError

    settings = get_settings()
    gw = ModelGateway(
        default_provider=settings.default_ai_provider,
        api_keys={
            "openai": settings.openai_api_key,
            "gemini": settings.gemini_api_key,
            "groq": settings.groq_api_key,
            "openrouter": settings.openrouter_api_key,
        },
        openai_model=settings.openai_model,
    )
    try:
        profile = await build_company_profile_from_url(
            payload.website_url,
            gateway=gw,
            max_subpages=payload.max_subpages,
        )
    except UnsafeURLError as exc:
        raise AppError("UNSAFE_URL", str(exc), 400) from exc
    except ValueError as exc:
        raise AppError("INVALID_URL", str(exc), 400) from exc
    except Exception as exc:
        raise AppError("SCAN_FAILED", f"Could not analyze website: {type(exc).__name__}", 502) from exc

    saved = save_company_profile(db, profile, actor_email=user.email)
    return success_response(saved)


@router.post("/system/trigger-cycle")
def trigger_autonomous_cycle_endpoint(user: User = Depends(require_roles("admin", "owner"))):
    """Dispatch the GitHub Actions autonomous growth cycle immediately when GITHUB_DISPATCH_TOKEN is configured."""
    import os
    import httpx

    workflow_url = "https://github.com/karangangwar341/AKALEADS/actions/workflows/autonomous-cycle.yml"
    token = os.environ.get("GITHUB_DISPATCH_TOKEN", "").strip()
    if not token:
        return success_response({
            "dispatched": False,
            "reason": "GITHUB_DISPATCH_TOKEN is not configured on the API server yet.",
            "workflow_url": workflow_url,
        })
    try:
        r = httpx.post(
            "https://api.github.com/repos/karangangwar341/AKALEADS/actions/workflows/autonomous-cycle.yml/dispatches",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json={"ref": "main"},
            timeout=15.0,
        )
        ok = r.status_code in {200, 204}
        return success_response({
            "dispatched": ok,
            "status_code": r.status_code,
            "workflow_url": workflow_url,
        })
    except Exception:
        return success_response({
            "dispatched": False,
            "reason": "Unable to dispatch GitHub Actions workflow right now.",
            "workflow_url": workflow_url,
        })


@router.get("/analytics/attribution")
def analytics_attribution(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Measure which discovery source, category/industry, and city generate qualified pipeline."""
    leads = db.scalars(select(Lead)).all()

    def _agg(key_fn):
        buckets: dict[str, dict] = {}
        for l in leads:
            k = (key_fn(l) or "unknown").strip() or "unknown"
            b = buckets.setdefault(k, {
                "key": k,
                "leads": 0,
                "audited": 0,
                "qualified": 0,
                "contacted": 0,
                "engaged": 0,
                "opportunity": 0,
                "audit_sum": 0.0,
            })
            b["leads"] += 1
            if l.audit_score is not None:
                b["audited"] += 1
                b["audit_sum"] += float(l.audit_score)
            if l.status in {"qualified", "ready_for_review", "approved", "contacted", "engaged", "opportunity", "won"}:
                b["qualified"] += 1
            if l.status in {"contacted", "engaged", "opportunity", "won"}:
                b["contacted"] += 1
            if l.status in {"engaged", "opportunity", "won"}:
                b["engaged"] += 1
            if l.status in {"opportunity", "won"}:
                b["opportunity"] += 1
        out = []
        for b in buckets.values():
            avg_audit = round(b["audit_sum"] / b["audited"], 1) if b["audited"] > 0 else None
            out.append({
                "key": b["key"],
                "leads": b["leads"],
                "audited": b["audited"],
                "qualified": b["qualified"],
                "contacted": b["contacted"],
                "engaged": b["engaged"],
                "opportunity": b["opportunity"],
                "avg_audit_score": avg_audit,
            })
        return sorted(out, key=lambda x: (-x["leads"], x["key"]))

    return success_response({
        "by_source": _agg(lambda l: l.source),
        "by_category": _agg(lambda l: l.specialty),
        "by_city": _agg(lambda l: l.city),
    })


@router.get("/health/live")
def health_live():
    return success_response({"status": "alive"})


@router.get("/health/ready")
def health_ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return success_response({"status": "ready", "database": "ok"})


@router.get("/analytics/overview")
def analytics_overview(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    total_leads = db.scalar(select(func.count(Lead.id))) or 0
    inbound_leads = db.scalar(select(func.count(Lead.id)).where(Lead.direction == "inbound")) or 0
    outbound_leads = db.scalar(select(func.count(Lead.id)).where(Lead.direction != "inbound")) or 0
    web_page_views_30d = db.scalar(select(func.count(AnalyticsEvent.id)).where(AnalyticsEvent.type == "page_view")) or 0
    qualified_leads = db.scalar(select(func.count(Lead.id)).where(Lead.status.in_(["qualified", "ready_for_review", "approved", "contacted", "engaged", "opportunity", "won"]))) or 0
    pending_approvals = db.scalar(select(func.count(Approval.id)).where(Approval.status == "pending")) or 0
    active_campaigns = db.scalar(select(func.count(Campaign.id)).where(Campaign.status == "active")) or 0
    positive_replies = db.scalar(select(func.count(Conversation.id)).where(Conversation.last_reply_category.in_(["interested", "pricing_question", "information_request"]))) or 0
    meetings_booked = db.scalar(select(func.count(Meeting.id))) or 0
    opportunities = db.scalar(select(func.count(Opportunity.id))) or 0
    pipeline_value_inr = float(db.scalar(select(func.coalesce(func.sum(Opportunity.estimated_value_inr), 0.0))) or 0.0)
    audits_completed = db.scalar(select(func.count(WebsiteAudit.id)).where(WebsiteAudit.status == "completed")) or 0
    total_cost_inr = float(db.scalar(select(func.coalesce(func.sum(Campaign.spent_inr), 0.0))) or 0.0)

    # Funnel breakdown
    statuses = db.execute(select(Lead.status, func.count(Lead.id)).group_by(Lead.status)).all()
    status_counts = {row[0]: row[1] for row in statuses}

    # City breakdown
    cities = db.execute(select(Lead.city, func.count(Lead.id)).group_by(Lead.city)).all()
    city_counts = [{"city": row[0] or "Unknown", "count": row[1]} for row in cities]

    # Specialty breakdown
    specs = db.execute(select(Lead.specialty, func.count(Lead.id)).group_by(Lead.specialty)).all()
    specialty_counts = [{"specialty": row[0] or "general", "count": row[1]} for row in specs]

    return success_response({
        "kpis": {
            "total_leads": total_leads,
            "inbound_leads": inbound_leads,
            "outbound_leads": outbound_leads,
            "web_page_views_30d": web_page_views_30d,
            "qualified_leads": qualified_leads,
            "pending_approvals": pending_approvals,
            "active_campaigns": active_campaigns,
            "positive_replies": positive_replies,
            "meetings_booked": meetings_booked,
            "opportunities": opportunities,
            "pipeline_value_inr": pipeline_value_inr,
            "audits_completed": audits_completed,
            "total_cost_inr": total_cost_inr,
        },
        "status_breakdown": status_counts,
        "city_breakdown": city_counts,
        "specialty_breakdown": specialty_counts,
    })


@router.get("/analytics/campaigns")
def analytics_campaigns(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    campaigns = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    return success_response([
        {
            "id": str(c.id),
            "name": c.name,
            "status": c.status,
            "budget_inr": c.budget_inr,
            "spent_inr": c.spent_inr,
            "daily_limit": c.daily_limit,
        }
        for c in campaigns
    ])


@router.get("/analytics/costs")
def analytics_costs(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.scalars(select(ProviderUsage).order_by(ProviderUsage.occurred_at.desc()).limit(100)).all()
    total = round(sum(r.estimated_cost for r in rows), 2)
    return success_response({
        "total_estimated_inr": total,
        "entries": [
            {
                "id": str(r.id), "provider_name": r.provider_name, "operation": r.operation,
                "units_consumed": r.units_consumed, "estimated_cost": r.estimated_cost,
                "currency": r.currency, "occurred_at": r.occurred_at.isoformat(),
            }
            for r in rows
        ],
    })


@router.get("/agents/runs")
def list_agent_runs(
    status: str | None = None,
    days: int | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 15,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    from core.pagination import apply_time_and_pagination

    capped_limit = max(1, min(int(limit), 100))
    capped_offset = max(0, int(offset))
    stmt = select(AgentRun)
    if status and status.strip():
        stmt = stmt.where(AgentRun.status == status.strip().lower())
    runs, meta = apply_time_and_pagination(
        db,
        stmt,
        AgentRun.created_at,
        (AgentRun.created_at.desc(),),
        limit=capped_limit,
        offset=capped_offset,
        days=days,
        since=since,
        until=until,
    )
    lead_ids = {r.lead_id for r in runs if r.lead_id}
    lead_names = (
        {l.id: l.business_name for l in db.scalars(select(Lead).where(Lead.id.in_(lead_ids))).all()}
        if lead_ids
        else {}
    )
    run_ids = [r.id for r in runs]
    steps_by_run: dict = {}
    if run_ids:
        for s in db.scalars(
            select(AgentStep).where(AgentStep.run_id.in_(run_ids)).order_by(AgentStep.started_at.asc())
        ).all():
            steps_by_run.setdefault(s.run_id, []).append(s)
    items = []
    for r in runs:
        steps = steps_by_run.get(r.id, [])
        items.append({
            "id": str(r.id),
            "workflow_name": r.workflow_name,
            "lead_id": str(r.lead_id) if r.lead_id else None,
            "lead_name": lead_names.get(r.lead_id) if r.lead_id else None,
            "status": r.status,
            "current_node": r.current_node,
            "model_used": r.model_used,
            "total_tokens": r.total_tokens,
            "estimated_cost_inr": r.estimated_cost_inr,
            "retry_count": r.retry_count,
            "error_message": r.error_message,
            "output_summary": r.output_summary,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "steps": [
                {
                    "id": str(s.id),
                    "node_name": s.node_name,
                    "status": s.status,
                    "execution_time_ms": s.execution_time_ms,
                    "token_usage": s.token_usage,
                    "input_summary": s.input_summary,
                    "output_summary": s.output_summary,
                    "error_message": s.error_message,
                    "started_at": s.started_at.isoformat() if s.started_at else None,
                    "completed_at": s.completed_at.isoformat() if s.completed_at else None,
                }
                for s in steps
            ],
        })
    return success_response(items, meta=meta)


@router.get("/agents/prompts")
def list_prompts(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    prompts = db.scalars(select(PromptVersion).order_by(PromptVersion.agent_name.asc(), PromptVersion.version.desc())).all()
    return success_response([
        {
            "id": str(p.id), "agent_name": p.agent_name, "version": p.version,
            "system_prompt": p.system_prompt, "model_preference": p.model_preference,
            "status": p.status, "description": p.description,
        }
        for p in prompts
    ])


class PromptDraftCreate(BaseModel):
    agent_name: str = Field(min_length=2, max_length=120)
    version: str = Field(min_length=2, max_length=40)
    system_prompt: str = Field(min_length=10, max_length=8000)
    model_preference: str = "local"
    description: str = ""


@router.post("/agents/prompts", status_code=201)
def create_prompt_draft(
    payload: PromptDraftCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    """Create a controlled prompt version strictly in 'draft' status (never mutates live prompts)."""
    existing = db.scalar(
        select(PromptVersion).where(
            PromptVersion.agent_name == payload.agent_name.strip(),
            PromptVersion.version == payload.version.strip(),
        )
    )
    if existing:
        raise ConflictError(f"Prompt version '{payload.agent_name}:{payload.version}' already exists")
    pv = PromptVersion(
        agent_name=payload.agent_name.strip(),
        version=payload.version.strip(),
        system_prompt=payload.system_prompt.strip(),
        model_preference=payload.model_preference.strip(),
        description=payload.description.strip(),
        status="draft",
    )
    db.add(pv)
    db.add(AuditLog(actor_email=user.email, action="prompt.draft_created", resource_type="prompt", details={"agent": pv.agent_name, "version": pv.version}))
    db.commit()
    db.refresh(pv)
    return success_response({
        "id": str(pv.id), "agent_name": pv.agent_name, "version": pv.version,
        "system_prompt": pv.system_prompt, "model_preference": pv.model_preference,
        "status": pv.status, "description": pv.description,
    })


@router.post("/agents/prompts/{prompt_id}/publish")
def publish_prompt_version(
    prompt_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    """Publish a draft prompt version and archive any previously published version for that agent."""
    target = db.get(PromptVersion, prompt_id)
    if not target:
        raise NotFoundError("PromptVersion", str(prompt_id))
    current_live = db.scalars(
        select(PromptVersion).where(
            PromptVersion.agent_name == target.agent_name,
            PromptVersion.status == "published",
        )
    ).all()
    for live in current_live:
        if live.id != target.id:
            live.status = "archived"
    target.status = "published"
    db.add(AuditLog(actor_email=user.email, action="prompt.published", resource_type="prompt", resource_id=str(target.id), details={"agent": target.agent_name, "version": target.version}))
    db.commit()
    return success_response({"id": str(target.id), "agent_name": target.agent_name, "version": target.version, "status": target.status})


class MarketResearchRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=1000)
    company_website_url: str = ""
    default_city: str = "Lucknow"


_NODE_METADATA: dict[str, dict] = {
    # Prospect Intelligence Pipeline
    "validate_url_ssrf": {
        "label": "SSRF URL Guard",
        "agent": "Security Guardrail",
        "role": "Blocks private IPs, localhost, and unsafe redirects before crawling.",
        "kind": "guard",
        "tools": ["ssrf_validator", "ddgs"],
    },
    "crawl_and_audit_website": {
        "label": "Website Auditor",
        "agent": "Agent 3 · Auditor",
        "role": "Fetches HTML (or Crawl4AI on WAF/SPA), runs Lighthouse, detects placeholders, extracts emails.",
        "kind": "tool",
        "tools": ["httpx", "crawl4ai", "pagespeed"],
    },
    "reuse_existing_audit": {
        "label": "Reuse Cached Audit",
        "agent": "Audit Cache",
        "role": "Reuses a completed audit already stored in PostgreSQL without re-crawling.",
        "kind": "tool",
        "tools": ["postgres"],
    },
    "calculate_opportunity_score": {
        "label": "Opportunity Scorer",
        "agent": "Agent 4 · Scoring",
        "role": "Weighted deterministic score across industry fit, website gaps, contact quality, and city.",
        "kind": "tool",
        "tools": ["scoring_engine"],
    },
    "summarize_research": {
        "label": "Research Intelligence",
        "agent": "Agent 3/5 · Analyst",
        "role": "Synthesizes audit evidence and public web signals into a structured profile.",
        "kind": "agent",
        "tools": ["openai", "ddgs"],
    },
    "draft_evidence_outreach": {
        "label": "Outreach Personalizer",
        "agent": "Agent 5 · Personalization",
        "role": "Drafts concise, evidence-grounded B2B email with mandatory unsubscribe notice.",
        "kind": "agent",
        "tools": ["openai"],
    },
    "check_approval_eligibility": {
        "label": "Policy & Suppression",
        "agent": "OutboundPolicyService",
        "role": "Checks opt-out suppression list, valid email, and approval policy rules.",
        "kind": "guard",
        "tools": ["suppression_list", "postgres"],
    },
    "create_approval_record": {
        "label": "Queue Approval",
        "agent": "Approval Service",
        "role": "Stores immutable content-hashed message version inside Approvals.",
        "kind": "tool",
        "tools": ["postgres"],
    },
    "human_approval_gate": {
        "label": "Human Approval Gate",
        "agent": "LangGraph interrupt()",
        "role": "Pauses workflow persistently in Neon PostgresSaver until a human approves/rejects.",
        "kind": "gate",
        "tools": ["postgres_checkpointer"],
    },
    "finalize_after_review": {
        "label": "Post-Review Finalize",
        "agent": "Outreach Manager",
        "role": "Marks lead approved/rejected and emits domain event for permitted delivery.",
        "kind": "agent",
        "tools": ["resend", "postgres"],
    },
    "complete_without_approval": {
        "label": "Complete (No Queue)",
        "agent": "Pipeline Controller",
        "role": "Finishes research/audit cleanly when contact is suppressed or missing email.",
        "kind": "guard",
        "tools": ["postgres"],
    },
    # Discovery Orchestrator Subgraph
    "plan_icp": {
        "label": "Market Researcher",
        "agent": "Agent 1 · ICP Planner",
        "role": "Converts plain-language goals into target cities, categories, and search queries.",
        "kind": "agent",
        "tools": ["openai"],
    },
    "run_selected_providers": {
        "label": "Multi-Provider Search",
        "agent": "Agent 2 · Discovery",
        "role": "Fans across active business providers (Exa, Apify, Google Places, Overpass).",
        "kind": "tool",
        "tools": ["exa", "apify", "openstreetmap"],
    },
    "check_coverage": {
        "label": "Coverage Gate",
        "agent": "Discovery Router",
        "role": "Checks if unique results meet minimum threshold or need web search fallback.",
        "kind": "guard",
        "tools": ["dedupe_engine"],
    },
    "fallback_ddgs_search": {
        "label": "DuckDuckGo Fallback",
        "agent": "Fallback Search",
        "role": "Runs free ddgs web discovery when primary providers return sparse results.",
        "kind": "tool",
        "tools": ["ddgs"],
    },
    "dedupe_and_rank": {
        "label": "Dedupe & Rank",
        "agent": "Normalization Engine",
        "role": "Merges duplicates by domain/name/phone and prioritizes leads with websites/emails.",
        "kind": "tool",
        "tools": ["postgres"],
    },
}


@router.get("/agents/graph")
def get_agent_graph_info(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return live compiled LangGraph topologies, connected tool status, and real DB step metrics."""
    settings = get_settings()
    prospect = get_prospect_graph_topology()
    discovery = get_discovery_graph_topology()
    prospect["subgraphs"] = [discovery]

    # Live real step metrics aggregated straight from PostgreSQL
    rows = db.execute(
        select(
            AgentStep.node_name,
            func.count(AgentStep.id),
            func.avg(AgentStep.execution_time_ms),
            func.max(AgentStep.started_at),
        ).group_by(AgentStep.node_name)
    ).all()
    recent_metrics: dict[str, dict] = {}
    for node_name, cnt, avg_ms, last_at in rows:
        latest_step = db.scalars(
            select(AgentStep)
            .where(AgentStep.node_name == node_name)
            .order_by(AgentStep.started_at.desc())
            .limit(1)
        ).first()
        recent_metrics[node_name] = {
            "runs_count": int(cnt or 0),
            "avg_ms": int(round(avg_ms or 0)),
            "last_status": latest_step.status if latest_step else "idle",
            "last_run_at": last_at.isoformat() if last_at else None,
        }

    active_runs_count = db.scalar(
        select(func.count(AgentRun.id)).where(AgentRun.status == "running")
    ) or 0
    waiting_runs_count = db.scalar(
        select(func.count(AgentRun.id)).where(AgentRun.status == "waiting_approval")
    ) or 0
    total_runs_count = db.scalar(select(func.count(AgentRun.id))) or 0

    live_tools = [
        {"id": "openai", "label": f"OpenAI ({settings.openai_model})", "category": "LLM", "status": "live" if settings.openai_api_key else "off"},
        {"id": "crawl4ai", "label": "Crawl4AI + Chromium", "category": "Browser", "status": "live" if (settings.crawl_use_browser_fallback and is_crawl4ai_available()) else "actions_only"},
        {"id": "pagespeed", "label": "Google Lighthouse (PSI)", "category": "Audit", "status": "live" if settings.pagespeed_api_key else "off"},
        {"id": "exa", "label": "Exa Semantic Search", "category": "Discovery", "status": "live" if settings.exa_api_key else "off"},
        {"id": "apify", "label": "Apify Google Maps", "category": "Discovery", "status": "live" if settings.apify_api_key else "off"},
        {"id": "openstreetmap", "label": "OpenStreetMap Overpass", "category": "Discovery", "status": "live"},
        {"id": "ddgs", "label": "DuckDuckGo (ddgs)", "category": "Search", "status": "live" if (settings.search_enable_ddgs and is_ddgs_available()) else "off"},
        {"id": "resend", "label": "Resend Email + Svix", "category": "Email", "status": "live" if settings.resend_api_key else "off"},
        {"id": "postgres_checkpointer", "label": f"Checkpointer ({prospect.get('checkpointer', 'memory')})", "category": "State", "status": "live"},
    ]

    prospect["node_metadata"] = _NODE_METADATA
    prospect["recent_metrics"] = recent_metrics
    prospect["live_tools"] = live_tools
    prospect["summary_counts"] = {
        "total_runs": int(total_runs_count),
        "running": int(active_runs_count),
        "waiting_approval": int(waiting_runs_count),
    }
    return success_response(prospect)


@router.post("/ai/market-research")
def market_research(
    payload: MarketResearchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner", "sales", "operator")),
):
    """Agent 1 — Market Researcher & Natural-Language ICP Architect (LangGraph StateGraph)."""
    settings = get_settings()
    gw = ModelGateway(
        default_provider=settings.default_ai_provider,
        api_keys={
            "openai": settings.openai_api_key,
            "gemini": settings.gemini_api_key,
            "groq": settings.groq_api_key,
            "openrouter": settings.openrouter_api_key,
        },
        openai_model=settings.openai_model,
    )
    res = run_market_research_agent(
        payload.prompt,
        gateway=gw,
        company_website_url=payload.company_website_url,
        default_city=payload.default_city,
    )
    if res["tokens"] > 0 or res["cost_inr"] > 0:
        db.add(
            ProviderUsage(
                provider_name=res["provider"],
                operation="market_research",
                units_consumed=float(res["tokens"]),
                estimated_cost=res["cost_inr"],
                currency="INR",
            )
        )
    db.add(AuditLog(actor_email=user.email, action="agent.market_research", resource_type="agent", details={"model": res["model"], "cities": res["plan"]["cities"]}))
    db.commit()
    return success_response(res)


@router.get("/ai/providers")
def list_ai_providers(_: User = Depends(get_current_user)):
    settings = get_settings()
    gw = ModelGateway(
        default_provider=settings.default_ai_provider,
        api_keys={
            "openai": settings.openai_api_key,
            "gemini": settings.gemini_api_key,
            "groq": settings.groq_api_key,
            "openrouter": settings.openrouter_api_key,
        },
        openai_model=settings.openai_model,
    )
    return success_response({
        "default_provider": settings.default_ai_provider,
        "providers": gw.available_providers(),
    })


@router.get("/integrations")
def list_integrations(
    show_all: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    settings = get_settings()
    # Compute live status directly from runtime config so adding a key in .env reflects immediately
    catalog = [
        {"id": "openai", "provider_name": "openai", "category": "ai", "display_name": f"OpenAI ({settings.openai_model})", "status": "configured" if settings.openai_api_key else "not_configured", "enabled": bool(settings.openai_api_key), "config_summary": {"model": settings.openai_model, "active": settings.default_ai_provider == "openai"}},
        {"id": "gemini", "provider_name": "gemini", "category": "ai", "display_name": "Google Gemini", "status": "configured" if settings.gemini_api_key else "not_configured", "enabled": bool(settings.gemini_api_key), "config_summary": {"model": "gemini-2.0-flash", "active": settings.default_ai_provider == "gemini"}},
        {"id": "groq", "provider_name": "groq", "category": "ai", "display_name": "Groq Inference", "status": "configured" if settings.groq_api_key else "not_configured", "enabled": bool(settings.groq_api_key), "config_summary": {"model": "llama-3.3-70b-versatile", "active": settings.default_ai_provider == "groq"}},
        {"id": "openrouter", "provider_name": "openrouter", "category": "ai", "display_name": "OpenRouter", "status": "configured" if settings.openrouter_api_key else "not_configured", "enabled": bool(settings.openrouter_api_key), "config_summary": {"model": "openrouter/auto", "active": settings.default_ai_provider == "openrouter"}},
        {"id": "local_ai", "provider_name": "local_ai", "category": "ai", "display_name": "Local Deterministic Engine", "status": "available", "enabled": True, "config_summary": {"model": "deterministic-v1", "active": settings.default_ai_provider == "local"}},
        {"id": "openstreetmap", "provider_name": "openstreetmap", "category": "business_data", "display_name": "OpenStreetMap (Overpass + Nominatim)", "status": "available", "enabled": True, "config_summary": {"requires_key": False}},
        {"id": "duckduckgo", "provider_name": "duckduckgo", "category": "search", "display_name": "DuckDuckGo Search (ddgs)", "status": "available" if is_ddgs_available() and settings.search_enable_ddgs else "not_configured", "enabled": is_ddgs_available() and settings.search_enable_ddgs, "config_summary": {"requires_key": False}},
        {"id": "exa", "provider_name": "exa", "category": "business_data", "display_name": "Exa Semantic Search", "status": "configured" if settings.exa_api_key else "not_configured", "enabled": bool(settings.exa_api_key), "config_summary": {"free_tier": "$10/mo credits"}},
        {"id": "apify", "provider_name": "apify", "category": "business_data", "display_name": "Apify Google Maps Actor", "status": "configured" if settings.apify_api_key else "not_configured", "enabled": bool(settings.apify_api_key), "config_summary": {"free_tier": "$5/mo credits", "actor": settings.apify_google_maps_actor}},
        {"id": "google_places", "provider_name": "google_places", "category": "business_data", "display_name": "Google Places (New)", "status": "configured" if settings.google_places_api_key else "not_configured", "enabled": bool(settings.google_places_api_key), "config_summary": {"requires_key": True}},
        {"id": "manual_csv", "provider_name": "manual_csv", "category": "business_data", "display_name": "Manual CSV Import", "status": "available", "enabled": True, "config_summary": {"requires_key": False}},
        {"id": "crawl_auditor", "provider_name": "crawl_auditor", "category": "crawling", "display_name": "SSRF-Safe HTML Auditor", "status": "available", "enabled": True, "config_summary": {"timeout_s": settings.crawl_timeout_seconds}},
        {"id": "crawl4ai", "provider_name": "crawl4ai", "category": "crawling", "display_name": "Crawl4AI (Playwright JS)", "status": "available" if is_crawl4ai_available() else "not_configured", "enabled": is_crawl4ai_available() and settings.crawl_use_browser_fallback, "config_summary": {"requires_key": False, "open_source": True}},
        {"id": "pagespeed", "provider_name": "pagespeed", "category": "crawling", "display_name": "PageSpeed Insights", "status": "configured" if settings.pagespeed_api_key else "not_configured", "enabled": bool(settings.pagespeed_api_key), "config_summary": {"requires_key": True}},
        {"id": "resend", "provider_name": "resend", "category": "email", "display_name": "Resend Email", "status": "configured" if settings.resend_api_key else "not_configured", "enabled": bool(settings.resend_api_key), "config_summary": {"from": settings.email_from_address}},
        {"id": "console_email", "provider_name": "console_email", "category": "email", "display_name": "Console Email Adapter (Dev)", "status": "available", "enabled": settings.email_provider == "console", "config_summary": {"from": settings.email_from_address}},
    ]
    if show_all:
        return success_response(catalog)
    # Hide unconfigured AI/provider clutter; keep configured/available providers (hide local_ai if a real AI provider is configured)
    has_live_ai = any(p["category"] == "ai" and p["provider_name"] != "local_ai" and p["status"] == "configured" for p in catalog)
    has_live_email = settings.email_provider == "resend" and bool(settings.resend_api_key)
    filtered = [
        p for p in catalog
        if p["status"] in {"configured", "available"}
        and not (p["provider_name"] == "local_ai" and has_live_ai)
        and not (p["provider_name"] == "console_email" and has_live_email)
    ]
    return success_response(filtered)


@router.get("/integrations/{provider_name}/health")
def integration_health(provider_name: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    live_items = list_integrations(show_all=True, db=db, _=user)["data"]
    match = next((p for p in live_items if p["provider_name"] == provider_name), None)
    if match:
        return success_response({
            "provider_name": provider_name,
            "status": match["status"],
            "healthy": match["status"] in {"available", "configured"},
        })
    acc = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == provider_name))
    return success_response({
        "provider_name": provider_name,
        "status": acc.status if acc else "unknown",
        "healthy": acc.status in {"available", "configured"} if acc else False,
    })


@router.get("/system/monitor")
def system_monitor(db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "owner", "operator"))):
    settings = get_settings()
    events = db.scalars(select(SystemEvent).order_by(SystemEvent.created_at.desc()).limit(25)).all()
    audits = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(25)).all()
    suppressed_count = db.scalar(select(func.count(SuppressionEntry.id))) or 0
    worker_mode = (
        "celery_redis"
        if settings.celery_broker_url
        else "inline_async (Celery/Redis ready via docker-compose)"
    )
    _, ckpt_backend = get_checkpointer()
    return success_response({
        "api_status": "healthy",
        "graph_engine": "langgraph",
        "checkpointer": ckpt_backend,
        "worker_mode": worker_mode,
        "queue_depth": 0,
        "failed_jobs": 0,
        "suppression_count": suppressed_count,
        "events": [
            {"id": str(e.id), "level": e.level, "component": e.component, "message": e.message, "created_at": e.created_at.isoformat()}
            for e in events
        ],
        "audit_logs": [
            {"id": str(a.id), "actor_email": a.actor_email, "action": a.action, "resource_type": a.resource_type, "resource_id": a.resource_id, "created_at": a.created_at.isoformat()}
            for a in audits
        ],
    })
