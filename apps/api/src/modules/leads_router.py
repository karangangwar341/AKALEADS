from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ai.graphs.discovery_graph import run_discovery_orchestrator
from ai.graphs.prospect_pipeline import run_prospect_pipeline
from ai.model_gateway.gateway import ModelGateway
from ai.services.deep_research import run_deep_research
from ai.services.market_researcher import run_market_research_agent
from ai.services.scoring import calculate_opportunity_score
from core.enums import ALLOWED_LEAD_TRANSITIONS, LeadStatus
from core.exceptions import AppError, ConflictError, NotFoundError
from core.responses import success_response
from database.models import (
    Activity,
    AgentRun,
    AgentStep,
    Approval,
    AuditFinding,
    AuditLog,
    Campaign,
    CampaignLead,
    Contact,
    Conversation,
    DiscoveryJob,
    DomainEventOutbox,
    Evidence,
    Lead,
    LeadNote,
    LeadSource,
    LeadTag,
    Meeting,
    Opportunity,
    ProviderUsage,
    ResearchFinding,
    ResearchRun,
    Task,
    User,
    WebsiteAudit,
)
from database.session import get_db
from dependencies import get_current_user, require_roles
from integrations.business_data.apify import ApifyGoogleMapsProvider
from integrations.business_data.exa import ExaSearchProvider
from integrations.business_data.google_places import GooglePlacesProvider
from integrations.business_data.normalizer import clean_brand_name, extract_domain, normalize_business_name, normalize_phone, normalize_url
from integrations.business_data.openstreetmap import OpenStreetMapProvider
from integrations.search.duckduckgo import DuckDuckGoDiscoveryProvider
from config import get_settings

router = APIRouter(tags=["leads", "discovery"])


def _serialize_lead(
    lead: Lead,
    include_relations: bool = False,
    campaigns_map: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(lead.id),
        "business_name": lead.business_name,
        "business_type": lead.business_type,
        "specialty": lead.specialty,
        "city": lead.city,
        "state": lead.state,
        "country": lead.country,
        "address": lead.address,
        "phone": lead.phone,
        "email": lead.email,
        "website_url": lead.website_url,
        "website_domain": lead.website_domain,
        "status": lead.status,
        "source": lead.source,
        "direction": lead.direction,
        "priority": lead.priority,
        "assignee_id": str(lead.assignee_id) if lead.assignee_id else None,
        "budget": lead.budget,
        "project_type": lead.project_type,
        "inquiry_message": lead.inquiry_message,
        "utm_source": lead.utm_source,
        "utm_medium": lead.utm_medium,
        "utm_campaign": lead.utm_campaign,
        "last_contacted_at": lead.last_contacted_at.isoformat() if lead.last_contacted_at else None,
        "next_follow_up_at": lead.next_follow_up_at.isoformat() if lead.next_follow_up_at else None,
        "tags": [t.name for t in (lead.tags or [])],
        "campaigns": campaigns_map.get(str(lead.id), []) if campaigns_map is not None else [],
        "audit_score": lead.audit_score,
        "opportunity_score": lead.opportunity_score,
        "score_breakdown": lead.score_breakdown,
        "confidence_score": lead.confidence_score,
        "verified": lead.verified,
        "notes": lead.notes,
        "last_activity_at": lead.last_activity_at.isoformat() if lead.last_activity_at else None,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
    }
    if include_relations:
        data["contacts"] = [
            {
                "id": str(c.id), "full_name": c.full_name, "role_title": c.role_title,
                "email": c.email, "phone": c.phone, "is_primary": c.is_primary, "verified": c.verified, "source": c.source,
            }
            for c in lead.contacts
        ]
        data["sources"] = [
            {
                "id": str(s.id), "provider": s.provider, "external_id": s.external_id,
                "source_url": s.source_url, "retrieved_at": s.retrieved_at.isoformat(),
            }
            for s in lead.sources
        ]
        data["research_findings"] = [
            {
                "id": str(f.id), "category": f.category, "finding": f.finding,
                "fact_type": f.fact_type, "confidence": f.confidence, "verified": f.verified, "generated_by": f.generated_by,
            }
            for f in lead.research_findings
        ]
        data["audits"] = [
            {
                "id": str(a.id), "target_url": a.target_url, "status": a.status,
                "overall_score": a.overall_score, "recommended_service": a.recommended_service,
                "completed_at": a.completed_at.isoformat() if a.completed_at else None,
            }
            for a in sorted(lead.audits, key=lambda x: x.created_at, reverse=True)
        ]
        data["lead_notes"] = [
            {
                "id": str(n.id),
                "author_name": n.author_name,
                "body": n.body,
                "created_at": n.created_at.isoformat(),
            }
            for n in sorted(lead.lead_notes, key=lambda x: x.created_at, reverse=True)
        ]
    return data


def _load_campaigns_map(db: Session, lead_ids: list[UUID]) -> dict[str, list[dict[str, str]]]:
    if not lead_ids:
        return {}
    rows = db.execute(
        select(CampaignLead.lead_id, Campaign.id, Campaign.name, Campaign.status)
        .join(Campaign, Campaign.id == CampaignLead.campaign_id)
        .where(CampaignLead.lead_id.in_(lead_ids))
    ).all()
    mapping: dict[str, list[dict[str, str]]] = {}
    for lead_id, camp_id, camp_name, camp_status in rows:
        mapping.setdefault(str(lead_id), []).append({
            "id": str(camp_id),
            "name": camp_name,
            "status": camp_status,
        })
    return mapping


def _ensure_campaign_exists(db: Session, campaign_id: UUID | None) -> Campaign | None:
    if campaign_id is None:
        return None
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    return camp


def _attach_lead_to_campaign(db: Session, camp: Campaign | None, lead: Lead) -> bool:
    if camp is None:
        return False
    exists = db.scalar(
        select(CampaignLead.id).where(
            CampaignLead.campaign_id == camp.id,
            CampaignLead.lead_id == lead.id,
        )
    )
    if exists:
        return False
    db.add(CampaignLead(campaign_id=camp.id, lead_id=lead.id, stage=lead.status))
    return True


def _find_duplicate_lead(db: Session, name: str, domain: str, phone: str, city: str) -> Lead | None:
    norm_name = normalize_business_name(name)
    norm_phone = normalize_phone(phone)
    if domain:
        hit = db.scalar(select(Lead).where(Lead.website_domain == domain))
        if hit:
            return hit
    candidates = db.scalars(select(Lead).where(Lead.normalized_name == norm_name)).all()
    for cand in candidates:
        if cand.city.lower().strip() == city.lower().strip():
            return cand
        if norm_phone and normalize_phone(cand.phone) == norm_phone:
            return cand
    return None


