from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.graphs.prospect_pipeline import resume_prospect_graph
from core.enums import ApprovalStatus, LeadStatus, MessageDirection, MessageStatus
from core.exceptions import ConflictError, NotFoundError, PolicyViolationError
from core.responses import success_response
from database.models import (
    Activity,
    AgentRun,
    Approval,
    ApprovalEvent,
    AuditFinding,
    AuditLog,
    Campaign,
    Conversation,
    Lead,
    Message,
    ProviderAccount,
    ProviderUsage,
    ResearchRun,
    SuppressionEntry,
    User,
    WebsiteAudit,
)
from database.session import get_db
from dependencies import get_current_user, require_roles
from integrations.email.policy import is_recipient_suppressed
from security.auth import compute_content_hash
from config import get_settings

router = APIRouter(tags=["approvals"])


class ApproveRequest(BaseModel):
    subject: str | None = None
    body: str | None = None
    note: str = ""
    expected_content_hash: str | None = None


class RejectRequest(BaseModel):
    note: str = ""


class BulkApprovalRequest(BaseModel):
    ids: list[UUID]
    action: str  # "approve" | "reject"
    note: str = ""


def _serialize_approval(a: Approval, db: Session, read_map: dict | None = None) -> dict:
    from core.read_receipts import load_report_read_status_map

    lead = db.get(Lead, a.lead_id)
    if read_map is None:
        read_map = load_report_read_status_map(db, {a.lead_id})
    rr = read_map.get(a.lead_id) or {}
    latest_audit = db.scalars(
        select(WebsiteAudit).where(WebsiteAudit.lead_id == a.lead_id).order_by(WebsiteAudit.created_at.desc())
    ).first()
    meta = (latest_audit.page_metadata or {}) if latest_audit else {}
    psi = meta.get("pagespeed") or {}
    events = db.scalars(select(ApprovalEvent).where(ApprovalEvent.approval_id == a.id).order_by(ApprovalEvent.created_at.desc())).all()
    msg = db.scalars(select(Message).where(Message.approval_id == a.id).order_by(Message.created_at.desc())).first()
    matched_entry = next(
        (ev.get("finding", "") for ev in (a.evidence_summary or []) if isinstance(ev, dict) and ev.get("category") == "matched_offering"),
        "",
    )
    from urllib.parse import quote
    from ai.services.personalization import normalize_whatsapp_digits
    is_wa = (a.recipient_email or "").lower().startswith("whatsapp:") or (a.compliance_checks or {}).get("channel") == "whatsapp"
    wa_digits = normalize_whatsapp_digits(a.recipient_email.split(":", 1)[-1] if is_wa and ":" in a.recipient_email else (lead.phone if lead else ""))
    wa_url = f"https://wa.me/{wa_digits}?text={quote(a.body or '')}" if wa_digits else ""
    return {
        "id": str(a.id),
        "lead_id": str(a.lead_id),
        "channel": "whatsapp" if is_wa else "email",
        "whatsapp_url": wa_url,
        "has_website": bool(lead and (lead.website_url or "").strip()) and not bool(meta.get("is_social_only")),
        "business_name": lead.business_name if lead else "Unknown",
        "specialty": lead.specialty if lead else "",
        "city": lead.city if lead else "",
        "phone": lead.phone if lead else "",
        "website_url": lead.website_url if lead else "",
        "audit_score": lead.audit_score if lead else None,
        "latest_audit_id": str(latest_audit.id) if latest_audit else None,
        "lighthouse_perf": psi.get("performance_score"),
        "lcp_ms": psi.get("lcp_ms"),
        "is_placeholder": bool(meta.get("is_placeholder")),
        "recommended_service": latest_audit.recommended_service if latest_audit else "",
        "matched_offering": matched_entry,
        "campaign_id": str(a.campaign_id) if a.campaign_id else None,
        "recipient_email": a.recipient_email,
        "subject": a.subject,
        "body": a.body,
        "content_hash": a.content_hash,
        "message_id": str(msg.id) if msg else None,
        "message_status": msg.status if msg else None,
        "conversation_id": str(msg.conversation_id) if msg else None,
        "evidence_summary": a.evidence_summary,
        "compliance_checks": a.compliance_checks,
        "status": a.status,
        "reviewer_name": a.reviewer_name,
        "review_note": a.review_note,
        "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "report_opened": bool(rr.get("report_opened")),
        "report_view_count": int(rr.get("report_view_count") or 0),
        "report_viewed_at": rr.get("report_viewed_at"),
        "has_replied": bool(rr.get("has_replied")),
        "viewed_no_reply": bool(rr.get("viewed_no_reply")),
        "events": [
            {
                "id": str(e.id), "action": e.action, "actor_email": e.actor_email,
                "content_hash": e.content_hash, "note": e.note, "created_at": e.created_at.isoformat(),
            }
            for e in events
        ],
    }


