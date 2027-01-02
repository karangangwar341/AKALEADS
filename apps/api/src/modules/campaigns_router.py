from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import get_settings
from core.enums import CampaignStatus
from core.exceptions import NotFoundError
from core.responses import success_response
from database.models import Approval, AuditLog, Campaign, CampaignLead, Conversation, Lead, ProviderAccount, User
from database.session import SessionLocal, get_db
from dependencies import get_current_user, require_roles
from fastapi import BackgroundTasks

router = APIRouter(tags=["campaigns"])


class CampaignCreate(BaseModel):
    name: str = Field(min_length=3, max_length=255)
    description: str = ""
    target_industry: str = "general"
    target_cities: list[str] = Field(default_factory=lambda: ["Lucknow"])
    specialties: list[str] = Field(default_factory=lambda: ["general"])
    service_offering: str = "Website & Custom Software Development"
    qualification_criteria: dict = Field(default_factory=lambda: {"min_opportunity_score": 60})
    daily_limit: int | None = Field(default=None, ge=1, le=500)
    budget_inr: float = Field(default=0.0, ge=0)


class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = None
    target_industry: str | None = None
    target_cities: list[str] | None = None
    specialties: list[str] | None = None
    qualification_criteria: dict | None = None
    daily_limit: int | None = Field(default=None, ge=1, le=500)
    budget_inr: float | None = Field(default=None, ge=0)
    service_offering: str | None = None


class CampaignLeadAssignRequest(BaseModel):
    lead_ids: list[UUID] = Field(min_length=1, max_length=100)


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


def _sanitize_qualification_criteria(criteria: dict | None) -> dict:
    """Validate URLs inside reference_links so only safe http(s) links are stored for campaign citations."""
    out = dict(criteria or {})
    if "messaging_prompt" in out:
        out["messaging_prompt"] = str(out.get("messaging_prompt") or "").strip()[:1200]
    if "reference_links" in out:
        raw_links = out.get("reference_links") or []
        if isinstance(raw_links, str):
            raw_links = [line.strip() for line in raw_links.splitlines() if line.strip()]
        clean_links: list[str] = []
        for item in raw_links[:10]:
            u = str(item or "").strip()[:500]
            if u.lower().startswith(("http://", "https://")) and u not in clean_links:
                clean_links.append(u)
        out["reference_links"] = clean_links
    return out


