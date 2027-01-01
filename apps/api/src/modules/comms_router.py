from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.services.reply_intelligence import classify_reply
from config import get_settings
from core.enums import ApprovalStatus, LeadStatus, MessageDirection, MessageStatus
from core.exceptions import AppError, ConflictError, NotFoundError, PolicyViolationError, UnauthorizedError
from core.responses import success_response
from database.models import (
    Activity,
    Approval,
    AuditLog,
    Conversation,
    EmailEvent,
    Lead,
    Message,
    SuppressionEntry,
    User,
    WebhookEvent,
)
from database.session import get_db
from dependencies import get_current_user, require_roles
from integrations.email.policy import check_campaign_send_limit, is_recipient_suppressed, is_within_quiet_hours
from integrations.email.providers import get_email_provider
from security.auth import compute_content_hash, verify_webhook_signature

router = APIRouter(tags=["communications"])


class SimulateReplyRequest(BaseModel):
    sender_email: str | None = None
    subject: str | None = None
    body: str


class DraftOrSendReplyRequest(BaseModel):
    body: str = Field(min_length=2, max_length=10000)
    subject: str | None = None


class SuppressionCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    reason: str = "manual_suppression"


class WebhookEmailPayload(BaseModel):
    event_id: str
    event_type: str = "inbound_reply"
    sender_email: str
    subject: str = ""
    body: str = ""
    conversation_id: UUID | None = None