@router.get("/approvals")
def list_approvals(
    status: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    campaign_id: UUID | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=3650),
    since: str | None = Query(default=None),
    until: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    from core.pagination import apply_time_and_pagination

    stmt = select(Approval)
    if status:
        stmt = stmt.where(Approval.status == status.strip().lower())
    if campaign_id:
        stmt = stmt.where(Approval.campaign_id == campaign_id)
    if channel:
        ch = channel.strip().lower()
        if ch == "whatsapp":
            stmt = stmt.where(Approval.recipient_email.ilike("whatsapp:%"))
        elif ch == "email":
            stmt = stmt.where(~Approval.recipient_email.ilike("whatsapp:%"))
    items, meta = apply_time_and_pagination(
        db,
        stmt,
        Approval.created_at,
        (Approval.created_at.desc(),),
        limit=limit,
        offset=offset,
        days=days,
        since=since,
        until=until,
    )
    from core.read_receipts import load_report_read_status_map

    read_map = load_report_read_status_map(db, {a.lead_id for a in items})
    return success_response([_serialize_approval(a, db, read_map=read_map) for a in items], meta=meta)


@router.get("/approvals/{approval_id}")
def get_approval(approval_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    appr = db.get(Approval, approval_id)
    if not appr:
        raise NotFoundError("Approval", str(approval_id))
    return success_response(_serialize_approval(appr, db))


def _find_waiting_run_thread_id(db: Session, approval: Approval) -> str | None:
    runs = db.scalars(
        select(AgentRun).where(
            AgentRun.lead_id == approval.lead_id,
            AgentRun.status == "waiting_approval",
        ).order_by(AgentRun.created_at.desc())
    ).all()
    for r in runs:
        summary = r.output_summary or {}
        if summary.get("approval_id") == str(approval.id):
            return str(summary.get("checkpoint_thread_id") or r.id)
    return None


@router.post("/approvals/{approval_id}/approve")
def approve_message(
    approval_id: UUID,
    payload: ApproveRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "reviewer")),
):
    appr = db.get(Approval, approval_id)
    if not appr:
        raise NotFoundError("Approval", str(approval_id))
    if appr.status != ApprovalStatus.PENDING.value:
        raise ConflictError(f"Approval is already '{appr.status}' and cannot be modified")

    # Enforce exact and wildcard domain suppression before approving outbound communication
    if is_recipient_suppressed(db, appr.recipient_email):
        raise PolicyViolationError(f"Recipient {appr.recipient_email} is on the suppression list")

    # Verify caller hash if provided
    if payload.expected_content_hash and payload.expected_content_hash != appr.content_hash:
        raise ConflictError("Approval content hash mismatch — message was modified since you loaded it")

    final_subject = (payload.subject if payload.subject is not None else appr.subject).strip()
    final_body = (payload.body if payload.body is not None else appr.body).strip()
    final_hash = compute_content_hash(appr.recipient_email, final_subject, final_body)
    edited = final_hash != appr.content_hash

    appr.subject = final_subject
    appr.body = final_body
    appr.content_hash = final_hash
    appr.status = ApprovalStatus.APPROVED.value
    appr.reviewer_id = user.id
    appr.reviewer_name = user.full_name
    appr.review_note = payload.note.strip()
    appr.reviewed_at = datetime.now(timezone.utc)

    db.add(ApprovalEvent(
        approval_id=appr.id,
        action="approved_after_edit" if edited else "approved",
        actor_email=user.email,
        content_hash=final_hash,
        note=payload.note.strip() or ("Message edited and approved." if edited else "Approved as drafted."),
    ))

    # Create Conversation + approved Message bound to immutable content hash
    # SAFETY: WhatsApp proposals are NEVER routed into the Resend email queue!
    is_wa = (appr.recipient_email or "").lower().startswith("whatsapp:") or (appr.compliance_checks or {}).get("channel") == "whatsapp"
    msg = None
    conv = None
    if not is_wa:
        conv = Conversation(
            lead_id=appr.lead_id,
            campaign_id=appr.campaign_id,
            subject=final_subject,
            status="open",
            last_message_at=datetime.now(timezone.utc),
        )
        db.add(conv)
        db.flush()
        settings = get_settings()
        msg = Message(
            conversation_id=conv.id,
            approval_id=appr.id,
            direction=MessageDirection.OUTBOUND.value,
            sender=settings.email_from_address,
            recipient=appr.recipient_email,
            subject=final_subject,
            body=final_body,
            content_hash=final_hash,
            status=MessageStatus.APPROVED.value,
        )
        db.add(msg)

    lead = db.get(Lead, appr.lead_id)
    if lead and lead.status in {LeadStatus.DISCOVERED.value, LeadStatus.QUALIFIED.value, LeadStatus.READY_FOR_REVIEW.value}:
        lead.status = LeadStatus.APPROVED.value
        lead.last_activity_at = datetime.now(timezone.utc)

    ch_note = "WhatsApp proposal approved (ready for manual one-click send)" if is_wa else f"Outreach approved by {user.full_name} (hash {final_hash[:10]})."
    db.add(Activity(lead_id=appr.lead_id, activity_type="approval", summary=ch_note, actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="approval.approved", resource_type="approval", resource_id=str(appr.id), details={"content_hash": final_hash, "channel": "whatsapp" if is_wa else "email"}))
    db.commit()

    thread_id = _find_waiting_run_thread_id(db, appr)
    resume_info = None
    if thread_id:
        resume_info = resume_prospect_graph(
            db,
            thread_id=thread_id,
            decision="approved",
            actor_email=user.email,
            note=payload.note.strip(),
        )

    db.refresh(appr)
    result = _serialize_approval(appr, db)
    result["message_id"] = str(msg.id) if msg else None
    result["conversation_id"] = str(conv.id) if conv else None
    if resume_info is not None:
        result["langgraph_resume"] = resume_info
    return success_response(result)


