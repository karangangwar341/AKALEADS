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
    AuditLog,
    Conversation,
    Lead,
    Message,
    SuppressionEntry,
    User,
    WebsiteAudit,
)
from database.session import get_db
from dependencies import get_current_user, require_roles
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


def _serialize_approval(a: Approval, db: Session) -> dict:
    lead = db.get(Lead, a.lead_id)
    latest_audit = db.scalars(
        select(WebsiteAudit).where(WebsiteAudit.lead_id == a.lead_id).order_by(WebsiteAudit.created_at.desc())
    ).first()
    meta = (latest_audit.page_metadata or {}) if latest_audit else {}
    psi = meta.get("pagespeed") or {}
    events = db.scalars(select(ApprovalEvent).where(ApprovalEvent.approval_id == a.id).order_by(ApprovalEvent.created_at.desc())).all()
    return {
        "id": str(a.id),
        "lead_id": str(a.lead_id),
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
        "campaign_id": str(a.campaign_id) if a.campaign_id else None,
        "recipient_email": a.recipient_email,
        "subject": a.subject,
        "body": a.body,
        "content_hash": a.content_hash,
        "evidence_summary": a.evidence_summary,
        "compliance_checks": a.compliance_checks,
        "status": a.status,
        "reviewer_name": a.reviewer_name,
        "review_note": a.review_note,
        "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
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
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = select(Approval).order_by(Approval.created_at.desc())
    if status:
        stmt = stmt.where(Approval.status == status.strip().lower())
    items = db.scalars(stmt).all()
    return success_response([_serialize_approval(a, db) for a in items])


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

    # Enforce suppression list before approving outbound communication
    suppressed = db.scalar(select(SuppressionEntry).where(SuppressionEntry.email == appr.recipient_email.lower().strip()))
    if suppressed:
        raise PolicyViolationError(f"Recipient {appr.recipient_email} is on the suppression list ({suppressed.reason})")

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

    db.add(Activity(lead_id=appr.lead_id, activity_type="approval", summary=f"Outreach approved by {user.full_name} (hash {final_hash[:10]}).", actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="approval.approved", resource_type="approval", resource_id=str(appr.id), details={"content_hash": final_hash}))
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
    result["message_id"] = str(msg.id)
    result["conversation_id"] = str(conv.id)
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
