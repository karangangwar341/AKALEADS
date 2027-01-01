from __future__ import annotations

import hmac
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.services.scoring import calculate_opportunity_score
from config import get_settings
from core.enums import LeadStatus
from core.exceptions import UnauthorizedError
from core.responses import success_response
from database.models import (
    Activity,
    AnalyticsEvent,
    Contact,
    Lead,
    LeadSource,
)
from database.session import get_db
from events.outbox import emit_event
from integrations.business_data.normalizer import extract_domain, normalize_business_name, normalize_url

router = APIRouter(prefix="/public", tags=["public-intake"])

VALID_ANALYTICS_EVENT_TYPES = {
    "page_view",
    "cta_click",
    "external_link",
    "contact_submission",
    "service_view",
    "project_view",
    "blog_view",
}


def _check_intake_key(x_intake_key: str) -> None:
    settings = get_settings()
    expected = settings.public_intake_api_key
    if settings.is_production and not expected:
        raise UnauthorizedError("Public intake key is required in production")
    if expected and not hmac.compare_digest(expected, (x_intake_key or "").strip()):
        raise UnauthorizedError("Invalid X-Intake-Key header")


class PublicInquiryPayload(BaseModel):
    name: str = ""
    firstName: str = ""
    lastName: str = ""
    email: str = Field(min_length=3, max_length=255)
    phone: str = ""
    company: str = ""
    subject: str = ""
    service: str = ""
    budget: str = ""
    projectType: str = ""
    message: str = Field(min_length=1, max_length=8000)
    referrer: str = ""
    landingPage: str = ""
    utmSource: str = ""
    utmMedium: str = ""
    utmCampaign: str = ""
    website: str = ""


class PublicTrackPayload(BaseModel):
    type: str
    path: str = ""
    referrer: str = ""
    landingPage: str = ""
    utmSource: str = ""
    utmMedium: str = ""
    utmCampaign: str = ""
    metadata: dict[str, Any] | None = None


def _clip(v: str | None, max_len: int) -> str | None:
    if not v:
        return None
    t = v.strip()
    return t[:max_len] if t else None