@router.post("/approvals/bulk-action")
def bulk_approval_action(
    payload: BulkApprovalRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "reviewer")),
):
    """Bulk approve or reject pending outreach items with full suppression & immutable-hash enforcement."""
    action = (payload.action or "").lower().strip()
    if action not in {"approve", "reject"}:
        raise ConflictError("Action must be 'approve' or 'reject'")
    if len(payload.ids) > 50:
        raise ConflictError("Bulk action is capped at 50 items per request")

    succeeded = 0
    failed: list[dict] = []
    for aid in payload.ids:
        try:
            if action == "approve":
                approve_message(aid, ApproveRequest(note=payload.note or "Bulk approved"), db=db, user=user)
            else:
                reject_message(aid, RejectRequest(note=payload.note or "Bulk rejected"), db=db, user=user)
            succeeded += 1
        except Exception as exc:
            db.rollback()
            failed.append({"id": str(aid), "error": str(getattr(exc, "message", exc))})

    return success_response({"action": action, "succeeded": succeeded, "failed": failed})


@router.post("/approvals/{approval_id}/reject")
def reject_message(
    approval_id: UUID,
    payload: RejectRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "reviewer")),
):
    appr = db.get(Approval, approval_id)
    if not appr:
        raise NotFoundError("Approval", str(approval_id))
    if appr.status != ApprovalStatus.PENDING.value:
        raise ConflictError(f"Approval is already '{appr.status}'")
    appr.status = ApprovalStatus.REJECTED.value
    appr.reviewer_id = user.id
    appr.reviewer_name = user.full_name
    appr.review_note = payload.note.strip()
    appr.reviewed_at = datetime.now(timezone.utc)
    db.add(ApprovalEvent(
        approval_id=appr.id,
        action="rejected",
        actor_email=user.email,
        content_hash=appr.content_hash,
        note=payload.note.strip() or "Rejected by reviewer.",
    ))
    lead = db.get(Lead, appr.lead_id)
    if lead and lead.status == LeadStatus.READY_FOR_REVIEW.value:
        lead.status = LeadStatus.REJECTED.value
    db.add(AuditLog(actor_email=user.email, action="approval.rejected", resource_type="approval", resource_id=str(appr.id)))
    db.commit()

    thread_id = _find_waiting_run_thread_id(db, appr)
    resume_info = None
    if thread_id:
        resume_info = resume_prospect_graph(
            db,
            thread_id=thread_id,
            decision="rejected",
            actor_email=user.email,
            note=payload.note.strip(),
        )

    db.refresh(appr)
    result = _serialize_approval(appr, db)
    if resume_info is not None:
        result["langgraph_resume"] = resume_info
    return success_response(result)