def _serialize_conversation(c: Conversation, db: Session, include_messages: bool = False) -> dict:
    lead = db.get(Lead, c.lead_id)
    suppressed = bool(lead and lead.email and is_recipient_suppressed(db, lead.email))
    data = {
        "id": str(c.id),
        "lead_id": str(c.lead_id),
        "campaign_id": str(c.campaign_id) if c.campaign_id else None,
        "business_name": lead.business_name if lead else "Unknown",
        "lead_email": lead.email if lead else "",
        "city": lead.city if lead else "",
        "specialty": lead.specialty if lead else "",
        "subject": c.subject,
        "status": c.status,
        "suppressed": suppressed,
        "last_reply_category": c.last_reply_category,
        "last_reply_confidence": c.last_reply_confidence,
        "suggested_reply": c.suggested_reply,
        "requires_human_review": c.requires_human_review,
        "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
    }
    if include_messages:
        msgs = db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.created_at.asc())).all()
        data["messages"] = [
            {
                "id": str(m.id),
                "direction": m.direction,
                "sender": m.sender,
                "recipient": m.recipient,
                "subject": m.subject,
                "body": m.body,
                "status": m.status,
                "content_hash": m.content_hash,
                "classification": m.classification,
                "classification_confidence": m.classification_confidence,
                "sent_at": m.sent_at.isoformat() if m.sent_at else None,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ]
    return data


def _cancel_pending_for_email(db: Session, email: str) -> int:
    norm = email.lower().strip()
    pending = db.scalars(
        select(Message).where(
            Message.recipient == norm,
            Message.direction == MessageDirection.OUTBOUND.value,
            Message.status.in_(["draft", "pending_approval", "approved", "queued"]),
        )
    ).all()
    for m in pending:
        m.status = MessageStatus.CANCELLED.value
    return len(pending)


@router.get("/conversations")
def list_conversations(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    convs = db.scalars(select(Conversation).order_by(Conversation.last_message_at.desc().nulls_last())).all()
    return success_response([_serialize_conversation(c, db, include_messages=False) for c in convs])


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise NotFoundError("Conversation", str(conversation_id))
    return success_response(_serialize_conversation(conv, db, include_messages=True))


@router.post("/conversations/{conversation_id}/draft", status_code=201)
def create_reply_draft(
    conversation_id: UUID,
    payload: DraftOrSendReplyRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise NotFoundError("Conversation", str(conversation_id))
    lead = db.get(Lead, conv.lead_id)
    if not lead or not lead.email:
        raise AppError("MISSING_EMAIL", "Lead has no email address for reply", 400)
    suppressed = is_recipient_suppressed(db, lead.email)
    if suppressed:
        raise PolicyViolationError(f"Cannot draft reply: recipient is suppressed ({suppressed.reason})")

    settings = get_settings()
    subj = (payload.subject or f"Re: {conv.subject}").strip()
    body = payload.body.strip()
    draft = Message(
        conversation_id=conv.id,
        direction=MessageDirection.OUTBOUND.value,
        sender=settings.email_from_address,
        recipient=lead.email.lower().strip(),
        subject=subj,
        body=body,
        content_hash=compute_content_hash(lead.email, subj, body),
        status=MessageStatus.DRAFT.value,
    )
    db.add(draft)
    db.add(AuditLog(actor_email=user.email, action="reply.drafted", resource_type="conversation", resource_id=str(conv.id)))
    db.commit()
    db.refresh(draft)
    return success_response({"id": str(draft.id), "status": draft.status, "subject": draft.subject})


@router.post("/conversations/{conversation_id}/reply")
def send_human_reply(
    conversation_id: UUID,
    payload: DraftOrSendReplyRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    """
    Send a human-authored reply within an existing inbound/engaged conversation.
    Strictly enforces suppression (email & domain), campaign status/daily limit, and quiet hours.
    """
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise NotFoundError("Conversation", str(conversation_id))
    lead = db.get(Lead, conv.lead_id)
    if not lead or not lead.email:
        raise AppError("MISSING_EMAIL", "Lead has no email address for reply", 400)

    # Require prior inbound message so this endpoint can never bypass initial-outreach approval gate
    has_inbound = db.scalar(
        select(Message.id).where(Message.conversation_id == conv.id, Message.direction == MessageDirection.INBOUND.value).limit(1)
    )
    if not has_inbound:
        raise PolicyViolationError("Initial outreach must go through the Approval Center; no inbound reply exists in this thread")

    suppressed = is_recipient_suppressed(db, lead.email)
    if suppressed or lead.status == LeadStatus.SUPPRESSED.value:
        raise PolicyViolationError(f"OutboundPolicyService denied reply: recipient is suppressed")

    allowed, reason = check_campaign_send_limit(db, conv.campaign_id)
    if not allowed:
        raise PolicyViolationError(f"OutboundPolicyService denied reply: {reason}")

    settings = get_settings()
    if settings.outbound_enforce_quiet_hours and not is_within_quiet_hours(
        start_hour_ist=settings.outbound_start_hour_ist, end_hour_ist=settings.outbound_end_hour_ist
    ):
        raise PolicyViolationError("OutboundPolicyService denied reply: outside configured IST business hours")

    subj = (payload.subject or f"Re: {conv.subject}").strip()
    body = payload.body.strip()
    msg = Message(
        conversation_id=conv.id,
        direction=MessageDirection.OUTBOUND.value,
        sender=settings.email_from_address,
        recipient=lead.email.lower().strip(),
        subject=subj,
        body=body,
        content_hash=compute_content_hash(lead.email, subj, body),
        status=MessageStatus.QUEUED.value,
    )
    db.add(msg)
    db.flush()

    provider = get_email_provider(settings.email_provider, settings.resend_api_key)
    res = provider.send(msg.sender, msg.recipient, msg.subject, msg.body, idempotency_key=str(msg.id))
    msg.status = MessageStatus.SENT.value
    msg.provider_message_id = res.provider_message_id
    msg.sent_at = datetime.now(timezone.utc)
    conv.last_message_at = datetime.now(timezone.utc)
    conv.requires_human_review = False

    db.add(EmailEvent(message_id=msg.id, event_type="sent", provider=res.provider, payload={"detail": res.detail, "human_reply": True}))
    db.add(Activity(lead_id=lead.id, activity_type="reply_sent", summary=f"Human reply sent by {user.full_name}.", actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="reply.sent", resource_type="message", resource_id=str(msg.id)))
    db.commit()
    return success_response({"id": str(msg.id), "status": msg.status, "provider_message_id": res.provider_message_id})


@router.post("/messages/{message_id}/send")
def send_approved_message(message_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "sales", "reviewer"))):
    """
    Centralized OutboundPolicyService enforcement (Part 5.7):
    1. Must reference an APPROVED approval record.
    2. Current message content hash MUST match the approved immutable hash.
    3. Recipient MUST NOT be suppressed (exact email or domain).
    4. Campaign must be active and within daily send limit.
    5. Quiet hours respected when enabled.
    6. Cannot send an already-sent message (prevents duplicate delivery).
    """
    msg = db.get(Message, message_id)
    if not msg:
        raise NotFoundError("Message", str(message_id))
    if msg.status in {MessageStatus.SENT.value, MessageStatus.DELIVERED.value}:
        raise ConflictError("Message has already been sent — duplicate delivery prevented")

    if not msg.approval_id:
        raise PolicyViolationError("OutboundPolicyService denied send: initial outreach requires human approval")
    appr = db.get(Approval, msg.approval_id)
    if not appr or appr.status != ApprovalStatus.APPROVED.value:
        raise PolicyViolationError("OutboundPolicyService denied send: linked approval is not approved")

    live_hash = compute_content_hash(msg.recipient, msg.subject, msg.body)
    if live_hash != appr.content_hash:
        appr.status = ApprovalStatus.INVALIDATED.value
        db.commit()
        raise PolicyViolationError("OutboundPolicyService denied send: message content changed after approval (hash mismatch)")

    suppressed = is_recipient_suppressed(db, msg.recipient)
    if suppressed:
        msg.status = MessageStatus.CANCELLED.value
        db.commit()
        raise PolicyViolationError(f"OutboundPolicyService denied send: recipient is suppressed ({suppressed.reason})")

    conv = db.get(Conversation, msg.conversation_id)
    allowed, reason = check_campaign_send_limit(db, conv.campaign_id if conv else appr.campaign_id)
    if not allowed:
        raise PolicyViolationError(f"OutboundPolicyService denied send: {reason}")

    settings = get_settings()
    if settings.outbound_enforce_quiet_hours and not is_within_quiet_hours(
        start_hour_ist=settings.outbound_start_hour_ist, end_hour_ist=settings.outbound_end_hour_ist
    ):
        raise PolicyViolationError("OutboundPolicyService denied send: outside configured IST business hours")

    provider = get_email_provider(settings.email_provider, settings.resend_api_key)
    res = provider.send(msg.sender, msg.recipient, msg.subject, msg.body, idempotency_key=str(msg.id))
    msg.status = MessageStatus.SENT.value
    msg.provider_message_id = res.provider_message_id
    msg.sent_at = datetime.now(timezone.utc)

    db.add(EmailEvent(message_id=msg.id, event_type="sent", provider=res.provider, payload={"detail": res.detail}))
    if conv:
        conv.last_message_at = datetime.now(timezone.utc)
        lead = db.get(Lead, conv.lead_id)
        if lead:
            lead.status = LeadStatus.CONTACTED.value
            lead.last_activity_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_email=user.email, action="message.sent", resource_type="message", resource_id=str(msg.id)))
    db.commit()
    return success_response({"id": str(msg.id), "status": msg.status, "provider_message_id": msg.provider_message_id, "detail": res.detail})


