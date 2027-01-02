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

_BLOCKED_DOMAINS = frozenset({
    "exa.ai", "apify.com", "openai.com", "anthropic.com", "google.com", "googleapis.com",
    "gstatic.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "linkedin.com",
    "youtube.com", "tiktok.com", "whatsapp.com", "justdial.com", "indiamart.com",
    "sulekha.com", "practo.com", "1mg.com", "pharmeasy.in", "netmeds.com", "lybrate.com",
    "apollopharmacy.org", "apollopharmacy.in", "medplusmart.com", "truemeds.in",
    "sentry.io", "cloudflare.com", "github.com", "wix.com", "wordpress.com",
    "squarespace.com", "shopify.com", "godaddy.com", "example.com", "example.test",
})

_BLOCKED_LOCAL_PREFIXES = (
    "press", "media", "pr", "noreply", "no-reply", "donotreply", "do-not-reply",
    "postmaster", "hostmaster", "abuse", "security", "privacy", "legal", "dpo",
    "dmca", "webmaster", "brandlisting", "listings", "bounce", "mailer-daemon",
)

_GENERIC_BUSINESS_NAMES = frozenset({
    "pharmacies", "pharmacy", "medical store", "medical stores", "chemist", "chemists",
    "order medicine online", "buy medicine online", "online pharmacy",
    "clinic", "clinics", "hospital", "hospitals", "school", "schools",
    "restaurant", "restaurants", "store", "shop", "business", "unknown",
})


def _is_trusted_recipient(recipient: str, lead: Lead) -> tuple[bool, bool]:
    """Return (recipient_not_blocked, valid_business_name)."""
    rec = (recipient or "").strip().lower()
    if "@" not in rec:
        return False, False
    local, domain = rec.split("@", 1)
    domain = domain.strip().rstrip(".")
    # Match exact or subdomain of blocked domains
    domain_blocked = any(domain == bd or domain.endswith("." + bd) for bd in _BLOCKED_DOMAINS)
    lead_dom = (lead.website_domain or "").strip().lower().lstrip("www.")
    lead_domain_blocked = bool(lead_dom) and any(lead_dom == bd or lead_dom.endswith("." + bd) for bd in _BLOCKED_DOMAINS)
    # Match exact local-part or prefix with separator (e.g. press, press-in, no-reply)
    local_base = local.split("+", 1)[0]
    local_blocked = local_base in _BLOCKED_LOCAL_PREFIXES or any(
        local_base.startswith(p + ".") or local_base.startswith(p + "-") or local_base.startswith(p + "_")
        for p in _BLOCKED_LOCAL_PREFIXES
    )
    name_norm = re.sub(r"\s+", " ", (lead.business_name or "").strip().lower())
    name_ok = bool(name_norm) and name_norm not in _GENERIC_BUSINESS_NAMES and len(name_norm) >= 3
    return (not domain_blocked and not lead_domain_blocked and not local_blocked), name_ok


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
        start_hour_ist=int(getattr(settings, "outbound_start_hour_ist", 9)),
        end_hour_ist=int(getattr(settings, "outbound_end_hour_ist", 20)),
    )
    campaign_ok = True
    if campaign_id is not None:
        try:
            campaign_ok = bool(check_campaign_send_limit(db, campaign_id))
        except Exception:
            campaign_ok = False

    recipient_trusted, name_ok = _is_trusted_recipient(rec, lead)
    checks: dict[str, bool] = {
        "auto_send_enabled": bool(ws_cfg.get("auto_send_enabled", False)),
        "email_channel_only": email_ok,
        "recipient_not_blocked_or_junk": recipient_trusted,
        "valid_business_name": name_ok,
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


def auto_send_pending_sweep(db: Session, *, max_send: int = 20) -> dict[str, Any]:
    """
    Evaluate existing pending email approvals against the full fail-closed auto-send
    checklist (ordered highest opportunity_score first). Leaves failing items safely
    pending for human review and commits each successful send immediately.
    """
    from config import get_settings
    from database.models import ProviderAccount

    ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
    ws_cfg = (ws_row.config_summary or {}) if ws_row else {}
    if not bool(ws_cfg.get("auto_send_enabled", False)):
        return {"enabled": False, "checked": 0, "auto_sent": 0, "skipped": 0, "sent_recipients": [], "failed_reasons": {}}

    settings = get_settings()
    pending_rows = db.execute(
        select(Approval, Lead)
        .join(Lead, Lead.id == Approval.lead_id)
        .where(
            Approval.status == ApprovalStatus.PENDING.value,
            ~Approval.recipient_email.ilike("whatsapp:%"),
        )
        .order_by(Lead.opportunity_score.desc().nulls_last(), Approval.created_at.asc())
    ).all()

    checked = 0
    auto_sent = 0
    skipped = 0
    sent_recipients: list[str] = []
    failed_reasons: dict[str, int] = {}

    for appr, lead in pending_rows:
        if auto_sent >= max_send:
            break
        checked += 1
        res = try_auto_send_approval(
            db,
            approval=appr,
            lead=lead,
            opportunity_score=lead.opportunity_score,
            ws_cfg=ws_cfg,
            settings=settings,
        )
        if res.get("auto_sent"):
            db.commit()
            auto_sent += 1
            sent_recipients.append(appr.recipient_email)
        else:
            skipped += 1
            for reason in res.get("failed_checks", []):
                failed_reasons[reason] = failed_reasons.get(reason, 0) + 1

    return {
        "enabled": True,
        "checked": checked,
        "auto_sent": auto_sent,
        "skipped": skipped,
        "sent_recipients": sent_recipients,
        "failed_reasons": failed_reasons,
    }
