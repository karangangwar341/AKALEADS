from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.enums import ApprovalStatus, LeadStatus, MessageDirection, MessageStatus
from database.models import (
    Activity,
    Approval,
    ApprovalEvent,
    AuditLog,
    Conversation,
    EmailEvent,
    Lead,
    Message,
)
from integrations.email.policy import (
    check_campaign_send_limit,
    is_recipient_suppressed,
    is_within_quiet_hours,
)
from integrations.email.providers import get_email_provider
from security.auth import compute_content_hash

logger = logging.getLogger("aka.email.auto_send")

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")
_PLACEHOLDER_RE = re.compile(r"\[(?:your|recipient|insert|add|enter|name|position|title|clinic|company)[^\]]*\]", re.I)


def count_auto_sent_today(db: Session) -> int:
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(
        db.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.action == "approval.auto_sent",
                AuditLog.created_at >= today_start,
            )
        ) or 0
    )


def evaluate_auto_send_checklist(
    db: Session,
    *,
    lead: Lead,
    recipient: str,
    subject: str,
    body: str,
    opportunity_score: float | None,
    campaign_id: UUID | None,
    ws_cfg: dict[str, Any],
    settings: Any,
) -> tuple[bool, dict[str, bool]]:
    """
    Fail-closed checklist gating autonomous email dispatch without human approval.
    Every single check must pass (True) before any email is auto-sent.
    """
    rec = (recipient or "").strip().lower()
    min_score = max(0, min(100, int(ws_cfg.get("auto_send_min_score", 75))))
    daily_cap = max(1, min(100, int(ws_cfg.get("auto_send_daily_cap", 10))))

    email_ok = bool(rec and not rec.startswith("whatsapp:") and _EMAIL_RE.match(rec))
    suppressed = (not email_ok) or is_recipient_suppressed(db, rec) or lead.status == LeadStatus.SUPPRESSED.value
    provider_name = str(getattr(settings, "email_provider", "console") or "console").lower().strip()
    is_prod = bool(getattr(settings, "is_production", False))
    provider_ok = (provider_name != "console" or not is_prod) and (
        provider_name != "resend" or bool(getattr(settings, "resend_api_key", ""))
    )

    quiet_ok = (not bool(getattr(settings, "outbound_enforce_quiet_hours", False))) or is_within_quiet_hours(
        int(getattr(settings, "outbound_start_hour_ist", 9)),
        int(getattr(settings, "outbound_end_hour_ist", 20)),
    )
    campaign_ok = True
    if campaign_id is not None:
        try:
            campaign_ok = bool(check_campaign_send_limit(db, campaign_id))
        except Exception:
            campaign_ok = False

    checks: dict[str, bool] = {
        "auto_send_enabled": bool(ws_cfg.get("auto_send_enabled", False)),
        "email_channel_only": email_ok,
        "suppression_clear": not suppressed,
        "subject_and_body_present": bool((subject or "").strip() and len((body or "").strip()) >= 40),
        "zero_placeholders": not bool(_PLACEHOLDER_RE.search(body or "")),
        "no_markdown_artifacts": "**" not in (body or ""),
        "has_opt_out_notice": "unsubscribe" in (body or "").lower(),
        "score_meets_threshold": float(opportunity_score or 0.0) >= float(min_score),
        "quiet_hours_ok": quiet_ok,
        "global_daily_cap_ok": count_auto_sent_today(db) < daily_cap,
        "campaign_limit_ok": campaign_ok,
        "provider_configured": provider_ok,
    }
    return all(checks.values()), checks


def try_auto_send_approval(
    db: Session,
    *,
    approval: Approval,
    lead: Lead,
    opportunity_score: float | None,
    ws_cfg: dict[str, Any],
    settings: Any,
) -> dict[str, Any]:
    """
    If auto-send is enabled AND every safety checklist item passes, approve and dispatch
    the email immediately via the configured adapter with a full immutable audit trail.
    Otherwise leaves the approval safely in PENDING status for manual review.
    """
    all_passed, checks = evaluate_auto_send_checklist(
        db,
        lead=lead,
        recipient=approval.recipient_email,
        subject=approval.subject,
        body=approval.body,
        opportunity_score=opportunity_score,
        campaign_id=approval.campaign_id,
        ws_cfg=ws_cfg,
        settings=settings,
    )
    failed = [k for k, v in checks.items() if not v]
    if not all_passed:
        return {"auto_sent": False, "checks": checks, "failed_checks": failed}

    now = datetime.now(timezone.utc)
    final_hash = compute_content_hash(approval.recipient_email, approval.subject, approval.body)
    conv = Conversation(
        lead_id=approval.lead_id,
        campaign_id=approval.campaign_id,
        subject=approval.subject,
        status="open",
        last_message_at=now,
    )
    db.add(conv)
    db.flush()
    msg = Message(
        conversation_id=conv.id,
        approval_id=approval.id,
        direction=MessageDirection.OUTBOUND.value,
        sender=settings.email_from_address,
        recipient=approval.recipient_email,
        subject=approval.subject,
        body=approval.body,
        content_hash=final_hash,
        status=MessageStatus.APPROVED.value,
    )
    db.add(msg)
    db.flush()

    try:
        provider = get_email_provider(settings.email_provider, settings.resend_api_key)
        send_res = provider.send(
            msg.sender,
            msg.recipient,
            msg.subject,
            msg.body,
            idempotency_key=str(msg.id),
        )
    except Exception as exc:
        logger.warning("auto_send.dispatch_failed approval_id=%s error=%s", approval.id, type(exc).__name__)
        db.delete(msg)
        db.delete(conv)
        db.flush()
        return {"auto_sent": False, "checks": checks, "failed_checks": ["dispatch_error"], "error": type(exc).__name__}

    msg.provider_message_id = send_res.provider_message_id
    msg.status = MessageStatus.SENT.value
    msg.sent_at = now
    db.add(EmailEvent(message_id=msg.id, event_type="sent", provider=send_res.provider, payload={"detail": send_res.detail, "auto_sent": True}))

    approval.content_hash = final_hash
    approval.status = ApprovalStatus.APPROVED.value
    approval.reviewer_name = "Auto-Send Guard"
    approval.review_note = "Auto-approved & sent after passing all safety checks."
    approval.reviewed_at = now
    approval.compliance_checks = {**(approval.compliance_checks or {}), **checks, "auto_sent": True}
    db.add(
        ApprovalEvent(
            approval_id=approval.id,
            action="auto_approved",
            actor_email="auto-send@akainnovations.in",
            content_hash=final_hash,
            note=f"Passed all {len(checks)} auto-send safety checks; dispatched ({send_res.provider_message_id}).",
        )
    )
    lead.status = LeadStatus.CONTACTED.value
    lead.last_contacted_at = now
    lead.last_activity_at = now
    db.add(
        Activity(
            lead_id=lead.id,
            activity_type="email_sent",
            summary=f"Auto-approved & dispatched email to {approval.recipient_email} (passed all safety checks).",
            actor_name="Auto-Send Guard",
        )
    )
    db.add(
        AuditLog(
            actor_email="auto-send@akainnovations.in",
            action="approval.auto_sent",
            resource_type="approval",
            resource_id=str(approval.id),
            details={
                "content_hash": final_hash,
                "provider_message_id": send_res.provider_message_id,
                "opportunity_score": opportunity_score,
                "checks_passed": len(checks),
            },
        )
    )
    db.flush()
    return {
        "auto_sent": True,
        "checks": checks,
        "failed_checks": [],
        "message_id": str(msg.id),
        "provider_message_id": send_res.provider_message_id,
    }