@router.post("/conversations/{conversation_id}/simulate-reply")
def simulate_inbound_reply(
    conversation_id: UUID,
    payload: SimulateReplyRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise NotFoundError("Conversation", str(conversation_id))
    lead = db.get(Lead, conv.lead_id)
    sender = (payload.sender_email or (lead.email if lead else "prospect@example.com")).lower().strip()
    classification = classify_reply(payload.body, payload.subject or conv.subject)

    settings = get_settings()
    inbound = Message(
        conversation_id=conv.id,
        direction=MessageDirection.INBOUND.value,
        sender=sender,
        recipient=settings.email_from_address,
        subject=payload.subject or f"Re: {conv.subject}",
        body=payload.body,
        status=MessageStatus.RECEIVED.value,
        classification=classification.category,
        classification_confidence=classification.confidence,
        sent_at=datetime.now(timezone.utc),
    )
    db.add(inbound)
    conv.last_reply_category = classification.category
    conv.last_reply_confidence = classification.confidence
    conv.suggested_reply = classification.suggested_reply
    conv.requires_human_review = classification.requires_human_review
    conv.last_message_at = datetime.now(timezone.utc)

    suppressed_now = False
    if classification.category in {"unsubscribe", "complaint"}:
        if not db.scalar(select(SuppressionEntry).where(SuppressionEntry.email == sender)):
            domain = sender.split("@")[1] if "@" in sender else ""
            db.add(SuppressionEntry(email=sender, domain=domain, reason=classification.category, source="reply_intelligence"))
        suppressed_now = True
        conv.status = "closed_suppressed"
        if lead:
            lead.status = LeadStatus.SUPPRESSED.value
        _cancel_pending_for_email(db, sender)
    elif classification.category in {"interested", "pricing_question", "information_request"} and lead:
        if lead.status not in {LeadStatus.OPPORTUNITY.value, LeadStatus.WON.value, LeadStatus.SUPPRESSED.value}:
            lead.status = LeadStatus.ENGAGED.value

    db.add(Activity(
        lead_id=conv.lead_id,
        activity_type="reply_received",
        summary=f"Inbound reply classified as '{classification.category}' ({int(classification.confidence * 100)}%).",
        actor_name="Reply Intelligence",
    ))
    db.commit()
    return success_response({
        "conversation_id": str(conv.id),
        "classification": classification.model_dump(),
        "suppressed": suppressed_now,
    })


@router.post("/webhooks/email/{provider}")
async def email_webhook(
    provider: str,
    request: Request,
    x_webhook_signature: str = Header(default=""),
    db: Session = Depends(get_db),
):
    raw_body = await request.body()
    if len(raw_body) > 512_000:
        raise AppError("PAYLOAD_TOO_LARGE", "Webhook payload exceeds 512 KB limit", 413)
    settings = get_settings()
    if not verify_webhook_signature(raw_body, x_webhook_signature, settings.email_webhook_secret):
        raise UnauthorizedError("Invalid webhook signature")

    try:
        body_json = WebhookEmailPayload.model_validate_json(raw_body)
    except Exception as exc:
        raise AppError("INVALID_PAYLOAD", "Invalid webhook JSON payload", 400) from exc
    existing = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.provider == provider,
            WebhookEvent.external_event_id == body_json.event_id,
        )
    )
    if existing:
        return success_response({"status": "duplicate_ignored", "event_id": body_json.event_id})

    wh = WebhookEvent(
        provider=provider,
        external_event_id=body_json.event_id,
        event_type=body_json.event_type,
        payload=body_json.model_dump(mode="json"),
        status="processed",
        processed_at=datetime.now(timezone.utc),
    )
    db.add(wh)

    classification = classify_reply(body_json.body, body_json.subject)
    if classification.category in {"unsubscribe", "complaint"}:
        email = body_json.sender_email.lower().strip()
        if not db.scalar(select(SuppressionEntry).where(SuppressionEntry.email == email)):
            db.add(SuppressionEntry(email=email, domain=email.split("@")[-1] if "@" in email else "", reason=classification.category, source=f"webhook:{provider}"))
        _cancel_pending_for_email(db, email)

    db.commit()
    return success_response({"status": "processed", "event_id": body_json.event_id, "classification": classification.category})


