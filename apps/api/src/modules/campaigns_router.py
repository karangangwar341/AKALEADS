from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.enums import CampaignStatus
from core.exceptions import NotFoundError
from core.responses import success_response
from database.models import Approval, AuditLog, Campaign, CampaignLead, Conversation, Lead, User
from database.session import get_db
from dependencies import get_current_user, require_roles

router = APIRouter(tags=["campaigns"])


class CampaignCreate(BaseModel):
    name: str = Field(min_length=3, max_length=255)
    description: str = ""
    target_industry: str = "healthcare"
    target_cities: list[str] = Field(default_factory=lambda: ["Lucknow"])
    specialties: list[str] = Field(default_factory=lambda: ["dermatology"])
    service_offering: str = "Doctor & Clinic Website Development"
    qualification_criteria: dict = Field(default_factory=lambda: {"min_opportunity_score": 65})
    daily_limit: int = Field(default=15, ge=1, le=200)
    budget_inr: float = Field(default=5000.0, ge=0)


class CampaignUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    daily_limit: int | None = None
    budget_inr: float | None = None
    service_offering: str | None = None


def _serialize_campaign(c: Campaign, db: Session) -> dict:
    lead_count = db.scalar(select(func.count(CampaignLead.id)).where(CampaignLead.campaign_id == c.id)) or 0
    pending_approvals = db.scalar(select(func.count(Approval.id)).where(Approval.campaign_id == c.id, Approval.status == "pending")) or 0
    return {
        "id": str(c.id),
        "name": c.name,
        "description": c.description,
        "target_industry": c.target_industry,
        "target_cities": c.target_cities,
        "specialties": c.specialties,
        "service_offering": c.service_offering,
        "qualification_criteria": c.qualification_criteria,
        "daily_limit": c.daily_limit,
        "budget_inr": c.budget_inr,
        "spent_inr": c.spent_inr,
        "require_approval": c.require_approval,
        "status": c.status,
        "version": c.version,
        "lead_count": lead_count,
        "pending_approvals": pending_approvals,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.get("/campaigns")
def list_campaigns(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    campaigns = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    return success_response([_serialize_campaign(c, db) for c in campaigns])


@router.post("/campaigns", status_code=201)
def create_campaign(payload: CampaignCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    # Spec rule: Always save new campaign as draft first (never auto-launch)
    camp = Campaign(
        name=payload.name.strip(),
        description=payload.description.strip(),
        target_industry=payload.target_industry,
        target_cities=payload.target_cities,
        specialties=payload.specialties,
        service_offering=payload.service_offering,
        qualification_criteria=payload.qualification_criteria,
        daily_limit=payload.daily_limit,
        budget_inr=payload.budget_inr,
        require_approval=True,
        status=CampaignStatus.DRAFT.value,
    )
    db.add(camp)
    db.add(AuditLog(actor_email=user.email, action="campaign.created", resource_type="campaign", details={"name": camp.name}))
    db.commit()
    db.refresh(camp)
    return success_response(_serialize_campaign(camp, db))


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    return success_response(_serialize_campaign(camp, db))


@router.patch("/campaigns/{campaign_id}")
def update_campaign(campaign_id: UUID, payload: CampaignUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    if payload.name is not None:
        camp.name = payload.name.strip()
    if payload.description is not None:
        camp.description = payload.description.strip()
    if payload.daily_limit is not None:
        camp.daily_limit = payload.daily_limit
    if payload.budget_inr is not None:
        camp.budget_inr = payload.budget_inr
    if payload.service_offering is not None:
        camp.service_offering = payload.service_offering
    camp.version += 1
    db.add(AuditLog(actor_email=user.email, action="campaign.updated", resource_type="campaign", resource_id=str(camp.id)))
    db.commit()
    db.refresh(camp)
    return success_response(_serialize_campaign(camp, db))


@router.post("/campaigns/{campaign_id}/start")
def start_campaign(campaign_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    # Idempotent start
    if camp.status != CampaignStatus.ACTIVE.value:
        camp.status = CampaignStatus.ACTIVE.value
        db.add(AuditLog(actor_email=user.email, action="campaign.started", resource_type="campaign", resource_id=str(camp.id)))
        db.commit()
        db.refresh(camp)
    return success_response(_serialize_campaign(camp, db))


@router.post("/campaigns/{campaign_id}/pause")
def pause_campaign(campaign_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    camp.status = CampaignStatus.PAUSED.value
    db.add(AuditLog(actor_email=user.email, action="campaign.paused", resource_type="campaign", resource_id=str(camp.id)))
    db.commit()
    db.refresh(camp)
    return success_response(_serialize_campaign(camp, db))


@router.post("/campaigns/{campaign_id}/resume")
def resume_campaign(campaign_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    camp.status = CampaignStatus.ACTIVE.value
    db.add(AuditLog(actor_email=user.email, action="campaign.resumed", resource_type="campaign", resource_id=str(camp.id)))
    db.commit()
    db.refresh(camp)
    return success_response(_serialize_campaign(camp, db))


@router.get("/campaigns/{campaign_id}/analytics")
def campaign_analytics(campaign_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    lead_ids = [cl.lead_id for cl in db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all()]
    replies = db.scalar(select(func.count(Conversation.id)).where(Conversation.campaign_id == camp.id)) or 0
    return success_response({
        "campaign_id": str(camp.id),
        "leads_assigned": len(lead_ids),
        "replies": replies,
        "budget_inr": camp.budget_inr,
        "spent_inr": camp.spent_inr,
        "utilization_pct": round((camp.spent_inr / camp.budget_inr * 100), 1) if camp.budget_inr > 0 else 0.0,
    })


@router.get("/campaigns/{campaign_id}/leads")
def list_campaign_leads(campaign_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    rows = db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all()
    items = []
    for cl in rows:
        lead = db.get(Lead, cl.lead_id)
        if lead:
            items.append({
                "id": str(lead.id),
                "business_name": lead.business_name,
                "city": lead.city,
                "specialty": lead.specialty,
                "opportunity_score": lead.opportunity_score,
                "status": lead.status,
                "stage": cl.stage,
            })
    return success_response(items)


@router.post("/campaigns/{campaign_id}/assign-leads")
def auto_assign_matching_leads(campaign_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "sales"))):
    """Deterministically assign qualified, non-suppressed leads matching campaign targeting rules."""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))

    cities = {c.lower().strip() for c in (camp.target_cities or []) if c}
    specs = {s.lower().strip().replace(" ", "_") for s in (camp.specialties or []) if s}
    criteria = camp.qualification_criteria or {}
    min_score = float(criteria.get("min_opportunity_score", 0))
    require_verified = bool(criteria.get("require_verified_contact", False))

    existing_ids = {
        cl.lead_id for cl in db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all()
    }
    excluded_statuses = {"suppressed", "duplicate", "invalid", "archived"}

    assigned = 0
    skipped = 0
    all_leads = db.scalars(select(Lead)).all()
    for lead in all_leads:
        if lead.id in existing_ids:
            skipped += 1
            continue
        if lead.status in excluded_statuses:
            skipped += 1
            continue
        if cities and lead.city.lower().strip() not in cities:
            continue
        if specs and lead.specialty.lower().strip().replace(" ", "_") not in specs:
            continue
        if (lead.opportunity_score or 0) < min_score:
            continue
        if require_verified and not lead.verified:
            continue
        db.add(CampaignLead(campaign_id=camp.id, lead_id=lead.id, stage=lead.status))
        assigned += 1

    db.add(AuditLog(
        actor_email=user.email,
        action="campaign.leads_assigned",
        resource_type="campaign",
        resource_id=str(camp.id),
        details={"assigned": assigned, "skipped": skipped},
    ))
    db.commit()
    return success_response({"campaign_id": str(camp.id), "assigned": assigned, "skipped": skipped})