class LeadCreate(BaseModel):
    business_name: str = Field(min_length=2, max_length=255)
    business_type: str = "business"
    specialty: str = "general"
    city: str = ""
    state: str = "Uttar Pradesh"
    address: str = ""
    phone: str = ""
    email: str = ""
    website_url: str = ""
    source: str = "manual"
    verified: bool = False
    notes: str = ""
    campaign_id: UUID | None = None


class LeadUpdate(BaseModel):
    business_name: str | None = None
    specialty: str | None = None
    city: str | None = None
    phone: str | None = None
    email: str | None = None
    website_url: str | None = None
    status: str | None = None
    verified: bool | None = None
    notes: str | None = None
    priority: str | None = None
    assignee_id: UUID | None = None
    budget: str | None = None
    project_type: str | None = None
    next_follow_up_at: str | None = None


class LeadNoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class LeadTagsUpdate(BaseModel):
    tags: list[str] = Field(default_factory=list)


class DiscoverySearchRequest(BaseModel):
    provider: str = "openstreetmap"
    query: str = Field(min_length=2)
    location: str = Field(min_length=2)
    specialty: str = "general"
    limit: int = Field(default=10, ge=1, le=30)
    campaign_id: UUID | None = None


@router.get("/leads")
def list_leads(
    search: str | None = Query(default=None),
    city: str | None = Query(default=None),
    specialty: str | None = Query(default=None),
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    assignee_id: UUID | None = Query(default=None),
    campaign_id: UUID | None = Query(default=None),
    has_website: bool | None = Query(default=None),
    min_score: float | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=3650),
    since: str | None = Query(default=None),
    until: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    from core.pagination import apply_time_and_pagination

    stmt = select(Lead)
    if campaign_id:
        linked_ids = select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign_id)
        stmt = stmt.where(Lead.id.in_(linked_ids))
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(or_(Lead.business_name.ilike(pattern), Lead.city.ilike(pattern), Lead.specialty.ilike(pattern), Lead.website_domain.ilike(pattern), Lead.email.ilike(pattern)))
    if city:
        stmt = stmt.where(Lead.city.ilike(f"%{city.strip()}%"))
    if specialty:
        stmt = stmt.where(Lead.specialty.ilike(f"%{specialty.strip()}%"))
    if status:
        stmt = stmt.where(Lead.status == status.strip().lower())
    if direction:
        stmt = stmt.where(Lead.direction == direction.strip().lower())
    if priority:
        stmt = stmt.where(Lead.priority == priority.strip().lower())
    if assignee_id:
        stmt = stmt.where(Lead.assignee_id == assignee_id)
    if has_website is True:
        stmt = stmt.where(Lead.website_url != "")
    elif has_website is False:
        stmt = stmt.where(Lead.website_url == "")
    if min_score is not None:
        stmt = stmt.where(Lead.opportunity_score >= min_score)

    page, meta = apply_time_and_pagination(
        db,
        stmt,
        Lead.created_at,
        (Lead.opportunity_score.desc().nulls_last(), Lead.created_at.desc()),
        limit=limit,
        offset=offset,
        days=days,
        since=since,
        until=until,
    )
    camp_map = _load_campaigns_map(db, [l.id for l in page])
    return success_response([_serialize_lead(l, campaigns_map=camp_map) for l in page], meta=meta)


@router.post("/leads", status_code=201)
def create_lead(payload: LeadCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "sales"))):
    camp = _ensure_campaign_exists(db, payload.campaign_id)
    url = normalize_url(payload.website_url)
    domain = extract_domain(url)
    dup = _find_duplicate_lead(db, payload.business_name, domain, payload.phone, payload.city)
    if dup:
        raise ConflictError(f"Duplicate lead detected: matches existing record '{dup.business_name}' ({dup.id})")

    opp_score, breakdown = calculate_opportunity_score(
        specialty=payload.specialty, city=payload.city, website_url=url,
        has_email=bool(payload.email), has_phone=bool(payload.phone), verified=payload.verified,
    )
    lead = Lead(
        business_name=payload.business_name.strip(),
        normalized_name=normalize_business_name(payload.business_name),
        business_type=payload.business_type,
        specialty=payload.specialty.lower().replace(" ", "_"),
        city=payload.city.strip(),
        state=payload.state.strip(),
        address=payload.address.strip(),
        phone=payload.phone.strip(),
        email=payload.email.strip().lower(),
        website_url=url,
        website_domain=domain,
        status=LeadStatus.DISCOVERED.value,
        source=payload.source,
        opportunity_score=opp_score,
        score_breakdown=breakdown,
        confidence_score=0.9 if payload.verified else 0.7,
        verified=payload.verified,
        notes=payload.notes,
        last_activity_at=datetime.now(timezone.utc),
    )
    db.add(lead)
    db.flush()
    _attach_lead_to_campaign(db, camp, lead)
    db.add(LeadSource(lead_id=lead.id, provider=payload.source, external_id=f"manual-{lead.id}", source_url=url))
    db.add(DomainEventOutbox(event_type="lead.discovered", aggregate_id=str(lead.id), payload={"business_name": lead.business_name}))
    db.add(AuditLog(actor_email=user.email, action="lead.created", resource_type="lead", resource_id=str(lead.id)))
    db.commit()
    db.refresh(lead)
    return success_response(_serialize_lead(lead, include_relations=True, campaigns_map=_load_campaigns_map(db, [lead.id])))


def _csv_safe(value: Any) -> str:
    """Neutralize CSV formula injection (=, +, -, @, tab, CR) even with leading whitespace."""
    text = "" if value is None else str(value).replace("\r", " ").replace("\n", " ")
    stripped = text.lstrip()
    if stripped and stripped[0] in ("=", "+", "-", "@", "\t"):
        return "'" + text
    return text


class LeadMergeRequest(BaseModel):
    keep_id: UUID
    merge_id: UUID