@router.get("/suppression")
def list_suppression(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    entries = db.scalars(select(SuppressionEntry).order_by(SuppressionEntry.created_at.desc())).all()
    return success_response([
        {"id": str(e.id), "email": e.email, "domain": e.domain, "reason": e.reason, "source": e.source, "created_at": e.created_at.isoformat()}
        for e in entries
    ])


@router.post("/suppression", status_code=201)
def add_suppression(payload: SuppressionCreateRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    norm = payload.email.lower().strip()
    existing = db.scalar(select(SuppressionEntry).where(SuppressionEntry.email == norm))
    if existing:
        return success_response({"id": str(existing.id), "email": existing.email, "status": "already_suppressed"})
    domain = norm.split("@", 1)[1] if "@" in norm else ""
    entry = SuppressionEntry(email=norm, domain=domain, reason=payload.reason, source=f"manual:{user.email}")
    db.add(entry)
    cancelled = _cancel_pending_for_email(db, norm)
    # Mark matching leads suppressed
    matching_leads = db.scalars(select(Lead).where(Lead.email == norm)).all()
    for lead in matching_leads:
        lead.status = LeadStatus.SUPPRESSED.value
    db.add(AuditLog(actor_email=user.email, action="suppression.added", resource_type="suppression", details={"email": norm, "cancelled": cancelled}))
    db.commit()
    db.refresh(entry)
    return success_response({"id": str(entry.id), "email": entry.email, "reason": entry.reason, "cancelled_messages": cancelled})


@router.delete("/suppression/{entry_id}")
def delete_suppression(entry_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner"))):
    entry = db.get(SuppressionEntry, entry_id)
    if not entry:
        raise NotFoundError("SuppressionEntry", str(entry_id))
    db.add(AuditLog(actor_email=user.email, action="suppression.removed", resource_type="suppression", details={"email": entry.email}))
    db.delete(entry)
    db.commit()
    return success_response({"deleted": True, "id": str(entry_id)})