@router.post("/inquiries", status_code=201)
def receive_public_inquiry(
    payload: PublicInquiryPayload,
    x_intake_key: str = Header(default=""),
    db: Session = Depends(get_db),
):
    """
    Public inbound lead intake endpoint matching AKA-Innovations /api/contact payload.
    Creates/updates an inbound Lead, logs Activity, emits outbox event, and records
    a contact_submission AnalyticsEvent.
    """
    _check_intake_key(x_intake_key)

    contact_name = (
        payload.name.strip()
        or f"{payload.firstName} {payload.lastName}".strip()
        or payload.email.split("@", 1)[0]
    )
    email = payload.email.lower().strip()
    business_name = payload.company.strip() or contact_name
    service = (payload.service or payload.subject or "General Inquiry").strip()
    website_url = normalize_url(payload.website)
    domain = extract_domain(website_url)
    source = "referral" if payload.referrer.strip() else "website"

    # Match existing lead by email to avoid duplicates while preserving history
    lead = db.scalar(select(Lead).where(Lead.email == email))
    created = False
    if not lead:
        created = True
        opp_score, breakdown = calculate_opportunity_score(
            specialty="general",
            city="",
            website_url=website_url,
            has_email=True,
            has_phone=bool(payload.phone),
            verified=True,
        )
        lead = Lead(
            business_name=business_name,
            normalized_name=normalize_business_name(business_name),
            business_type="inbound_inquiry",
            specialty="general",
            city="",
            state="",
            phone=payload.phone.strip(),
            email=email,
            website_url=website_url,
            website_domain=domain,
            status=LeadStatus.QUALIFIED.value,
            source=source,
            direction="inbound",
            priority="high" if payload.budget else "medium",
            budget=payload.budget.strip(),
            project_type=(payload.projectType or service).strip(),
            inquiry_message=payload.message.strip(),
            utm_source=payload.utmSource.strip(),
            utm_medium=payload.utmMedium.strip(),
            utm_campaign=payload.utmCampaign.strip(),
            opportunity_score=opp_score,
            score_breakdown=breakdown,
            confidence_score=0.95,
            verified=True,
            last_activity_at=datetime.now(timezone.utc),
        )
        db.add(lead)
        db.flush()
        db.add(
            Contact(
                lead_id=lead.id,
                full_name=contact_name,
                role_title="Inbound Inquiry Contact",
                email=email,
                phone=payload.phone.strip(),
                is_primary=True,
                verified=True,
                source=source,
            )
        )
        db.add(
            LeadSource(
                lead_id=lead.id,
                provider="aka_website",
                external_id=f"web-{lead.id}",
                source_url=payload.landingPage or "/contact",
                raw_reference={"utm_source": payload.utmSource, "utm_campaign": payload.utmCampaign},
            )
        )
    else:
        if not lead.inquiry_message:
            lead.inquiry_message = payload.message.strip()
        lead.last_activity_at = datetime.now(timezone.utc)
        if not lead.budget and payload.budget:
            lead.budget = payload.budget.strip()
        if not lead.project_type and (payload.projectType or service):
            lead.project_type = (payload.projectType or service).strip()
        # Security fail-safe: never silently un-suppress an opted-out contact via public form
        if lead.status == LeadStatus.SUPPRESSED.value:
            lead.status = LeadStatus.SUPPRESSED.value

    db.add(
        Activity(
            lead_id=lead.id,
            activity_type="inquiry_received",
            summary=f"Website inquiry from {contact_name} ({service})",
            actor_name="AKA Website Intake",
        )
    )
    emit_event(
        db,
        "lead.inbound_received",
        str(lead.id),
        {"email": email, "service": service, "created": created},
    )
    db.add(
        AnalyticsEvent(
            type="contact_submission",
            path="/contact",
            referrer=_clip(payload.referrer, 512),
            landing_page=_clip(payload.landingPage, 512),
            utm_source=_clip(payload.utmSource, 200),
            utm_medium=_clip(payload.utmMedium, 200),
            utm_campaign=_clip(payload.utmCampaign, 200),
            metadata_json={"leadId": str(lead.id), "name": contact_name, "service": service},
        )
    )
    db.commit()
    return success_response({"lead_id": str(lead.id), "created": created, "direction": "inbound"})


@router.post("/track", status_code=204)
def receive_public_track_event(
    payload: PublicTrackPayload,
    db: Session = Depends(get_db),
):
    """
    First-party privacy-preserving website telemetry ingestion (mirrors AKA-Innovations /api/track).
    Blocks /admin and /api routes and deduplicates identical page_view paths within 10 minutes.
    """
    if get_settings().analytics_provider != "internal":
        return Response(status_code=204)
    if payload.type not in VALID_ANALYTICS_EVENT_TYPES:
        return Response(status_code=204)

    path = (payload.path or "").strip()
    if path.startswith("/admin") or path.startswith("/api"):
        return Response(status_code=204)

    if payload.type == "page_view":
        ten_mins_ago = datetime.now(timezone.utc) - timedelta(minutes=10)
        dup = db.scalar(
            select(AnalyticsEvent.id)
            .where(
                AnalyticsEvent.type == "page_view",
                AnalyticsEvent.path == _clip(path, 512),
                AnalyticsEvent.created_at >= ten_mins_ago,
            )
            .limit(1)
        )
        if dup:
            return Response(status_code=204)

    import json

    raw_meta = payload.metadata or {}
    if isinstance(raw_meta, dict):
        try:
            encoded = json.dumps(raw_meta)
            safe_meta = raw_meta if len(encoded) <= 2048 else {"truncated": True}
        except Exception:
            safe_meta = {}
    else:
        safe_meta = {}

    db.add(
        AnalyticsEvent(
            type=payload.type,
            path=_clip(path, 512),
            referrer=_clip(payload.referrer, 512),
            landing_page=_clip(payload.landingPage, 512),
            utm_source=_clip(payload.utmSource, 200),
            utm_medium=_clip(payload.utmMedium, 200),
            utm_campaign=_clip(payload.utmCampaign, 200),
            metadata_json=safe_meta,
        )
    )
    db.commit()
    return Response(status_code=204)
