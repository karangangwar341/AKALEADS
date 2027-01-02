from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import logging
import time
from datetime import datetime, timezone
from typing import Any, Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.graphs.checkpointer import get_checkpointer
from ai.model_gateway.gateway import ModelGateway
from ai.services.company_profile import load_company_profile, match_best_offering
from ai.services.personalization import generate_outreach_draft, generate_whatsapp_proposal, normalize_whatsapp_digits
from ai.services.scoring import calculate_opportunity_score
from config import get_settings
from core.enums import ApprovalStatus, LeadStatus
from database.models import (
    Activity,
    AgentRun,
    AgentStep,
    Approval,
    ApprovalEvent,
    AuditFinding,
    Campaign,
    CampaignLead,
    Lead,
    LeadSource,
    ProviderUsage,
    ProviderAccount,
    ResearchFinding,
    ResearchRun,
    SuppressionEntry,
    WebsiteAudit,
)
from database.session import SessionLocal
from events.outbox import emit_event
from integrations.crawling.auditor import run_no_website_online_presence_audit, run_website_audit
from integrations.crawling.campaign_checks import build_campaign_context_dict
from integrations.crawling.ssrf import UnsafeURLError, validate_safe_url
from integrations.email.policy import is_recipient_suppressed
from integrations.search.duckduckgo import find_official_website, search_business_signals
from security.auth import compute_content_hash

logger = logging.getLogger("aka.langgraph.prospect_pipeline")

