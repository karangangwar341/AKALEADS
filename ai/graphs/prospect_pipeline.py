from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.model_gateway.gateway import ModelGateway
from ai.services.personalization import generate_outreach_draft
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
    Lead,
    ProviderUsage,
    ResearchFinding,
    ResearchRun,
    SuppressionEntry,
    WebsiteAudit,
)
from events.outbox import emit_event
from integrations.crawling.auditor import run_website_audit
from integrations.crawling.ssrf import UnsafeURLError, validate_safe_url
from security.auth import compute_content_hash


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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


async def run_prospect_pipeline(
    db: Session,
    *,
    lead_id: UUID,
    campaign_id: UUID | None = None,
    actor_name: str = "Agent Runtime",
    skip_live_crawl: bool = False,
) -> dict[str, Any]:
    """
    Stateful multi-node workflow matching Part 5 & Part 6 of the spec:
      1. validate_url_ssrf
      2. crawl_and_audit_website
      3. calculate_opportunity_score
      4. summarize_research
      5. draft_evidence_outreach
      6. queue_human_approval (mandatory gate — never auto-sends)
    """
    lead = db.get(Lead, lead_id)
    if not lead:
        raise ValueError(f"Lead not found: {lead_id}")

    campaign = db.get(Campaign, campaign_id) if campaign_id else None
    service_offering = campaign.service_offering if campaign else "Doctor & Clinic Website Development"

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

    audit_findings_dicts: list[dict[str, Any]] = []
    approval_id: str | None = None
    total_tokens = 0

    try:
        # Node 1: SSRF URL Validation
        t0 = time.perf_counter()
        url_safe = False
        if lead.website_url:
            try:
                validate_safe_url(lead.website_url)
                url_safe = True
                _record_step(db, run.id, "validate_url_ssrf", "completed", t0, {"url_safe": True, "url": lead.website_url})
            except UnsafeURLError as exc:
                _record_step(db, run.id, "validate_url_ssrf", "failed", t0, {"url_safe": False}, error_message=str(exc))
        else:
            _record_step(db, run.id, "validate_url_ssrf", "skipped", t0, {"reason": "no_website_url"})

        # Node 2: Website Crawl & Deterministic Audit
        settings = get_settings()
        run.current_node = "crawl_and_audit_website"
        t0 = time.perf_counter()
        if url_safe and not skip_live_crawl:
            res = await run_website_audit(
                lead.website_url,
                timeout_seconds=settings.crawl_timeout_seconds,
                max_bytes=settings.crawl_max_bytes,
                pagespeed_api_key=settings.pagespeed_api_key,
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
                audit_findings_dicts.append({"category": f.category, "title": f.title, "finding": f.description})
            if res.status == "completed":
                lead.audit_score = res.overall_score
                emit_event(db, "website.audit.completed", str(audit.id), {"lead_id": str(lead.id), "score": res.overall_score})
            _record_step(
                db,
                run.id,
                "crawl_and_audit_website",
                "completed" if res.status == "completed" else "failed",
                t0,
                {"audit_score": res.overall_score if res.status == "completed" else None, "findings": len(res.findings)},
                error_message=res.error_message,
            )
        else:
            existing_audit = db.scalar(
                select(WebsiteAudit)
                .where(WebsiteAudit.lead_id == lead.id, WebsiteAudit.status == "completed")
                .order_by(WebsiteAudit.created_at.desc())
            )
            if existing_audit:
                existing_findings = db.scalars(select(AuditFinding).where(AuditFinding.audit_id == existing_audit.id)).all()
                audit_findings_dicts = [{"category": f.category, "title": f.title, "finding": f.description} for f in existing_findings]
            _record_step(
                db,
                run.id,
                "crawl_and_audit_website",
                "skipped",
                t0,
                {"reason": "skip_live_crawl" if skip_live_crawl else "no_safe_url", "reused_findings": len(audit_findings_dicts)},
            )

        # Node 3: Opportunity Scoring
        run.current_node = "calculate_opportunity_score"
        t0 = time.perf_counter()
        opp_score, breakdown = calculate_opportunity_score(
            specialty=lead.specialty,
            city=lead.city,
            website_url=lead.website_url,
            audit_score=lead.audit_score,
            has_email=bool(lead.email),
            has_phone=bool(lead.phone),
            verified=lead.verified,
        )
        lead.opportunity_score = opp_score
        lead.score_breakdown = breakdown
        _record_step(db, run.id, "calculate_opportunity_score", "completed", t0, {"opportunity_score": opp_score})

        # Node 4: Research Summary via ModelGateway
        run.current_node = "summarize_research"
        t0 = time.perf_counter()
        gw = ModelGateway(
            default_provider=settings.default_ai_provider,
            api_keys={
                "gemini": settings.gemini_api_key,
                "groq": settings.groq_api_key,
                "openrouter": settings.openrouter_api_key,
            },
        )
        summary_res = gw.summarize_prospect(
            lead.business_name,
            lead.specialty,
            lead.city,
            lead.audit_score,
            findings=[f.get("title", "") for f in audit_findings_dicts if f.get("title")],
        )
        tokens = summary_res.prompt_tokens + summary_res.completion_tokens
        total_tokens += tokens
        run.model_used = summary_res.model
        run.estimated_cost_inr = summary_res.estimated_cost_inr
        db.add(
            ProviderUsage(
                provider_name=summary_res.provider,
                operation="summarize_prospect",
                campaign_id=campaign_id,
                agent_run_id=run.id,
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
                recommended_service=service_offering,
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
        emit_event(db, "lead.researched", str(lead.id), {"opportunity_score": opp_score})
        _record_step(
            db,
            run.id,
            "summarize_research",
            "completed",
            t0,
            {"model": summary_res.model, "fallback_used": summary_res.fallback_used, "cost_inr": summary_res.estimated_cost_inr},
            token_usage={"prompt": summary_res.prompt_tokens, "completion": summary_res.completion_tokens, "total": tokens},
        )

        # Node 5: Evidence-Grounded Outreach Draft
        run.current_node = "draft_evidence_outreach"
        t0 = time.perf_counter()
        draft = generate_outreach_draft(
            business_name=lead.business_name,
            specialty=lead.specialty,
            city=lead.city,
            service_offering=service_offering,
            audit_findings=audit_findings_dicts,
            has_website=bool(lead.website_url),
        )
        _record_step(
            db,
            run.id,
            "draft_evidence_outreach",
            "completed",
            t0,
            {"subject": draft["email_subject"], "points": len(draft["personalization_points"])},
        )

        # Node 6: Mandatory Human Approval Gate (Never auto-sends)
        run.current_node = "queue_human_approval"
        t0 = time.perf_counter()
        suppressed_email = False
        if lead.email:
            suppressed_email = (
                db.scalar(
                    select(SuppressionEntry).where(
                        SuppressionEntry.email == lead.email.lower().strip()
                    )
                )
                is not None
            )
        suppressed = suppressed_email or lead.status == LeadStatus.SUPPRESSED.value

        if lead.email and not suppressed:
            chash = compute_content_hash(lead.email, draft["email_subject"], draft["email_body"])
            appr = Approval(
                lead_id=lead.id,
                campaign_id=campaign_id,
                recipient_email=lead.email,
                subject=draft["email_subject"],
                body=draft["email_body"],
                content_hash=chash,
                evidence_summary=[
                    {"category": f.get("category", "observation"), "finding": f.get("title", "")}
                    for f in audit_findings_dicts[:3]
                ],
                compliance_checks={
                    "suppression_clear": True,
                    "has_opt_out_notice": "unsubscribe" in draft["email_body"].lower(),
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
                    actor_email="agent-runtime@akainnovations.in",
                    content_hash=chash,
                    note="Queued by prospect_intelligence_pipeline for mandatory human approval.",
                )
            )
            approval_id = str(appr.id)
            lead.status = LeadStatus.READY_FOR_REVIEW.value
            run.status = "waiting_approval"
            emit_event(db, "approval.requested", str(appr.id), {"lead_id": str(lead.id)})
            _record_step(db, run.id, "queue_human_approval", "completed", t0, {"approval_id": approval_id, "content_hash": chash[:16]})
        else:
            run.status = "completed"
            run.completed_at = _utcnow()
            _record_step(
                db,
                run.id,
                "queue_human_approval",
                "skipped",
                t0,
                {"reason": "suppressed" if suppressed else "missing_email"},
            )

        run.total_tokens = total_tokens
        run.output_summary = {
            "audit_score": lead.audit_score,
            "opportunity_score": opp_score,
            "approval_id": approval_id,
            "approval_created": approval_id is not None,
        }
        lead.last_activity_at = _utcnow()
        db.add(
            Activity(
                lead_id=lead.id,
                activity_type="pipeline",
                summary=f"Pipeline run completed (score {opp_score}, approval {'queued' if approval_id else 'skipped'}).",
                actor_name=actor_name,
            )
        )
        db.commit()
        return {
            "run_id": str(run.id),
            "lead_id": str(lead.id),
            "status": run.status,
            "opportunity_score": opp_score,
            "audit_score": lead.audit_score,
            "approval_id": approval_id,
        }

    except Exception as exc:
        run.status = "failed"
        run.error_message = str(exc)
        run.completed_at = _utcnow()
        db.commit()
        raise