@router.get("/leads/duplicates")
def list_duplicate_leads(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Detect potential duplicate prospects by shared domain, normalized name+city, or normalized phone."""
    leads = db.scalars(select(Lead).order_by(Lead.created_at.asc())).all()
    seen_pairs: set[tuple[str, str]] = set()
    groups: list[dict[str, Any]] = []

    def _add_pair(a: Lead, b: Lead, reason: str):
        key = tuple(sorted([str(a.id), str(b.id)]))
        if key in seen_pairs:
            return
        seen_pairs.add(key)  # type: ignore[arg-type]
        groups.append({
            "reason": reason,
            "leads": [
                {
                    "id": str(x.id), "business_name": x.business_name, "city": x.city,
                    "specialty": x.specialty, "website_domain": x.website_domain,
                    "email": x.email, "phone": x.phone, "source": x.source,
                    "audit_score": x.audit_score, "opportunity_score": x.opportunity_score,
                }
                for x in (a, b)
            ],
        })

    by_domain: dict[str, list[Lead]] = {}
    by_name_city: dict[tuple[str, str], list[Lead]] = {}
    by_phone: dict[str, list[Lead]] = {}
    for l in leads:
        if l.website_domain:
            by_domain.setdefault(l.website_domain.lower(), []).append(l)
        if l.normalized_name:
            by_name_city.setdefault((l.normalized_name, (l.city or "").lower().strip()), []).append(l)
        ph = normalize_phone(l.phone)
        if len(ph) >= 10:
            by_phone.setdefault(ph, []).append(l)

    for reason, bucket in (("Same website domain", by_domain), ("Same name & city", by_name_city), ("Same phone number", by_phone)):
        for group in bucket.values():
            if len(group) < 2:
                continue
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    _add_pair(group[i], group[j], reason)

    return success_response(groups[:50])


@router.post("/leads/merge")
def merge_duplicate_leads(
    payload: LeadMergeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    """Merge merge_id into keep_id: preserves missing fields, reparents related records, deletes duplicate."""
    if payload.keep_id == payload.merge_id:
        raise AppError("INVALID_MERGE", "Cannot merge a lead into itself", 400)
    keep = db.get(Lead, payload.keep_id)
    drop = db.get(Lead, payload.merge_id)
    if not keep or not drop:
        raise NotFoundError("Lead", str(payload.merge_id if not drop else payload.keep_id))

    # Fill blank fields on keeper from duplicate
    for fld in (
        "email", "phone", "website_url", "website_domain", "address", "state", "city",
        "notes", "inquiry_message", "budget", "project_type", "utm_source", "utm_medium", "utm_campaign",
    ):
        if not getattr(keep, fld) and getattr(drop, fld):
            setattr(keep, fld, getattr(drop, fld))
    if keep.audit_score is None and drop.audit_score is not None:
        keep.audit_score = drop.audit_score
    if drop.opportunity_score is not None and (keep.opportunity_score is None or drop.opportunity_score > keep.opportunity_score):
        keep.opportunity_score = drop.opportunity_score
        keep.score_breakdown = drop.score_breakdown
    keep.verified = bool(keep.verified or drop.verified)

    # Preserve tags (M2M) before deleting duplicate
    keep_tag_ids = {t.id for t in keep.tags}
    for t in list(drop.tags):
        if t.id not in keep_tag_ids:
            keep.tags.append(t)
            keep_tag_ids.add(t.id)

    # Reparent all child rows safely (including Task and Meeting to prevent CASCADE deletion)
    for model in (
        Contact, LeadSource, WebsiteAudit, ResearchRun, ResearchFinding, Evidence,
        Activity, LeadNote, Approval, Conversation, Opportunity, AgentRun, Task, Meeting,
    ):
        for row in db.scalars(select(model).where(model.lead_id == drop.id)).all():
            row.lead_id = keep.id

    keep_camps = {cl.campaign_id for cl in db.scalars(select(CampaignLead).where(CampaignLead.lead_id == keep.id)).all()}
    for cl in db.scalars(select(CampaignLead).where(CampaignLead.lead_id == drop.id)).all():
        if cl.campaign_id in keep_camps:
            db.delete(cl)
        else:
            cl.lead_id = keep.id
            keep_camps.add(cl.campaign_id)

    merged_name = drop.business_name
    db.delete(drop)
    db.add(Activity(lead_id=keep.id, activity_type="merged", summary=f"Merged duplicate record '{merged_name}' into this prospect.", actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="lead.merged", resource_type="lead", resource_id=str(keep.id), details={"merged_id": str(payload.merge_id), "merged_name": merged_name}))
    db.commit()
    return success_response({"kept_id": str(keep.id), "merged_id": str(payload.merge_id), "merged_name": merged_name})


@router.get("/leads/export")
def export_leads_csv(
    search: str | None = Query(default=None),
    city: str | None = Query(default=None),
    specialty: str | None = Query(default=None),
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    campaign_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = select(Lead).order_by(Lead.opportunity_score.desc().nulls_last(), Lead.created_at.desc())
    if campaign_id:
        linked_ids = select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign_id)
        stmt = stmt.where(Lead.id.in_(linked_ids))
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Lead.business_name.ilike(term), Lead.city.ilike(term), Lead.website_domain.ilike(term), Lead.email.ilike(term)))
    if city:
        stmt = stmt.where(Lead.city.ilike(f"%{city.strip()}%"))
    if specialty:
        stmt = stmt.where(Lead.specialty == specialty.strip().lower())
    if status:
        stmt = stmt.where(Lead.status == status.strip().lower())
    if direction:
        stmt = stmt.where(Lead.direction == direction.strip().lower())

    rows = db.scalars(stmt.limit(5000)).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "business_name", "specialty", "city", "state", "email", "phone",
        "website_url", "audit_score", "opportunity_score", "status", "source", "direction", "verified",
    ])
    for r in rows:
        writer.writerow([
            _csv_safe(r.business_name), _csv_safe(r.specialty), _csv_safe(r.city), _csv_safe(r.state),
            _csv_safe(r.email), _csv_safe(r.phone), _csv_safe(r.website_url),
            r.audit_score if r.audit_score is not None else "",
            r.opportunity_score if r.opportunity_score is not None else "",
            _csv_safe(r.status), _csv_safe(r.source), _csv_safe(r.direction),
            "yes" if r.verified else "no",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="aka-leads-export.csv"'},
    )


@router.get("/leads/{lead_id}")
def get_lead(lead_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    data = _serialize_lead(lead, include_relations=True, campaigns_map=_load_campaigns_map(db, [lead.id]))
    data["activities"] = [
        {"id": str(a.id), "activity_type": a.activity_type, "summary": a.summary, "actor_name": a.actor_name, "created_at": a.created_at.isoformat()}
        for a in db.scalars(select(Activity).where(Activity.lead_id == lead.id).order_by(Activity.created_at.desc())).all()
    ]
    data["conversations"] = [
        {"id": str(c.id), "subject": c.subject, "status": c.status, "last_reply_category": c.last_reply_category}
        for c in db.scalars(select(Conversation).where(Conversation.lead_id == lead.id)).all()
    ]
    data["research_runs"] = [
        {
            "id": str(r.id),
            "summary": r.summary,
            "digital_presence": r.digital_presence,
            "recommended_service": r.recommended_service,
            "confidence": r.confidence,
            "model_used": r.model_used,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in db.scalars(select(ResearchRun).where(ResearchRun.lead_id == lead.id).order_by(ResearchRun.created_at.desc()).limit(5)).all()
    ]
    data["evidence"] = [
        {
            "id": str(e.id),
            "source_type": e.source_type,
            "source_url": e.source_url,
            "excerpt": e.excerpt,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in db.scalars(select(Evidence).where(Evidence.lead_id == lead.id).order_by(Evidence.created_at.desc()).limit(15)).all()
    ]
    return success_response(data)


@router.patch("/leads/{lead_id}")
def update_lead(lead_id: UUID, payload: LeadUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales"))):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    if payload.status is not None and payload.status != lead.status:
        try:
            cur = LeadStatus(lead.status)
            nxt = LeadStatus(payload.status)
        except ValueError as exc:
            raise AppError("INVALID_STATUS", f"Unknown lead status: {payload.status}", 400) from exc
        if nxt not in ALLOWED_LEAD_TRANSITIONS.get(cur, set()):
            raise AppError("INVALID_TRANSITION", f"Transition {cur.value} -> {nxt.value} is not allowed", 400)
        lead.status = nxt.value

    if payload.business_name is not None:
        lead.business_name = payload.business_name.strip()
        lead.normalized_name = normalize_business_name(lead.business_name)
    if payload.specialty is not None:
        lead.specialty = payload.specialty.lower().replace(" ", "_")
    if payload.city is not None:
        lead.city = payload.city.strip()
    if payload.phone is not None:
        lead.phone = payload.phone.strip()
    if payload.email is not None:
        lead.email = payload.email.strip().lower()
    if payload.website_url is not None:
        lead.website_url = normalize_url(payload.website_url)
        lead.website_domain = extract_domain(lead.website_url)
    if payload.verified is not None:
        lead.verified = payload.verified
    if payload.notes is not None:
        lead.notes = payload.notes
    if payload.priority is not None and payload.priority in {"low", "medium", "high"}:
        lead.priority = payload.priority
    if payload.budget is not None:
        lead.budget = payload.budget.strip()
    if payload.project_type is not None:
        lead.project_type = payload.project_type.strip()
    if "assignee_id" in payload.model_fields_set:
        if payload.assignee_id is None and lead.assignee_id is not None:
            lead.assignee_id = None
            db.add(Activity(
                lead_id=lead.id,
                activity_type="assignment_changed",
                summary="Unassigned lead owner",
                actor_name=user.full_name,
            ))
        elif payload.assignee_id is not None and payload.assignee_id != lead.assignee_id:
            owner = db.get(User, payload.assignee_id)
            if not owner or not owner.is_active:
                raise AppError("INVALID_ASSIGNEE", "Selected assignee does not exist or is inactive", 400)
            lead.assignee_id = payload.assignee_id
            db.add(Activity(
                lead_id=lead.id,
                activity_type="assignment_changed",
                summary=f"Assigned to {owner.full_name}",
                actor_name=user.full_name,
            ))
    if payload.next_follow_up_at is not None:
        raw_dt = payload.next_follow_up_at.strip()
        if raw_dt:
            try:
                parsed_dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                if parsed_dt.tzinfo is None:
                    parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
                lead.next_follow_up_at = parsed_dt
                db.add(Activity(
                    lead_id=lead.id,
                    activity_type="follow_up_created",
                    summary=f"Follow-up scheduled for {parsed_dt.date().isoformat()}",
                    actor_name=user.full_name,
                ))
            except ValueError as exc:
                raise AppError("INVALID_DATE", f"Invalid follow-up date: {raw_dt}", 400) from exc
        else:
            lead.next_follow_up_at = None

    opp_score, breakdown = calculate_opportunity_score(
        specialty=lead.specialty, city=lead.city, website_url=lead.website_url,
        audit_score=lead.audit_score, has_email=bool(lead.email), has_phone=bool(lead.phone), verified=lead.verified,
    )
    lead.opportunity_score = opp_score
    lead.score_breakdown = breakdown
    lead.last_activity_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_email=user.email, action="lead.updated", resource_type="lead", resource_id=str(lead.id)))
    db.commit()
    db.refresh(lead)
    return success_response(_serialize_lead(lead))


@router.post("/leads/import")
async def import_leads_csv(
    file: UploadFile = File(...),
    campaign_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    camp = _ensure_campaign_exists(db, campaign_id)
    if not (file.filename or "").lower().endswith(".csv"):
        raise AppError("INVALID_FILE", "Only CSV files are supported for lead import", 400)
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise AppError("PAYLOAD_TOO_LARGE", "CSV file exceeds 2 MB limit", 413)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError("INVALID_ENCODING", "CSV file must be valid UTF-8", 400) from exc
    reader = csv.DictReader(io.StringIO(text))
    created = 0
    duplicates = 0
    skipped = 0
    assigned = 0
    for idx, row in enumerate(reader):
        if idx >= 1000:
            raise AppError("TOO_MANY_ROWS", "CSV import is capped at 1,000 rows per batch", 400)
        name = (row.get("business_name") or row.get("name") or "").strip()
        if not name:
            skipped += 1
            continue
        url = normalize_url(row.get("website_url") or row.get("website") or "")
        domain = extract_domain(url)
        city = (row.get("city") or "").strip()
        phone = (row.get("phone") or "").strip()
        dup = _find_duplicate_lead(db, name, domain, phone, city)
        if dup:
            duplicates += 1
            if _attach_lead_to_campaign(db, camp, dup):
                assigned += 1
            continue
        spec = (row.get("specialty") or "general").strip().lower().replace(" ", "_")
        email = (row.get("email") or "").strip().lower()
        opp, brk = calculate_opportunity_score(specialty=spec, city=city, website_url=url, has_email=bool(email), has_phone=bool(phone))
        lead = Lead(
            business_name=name,
            normalized_name=normalize_business_name(name),
            business_type=(row.get("business_type") or "business").strip(),
            specialty=spec,
            city=city,
            state=(row.get("state") or "Uttar Pradesh").strip(),
            phone=phone,
            email=email,
            website_url=url,
            website_domain=domain,
            source="manual_csv",
            status=LeadStatus.DISCOVERED.value,
            opportunity_score=opp,
            score_breakdown=brk,
            confidence_score=0.72,
        )
        db.add(lead)
        db.flush()
        if _attach_lead_to_campaign(db, camp, lead):
            assigned += 1
        db.add(LeadSource(lead_id=lead.id, provider="manual_csv", external_id=f"csv-{lead.id}", raw_reference=dict(row)))
        created += 1
    db.add(AuditLog(actor_email=user.email, action="leads.imported", resource_type="lead", details={"created": created, "duplicates": duplicates, "skipped": skipped, "assigned": assigned}))
    db.commit()
    return success_response({"created": created, "duplicates": duplicates, "skipped": skipped, "assigned_to_campaign": assigned})


@router.post("/discovery/search")
async def run_discovery(payload: DiscoverySearchRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales", "operator"))):
    camp = _ensure_campaign_exists(db, payload.campaign_id)
    settings = get_settings()
    if payload.provider == "google_places":
        provider = GooglePlacesProvider(api_key=settings.google_places_api_key)
    elif payload.provider == "exa":
        provider = ExaSearchProvider(api_key=settings.exa_api_key)
    elif payload.provider == "apify":
        provider = ApifyGoogleMapsProvider(
            api_key=settings.apify_api_key,
            actor_id=settings.apify_google_maps_actor,
        )
    elif payload.provider == "duckduckgo":
        provider = DuckDuckGoDiscoveryProvider()
    else:
        provider = OpenStreetMapProvider()

    records = await provider.search(payload.query, payload.location, payload.specialty, payload.limit)
    created = 0
    duplicates = 0
    assigned = 0
    for rec in records:
        url = normalize_url(rec.website_url)
        domain = extract_domain(url)
        dup = _find_duplicate_lead(db, rec.business_name, domain, rec.phone, rec.city)
        if dup:
            duplicates += 1
            if _attach_lead_to_campaign(db, camp, dup):
                assigned += 1
            continue
        opp, brk = calculate_opportunity_score(
            specialty=rec.specialty, city=rec.city, website_url=url, has_email=bool(rec.email), has_phone=bool(rec.phone)
        )
        lead = Lead(
            business_name=clean_brand_name(rec.business_name, url, rec.city),
            normalized_name=normalize_business_name(clean_brand_name(rec.business_name, url, rec.city)),
            business_type=rec.business_type,
            specialty=rec.specialty,
            city=rec.city,
            state=rec.state,
            country=rec.country,
            address=rec.address,
            phone=rec.phone,
            email=rec.email,
            website_url=url,
            website_domain=domain,
            source=rec.provider,
            status=LeadStatus.DISCOVERED.value,
            opportunity_score=opp,
            score_breakdown=brk,
            confidence_score=0.65,
        )
        db.add(lead)
        db.flush()
        if _attach_lead_to_campaign(db, camp, lead):
            assigned += 1
        db.add(LeadSource(
            lead_id=lead.id,
            provider=rec.provider,
            external_id=rec.external_id or f"{rec.provider}-{lead.id}",
            source_url=rec.source_url,
            raw_reference=rec.raw_reference,
        ))
        created += 1

    job = DiscoveryJob(
        provider=payload.provider,
        query=payload.query,
        location=payload.location,
        specialty=payload.specialty,
        limit_count=payload.limit,
        status="completed",
        discovered_count=len(records),
        created_count=created,
        duplicate_count=duplicates,
        campaign_id=payload.campaign_id,
    )
    db.add(job)
    db.add(ProviderUsage(provider_name=payload.provider, operation="search", campaign_id=payload.campaign_id, units_consumed=float(len(records) or 1), estimated_cost=0.0))
    db.add(AuditLog(actor_email=user.email, action="discovery.search", resource_type="discovery_job", details={"query": payload.query, "location": payload.location, "created": created, "assigned": assigned}))
    db.commit()
    db.refresh(job)
    return success_response({
        "id": str(job.id),
        "provider": job.provider,
        "query": job.query,
        "location": job.location,
        "status": job.status,
        "campaign_id": str(job.campaign_id) if job.campaign_id else None,
        "discovered_count": job.discovered_count,
        "created_count": job.created_count,
        "duplicate_count": job.duplicate_count,
        "assigned_to_campaign": assigned,
    })


class NaturalLanguageDiscoveryRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=1000)
    provider: str = "auto"
    company_website_url: str = ""
    limit_per_query: int = Field(default=6, ge=1, le=20)
    campaign_id: UUID | None = None


@router.post("/discovery/nl-search")
def run_nl_discovery(
    payload: NaturalLanguageDiscoveryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner", "sales", "operator")),
):
    """
    Explee-style autonomous prospecting powered by the LangGraph Discovery Orchestrator:
    plain-language prompt -> ICP & queries -> multi-provider fan-out (Exa + Apify + Google Places
    + Overpass) -> automatic DuckDuckGo fallback if sparse -> dedupe/rank -> persist with provenance.
    """
    camp = _ensure_campaign_exists(db, payload.campaign_id)
    orch = run_discovery_orchestrator(
        payload.prompt,
        requested_provider=payload.provider,
        company_website_url=payload.company_website_url,
        limit_per_query=payload.limit_per_query,
        campaign_id=str(payload.campaign_id) if payload.campaign_id else None,
    )
    if orch["research_tokens"] > 0 or orch["research_cost_inr"] > 0:
        db.add(
            ProviderUsage(
                provider_name=orch["research_provider"],
                operation="nl_discovery_plan",
                campaign_id=payload.campaign_id,
                units_consumed=float(orch["research_tokens"]),
                estimated_cost=orch["research_cost_inr"],
                currency="INR",
            )
        )

    total_created = 0
    total_dups = max(0, orch["raw_count"] - len(orch["records"]))
    total_assigned = 0
    for rec in orch["records"]:
        url = normalize_url(rec.get("website_url") or "")
        domain = extract_domain(url)
        dup = _find_duplicate_lead(db, rec["business_name"], domain, rec.get("phone") or "", rec.get("city") or orch["primary_city"])
        if dup:
            total_dups += 1
            if _attach_lead_to_campaign(db, camp, dup):
                total_assigned += 1
            continue
        opp, brk = calculate_opportunity_score(
            specialty=rec.get("specialty") or orch["primary_specialty"],
            city=rec.get("city") or orch["primary_city"],
            website_url=url,
            has_email=bool(rec.get("email")),
            has_phone=bool(rec.get("phone")),
        )
        clean_name = clean_brand_name(rec["business_name"], url, rec.get("city") or orch["primary_city"])
        lead = Lead(
            business_name=clean_name,
            normalized_name=normalize_business_name(clean_name),
            business_type=rec.get("business_type", "business"),
            specialty=rec.get("specialty") or orch["primary_specialty"],
            city=rec.get("city") or orch["primary_city"],
            state=rec.get("state", ""),
            country=rec.get("country", "India"),
            address=rec.get("address", ""),
            phone=rec.get("phone", ""),
            email=rec.get("email", ""),
            website_url=url,
            website_domain=domain,
            source=rec.get("provider", "openstreetmap"),
            status=LeadStatus.DISCOVERED.value,
            opportunity_score=opp,
            score_breakdown=brk,
            confidence_score=0.65,
        )
        db.add(lead)
        db.flush()
        if _attach_lead_to_campaign(db, camp, lead):
            total_assigned += 1
        db.add(LeadSource(
            lead_id=lead.id,
            provider=rec.get("provider", "openstreetmap"),
            external_id=rec.get("external_id") or f"{rec.get('provider', 'auto')}-{lead.id}",
            source_url=rec.get("source_url", ""),
            raw_reference=rec.get("raw_reference") or {},
        ))
        total_created += 1

    providers_label = ",".join(orch["providers_used"]) or payload.provider
    job = DiscoveryJob(
        provider=providers_label[:80],
        query=payload.prompt[:200],
        location=orch["primary_city"],
        specialty=orch["primary_specialty"],
        limit_count=payload.limit_per_query * max(1, len(orch["queries_executed"])),
        status="completed",
        discovered_count=orch["raw_count"],
        created_count=total_created,
        duplicate_count=total_dups,
        campaign_id=payload.campaign_id,
    )
    db.add(job)
    db.add(AuditLog(
        actor_email=user.email,
        action="discovery.nl_search",
        resource_type="discovery_job",
        details={"prompt": payload.prompt[:160], "providers": orch["providers_used"], "created": total_created, "assigned": total_assigned},
    ))
    db.commit()
    db.refresh(job)
    return success_response({
        "job_id": str(job.id),
        "provider": providers_label,
        "providers_used": orch["providers_used"],
        "fallback_triggered": orch["fallback_triggered"],
        "plan": orch["plan"],
        "model": orch["model"],
        "queries_executed": orch["queries_executed"],
        "campaign_id": str(job.campaign_id) if job.campaign_id else None,
        "discovered_count": orch["raw_count"],
        "created_count": total_created,
        "duplicate_count": total_dups,
        "assigned_to_campaign": total_assigned,
    })


@router.get("/discovery/jobs")
def list_discovery_jobs(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    jobs = db.scalars(select(DiscoveryJob).order_by(DiscoveryJob.created_at.desc()).limit(30)).all()
    camp_ids = {j.campaign_id for j in jobs if j.campaign_id}
    camp_names = (
        {c.id: c.name for c in db.scalars(select(Campaign).where(Campaign.id.in_(camp_ids))).all()}
        if camp_ids
        else {}
    )
    return success_response([
        {
            "id": str(j.id), "provider": j.provider, "query": j.query, "location": j.location,
            "specialty": j.specialty, "status": j.status, "discovered_count": j.discovered_count,
            "created_count": j.created_count, "duplicate_count": j.duplicate_count,
            "campaign_id": str(j.campaign_id) if j.campaign_id else None,
            "campaign_name": camp_names.get(j.campaign_id) if j.campaign_id else None,
            "created_at": j.created_at.isoformat(),
        }
        for j in jobs
    ])


@router.get("/discovery/jobs/{job_id}")
def get_discovery_job(job_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    job = db.get(DiscoveryJob, job_id)
    if not job:
        raise NotFoundError("DiscoveryJob", str(job_id))
    return success_response({
        "id": str(job.id), "provider": job.provider, "query": job.query, "location": job.location,
        "status": job.status, "discovered_count": job.discovered_count, "created_count": job.created_count,
        "duplicate_count": job.duplicate_count,
    })


class ContactCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    role_title: str = ""
    email: str = ""
    phone: str = ""
    is_primary: bool = False
    verified: bool = False
    source: str = "manual"


class ContactUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=255)
    role_title: str | None = None
    email: str | None = None
    phone: str | None = None
    is_primary: bool | None = None
    verified: bool | None = None


@router.post("/leads/{lead_id}/contacts", status_code=201)
def create_lead_contact(
    lead_id: UUID,
    payload: ContactCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    if payload.is_primary:
        for existing in db.scalars(select(Contact).where(Contact.lead_id == lead.id, Contact.is_primary.is_(True))).all():
            existing.is_primary = False
    email_clean = payload.email.strip().lower()
    contact = Contact(
        lead_id=lead.id,
        full_name=payload.full_name.strip(),
        role_title=payload.role_title.strip(),
        email=email_clean,
        phone=payload.phone.strip(),
        is_primary=payload.is_primary,
        verified=payload.verified,
        source=payload.source.strip() or "manual",
    )
    db.add(contact)
    if email_clean and not lead.email:
        lead.email = email_clean
    if contact.phone and not lead.phone:
        lead.phone = contact.phone
    lead.last_activity_at = datetime.now(timezone.utc)
    db.add(Activity(lead_id=lead.id, activity_type="contact_added", summary=f"Added contact: {contact.full_name} ({contact.role_title or 'No role'}).", actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="contact.created", resource_type="contact", resource_id=str(lead.id)))
    db.commit()
    db.refresh(contact)
    return success_response({
        "id": str(contact.id), "full_name": contact.full_name, "role_title": contact.role_title,
        "email": contact.email, "phone": contact.phone, "is_primary": contact.is_primary,
        "verified": contact.verified, "source": contact.source,
    })


@router.patch("/leads/{lead_id}/contacts/{contact_id}")
def update_lead_contact(
    lead_id: UUID,
    contact_id: UUID,
    payload: ContactUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    contact = db.scalar(select(Contact).where(Contact.id == contact_id, Contact.lead_id == lead_id))
    if not contact:
        raise NotFoundError("Contact", str(contact_id))
    if payload.is_primary is True:
        for existing in db.scalars(select(Contact).where(Contact.lead_id == lead_id, Contact.is_primary.is_(True))).all():
            existing.is_primary = False
    if payload.full_name is not None:
        contact.full_name = payload.full_name.strip()
    if payload.role_title is not None:
        contact.role_title = payload.role_title.strip()
    if payload.email is not None:
        contact.email = payload.email.strip().lower()
    if payload.phone is not None:
        contact.phone = payload.phone.strip()
    if payload.is_primary is not None:
        contact.is_primary = payload.is_primary
    if payload.verified is not None:
        contact.verified = payload.verified
    db.add(AuditLog(actor_email=user.email, action="contact.updated", resource_type="contact", resource_id=str(contact.id)))
    db.commit()
    db.refresh(contact)
    return success_response({
        "id": str(contact.id), "full_name": contact.full_name, "role_title": contact.role_title,
        "email": contact.email, "phone": contact.phone, "is_primary": contact.is_primary,
        "verified": contact.verified, "source": contact.source,
    })


@router.delete("/leads/{lead_id}/contacts/{contact_id}")
def delete_lead_contact(
    lead_id: UUID,
    contact_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    contact = db.scalar(select(Contact).where(Contact.id == contact_id, Contact.lead_id == lead_id))
    if not contact:
        raise NotFoundError("Contact", str(contact_id))
    db.delete(contact)
    db.add(AuditLog(actor_email=user.email, action="contact.deleted", resource_type="contact", resource_id=str(contact_id)))
    db.commit()
    return success_response({"id": str(contact_id), "deleted": True})


@router.post("/leads/{lead_id}/research")
def run_lead_research(lead_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales", "operator"))):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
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

    latest_audit = db.scalars(
        select(WebsiteAudit).where(WebsiteAudit.lead_id == lead.id).order_by(WebsiteAudit.created_at.desc())
    ).first()
    audit_findings_data: list[dict[str, Any]] = []
    if latest_audit:
        for f in db.scalars(select(AuditFinding).where(AuditFinding.audit_id == latest_audit.id)).all():
            audit_findings_data.append({
                "category": f.category,
                "severity": f.severity,
                "title": f.title,
                "description": f.description,
                "page_url": f.page_url,
                "evidence": f.evidence or {},
            })

    from ai.services.company_profile import load_company_profile

    deep = run_deep_research(
        gateway=gw,
        business_name=lead.business_name,
        specialty=lead.specialty,
        city=lead.city,
        state=lead.state,
        website_url=lead.website_url,
        email=lead.email,
        phone=lead.phone,
        audit_score=latest_audit.overall_score if latest_audit and latest_audit.status == "completed" else lead.audit_score,
        category_scores=latest_audit.category_scores if latest_audit else {},
        audit_meta=latest_audit.page_metadata if latest_audit else {},
        recommended_service=(latest_audit.recommended_service if latest_audit else "") or "Website & Custom Software Development",
        findings=audit_findings_data,
        fetch_web_signals=settings.search_enable_ddgs,
        company_profile=load_company_profile(db),
    )
    report = deep["report"]

    db.add(ProviderUsage(
        provider_name=deep["provider"],
        operation="deep_research",
        units_consumed=float(deep["total_tokens"]),
        estimated_cost=deep["estimated_cost_inr"],
        currency="INR",
    ))
    opp_score, breakdown = calculate_opportunity_score(
        specialty=lead.specialty, city=lead.city, website_url=lead.website_url,
        audit_score=lead.audit_score, has_email=bool(lead.email), has_phone=bool(lead.phone), verified=lead.verified,
    )
    lead.opportunity_score = opp_score
    lead.score_breakdown = breakdown

    rr = ResearchRun(
        lead_id=lead.id,
        status="completed",
        summary=report["executive_summary"],
        digital_presence=deep["digital_presence"],
        recommended_service=deep["recommended_service"],
        confidence=0.88 if (lead.verified and latest_audit) else 0.78 if latest_audit else 0.68,
        model_used=deep["model"],
    )
    db.add(rr)

    # Save structured, categorized research findings (observed vs interpretation vs hypothesis)
    db.add(ResearchFinding(
        lead_id=lead.id, category="executive_summary", finding=report["executive_summary"],
        fact_type="interpretation", confidence=rr.confidence, generated_by=deep["model"], verified=False,
    ))
    db.add(ResearchFinding(
        lead_id=lead.id, category="digital_presence", finding=report["digital_presence_assessment"],
        fact_type="observed" if latest_audit else "interpretation", confidence=rr.confidence, generated_by=deep["model"], verified=False,
    ))
    for pp in report.get("pain_points") or []:
        db.add(ResearchFinding(
            lead_id=lead.id, category="pain_point", finding=pp,
            fact_type="observed" if latest_audit else "hypothesis", confidence=0.86 if latest_audit else 0.65,
            generated_by=deep["model"], verified=False,
        ))
    for sol in report.get("recommended_solutions") or []:
        db.add(ResearchFinding(
            lead_id=lead.id, category="recommended_solution", finding=sol,
            fact_type="interpretation", confidence=0.82, generated_by=deep["model"], verified=False,
        ))
    for pitch in report.get("pitch_angles") or []:
        db.add(ResearchFinding(
            lead_id=lead.id, category="pitch_angle", finding=pitch,
            fact_type="interpretation", confidence=0.78, generated_by=deep["model"], verified=False,
        ))

    # Persist real public web signal URLs as Evidence
    for sig in (deep.get("web_signals") or [])[:5]:
        db.add(Evidence(
            lead_id=lead.id,
            source_type="web_search",
            source_url=sig.get("url", "")[:500],
            excerpt=f"{sig.get('title', '')}: {sig.get('snippet', '')}"[:1200],
        ))

    # Surface publicly listed contact email in Contacts (unverified) if not already linked
    candidate_emails = list(((latest_audit.page_metadata or {}).get("extracted_emails") if latest_audit else None) or [])
    if lead.email and lead.email not in candidate_emails:
        candidate_emails.insert(0, lead.email)
    existing_contact_emails = {
        c.email.lower().strip()
        for c in db.scalars(select(Contact).where(Contact.lead_id == lead.id)).all()
        if c.email
    }
    contacts_added = 0
    for em in candidate_emails[:2]:
        em_l = em.lower().strip()
        if em_l and em_l not in existing_contact_emails:
            db.add(Contact(
                lead_id=lead.id,
                full_name=f"{lead.business_name} Enquiry Desk",
                role_title="Public / General Contact",
                email=em_l,
                phone=lead.phone or "",
                is_primary=(len(existing_contact_emails) == 0 and contacts_added == 0),
                verified=False,
                source="website_audit" if latest_audit else "lead_record",
            ))
            existing_contact_emails.add(em_l)
            contacts_added += 1

    # Also add explicitly extracted named decision-makers from website audit HTML (unverified)
    dm_hints = ((latest_audit.page_metadata or {}).get("decision_maker_hints") if latest_audit else None) or []
    existing_contact_names = {
        c.full_name.lower().strip()
        for c in db.scalars(select(Contact).where(Contact.lead_id == lead.id)).all()
    }
    for hint in dm_hints[:3]:
        nm = str(hint.get("full_name") or "").strip()
        if nm and nm.lower() not in existing_contact_names:
            db.add(Contact(
                lead_id=lead.id,
                full_name=nm,
                role_title=str(hint.get("role_title") or "Publicly Listed Leader"),
                email="",
                phone="",
                is_primary=False,
                verified=False,
                source="website_audit",
            ))
            existing_contact_names.add(nm.lower())
            contacts_added += 1

    arun = AgentRun(
        workflow_name="lead_intelligence_deep_research",
        lead_id=lead.id,
        status="completed",
        current_node="completed",
        model_used=deep["model"],
        total_tokens=deep["total_tokens"],
        estimated_cost_inr=deep["estimated_cost_inr"],
        output_summary={
            "opportunity_score": opp_score,
            "pain_points": len(report.get("pain_points") or []),
            "web_signals": len(deep.get("web_signals") or []),
            "contacts_added": contacts_added,
        },
        completed_at=datetime.now(timezone.utc),
    )
    db.add(arun)
    db.flush()
    db.add(AgentStep(run_id=arun.id, node_name="gather_audit_and_web_signals", status="completed", execution_time_ms=120, token_usage={"web_signals": len(deep.get("web_signals") or [])}, output_summary={"ok": True}))
    db.add(AgentStep(run_id=arun.id, node_name="synthesize_deep_dossier", status="completed", execution_time_ms=240, token_usage={"total": deep["total_tokens"]}, output_summary={"model": deep["model"], "fallback": deep["fallback_used"]}))
    db.add(Activity(lead_id=lead.id, activity_type="research", summary=f"Generated detailed research dossier (score {opp_score}, {len(report.get('pain_points') or [])} pain points, {len(deep.get('web_signals') or [])} web signals).", actor_name=user.full_name))
    db.commit()
    return success_response({
        "lead_id": str(lead.id),
        "summary": rr.summary,
        "report": report,
        "digital_presence": deep["digital_presence"],
        "contacts_added": contacts_added,
        "opportunity_score": opp_score,
        "breakdown": breakdown,
    })


class PipelineRunRequest(BaseModel):
    campaign_id: UUID | None = None
    skip_live_crawl: bool = False


@router.post("/leads/{lead_id}/run-pipeline")
async def trigger_prospect_pipeline(
    lead_id: UUID,
    payload: PipelineRunRequest | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    if not db.get(Lead, lead_id):
        raise NotFoundError("Lead", str(lead_id))
    result = await run_prospect_pipeline(
        db,
        lead_id=lead_id,
        campaign_id=payload.campaign_id if payload else None,
        actor_name=user.full_name,
        skip_live_crawl=payload.skip_live_crawl if payload else False,
    )
    db.add(AuditLog(
        actor_email=user.email,
        action="pipeline.executed",
        resource_type="lead",
        resource_id=str(lead_id),
        details={"run_id": result.get("run_id"), "status": result.get("status")},
    ))
    db.commit()
    return success_response(result)


@router.get("/leads/{lead_id}/notes")
def list_lead_notes(lead_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    if not db.get(Lead, lead_id):
        raise NotFoundError("Lead", str(lead_id))
    rows = db.scalars(select(LeadNote).where(LeadNote.lead_id == lead_id).order_by(LeadNote.created_at.desc())).all()
    return success_response([
        {"id": str(n.id), "author_name": n.author_name, "body": n.body, "created_at": n.created_at.isoformat()}
        for n in rows
    ])


@router.post("/leads/{lead_id}/notes", status_code=201)
def add_lead_note(lead_id: UUID, payload: LeadNoteCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales"))):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    note = LeadNote(lead_id=lead.id, author_name=user.full_name, body=payload.body.strip())
    db.add(note)
    lead.last_activity_at = datetime.now(timezone.utc)
    db.add(Activity(lead_id=lead.id, activity_type="note_added", summary=payload.body.strip()[:140], actor_name=user.full_name))
    db.commit()
    db.refresh(note)
    return success_response({"id": str(note.id), "author_name": note.author_name, "body": note.body, "created_at": note.created_at.isoformat()})


@router.put("/leads/{lead_id}/tags")
def set_lead_tags(lead_id: UUID, payload: LeadTagsUpdate, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "owner", "sales"))):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    cleaned = []
    seen = set()
    for raw in payload.tags:
        name = raw.strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            cleaned.append(name)
    tag_objs: list[LeadTag] = []
    for name in cleaned:
        t = db.scalar(select(LeadTag).where(LeadTag.name == name))
        if not t:
            t = LeadTag(name=name)
            db.add(t)
            db.flush()
        tag_objs.append(t)
    lead.tags = tag_objs
    db.commit()
    return success_response({"lead_id": str(lead.id), "tags": [t.name for t in lead.tags]})


@router.get("/leads/{lead_id}/research")
def get_lead_research(lead_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    runs = db.scalars(select(ResearchRun).where(ResearchRun.lead_id == lead_id).order_by(ResearchRun.created_at.desc())).all()
    findings = db.scalars(select(ResearchFinding).where(ResearchFinding.lead_id == lead_id).order_by(ResearchFinding.created_at.desc())).all()
    return success_response({
        "runs": [
            {"id": str(r.id), "summary": r.summary, "digital_presence": r.digital_presence, "recommended_service": r.recommended_service, "confidence": r.confidence, "model_used": r.model_used, "created_at": r.created_at.isoformat()}
            for r in runs
        ],
        "findings": [
            {"id": str(f.id), "category": f.category, "finding": f.finding, "fact_type": f.fact_type, "confidence": f.confidence, "verified": f.verified, "generated_by": f.generated_by}
            for f in findings
        ],
    })