# Scoped SQLAlchemy session passed safely outside msgpack-checkpointed state
_current_db: contextvars.ContextVar[Session | None] = contextvars.ContextVar("aka_lg_db", default=None)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _run_coro_sync(coro):
    """Execute an async coroutine safely whether or not an event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class ProspectState(TypedDict, total=False):
    run_id: str
    lead_id: str
    campaign_id: str | None
    service_offering: str
    actor_name: str
    skip_live_crawl: bool
    website_url: str
    business_name: str
    specialty: str
    city: str
    url_safe: bool
    audit_score: float | None
    audit_findings: list[dict[str, Any]]
    markdown_excerpt: str
    web_signals: list[str]
    extracted_email: str | None
    opportunity_score: float
    total_tokens: int
    estimated_cost_inr: float
    model_used: str
    draft: dict[str, Any]
    eligible_for_approval: bool
    skip_reason: str | None
    approval_id: str | None
    content_hash: str | None
    auto_sent: bool
    human_decision: str | None
    reviewer_email: str | None
    review_note: str | None
    status: str


def _get_db() -> tuple[Session, bool]:
    db = _current_db.get()
    if db is not None:
        return db, False
    return SessionLocal(), True


def _record_step(
    db: Session,
    run_id: UUID,
    node_name: str,
    status: str,
    started_ms: float,
    output_summary: dict[str, Any] | None = None,
    token_usage: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    elapsed_ms = max(1, int((time.perf_counter() - started_ms) * 1000))
    db.add(
        AgentStep(
            run_id=run_id,
            node_name=node_name,
            status=status,
            execution_time_ms=elapsed_ms,
            token_usage=token_usage or {"total": 0},
            output_summary=output_summary or {},
            error_message=error_message,
            completed_at=_utcnow(),
        )
    )


def _build_gateway() -> ModelGateway:
    settings = get_settings()
    return ModelGateway(
        default_provider=settings.default_ai_provider,
        api_keys={
            "openai": settings.openai_api_key,
            "gemini": settings.gemini_api_key,
            "groq": settings.groq_api_key,
            "openrouter": settings.openrouter_api_key,
        },
        openai_model=settings.openai_model,
    )


# ── LangGraph Nodes ──────────────────────────────────────────────────────────

def _node_validate_url_ssrf(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        run = db.get(AgentRun, run_id)
        if run:
            run.current_node = "validate_url_ssrf"
        website_url = (state.get("website_url") or "").strip()
        if not website_url and not state.get("skip_live_crawl") and get_settings().search_enable_ddgs:
            discovered_url = find_official_website(
                state.get("business_name") or "",
                state.get("city") or "",
                state.get("specialty") or "",
            )
            if discovered_url:
                website_url = discovered_url
                lead_obj = db.get(Lead, UUID(state["lead_id"]))
                if lead_obj and not lead_obj.website_url:
                    lead_obj.website_url = discovered_url
                    db.add(
                        Activity(
                            lead_id=lead_obj.id,
                            activity_type="enrichment",
                            summary=f"Found likely official website '{discovered_url}' via free DuckDuckGo search (unverified).",
                            actor_name=state.get("actor_name", "LangGraph Runtime"),
                        )
                    )
        url_safe = False
        if website_url:
            try:
                validate_safe_url(website_url)
                url_safe = True
                _record_step(db, run_id, "validate_url_ssrf", "completed", t0, {"url_safe": True, "url": website_url})
            except UnsafeURLError as exc:
                _record_step(db, run_id, "validate_url_ssrf", "failed", t0, {"url_safe": False}, error_message=str(exc))
        else:
            _record_step(db, run_id, "validate_url_ssrf", "skipped", t0, {"reason": "no_website_url"})
        db.flush()
        return {"url_safe": url_safe, "website_url": website_url}
    finally:
        if owns:
            db.commit()
            db.close()


def _node_crawl_and_audit_website(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        if run:
            run.current_node = "crawl_and_audit_website"
        settings = get_settings()
        camp = db.get(Campaign, UUID(state["campaign_id"])) if state.get("campaign_id") else None
        if not camp:
            cl = db.scalars(
                select(CampaignLead).where(CampaignLead.lead_id == lead.id).order_by(CampaignLead.created_at.desc())
            ).first()
            if cl:
                camp = db.get(Campaign, cl.campaign_id)
        camp_ctx = build_campaign_context_dict(camp)
        lead_sources_rows = list(db.scalars(select(LeadSource).where(LeadSource.lead_id == lead.id)).all())
        lead_ctx = {
            "business_name": lead.business_name,
            "city": lead.city,
            "specialty": lead.specialty,
            "email": lead.email or "",
            "lead_sources": [
                {"provider": s.provider, "source_url": s.source_url, "raw_reference": s.raw_reference or {}}
                for s in lead_sources_rows
            ],
            "enable_web_search": bool(settings.search_enable_ddgs and not state.get("skip_live_crawl")),
            "enable_dns_check": True,
        }
        res = _run_coro_sync(
            run_website_audit(
                lead.website_url,
                timeout_seconds=settings.crawl_timeout_seconds,
                max_bytes=settings.crawl_max_bytes,
                max_pages=settings.crawl_max_pages,
                pagespeed_api_key=settings.pagespeed_api_key,
                use_browser_fallback=settings.crawl_use_browser_fallback,
                browser_timeout_ms=settings.crawl_browser_timeout_ms,
                campaign_context=camp_ctx,
                lead_context=lead_ctx,
            )
        )
        audit = WebsiteAudit(
            lead_id=lead.id,
            target_url=res.target_url,
            final_url=res.final_url,
            status=res.status,
            http_status=res.http_status,
            has_ssl=res.has_ssl,
            overall_score=res.overall_score if res.status == "completed" else None,
            category_scores=res.category_scores,
            page_metadata=res.page_metadata,
            pages_crawled=res.pages_crawled,
            recommended_service=res.recommended_service,
            summary=res.summary,
            error_message=res.error_message,
            completed_at=_utcnow(),
        )
        db.add(audit)
        db.flush()

        findings_dicts: list[dict[str, Any]] = []
        for f in res.findings:
            db.add(
                AuditFinding(
                    audit_id=audit.id,
                    category=f.category,
                    severity=f.severity,
                    title=f.title,
                    description=f.description,
                    page_url=f.page_url,
                    evidence=f.evidence,
                    fact_type=f.fact_type,
                    confidence=f.confidence,
                    verified=True,
                )
            )
            findings_dicts.append({
                "category": f.category,
                "severity": f.severity,
                "title": f.title,
                "description": f.description,
                "page_url": f.page_url,
                "evidence": f.evidence or {},
                "finding": f.description,
            })

        extracted_email: str | None = None
        if res.status == "completed":
            lead.audit_score = res.overall_score
            extracted_list = res.page_metadata.get("extracted_emails") or []
            if not lead.email and extracted_list:
                for cand in extracted_list:
                    if not is_recipient_suppressed(db, cand):
                        lead.email = cand
                        extracted_email = cand
                        db.add(
                            Activity(
                                lead_id=lead.id,
                                activity_type="enrichment",
                                summary=f"Extracted public contact email '{cand}' from website audit (unverified).",
                                actor_name=state.get("actor_name", "LangGraph Runtime"),
                            )
                        )
                        break
            emit_event(db, "website.audit.completed", str(audit.id), {"lead_id": str(lead.id), "score": res.overall_score})

        _record_step(
            db,
            run_id,
            "crawl_and_audit_website",
            "completed" if res.status == "completed" else "failed",
            t0,
            {
                "audit_score": res.overall_score if res.status == "completed" else None,
                "findings": len(res.findings),
                "extracted_email": extracted_email,
                "crawler_engine": res.page_metadata.get("crawler_engine", "httpx"),
            },
            error_message=res.error_message,
        )
        db.flush()
        return {
            "audit_score": res.overall_score if res.status == "completed" else lead.audit_score,
            "audit_findings": findings_dicts,
            "markdown_excerpt": str(res.page_metadata.get("markdown_excerpt") or "")[:1500],
            "extracted_email": extracted_email,
        }
    finally:
        if owns:
            db.commit()
            db.close()


def _node_reuse_existing_audit(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        if run:
            run.current_node = "reuse_existing_audit"
        findings_dicts: list[dict[str, Any]] = []
        existing_audit = db.scalar(
            select(WebsiteAudit)
            .where(WebsiteAudit.lead_id == lead.id, WebsiteAudit.status == "completed")
            .order_by(WebsiteAudit.created_at.desc())
        )
        if not existing_audit and lead and not (lead.website_url or "").strip() and not state.get("skip_live_crawl"):
            settings = get_settings()
            camp = db.get(Campaign, UUID(state["campaign_id"])) if state.get("campaign_id") else None
            if not camp:
                cl = db.scalars(select(CampaignLead).where(CampaignLead.lead_id == lead.id).order_by(CampaignLead.created_at.desc())).first()
                if cl:
                    camp = db.get(Campaign, cl.campaign_id)
            srows = list(db.scalars(select(LeadSource).where(LeadSource.lead_id == lead.id)).all())
            nw_res = run_no_website_online_presence_audit(
                lead_context={
                    "business_name": lead.business_name,
                    "city": lead.city,
                    "specialty": lead.specialty,
                    "email": lead.email or "",
                    "lead_sources": [{"provider": s.provider, "source_url": s.source_url, "raw_reference": s.raw_reference or {}} for s in srows],
                    "enable_web_search": bool(settings.search_enable_ddgs),
                },
                campaign_context=build_campaign_context_dict(camp),
            )
            existing_audit = WebsiteAudit(
                lead_id=lead.id,
                target_url=nw_res.target_url,
                final_url="",
                status="completed",
                http_status=None,
                has_ssl=False,
                overall_score=nw_res.overall_score,
                category_scores=nw_res.category_scores,
                page_metadata=nw_res.page_metadata,
                pages_crawled=0,
                recommended_service=nw_res.recommended_service,
                summary=nw_res.summary,
                completed_at=_utcnow(),
            )
            db.add(existing_audit)
            db.flush()
            for f in nw_res.findings:
                db.add(AuditFinding(
                    audit_id=existing_audit.id,
                    category=f.category,
                    severity=f.severity,
                    title=f.title,
                    description=f.description,
                    page_url=f.page_url,
                    evidence=f.evidence,
                    fact_type=f.fact_type,
                    confidence=f.confidence,
                    verified=True,
                ))
            lead.audit_score = nw_res.overall_score
        if existing_audit:
            existing_findings = db.scalars(select(AuditFinding).where(AuditFinding.audit_id == existing_audit.id)).all()
            findings_dicts = [
                {
                    "category": f.category,
                    "severity": f.severity,
                    "title": f.title,
                    "description": f.description,
                    "page_url": f.page_url,
                    "evidence": f.evidence or {},
                    "finding": f.description,
                }
                for f in existing_findings
            ]
        _record_step(
            db,
            run_id,
            "reuse_existing_audit",
            "skipped",
            t0,
            {"reason": "skip_live_crawl" if state.get("skip_live_crawl") else "no_safe_url", "reused_findings": len(findings_dicts)},
        )
        db.flush()
        return {
            "audit_score": lead.audit_score if lead else None,
            "audit_findings": findings_dicts,
        }
    finally:
        if owns:
            db.commit()
            db.close()


def _node_calculate_opportunity_score(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        if run:
            run.current_node = "calculate_opportunity_score"
        latest_audit = db.scalars(
            select(WebsiteAudit)
            .where(WebsiteAudit.lead_id == lead.id, WebsiteAudit.status == "completed")
            .order_by(WebsiteAudit.created_at.desc())
        ).first()
        audit_meta = (latest_audit.page_metadata or {}) if latest_audit else {}
        op_meta = audit_meta.get("online_presence") or {}
        gbp_meta = op_meta.get("google_business") or {}
        opp_score, breakdown = calculate_opportunity_score(
            specialty=lead.specialty,
            city=lead.city,
            website_url=lead.website_url,
            audit_score=lead.audit_score,
            has_email=bool(lead.email),
            has_phone=bool(lead.phone),
            verified=lead.verified,
            business_name=lead.business_name,
            campaign_fit_score=audit_meta.get("campaign_fit_score"),
            online_presence_score=op_meta.get("score"),
            google_rating=gbp_meta.get("rating") if gbp_meta.get("status") == "available" else None,
            google_reviews=gbp_meta.get("reviews_count") if gbp_meta.get("status") == "available" else None,
            is_social_only=bool(audit_meta.get("is_social_only")),
        )
        lead.opportunity_score = opp_score
        lead.score_breakdown = breakdown
        _record_step(db, run_id, "calculate_opportunity_score", "completed", t0, {"opportunity_score": opp_score})
        db.flush()
        return {"opportunity_score": opp_score}
    finally:
        if owns:
            db.commit()
            db.close()


def _node_summarize_research(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        campaign_id = UUID(state["campaign_id"]) if state.get("campaign_id") else None
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        if run:
            run.current_node = "summarize_research"
        gw = _build_gateway()
        findings = state.get("audit_findings") or []
        finding_titles = [f.get("title", "") for f in findings if f.get("title")]
        web_snippets: list[str] = []
        if not state.get("skip_live_crawl") and get_settings().search_enable_ddgs:
            signals = search_business_signals(lead.business_name, lead.city, lead.specialty, max_results=2)
            web_snippets = [f"{s['title']}: {s['snippet'][:180]}" for s in signals if s.get("snippet")]
        md_excerpt = (state.get("markdown_excerpt") or "").strip()
        context_items = list(finding_titles)
        if web_snippets:
            context_items.append("Public web context: " + " | ".join(web_snippets[:2]))
        if md_excerpt:
            context_items.append("Rendered site excerpt: " + md_excerpt[:500])
        summary_res = gw.summarize_prospect(
            lead.business_name,
            lead.specialty,
            lead.city,
            lead.audit_score,
            findings=context_items,
        )
        tokens = summary_res.prompt_tokens + summary_res.completion_tokens
        total_tokens = int(state.get("total_tokens") or 0) + tokens
        total_cost = round(float(state.get("estimated_cost_inr") or 0.0) + summary_res.estimated_cost_inr, 6)
        if run:
            run.model_used = summary_res.model
            run.estimated_cost_inr = total_cost
            run.total_tokens = total_tokens
        db.add(
            ProviderUsage(
                provider_name=summary_res.provider,
                operation="summarize_prospect",
                campaign_id=campaign_id,
                agent_run_id=run_id,
                units_consumed=float(tokens),
                estimated_cost=summary_res.estimated_cost_inr,
                currency="INR",
            )
        )
        db.add(
            ResearchRun(
                lead_id=lead.id,
                status="completed",
                summary=summary_res.output_text,
                digital_presence={"has_website": bool(lead.website_url), "audit_score": lead.audit_score},
                recommended_service=state.get("service_offering") or "Website & Custom Software Development",
                confidence=0.88 if lead.verified else 0.72,
                model_used=summary_res.model,
            )
        )
        db.add(
            ResearchFinding(
                lead_id=lead.id,
                category="digital_presence",
                finding=summary_res.output_text,
                fact_type="interpretation",
                confidence=0.88 if lead.verified else 0.72,
                generated_by=summary_res.model,
                verified=False,
            )
        )
        emit_event(db, "lead.researched", str(lead.id), {"opportunity_score": state.get("opportunity_score")})
        _record_step(
            db,
            run_id,
            "summarize_research",
            "completed",
            t0,
            {"model": summary_res.model, "fallback_used": summary_res.fallback_used, "cost_inr": summary_res.estimated_cost_inr},
            token_usage={"prompt": summary_res.prompt_tokens, "completion": summary_res.completion_tokens, "total": tokens},
        )
        db.flush()
        return {"total_tokens": total_tokens, "estimated_cost_inr": total_cost, "model_used": summary_res.model}
    finally:
        if owns:
            db.commit()
            db.close()


def _node_draft_evidence_outreach(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        campaign_id = UUID(state["campaign_id"]) if state.get("campaign_id") else None
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        if run:
            run.current_node = "draft_evidence_outreach"
        settings = get_settings()
        service_offering = state.get("service_offering") or "Website & Custom Software Development"
        findings = list(state.get("audit_findings") or [])
        total_tokens = int(state.get("total_tokens") or 0)
        total_cost = float(state.get("estimated_cost_inr") or 0.0)

        # Load stored Company Brain, Workspace config, latest Audit metrics, ResearchRun & Campaign context
        company_profile = load_company_profile(db)
        ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
        ws_cfg = (ws_row.config_summary or {}) if ws_row else {}

        latest_audit = db.scalars(
            select(WebsiteAudit).where(WebsiteAudit.lead_id == lead.id).order_by(WebsiteAudit.created_at.desc())
        ).first()
        audit_metrics: dict[str, Any] = {}
        campaign_checks: list[dict[str, Any]] = []
        online_presence: dict[str, Any] | None = None
        if latest_audit:
            meta = latest_audit.page_metadata or {}
            psi = meta.get("pagespeed") or {}
            campaign_checks = list(meta.get("campaign_checks") or [])
            online_presence = meta.get("online_presence") or None
            audit_metrics = {
                "overall_score": latest_audit.overall_score,
                "performance_score": psi.get("performance_score"),
                "lcp_ms": psi.get("lcp_ms"),
                "has_ssl": latest_audit.has_ssl,
                "is_placeholder": bool(meta.get("is_placeholder")),
                "is_social_only": bool(meta.get("is_social_only")),
                "social_platform": meta.get("social_platform", ""),
                "pages_crawled": latest_audit.pages_crawled,
            }
            if not findings:
                db_findings = db.scalars(
                    select(AuditFinding).where(AuditFinding.audit_id == latest_audit.id)
                ).all()
                findings = [
                    {
                        "category": f.category,
                        "severity": f.severity,
                        "title": f.title,
                        "description": f.description,
                        "page_url": f.page_url,
                        "evidence": f.evidence or {},
                    }
                    for f in db_findings
                ]

        latest_research = db.scalars(
            select(ResearchRun).where(ResearchRun.lead_id == lead.id).order_by(ResearchRun.created_at.desc())
        ).first()
        research_summary = latest_research.summary if latest_research else ""

        camp = db.get(Campaign, campaign_id) if campaign_id else None
        if not camp:
            cl = db.scalars(
                select(CampaignLead).where(CampaignLead.lead_id == lead.id).order_by(CampaignLead.created_at.desc())
            ).first()
            if cl:
                camp = db.get(Campaign, cl.campaign_id)
        campaign_context = f"{camp.name}: {camp.description}".strip(": ") if camp else ""
        camp_offering = (camp.service_offering if camp else "") or service_offering
        camp_criteria = (camp.qualification_criteria or {}) if camp else {}
        messaging_prompt = str(camp_criteria.get("messaging_prompt") or "").strip()
        reference_links = list(camp_criteria.get("reference_links") or [])

        from database.models import Contact
        from security.share_links import build_audit_share_url

        primary_contact = db.scalars(
            select(Contact).where(Contact.lead_id == lead.id).order_by(Contact.is_primary.desc(), Contact.verified.desc())
        ).first()
        recipient_name = (primary_contact.full_name if primary_contact else "") or ""
        audit_report_url = (
            build_audit_share_url(
                latest_audit.id,
                db=db,
                business_name=lead.business_name,
                ttl_days=60,
                created_by="langgraph-runtime",
            )
            if latest_audit and latest_audit.status == "completed"
            else ""
        )

        matched_offering = match_best_offering(
            company_profile,
            business_name=lead.business_name,
            specialty=lead.specialty,
            campaign_service_offering=camp_offering,
            audit_findings=findings,
        )

        if settings.ai_enable_llm_outreach:
            gw = _build_gateway()
            draft_res = gw.draft_outreach(
                business_name=lead.business_name,
                specialty=lead.specialty,
                city=lead.city,
                service_offering=camp_offering,
                audit_findings=findings,
                has_website=bool(lead.website_url),
                audit_metrics=audit_metrics,
                campaign_checks=campaign_checks,
                online_presence=online_presence,
                messaging_prompt=messaging_prompt,
                reference_links=reference_links,
                company_profile=company_profile,
                matched_offering=matched_offering,
                research_summary=research_summary,
                campaign_context=campaign_context,
                sender_name=ws_cfg.get("sender_name", ""),
                email_signature=ws_cfg.get("email_signature", ""),
                booking_url=ws_cfg.get("booking_url", ""),
                recipient_name=recipient_name,
                audit_report_url=audit_report_url,
            )
            draft = draft_res.structured or generate_outreach_draft(
                business_name=lead.business_name,
                specialty=lead.specialty,
                city=lead.city,
                service_offering=camp_offering,
                audit_findings=findings,
                has_website=bool(lead.website_url),
                audit_metrics=audit_metrics,
                campaign_checks=campaign_checks,
                online_presence=online_presence,
                messaging_prompt=messaging_prompt,
                reference_links=reference_links,
                company_profile=company_profile,
                matched_offering=matched_offering,
                research_summary=research_summary,
                sender_name=ws_cfg.get("sender_name", ""),
                email_signature=ws_cfg.get("email_signature", ""),
                booking_url=ws_cfg.get("booking_url", ""),
                recipient_name=recipient_name,
                audit_report_url=audit_report_url,
            )
            dtok = draft_res.prompt_tokens + draft_res.completion_tokens
            total_tokens += dtok
            total_cost = round(total_cost + draft_res.estimated_cost_inr, 6)
            if dtok > 0 or draft_res.estimated_cost_inr > 0:
                db.add(
                    ProviderUsage(
                        provider_name=draft_res.provider,
                        operation="draft_outreach",
                        campaign_id=campaign_id,
                        agent_run_id=run_id,
                        units_consumed=float(dtok),
                        estimated_cost=draft_res.estimated_cost_inr,
                        currency="INR",
                    )
                )
            _record_step(
                db,
                run_id,
                "draft_evidence_outreach",
                "completed",
                t0,
                {
                    "subject": draft["email_subject"],
                    "points": len(draft["personalization_points"]),
                    "matched_offering": draft.get("matched_offering_name") or (matched_offering or {}).get("name", ""),
                    "model": draft_res.model,
                    "fallback_used": draft_res.fallback_used,
                    "cost_inr": draft_res.estimated_cost_inr,
                },
                token_usage={"prompt": draft_res.prompt_tokens, "completion": draft_res.completion_tokens, "total": dtok},
            )
        else:
            draft = generate_outreach_draft(
                business_name=lead.business_name,
                specialty=lead.specialty,
                city=lead.city,
                service_offering=camp_offering,
                audit_findings=findings,
                has_website=bool(lead.website_url),
                audit_metrics=audit_metrics,
                campaign_checks=campaign_checks,
                online_presence=online_presence,
                company_profile=company_profile,
                matched_offering=matched_offering,
                research_summary=research_summary,
                sender_name=ws_cfg.get("sender_name", ""),
                email_signature=ws_cfg.get("email_signature", ""),
                booking_url=ws_cfg.get("booking_url", ""),
                recipient_name=recipient_name,
                audit_report_url=audit_report_url,
            )
            _record_step(
                db,
                run_id,
                "draft_evidence_outreach",
                "completed",
                t0,
                {
                    "subject": draft["email_subject"],
                    "points": len(draft["personalization_points"]),
                    "matched_offering": draft.get("matched_offering_name") or (matched_offering or {}).get("name", ""),
                    "model": "deterministic-v1",
                },
            )

        if run:
            run.total_tokens = total_tokens
            run.estimated_cost_inr = total_cost
        db.flush()
        return {"draft": draft, "total_tokens": total_tokens, "estimated_cost_inr": total_cost}
    finally:
        if owns:
            db.commit()
            db.close()


def _node_check_approval_eligibility(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead = db.get(Lead, UUID(state["lead_id"]))
        suppressed_email = bool(lead and lead.email and is_recipient_suppressed(db, lead.email))
        suppressed = suppressed_email or (lead is not None and lead.status == LeadStatus.SUPPRESSED.value)
        if suppressed:
            _record_step(db, run_id, "check_approval_eligibility", "completed", t0, {"eligible": False, "reason": "suppressed"})
            return {"eligible_for_approval": False, "skip_reason": "suppressed"}
        if not lead:
            _record_step(db, run_id, "check_approval_eligibility", "completed", t0, {"eligible": False, "reason": "missing_lead"})
            return {"eligible_for_approval": False, "skip_reason": "missing_lead"}
        wa_digits = normalize_whatsapp_digits(lead.phone or "")
        if not lead.email and not wa_digits:
            _record_step(db, run_id, "check_approval_eligibility", "completed", t0, {"eligible": False, "reason": "missing_contact"})
            return {"eligible_for_approval": False, "skip_reason": "missing_contact"}
        channel = "email" if lead.email else "whatsapp"
        _record_step(db, run_id, "check_approval_eligibility", "completed", t0, {"eligible": True, "channel": channel})
        return {"eligible_for_approval": True, "skip_reason": None}
    finally:
        if owns:
            db.commit()
            db.close()


def _node_create_approval_record(state: ProspectState) -> dict[str, Any]:
    """Side-effect node executed ONCE before interrupt() so resumes stay 100% idempotent."""
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        campaign_id = UUID(state["campaign_id"]) if state.get("campaign_id") else None
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        draft = state.get("draft") or {}
        findings = state.get("audit_findings") or []

        is_whatsapp = not (lead.email or "").strip()
        if is_whatsapp:
            wa_digits = normalize_whatsapp_digits(lead.phone or "")
            recipient = f"whatsapp:{wa_digits}"
            latest_audit = db.scalars(
                select(WebsiteAudit).where(WebsiteAudit.lead_id == lead.id, WebsiteAudit.status == "completed").order_by(WebsiteAudit.created_at.desc())
            ).first()
            meta = (latest_audit.page_metadata or {}) if latest_audit else {}
            camp = db.get(Campaign, campaign_id) if campaign_id else None
            camp_criteria = (camp.qualification_criteria or {}) if camp else {}
            wa_prompt = str(camp_criteria.get("messaging_prompt") or "").strip()
            wa_refs = list(camp_criteria.get("reference_links") or [])
            from security.share_links import build_audit_share_url
            wa_url = build_audit_share_url(latest_audit.id, db=db, business_name=lead.business_name, ttl_days=60, created_by="langgraph-runtime") if latest_audit else ""
            wa_gw = _build_gateway()
            wa_res = wa_gw.draft_whatsapp_proposal(
                business_name=lead.business_name,
                specialty=lead.specialty,
                city=lead.city,
                service_offering=(camp.service_offering if camp else "") or state.get("service_offering") or "Custom Business Website",
                campaign_checks=meta.get("campaign_checks") or [],
                online_presence=meta.get("online_presence") or None,
                has_website=bool((lead.website_url or "").strip()) and not bool(meta.get("is_social_only")),
                messaging_prompt=wa_prompt,
                reference_links=wa_refs,
                company_profile=load_company_profile(db),
                audit_report_url=wa_url,
            )
            wa_draft = wa_res.structured or generate_whatsapp_proposal(
                business_name=lead.business_name,
                specialty=lead.specialty,
                city=lead.city,
                service_offering=(camp.service_offering if camp else "") or state.get("service_offering") or "Custom Business Website",
                campaign_checks=meta.get("campaign_checks") or [],
                online_presence=meta.get("online_presence") or None,
                has_website=bool((lead.website_url or "").strip()) and not bool(meta.get("is_social_only")),
                messaging_prompt=wa_prompt,
                reference_links=wa_refs,
                audit_report_url=wa_url,
            )
            draft = wa_draft
        else:
            recipient = lead.email.lower().strip()

        chash = compute_content_hash(recipient, draft["email_subject"], draft["email_body"])
        prioritized_findings = sorted(
            findings,
            key=lambda x: (
                0 if x.get("category") == "campaign_fit" else (1 if x.get("category") == "online_presence" else 2),
                {"high": 0, "medium": 1, "low": 2, "info": 3}.get(str(x.get("severity") or "info").lower(), 3),
            ),
        )
        appr = Approval(
            lead_id=lead.id,
            campaign_id=campaign_id,
            recipient_email=recipient,
            subject=draft["email_subject"],
            body=draft["email_body"],
            content_hash=chash,
            evidence_summary=[
                {"category": f.get("category", "observation"), "finding": f.get("title", "")}
                for f in prioritized_findings[:5]
            ] + (
                [{"category": "matched_offering", "finding": f"{draft['matched_offering_name']} — {draft.get('match_reason', '')}".strip(" —")}]
                if draft.get("matched_offering_name")
                else []
            ),
            compliance_checks={
                "channel": "whatsapp" if is_whatsapp else "email",
                "manual_whatsapp_only": is_whatsapp,
                "suppression_clear": True,
                "has_opt_out_notice": ("stop" in draft["email_body"].lower()) if is_whatsapp else ("unsubscribe" in draft["email_body"].lower()),
                "no_medical_claims": True,
                "source_verified": bool(lead.verified),
            },
            status=ApprovalStatus.PENDING.value,
        )
        db.add(appr)
        db.flush()
        db.add(
            ApprovalEvent(
                approval_id=appr.id,
                action="requested",
                actor_email="langgraph-runtime@akainnovations.in",
                content_hash=chash,
                note=f"Checkpointed in LangGraph thread {run_id} awaiting mandatory human approval.",
            )
        )
        approval_id = str(appr.id)
        _, backend = get_checkpointer()

        # Optional guarded auto-send: ONLY runs when admin enabled auto_send_enabled AND all 12 safety checks pass!
        ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
        ws_cfg = (ws_row.config_summary or {}) if ws_row else {}
        if not is_whatsapp and bool(ws_cfg.get("auto_send_enabled", False)):
            from integrations.email.auto_send import try_auto_send_approval

            auto_res = try_auto_send_approval(
                db,
                approval=appr,
                lead=lead,
                opportunity_score=state.get("opportunity_score"),
                ws_cfg=ws_cfg,
                settings=get_settings(),
            )
            if auto_res.get("auto_sent"):
                if run:
                    run.current_node = "create_approval_record"
                    run.status = "completed"
                    run.completed_at = _utcnow()
                    run.output_summary = {
                        "audit_score": lead.audit_score,
                        "opportunity_score": state.get("opportunity_score"),
                        "approval_id": approval_id,
                        "approval_created": True,
                        "auto_sent": True,
                        "provider_message_id": auto_res.get("provider_message_id"),
                        "graph_engine": "langgraph",
                        "checkpoint_backend": backend,
                        "checkpoint_thread_id": str(run_id),
                    }
                _record_step(
                    db,
                    run_id,
                    "create_approval_record",
                    "completed",
                    t0,
                    {"approval_id": approval_id, "auto_sent": True, "checks_passed": len(auto_res.get("checks") or {})},
                )
                db.commit()
                return {"approval_id": approval_id, "content_hash": appr.content_hash, "auto_sent": True, "status": "completed"}

        lead.status = LeadStatus.READY_FOR_REVIEW.value
        lead.last_activity_at = _utcnow()
        if run:
            run.current_node = "human_approval_gate"
            run.status = "waiting_approval"
            run.output_summary = {
                "audit_score": lead.audit_score,
                "opportunity_score": state.get("opportunity_score"),
                "approval_id": approval_id,
                "approval_created": True,
                "auto_sent": False,
                "graph_engine": "langgraph",
                "checkpoint_backend": backend,
                "checkpoint_thread_id": str(run_id),
            }
        emit_event(db, "approval.requested", approval_id, {"lead_id": str(lead.id), "thread_id": str(run_id)})
        _record_step(db, run_id, "create_approval_record", "completed", t0, {"approval_id": approval_id, "content_hash": chash[:16], "auto_sent": False})
        db.add(
            Activity(
                lead_id=lead.id,
                activity_type="pipeline",
                summary=f"LangGraph pipeline paused at human approval gate (score {state.get('opportunity_score')}).",
                actor_name=state.get("actor_name", "LangGraph Runtime"),
            )
        )
        db.commit()
        return {"approval_id": approval_id, "content_hash": chash, "auto_sent": False, "status": "waiting_approval"}
    finally:
        if owns:
            db.close()


def _node_human_approval_gate(state: ProspectState) -> dict[str, Any]:
    """Pure LangGraph interrupt() node — pauses execution in the checkpointer until human review."""
    decision_payload = interrupt(
        {
            "type": "human_approval_required",
            "run_id": state.get("run_id"),
            "approval_id": state.get("approval_id"),
            "content_hash": state.get("content_hash"),
        }
    )
    if isinstance(decision_payload, dict):
        return {
            "human_decision": str(decision_payload.get("decision") or "approved"),
            "reviewer_email": str(decision_payload.get("actor_email") or ""),
            "review_note": str(decision_payload.get("note") or ""),
        }
    return {"human_decision": str(decision_payload)}


def _node_finalize_after_review(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        run = db.get(AgentRun, run_id)
        decision = (state.get("human_decision") or "approved").lower()
        final_status = "completed" if decision == "approved" else "rejected"
        if run:
            run.current_node = "finalize_after_review"
            run.status = final_status
            run.completed_at = _utcnow()
            summary = dict(run.output_summary or {})
            summary.update({
                "human_decision": decision,
                "reviewer_email": state.get("reviewer_email"),
                "resumed_via_langgraph": True,
            })
            run.output_summary = summary
        _record_step(
            db,
            run_id,
            "finalize_after_review",
            "completed",
            t0,
            {"decision": decision, "reviewer_email": state.get("reviewer_email")},
        )
        db.commit()
        return {"status": final_status}
    finally:
        if owns:
            db.close()


def _node_complete_without_approval(state: ProspectState) -> dict[str, Any]:
    db, owns = _get_db()
    try:
        t0 = time.perf_counter()
        run_id = UUID(state["run_id"])
        lead_id = UUID(state["lead_id"])
        run = db.get(AgentRun, run_id)
        lead = db.get(Lead, lead_id)
        _, backend = get_checkpointer()
        reason = state.get("skip_reason") or "ineligible"
        if run:
            run.current_node = "complete_without_approval"
            run.status = "completed"
            run.completed_at = _utcnow()
            run.output_summary = {
                "audit_score": lead.audit_score if lead else None,
                "opportunity_score": state.get("opportunity_score"),
                "approval_id": None,
                "approval_created": False,
                "skip_reason": reason,
                "graph_engine": "langgraph",
                "checkpoint_backend": backend,
                "checkpoint_thread_id": str(run_id),
            }
        if lead:
            lead.last_activity_at = _utcnow()
            db.add(
                Activity(
                    lead_id=lead.id,
                    activity_type="pipeline",
                    summary=f"LangGraph pipeline completed (score {state.get('opportunity_score')}, approval skipped: {reason}).",
                    actor_name=state.get("actor_name", "LangGraph Runtime"),
                )
            )
        _record_step(db, run_id, "complete_without_approval", "skipped", t0, {"reason": reason})
        db.commit()
        return {"status": "completed"}
    finally:
        if owns:
            db.commit()
            db.close()


# ── Conditional Routers ──────────────────────────────────────────────────────

def _route_after_ssrf(state: ProspectState) -> Literal["crawl", "reuse"]:
    if state.get("url_safe") and not state.get("skip_live_crawl"):
        return "crawl"
    return "reuse"


def _route_after_eligibility(state: ProspectState) -> Literal["approve", "skip"]:
    if state.get("eligible_for_approval"):
        return "approve"
    return "skip"


def _route_after_approval_created(state: ProspectState) -> Literal["done", "gate"]:
    if state.get("auto_sent"):
        return "done"
    return "gate"


def compile_prospect_graph():
    saver, backend = get_checkpointer()
    builder = StateGraph(ProspectState)

    builder.add_node("validate_url_ssrf", _node_validate_url_ssrf)
    builder.add_node("crawl_and_audit_website", _node_crawl_and_audit_website)
    builder.add_node("reuse_existing_audit", _node_reuse_existing_audit)
    builder.add_node("calculate_opportunity_score", _node_calculate_opportunity_score)
    builder.add_node("summarize_research", _node_summarize_research)
    builder.add_node("draft_evidence_outreach", _node_draft_evidence_outreach)
    builder.add_node("check_approval_eligibility", _node_check_approval_eligibility)
    builder.add_node("create_approval_record", _node_create_approval_record)
    builder.add_node("human_approval_gate", _node_human_approval_gate)
    builder.add_node("finalize_after_review", _node_finalize_after_review)
    builder.add_node("complete_without_approval", _node_complete_without_approval)

    builder.add_edge(START, "validate_url_ssrf")
    builder.add_conditional_edges(
        "validate_url_ssrf",
        _route_after_ssrf,
        {"crawl": "crawl_and_audit_website", "reuse": "reuse_existing_audit"},
    )
    builder.add_edge("crawl_and_audit_website", "calculate_opportunity_score")
    builder.add_edge("reuse_existing_audit", "calculate_opportunity_score")
    builder.add_edge("calculate_opportunity_score", "summarize_research")
    builder.add_edge("summarize_research", "draft_evidence_outreach")
    builder.add_edge("draft_evidence_outreach", "check_approval_eligibility")
    builder.add_conditional_edges(
        "check_approval_eligibility",
        _route_after_eligibility,
        {"approve": "create_approval_record", "skip": "complete_without_approval"},
    )
    builder.add_conditional_edges(
        "create_approval_record",
        _route_after_approval_created,
        {"done": END, "gate": "human_approval_gate"},
    )
    builder.add_edge("human_approval_gate", "finalize_after_review")
    builder.add_edge("finalize_after_review", END)
    builder.add_edge("complete_without_approval", END)

    return builder.compile(checkpointer=saver), backend


def get_prospect_graph_topology() -> dict[str, Any]:
    """Return live compiled LangGraph nodes, edges, and checkpointer backend for Agent Studio UI."""
    compiled, backend = compile_prospect_graph()
    graph_repr = compiled.get_graph()
    return {
        "engine": "langgraph",
        "checkpointer": backend,
        "nodes": [n for n in graph_repr.nodes.keys()],
        "edges": [
            {"source": e.source, "target": e.target, "conditional": bool(e.conditional)}
            for e in graph_repr.edges
        ],
    }


async def run_prospect_pipeline(
    db: Session,
    *,
    lead_id: UUID,
    campaign_id: UUID | None = None,
    actor_name: str = "LangGraph Runtime",
    skip_live_crawl: bool = False,
) -> dict[str, Any]:
    """Execute the checkpointed LangGraph StateGraph for a prospect."""
    lead = db.get(Lead, lead_id)
    if not lead:
        raise ValueError(f"Lead not found: {lead_id}")

    campaign = db.get(Campaign, campaign_id) if campaign_id else None
    service_offering = campaign.service_offering if campaign else "Website & Custom Software Development"

    run = AgentRun(
        workflow_name="prospect_intelligence_pipeline",
        lead_id=lead.id,
        campaign_id=campaign_id,
        status="running",
        current_node="validate_url_ssrf",
        model_used="deterministic-v1",
        started_at=_utcnow(),
    )
    db.add(run)
    db.flush()

    compiled, backend = compile_prospect_graph()
    config = {"configurable": {"thread_id": str(run.id)}}
    initial_state: ProspectState = {
        "run_id": str(run.id),
        "lead_id": str(lead.id),
        "campaign_id": str(campaign_id) if campaign_id else None,
        "service_offering": service_offering,
        "actor_name": actor_name,
        "skip_live_crawl": skip_live_crawl,
        "website_url": lead.website_url or "",
        "business_name": lead.business_name,
        "specialty": lead.specialty,
        "city": lead.city,
        "total_tokens": 0,
        "estimated_cost_inr": 0.0,
    }

    token = _current_db.set(db)
    try:
        final_state = compiled.invoke(initial_state, config=config)
        interrupted = "__interrupt__" in final_state
        db.commit()
        return {
            "run_id": str(run.id),
            "lead_id": str(lead.id),
            "status": run.status,
            "opportunity_score": final_state.get("opportunity_score"),
            "audit_score": lead.audit_score,
            "approval_id": final_state.get("approval_id"),
            "graph_engine": "langgraph",
            "checkpoint_backend": backend,
            "checkpoint_thread_id": str(run.id),
            "interrupted": interrupted,
        }
    except Exception as exc:
        run.status = "failed"
        run.error_message = str(exc)
        run.completed_at = _utcnow()
        db.commit()
        raise
    finally:
        _current_db.reset(token)


def resume_prospect_graph(
    db: Session,
    *,
    thread_id: str,
    decision: Literal["approved", "rejected"],
    actor_email: str,
    note: str = "",
) -> dict[str, Any]:
    """Resume a paused LangGraph thread after human review using Command(resume=...)."""
    compiled, backend = compile_prospect_graph()
    config = {"configurable": {"thread_id": thread_id}}
    token = _current_db.set(db)
    try:
        res = compiled.invoke(
            Command(resume={"decision": decision, "actor_email": actor_email, "note": note}),
            config=config,
        )
        return {
            "resumed": True,
            "thread_id": thread_id,
            "checkpointer": backend,
            "status": res.get("status", "completed" if decision == "approved" else "rejected"),
        }
    except Exception as exc:
        logger.warning("langgraph.resume_skipped thread_id=%s reason=%s", thread_id, exc)
        return {"resumed": False, "thread_id": thread_id, "reason": str(exc)}
    finally:
        _current_db.reset(token)
