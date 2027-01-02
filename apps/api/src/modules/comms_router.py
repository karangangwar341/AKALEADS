from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai.model_gateway.gateway import ModelGateway
from ai.services.reply_intelligence import classify_reply
from ai.services.sales_qualifier import qualify_sales_conversation
from config import get_settings
from core.enums import ApprovalStatus, LeadStatus, MessageDirection, MessageStatus, OpportunityStage
from core.exceptions import AppError, ConflictError, NotFoundError, PolicyViolationError, UnauthorizedError
from core.responses import success_response
from database.models import (
    Activity,
    AgentRun,
    Approval,
    AuditLog,
    Conversation,
    EmailEvent,
    Lead,
    Message,
    Opportunity,
    ProviderUsage,
    SuppressionEntry,
    User,
    WebhookEvent,
)
from database.session import get_db
from dependencies import get_current_user, require_roles
from integrations.email.policy import check_campaign_send_limit, is_recipient_suppressed, is_within_quiet_hours
from integrations.email.providers import get_email_provider
from security.auth import compute_content_hash, verify_svix_signature, verify_webhook_signature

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


def _serialize_conversation(c: Conversation, db: Session, include_messages: bool = False, read_map: dict | None = None) -> dict:
    from core.read_receipts import load_message_report_opened_map, load_report_read_status_map

    lead = db.get(Lead, c.lead_id)
    if read_map is None:
        read_map = load_report_read_status_map(db, {c.lead_id})
    rr = read_map.get(c.lead_id) or {}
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
        "report_opened": bool(rr.get("report_opened")),
        "report_view_count": int(rr.get("report_view_count") or 0),
        "report_viewed_at": rr.get("report_viewed_at"),
        "has_replied": bool(rr.get("has_replied")),
        "viewed_no_reply": bool(rr.get("viewed_no_reply")),
    }
    if include_messages:
        msgs = db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.created_at.asc())).all()
        opened_map = load_message_report_opened_map(db, [m.id for m in msgs if m.direction == "outbound"])
        data["messages"] = [
            {
                "id": str(m.id),
                "direction": m.direction,
                "sender": m.sender,
                "recipient": m.recipient,
                "subject": m.subject,
                "body": m.body,
                "status": m.status,
                "read_status": (
                    "read"
                    if m.direction == "outbound" and (m.id in opened_map or bool(rr.get("report_opened")))
                    else "unread"
                ),
                "report_opened": m.direction == "outbound" and (m.id in opened_map or bool(rr.get("report_opened"))),
                "report_opened_at": opened_map.get(m.id) or (rr.get("report_viewed_at") if m.direction == "outbound" else None),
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
    if norm.startswith("*@"):
        domain = norm[2:].strip()
        if not domain:
            return 0
        escaped = domain.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        match_clause = func.lower(Message.recipient).like(f"%@{escaped}", escape="\\")
    else:
        match_clause = func.lower(Message.recipient) == norm
    pending = db.scalars(
        select(Message).where(
            match_clause,
            Message.direction == MessageDirection.OUTBOUND.value,
            Message.status.in_(["draft", "pending_approval", "approved", "queued"]),
        )
    ).all()
    for m in pending:
        m.status = MessageStatus.CANCELLED.value
    return len(pending)


@router.get("/conversations")
def list_conversations(
    status: str | None = None,
    days: int | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    from core.pagination import apply_time_and_pagination

    capped_limit = max(1, min(int(limit), 100))
    capped_offset = max(0, int(offset))
    stmt = select(Conversation)
    if status and status.strip():
        stmt = stmt.where(Conversation.status == status.strip().lower())
    convs, meta = apply_time_and_pagination(
        db,
        stmt,
        func.coalesce(Conversation.last_message_at, Conversation.created_at),
        (Conversation.last_message_at.desc().nulls_last(), Conversation.created_at.desc()),
        limit=capped_limit,
        offset=capped_offset,
        days=days,
        since=since,
        until=until,
    )
    from core.read_receipts import load_report_read_status_map

    read_map = load_report_read_status_map(db, {c.lead_id for c in convs})
    return success_response([_serialize_conversation(c, db, include_messages=False, read_map=read_map) for c in convs], meta=meta)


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
    user: User = Depends(require_roles("admin", "owner", "sales")),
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


_ANGLE_EMAIL_RE = re.compile(r"<([^>]+@[^>]+)>")


def _extract_email_address(raw: str | list | None) -> str:
    if not raw:
        return ""
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    text = str(raw).strip()
    m = _ANGLE_EMAIL_RE.search(text)
    if m:
        return m.group(1).lower().strip()
    return text.lower().strip()


def _apply_suppression(db: Session, email: str, reason: str, source: str) -> int:
    norm = _extract_email_address(email)
    if not norm:
        return 0
    if not db.scalar(select(SuppressionEntry).where(SuppressionEntry.email == norm)):
        domain = norm.split("@", 1)[1] if "@" in norm else ""
        db.add(SuppressionEntry(email=norm, domain=domain, reason=reason, source=source))
    cancelled = _cancel_pending_for_email(db, norm)
    matching_leads = db.scalars(select(Lead).where(Lead.email == norm)).all()
    for lead in matching_leads:
        lead.status = LeadStatus.SUPPRESSED.value
    return cancelled


def _classify_inbound(db: Session, body: str, subject: str):
    settings = get_settings()
    if settings.ai_enable_llm_reply_fallback and settings.default_ai_provider != "local":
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
        classification, meta = gw.classify_reply_with_llm(body, subject)
        if meta.get("tokens", 0) > 0:
            db.add(
                ProviderUsage(
                    provider_name=meta["provider"],
                    operation="classify_reply",
                    units_consumed=float(meta["tokens"]),
                    estimated_cost=float(meta.get("cost_inr", 0.0)),
                    currency="INR",
                )
            )
        return classification
    return classify_reply(body, subject)


def _find_or_create_conversation(
    db: Session,
    *,
    conversation_id: UUID | None,
    sender_email: str,
    subject: str,
    provider_message_id: str = "",
) -> tuple[Conversation | None, Lead | None]:
    conv: Conversation | None = None
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
    if not conv and provider_message_id:
        msg = db.scalar(select(Message).where(Message.provider_message_id == provider_message_id))
        if msg:
            conv = db.get(Conversation, msg.conversation_id)
    lead: Lead | None = db.get(Lead, conv.lead_id) if conv else None
    if not lead and sender_email:
        lead = db.scalar(select(Lead).where(Lead.email == sender_email).order_by(Lead.created_at.desc()))
    if not conv and lead:
        conv = db.scalar(
            select(Conversation)
            .where(Conversation.lead_id == lead.id)
            .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.created_at.desc())
        )
    if not conv and lead:
        conv = Conversation(
            lead_id=lead.id,
            subject=subject or f"Inbound reply from {lead.business_name}",
            status="open",
            last_message_at=datetime.now(timezone.utc),
        )
        db.add(conv)
        db.flush()
    return conv, lead


def _process_inbound_reply(
    db: Session,
    *,
    conv: Conversation | None,
    lead: Lead | None,
    sender: str,
    subject: str,
    body: str,
    source: str,
) -> tuple[object, bool]:
    classification = _classify_inbound(db, body, subject or (conv.subject if conv else ""))
    settings = get_settings()
    now = datetime.now(timezone.utc)

    if conv:
        inbound = Message(
            conversation_id=conv.id,
            direction=MessageDirection.INBOUND.value,
            sender=sender,
            recipient=settings.email_from_address,
            subject=subject or f"Re: {conv.subject}",
            body=body,
            status=MessageStatus.RECEIVED.value,
            classification=classification.category,
            classification_confidence=classification.confidence,
            sent_at=now,
        )
        db.add(inbound)
        conv.last_reply_category = classification.category
        conv.last_reply_confidence = classification.confidence
        conv.suggested_reply = classification.suggested_reply
        conv.requires_human_review = classification.requires_human_review
        conv.last_message_at = now

    suppressed_now = False
    if classification.category in {"unsubscribe", "complaint"}:
        _apply_suppression(db, sender, classification.category, source)
        suppressed_now = True
        if conv:
            conv.status = "closed_suppressed"
        if lead:
            lead.status = LeadStatus.SUPPRESSED.value
    elif classification.category in {"interested", "pricing_question", "information_request"} and lead:
        if lead.status not in {LeadStatus.OPPORTUNITY.value, LeadStatus.WON.value, LeadStatus.SUPPRESSED.value}:
            lead.status = LeadStatus.ENGAGED.value

    if lead:
        lead.last_activity_at = now
        db.add(Activity(
            lead_id=lead.id,
            activity_type="reply_received",
            summary=f"Inbound reply classified as '{classification.category}' ({int(classification.confidence * 100)}%).",
            actor_name="Reply Intelligence",
        ))
    return classification, suppressed_now


@router.post("/conversations/{conversation_id}/qualify")
def qualify_conversation(
    conversation_id: UUID,
    auto_create_opportunity: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner", "sales")),
):
    """Agent 8 — Sales Qualifier extracting commercial intent, budget, urgency & meeting readiness."""
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise NotFoundError("Conversation", str(conversation_id))
    lead = db.get(Lead, conv.lead_id)
    if not lead:
        raise NotFoundError("Lead", str(conv.lead_id))
    msgs = db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at.asc())).all()
    msg_dicts = [{"direction": m.direction, "body": m.body} for m in msgs]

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
    qual, meta = qualify_sales_conversation(
        gateway=gw,
        business_name=lead.business_name,
        specialty=lead.specialty,
        city=lead.city,
        messages=msg_dicts,
    )
    run = AgentRun(
        workflow_name="sales_qualifier",
        lead_id=lead.id,
        campaign_id=conv.campaign_id,
        status="completed",
        current_node="qualify_conversation",
        model_used=meta["model"],
        total_tokens=meta["tokens"],
        estimated_cost_inr=meta["cost_inr"],
        output_summary=qual.model_dump(),
        completed_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()
    if meta["tokens"] > 0 or meta["cost_inr"] > 0:
        db.add(
            ProviderUsage(
                provider_name=meta["provider"],
                operation="sales_qualifier",
                campaign_id=conv.campaign_id,
                agent_run_id=run.id,
                units_consumed=float(meta["tokens"]),
                estimated_cost=meta["cost_inr"],
                currency="INR",
            )
        )

    created_opp_id: str | None = None
    if auto_create_opportunity and qual.create_opportunity and lead.status != LeadStatus.SUPPRESSED.value:
        existing_opp = db.scalar(select(Opportunity).where(Opportunity.lead_id == lead.id))
        if not existing_opp:
            opp = Opportunity(
                lead_id=lead.id,
                title=f"{lead.business_name} — {qual.service_requirement[:120]}",
                stage=OpportunityStage.DISCOVERY.value if qual.recommended_stage == "none" else qual.recommended_stage,
                owner_name=user.full_name,
                notes=qual.reasoning,
            )
            db.add(opp)
            db.flush()
            lead.status = LeadStatus.OPPORTUNITY.value
            created_opp_id = str(opp.id)
    db.add(Activity(
        lead_id=lead.id,
        activity_type="qualification",
        summary=f"Sales Qualifier score {qual.qualification_score}/100 ({'ready for opportunity' if qual.create_opportunity else 'needs follow-up'}).",
        actor_name="Sales Qualifier Agent",
    ))
    db.commit()
    return success_response({
        "conversation_id": str(conv.id),
        "qualification": qual.model_dump(),
        "model": meta["model"],
        "fallback_used": meta["fallback_used"],
        "opportunity_created_id": created_opp_id,
    })


@router.post("/conversations/{conversation_id}/simulate-reply")
def simulate_inbound_reply(
    conversation_id: UUID,
    payload: SimulateReplyRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    if get_settings().is_production:
        raise AppError("FORBIDDEN", "Simulated replies are disabled in production", 403)
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise NotFoundError("Conversation", str(conversation_id))
    lead = db.get(Lead, conv.lead_id)
    sender = _extract_email_address(payload.sender_email or (lead.email if lead else "prospect@example.com"))
    classification, suppressed_now = _process_inbound_reply(
        db,
        conv=conv,
        lead=lead,
        sender=sender,
        subject=payload.subject or f"Re: {conv.subject}",
        body=payload.body,
        source="reply_intelligence",
    )
    db.commit()
    return success_response({
        "conversation_id": str(conv.id),
        "classification": classification.model_dump(),
        "suppressed": suppressed_now,
    })


_ALLOWED_EMAIL_PROVIDERS = {"resend", "postmark", "generic", "sendgrid"}


@router.post("/webhooks/email/{provider}")
async def email_webhook(
    provider: str,
    request: Request,
    x_webhook_signature: str = Header(default=""),
    svix_id: str = Header(default=""),
    svix_timestamp: str = Header(default=""),
    svix_signature: str = Header(default=""),
    db: Session = Depends(get_db),
):
    provider = provider.lower().strip()
    settings = get_settings()
    allowed_providers = _ALLOWED_EMAIL_PROVIDERS if settings.is_production else (_ALLOWED_EMAIL_PROVIDERS | {"console"})
    if provider not in allowed_providers:
        raise AppError("INVALID_PROVIDER", f"Unsupported email webhook provider: {provider}", 400)
    raw_body = await request.body()
    if len(raw_body) > 512_000:
        raise AppError("PAYLOAD_TOO_LARGE", "Webhook payload exceeds 512 KB limit", 413)

    if svix_id or svix_timestamp or svix_signature:
        secret = settings.resend_webhook_secret
        if not secret:
            raise UnauthorizedError("Svix webhook secret is not configured")
        if not verify_svix_signature(raw_body, svix_id, svix_timestamp, svix_signature, secret):
            raise UnauthorizedError("Invalid Svix webhook signature")
    else:
        if not verify_webhook_signature(raw_body, x_webhook_signature, settings.email_webhook_secret):
            raise UnauthorizedError("Invalid webhook signature")

    try:
        raw_json = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise AppError("INVALID_PAYLOAD", "Invalid webhook JSON payload", 400) from exc

    # Normalize both Resend event envelopes ({type, data}) and canonical WebhookEmailPayload
    is_resend_envelope = isinstance(raw_json, dict) and "type" in raw_json and isinstance(raw_json.get("data"), dict)
    if is_resend_envelope:
        event_type = str(raw_json.get("type") or "").lower().strip()
        data = raw_json["data"]
        provider_message_id = str(data.get("email_id") or data.get("id") or "")
        event_id = svix_id or str(raw_json.get("event_id") or f"{provider_message_id}:{event_type}")
        sender_email = _extract_email_address(data.get("from") or data.get("to") or data.get("sender_email"))
        recipient_email = _extract_email_address(data.get("to"))
        subject = str(data.get("subject") or "")
        body = str(data.get("text") or data.get("body") or data.get("html") or "")
        in_reply_to = str(data.get("in_reply_to") or "")
        conversation_id = None
    else:
        try:
            parsed = WebhookEmailPayload.model_validate(raw_json)
        except Exception as exc:
            raise AppError("INVALID_PAYLOAD", "Invalid webhook payload schema", 400) from exc
        event_id = svix_id or parsed.event_id
        event_type = parsed.event_type.lower().strip()
        sender_email = _extract_email_address(parsed.sender_email)
        recipient_email = ""
        subject = parsed.subject
        body = parsed.body
        provider_message_id = ""
        in_reply_to = ""
        conversation_id = parsed.conversation_id

    existing = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.provider == provider,
            WebhookEvent.external_event_id == event_id,
        )
    )
    if existing:
        return success_response({"status": "duplicate_ignored", "event_id": event_id})

    wh = WebhookEvent(
        provider=provider,
        external_event_id=event_id,
        event_type=event_type,
        payload=raw_json,
        status="processed",
        processed_at=datetime.now(timezone.utc),
    )
    db.add(wh)

    # Delivery lifecycle events (Resend / ESP status callbacks)
    if event_type in {"email.delivered", "email.bounced", "email.complained", "email.opened", "email.clicked", "delivered", "bounced", "complained"}:
        msg = (
            db.scalar(select(Message).where(Message.provider_message_id == provider_message_id))
            if provider_message_id
            else None
        )
        if msg:
            db.add(EmailEvent(message_id=msg.id, provider=provider, event_type=event_type, payload=raw_json))
        norm_target = recipient_email or (msg.recipient if msg else sender_email)
        if event_type in {"email.delivered", "delivered"} and msg:
            msg.status = MessageStatus.DELIVERED.value
        elif event_type in {"email.bounced", "bounced"}:
            if msg:
                msg.status = MessageStatus.BOUNCED.value
            bounce_type = str((raw_json.get("data") or {}).get("bounce", {}).get("type", "hard")).lower() if is_resend_envelope else "hard"
            if bounce_type != "soft" and norm_target:
                _apply_suppression(db, norm_target, "hard_bounce", f"webhook:{provider}")
        elif event_type in {"email.complained", "complained"}:
            if norm_target:
                _apply_suppression(db, norm_target, "complaint", f"webhook:{provider}")
            if msg:
                conv = db.get(Conversation, msg.conversation_id)
                if conv:
                    conv.status = "closed_suppressed"
        db.commit()
        return success_response({"status": "processed", "event_id": event_id, "event_type": event_type, "matched_message": bool(msg)})

    # Inbound reply events
    conv, lead = _find_or_create_conversation(
        db,
        conversation_id=conversation_id,
        sender_email=sender_email,
        subject=subject,
        provider_message_id=in_reply_to,
    )
    classification, suppressed_now = _process_inbound_reply(
        db,
        conv=conv,
        lead=lead,
        sender=sender_email,
        subject=subject,
        body=body,
        source=f"webhook:{provider}",
    )
    db.commit()
    return success_response({
        "status": "processed",
        "event_id": event_id,
        "event_type": event_type,
        "conversation_id": str(conv.id) if conv else None,
        "classification": classification.category,
        "suppressed": suppressed_now,
    })


