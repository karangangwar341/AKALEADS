from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.enums import ApprovalStatus, CampaignStatus, LeadStatus, MessageDirection
from database.models import Approval, ApprovalEvent, Campaign, Conversation, Lead, Message, ProviderAccount
from integrations.email.policy import check_campaign_send_limit, is_recipient_suppressed, is_within_quiet_hours
from security.auth import compute_content_hash


def queue_eligible_followups(
    db: Session,
    *,
    min_days_since_last_send: int = 4,
    max_to_queue: int = 10,
    enforce_quiet_hours: bool = False,
    now_utc: datetime | None = None,
) -> dict[str, int]:
    """
    Identify conversations eligible for a polite follow-up and queue drafts for human approval.
    Never auto-sends. Respects campaign status, daily limits, suppression (email & domain),
    and quiet hours.
    """
    now = now_utc or datetime.now(timezone.utc)
    if enforce_quiet_hours and not is_within_quiet_hours(now):
        return {"queued": 0, "skipped": 0, "reason_quiet_hours": 1}

    cutoff = now - timedelta(days=min_days_since_last_send)
    convs = db.scalars(select(Conversation).where(Conversation.status == "open")).all()

    ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
    ws_cfg = (ws_row.config_summary or {}) if ws_row else {}
    signature = (ws_cfg.get("email_signature") or "Best regards,\nAKA Innovations").strip()
    booking_url = (ws_cfg.get("booking_url") or "").strip()
    booking_line = f"\nIf convenient, you can book a quick intro call here: {booking_url}\n" if booking_url else ""

    queued = 0
    skipped = 0
    for conv in convs:
        if queued >= max_to_queue:
            break
        lead = db.get(Lead, conv.lead_id)
        if not lead or not lead.email or lead.status in {LeadStatus.SUPPRESSED.value, LeadStatus.WON.value, LeadStatus.LOST.value, LeadStatus.ARCHIVED.value}:
            skipped += 1
            continue
        if is_recipient_suppressed(db, lead.email):
            skipped += 1
            continue
        if conv.campaign_id:
            camp = db.get(Campaign, conv.campaign_id)
            if camp and camp.status != CampaignStatus.ACTIVE.value:
                skipped += 1
                continue
            allowed, _ = check_campaign_send_limit(db, conv.campaign_id)
            if not allowed:
                skipped += 1
                continue

        msgs = db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at.asc())).all()
        if not msgs:
            continue
        # Only follow up when the last message was an outbound sent message with NO inbound reply
        if any(m.direction == MessageDirection.INBOUND.value for m in msgs):
            continue
        last_msg = msgs[-1]
        if last_msg.direction != MessageDirection.OUTBOUND.value or last_msg.status not in {"sent", "delivered"}:
            continue
        sent_at = last_msg.sent_at
        if sent_at is None:
            continue
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        if sent_at > cutoff:
            continue

        # Skip if a follow-up has already been queued/sent/rejected for this lead+subject
        existing_followup = db.scalar(
            select(Approval.id).where(
                Approval.lead_id == lead.id,
                (Approval.status == ApprovalStatus.PENDING.value) | (Approval.subject == f"Follow-up: {conv.subject}"),
            ).limit(1)
        )
        if existing_followup:
            skipped += 1
            continue

        subj = f"Follow-up: {conv.subject}"
        body = (
            f"Hello Team {lead.business_name},\n\n"
            f"Just following up briefly on our earlier note regarding website improvement ideas for your business. "
            f"Happy to share the concise summary if useful.\n"
            f"{booking_line}\n"
            f"{signature}\n"
            f"Reply 'unsubscribe' at any time if you prefer not to hear from us."
        )
        chash = compute_content_hash(lead.email, subj, body)
        appr = Approval(
            lead_id=lead.id,
            campaign_id=conv.campaign_id,
            recipient_email=lead.email.lower().strip(),
            subject=subj,
            body=body,
            content_hash=chash,
            evidence_summary=[{"category": "follow_up", "finding": f"No reply received since {sent_at.date().isoformat()}"}],
            compliance_checks={"suppression_clear": True, "has_opt_out_notice": True, "campaign_active": True},
            status=ApprovalStatus.PENDING.value,
        )
        db.add(appr)
        db.flush()
        db.add(
            ApprovalEvent(
                approval_id=appr.id,
                action="followup_requested",
                actor_email="followup-scheduler@akainnovations.in",
                content_hash=chash,
                note="Permitted follow-up queued for human approval.",
            )
        )
        queued += 1

    db.commit()
    return {"queued": queued, "skipped": skipped}