@router.post("/campaigns", status_code=201)
def create_campaign(payload: CampaignCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    # Spec rule: Always save new campaign as draft first (never auto-launch)
    default_limit = 15
    if payload.daily_limit is None:
        ws_row = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == "workspace_config"))
        default_limit = int(((ws_row.config_summary or {}) if ws_row else {}).get("default_daily_limit", 15))
    camp = Campaign(
        name=payload.name.strip(),
        description=payload.description.strip(),
        target_industry=payload.target_industry,
        target_cities=payload.target_cities,
        specialties=payload.specialties,
        service_offering=payload.service_offering,
        qualification_criteria=_sanitize_qualification_criteria(payload.qualification_criteria),
        daily_limit=payload.daily_limit if payload.daily_limit is not None else default_limit,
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
def update_campaign(
    campaign_id: UUID,
    payload: CampaignUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    if payload.name is not None:
        camp.name = payload.name.strip()
    if payload.description is not None:
        camp.description = payload.description.strip()
    if payload.target_industry is not None:
        camp.target_industry = payload.target_industry.strip().lower().replace(" ", "_") or "general"
    if payload.target_cities is not None:
        camp.target_cities = [c.strip() for c in payload.target_cities if c.strip()]
    if payload.specialties is not None:
        camp.specialties = [s.strip().lower().replace(" ", "_") for s in payload.specialties if s.strip()]
    if payload.daily_limit is not None:
        camp.daily_limit = payload.daily_limit
    if payload.qualification_criteria is not None:
        merged = dict(camp.qualification_criteria or {})
        merged.update(_sanitize_qualification_criteria(payload.qualification_criteria))
        camp.qualification_criteria = merged
    if payload.budget_inr is not None:
        camp.budget_inr = payload.budget_inr
    if payload.service_offering is not None:
        camp.service_offering = payload.service_offering.strip()
    camp.version += 1
    db.add(AuditLog(actor_email=user.email, action="campaign.updated", resource_type="campaign", resource_id=str(camp.id)))
    db.commit()
    db.refresh(camp)
    return success_response(_serialize_campaign(camp, db))


def _dispatch_campaign_batch_bg(campaign_id: UUID, max_leads: int | None = None) -> None:
    from workers.tasks import run_campaign_batch

    with SessionLocal() as bg_db:
        run_campaign_batch(bg_db, campaign_id, max_leads=max_leads)


@router.post("/campaigns/{campaign_id}/start")
def start_campaign(
    campaign_id: UUID,
    background_tasks: BackgroundTasks,
    auto_run: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    # Idempotent start
    newly_started = camp.status != CampaignStatus.ACTIVE.value
    if newly_started:
        camp.status = CampaignStatus.ACTIVE.value
        db.add(AuditLog(actor_email=user.email, action="campaign.started", resource_type="campaign", resource_id=str(camp.id)))
        db.commit()
        db.refresh(camp)
    dispatched = False
    settings = get_settings()
    if newly_started and auto_run:
        if settings.celery_broker_url:
            try:
                from workers.tasks import run_campaign_batch_task

                run_campaign_batch_task.delay(str(camp.id))
                dispatched = True
            except Exception:
                background_tasks.add_task(_dispatch_campaign_batch_bg, camp.id, None)
                dispatched = True
        else:
            background_tasks.add_task(_dispatch_campaign_batch_bg, camp.id, None)
            dispatched = True
    data = _serialize_campaign(camp, db)
    data["batch_dispatched"] = dispatched
    return success_response(data)


@router.post("/campaigns/{campaign_id}/run-batch")
def run_campaign_batch_endpoint(
    campaign_id: UUID,
    max_leads: int = 5,
    skip_live_crawl: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    """Run the prospect intelligence pipeline for eligible leads in an active campaign within daily_limit."""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    capped = max(1, min(int(max_leads), 50))
    from workers.tasks import run_campaign_batch

    summary = run_campaign_batch(db, camp.id, max_leads=capped, skip_live_crawl=skip_live_crawl)
    db.add(AuditLog(
        actor_email=user.email,
        action="campaign.batch_executed",
        resource_type="campaign",
        resource_id=str(camp.id),
        details={"processed": summary["processed"], "skipped": summary["skipped"], "status": summary["status"]},
    ))
    db.commit()
    return success_response(summary)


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


@router.post("/campaigns/{campaign_id}/leads")
def assign_specific_leads(
    campaign_id: UUID,
    payload: CampaignLeadAssignRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    """Explicitly assign selected prospect IDs to a campaign."""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    existing_ids = {
        cl.lead_id for cl in db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all()
    }
    assigned = 0
    skipped = 0
    for lid in payload.lead_ids:
        if lid in existing_ids:
            skipped += 1
            continue
        lead = db.get(Lead, lid)
        if not lead or lead.status in {"suppressed", "duplicate", "invalid"}:
            skipped += 1
            continue
        db.add(CampaignLead(campaign_id=camp.id, lead_id=lead.id, stage=lead.status))
        existing_ids.add(lead.id)
        assigned += 1
    db.add(AuditLog(
        actor_email=user.email,
        action="campaign.leads_assigned_manual",
        resource_type="campaign",
        resource_id=str(camp.id),
        details={"assigned": assigned, "skipped": skipped},
    ))
    db.commit()
    return success_response({"campaign_id": str(camp.id), "assigned": assigned, "skipped": skipped})


@router.delete("/campaigns/{campaign_id}/leads/{lead_id}")
def unassign_lead_from_campaign(
    campaign_id: UUID,
    lead_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    link = db.scalar(
        select(CampaignLead).where(
            CampaignLead.campaign_id == campaign_id,
            CampaignLead.lead_id == lead_id,
        )
    )
    if not link:
        raise NotFoundError("CampaignLead", f"{campaign_id}:{lead_id}")
    db.delete(link)
    db.add(AuditLog(
        actor_email=user.email,
        action="campaign.lead_unassigned",
        resource_type="campaign",
        resource_id=str(campaign_id),
        details={"lead_id": str(lead_id)},
    ))
    db.commit()
    return success_response({"campaign_id": str(campaign_id), "lead_id": str(lead_id), "removed": True})


@router.post("/campaigns/{campaign_id}/discover-and-run")
def discover_and_run_campaign(
    campaign_id: UUID,
    max_discovery: int = 6,
    max_leads: int = 5,
    skip_live_crawl: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "sales")),
):
    """Discover new matching prospects for this campaign, assign them, and run a bounded pipeline batch."""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))
    from workers.tasks import discover_for_campaign, run_campaign_batch

    disc_summary = discover_for_campaign(
        db,
        camp.id,
        max_discovery=max(1, min(int(max_discovery), 15)),
    )
    batch_summary = (
        run_campaign_batch(db, camp.id, max_leads=max(1, min(int(max_leads), 20)), skip_live_crawl=skip_live_crawl)
        if camp.status == CampaignStatus.ACTIVE.value
        else {"status": f"ignored_{camp.status}", "processed": 0, "skipped": 0, "remaining_quota": camp.daily_limit}
    )
    db.add(AuditLog(
        actor_email=user.email,
        action="campaign.discover_and_run",
        resource_type="campaign",
        resource_id=str(camp.id),
        details={"discovered_added": disc_summary["discovered_added"], "assigned": disc_summary["assigned_to_campaign"], "processed": batch_summary["processed"]},
    ))
    db.commit()
    return success_response({
        "campaign_id": str(camp.id),
        "discovery": disc_summary,
        "batch": batch_summary,
    })


@router.post("/campaigns/{campaign_id}/assign-leads")
def auto_assign_matching_leads(campaign_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "sales"))):
    """Deterministically assign qualified, non-suppressed leads matching campaign targeting rules."""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise NotFoundError("Campaign", str(campaign_id))

    cities = {c.lower().strip() for c in (camp.target_cities or []) if c}
    specs = {s.lower().strip().replace(" ", "_") for s in (camp.specialties or []) if s and s.lower().strip() != "general"}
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
        lead_spec = (lead.specialty or "").lower().strip().replace(" ", "_")
        if specs and not any(s == lead_spec or s in lead_spec or lead_spec in s for s in specs):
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