@router.post("/approvals/{approval_id}/redraft")
def redraft_approval(
    approval_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner", "reviewer", "sales")),
):
    """Re-generate a pending outreach draft using the latest stored Company Profile, audit findings, and research."""
    from ai.model_gateway.gateway import ModelGateway
    from ai.services.company_profile import load_company_profile, match_best_offering
    from ai.services.personalization import generate_outreach_draft

    appr = db.get(Approval, approval_id)
    if not appr:
        raise NotFoundError("Approval", str(approval_id))
    if appr.status != ApprovalStatus.PENDING.value:
        raise ConflictError(f"Only pending approvals can be re-drafted (current status: '{appr.status}')")
    lead = db.get(Lead, appr.lead_id)
    if not lead:
        raise NotFoundError("Lead", str(appr.lead_id))

    company_profile = load_company_profile(db)
    ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
    ws_cfg = (ws_row.config_summary or {}) if ws_row else {}
    latest_audit = db.scalars(
        select(WebsiteAudit).where(WebsiteAudit.lead_id == lead.id).order_by(WebsiteAudit.created_at.desc())
    ).first()
    findings: list[dict] = []
    audit_metrics: dict = {}
    campaign_checks: list[dict] = []
    online_presence: dict | None = None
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
        db_findings = db.scalars(select(AuditFinding).where(AuditFinding.audit_id == latest_audit.id)).all()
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
    from database.models import CampaignLead
    camp = db.get(Campaign, appr.campaign_id) if appr.campaign_id else None
    if not camp:
        cl = db.scalars(
            select(CampaignLead).where(CampaignLead.lead_id == lead.id).order_by(CampaignLead.created_at.desc())
        ).first()
        if cl:
            camp = db.get(Campaign, cl.campaign_id)
    camp_offering = (camp.service_offering if camp else "") or (latest_audit.recommended_service if latest_audit else "Website & Custom Software Development")
    campaign_context = f"{camp.name}: {camp.description}".strip(": ") if camp else ""
    camp_criteria = (camp.qualification_criteria or {}) if camp else {}
    messaging_prompt = str(camp_criteria.get("messaging_prompt") or "").strip()
    reference_links = list(camp_criteria.get("reference_links") or [])

    matched = match_best_offering(
        company_profile,
        business_name=lead.business_name,
        specialty=lead.specialty,
        campaign_service_offering=camp_offering,
        audit_findings=findings,
    )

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
            created_by=user.email,
        )
        if latest_audit and latest_audit.status == "completed"
        else ""
    )

    is_wa_appr = (appr.recipient_email or "").lower().startswith("whatsapp:") or (appr.compliance_checks or {}).get("channel") == "whatsapp"
    if is_wa_appr:
        from ai.services.personalization import generate_whatsapp_proposal
        res = gw.draft_whatsapp_proposal(
            business_name=lead.business_name,
            specialty=lead.specialty,
            city=lead.city,
            service_offering=camp_offering,
            campaign_checks=campaign_checks,
            online_presence=online_presence,
            has_website=bool((lead.website_url or "").strip()) and not bool(audit_metrics.get("is_social_only")),
            messaging_prompt=messaging_prompt,
            reference_links=reference_links,
            company_profile=company_profile,
            audit_report_url=audit_report_url,
        )
        draft = res.structured or generate_whatsapp_proposal(
            business_name=lead.business_name,
            specialty=lead.specialty,
            city=lead.city,
            service_offering=camp_offering,
            campaign_checks=campaign_checks,
            online_presence=online_presence,
            has_website=bool((lead.website_url or "").strip()) and not bool(audit_metrics.get("is_social_only")),
            messaging_prompt=messaging_prompt,
            reference_links=reference_links,
            company_name=company_profile.get("company_name") or ws_cfg.get("sender_name") or "AKA Innovations",
            company_url=company_profile.get("website_url") or "https://www.akainnovations.com",
            audit_report_url=audit_report_url,
        )
    else:
        res = gw.draft_outreach(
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
            matched_offering=matched,
            research_summary=latest_research.summary if latest_research else "",
            campaign_context=campaign_context,
            sender_name=ws_cfg.get("sender_name", ""),
            email_signature=ws_cfg.get("email_signature", ""),
            booking_url=ws_cfg.get("booking_url", ""),
            recipient_name=recipient_name,
            audit_report_url=audit_report_url,
        )
        draft = res.structured or generate_outreach_draft(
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
            matched_offering=matched,
            research_summary=latest_research.summary if latest_research else "",
            sender_name=ws_cfg.get("sender_name", ""),
            email_signature=ws_cfg.get("email_signature", ""),
            booking_url=ws_cfg.get("booking_url", ""),
            recipient_name=recipient_name,
            audit_report_url=audit_report_url,
        )

    appr.subject = draft["email_subject"].strip()
    appr.body = draft["email_body"].strip()
    appr.content_hash = compute_content_hash(appr.recipient_email, appr.subject, appr.body)
    off_name = draft.get("matched_offering_name") or (matched or {}).get("name", "")
    prioritized_findings = sorted(
        findings,
        key=lambda x: (
            0 if x.get("category") == "campaign_fit" else (1 if x.get("category") == "online_presence" else 2),
            {"high": 0, "medium": 1, "low": 2, "info": 3}.get(str(x.get("severity") or "info").lower(), 3),
        ),
    )
    appr.evidence_summary = [
        {"category": f.get("category", "observation"), "finding": f.get("title", "")}
        for f in prioritized_findings[:5]
    ] + (
        [{"category": "matched_offering", "finding": f"{off_name} — {draft.get('match_reason') or (matched or {}).get('match_reason', '')}".strip(" —")}]
        if off_name
        else []
    )

    tok = res.prompt_tokens + res.completion_tokens
    if tok > 0 or res.estimated_cost_inr > 0:
        db.add(ProviderUsage(
            provider_name=res.provider,
            operation="redraft_outreach",
            campaign_id=appr.campaign_id,
            units_consumed=float(tok),
            estimated_cost=res.estimated_cost_inr,
            currency="INR",
        ))
    db.add(ApprovalEvent(
        approval_id=appr.id,
        action="redrafted",
        actor_email=user.email,
        content_hash=appr.content_hash,
        note=f"Re-drafted via {res.model}" + (f" matching '{off_name}'" if off_name else ""),
    ))
    db.add(AuditLog(actor_email=user.email, action="approval.redrafted", resource_type="approval", resource_id=str(appr.id), details={"model": res.model, "matched_offering": off_name}))
    db.commit()
    db.refresh(appr)
    out = _serialize_approval(appr, db)
    out["model_used"] = res.model
    out["fallback_used"] = res.fallback_used
    return success_response(out)