@router.get("/suppression")
def list_suppression(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    entries = db.scalars(select(SuppressionEntry).order_by(SuppressionEntry.created_at.desc())).all()
    return success_response([
        {"id": str(e.id), "email": e.email, "domain": e.domain, "reason": e.reason, "source": e.source, "created_at": e.created_at.isoformat()}
        for e in entries
    ])


@router.post("/suppression", status_code=201)
def add_suppression(payload: SuppressionCreateRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales", "reviewer"))):
    norm = payload.email.lower().strip()
    existing = db.scalar(select(SuppressionEntry).where(func.lower(SuppressionEntry.email) == norm))
    if existing:
        return success_response({"id": str(existing.id), "email": existing.email, "status": "already_suppressed"})
    domain = norm.split("@", 1)[1] if "@" in norm else ""
    entry = SuppressionEntry(email=norm, domain=domain, reason=payload.reason, source=f"manual:{user.email}")
    db.add(entry)
    cancelled = _cancel_pending_for_email(db, norm)
    # Mark matching leads suppressed (case-insensitive + wildcard domain support)
    if norm.startswith("*@") and domain:
        escaped = domain.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        lead_match = func.lower(Lead.email).like(f"%@{escaped}", escape="\\")
    else:
        lead_match = func.lower(Lead.email) == norm
    matching_leads = db.scalars(select(Lead).where(lead_match)).all()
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
