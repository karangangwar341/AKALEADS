from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.enums import LeadStatus, OpportunityStage
from core.exceptions import AppError, NotFoundError
from core.responses import success_response
from database.models import Activity, AuditLog, Lead, Meeting, Opportunity, Task, User
from database.session import get_db
from dependencies import get_current_user, require_roles

router = APIRouter(tags=["crm"])
_VALID_OPP_STAGES = {s.value for s in OpportunityStage}
_VALID_TASK_STATUSES = {"open", "in_progress", "done", "cancelled"}


def _validate_http_url(url: str) -> str:
    cleaned = (url or "").strip()
    if cleaned and not cleaned.lower().startswith(("http://", "https://")):
        raise AppError("INVALID_URL", "Meeting link must start with http:// or https://", 400)
    return cleaned


class OpportunityCreate(BaseModel):
    lead_id: UUID
    title: str = Field(min_length=3)
    stage: str = OpportunityStage.DISCOVERY.value
    estimated_value_inr: float = 0.0
    service_offering: str = "Business Website & Web Application Development"
    expected_close_date: str | None = None
    notes: str = ""


class OpportunityUpdate(BaseModel):
    stage: str | None = None
    estimated_value_inr: float | None = None
    won_lost_reason: str | None = None
    notes: str | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=2)
    lead_id: UUID | None = None
    opportunity_id: UUID | None = None
    due_date: str | None = None


class TaskUpdate(BaseModel):
    status: str


class MeetingCreate(BaseModel):
    lead_id: UUID
    opportunity_id: UUID | None = None
    title: str = Field(min_length=3)
    scheduled_at: str
    timezone: str = "Asia/Kolkata"
    meeting_link: str = ""


@router.get("/opportunities")
def list_opportunities(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    opps = db.scalars(select(Opportunity).order_by(Opportunity.created_at.desc())).all()
    items = []
    for o in opps:
        lead = db.get(Lead, o.lead_id)
        items.append({
            "id": str(o.id),
            "lead_id": str(o.lead_id),
            "business_name": lead.business_name if lead else "Unknown",
            "city": lead.city if lead else "",
            "title": o.title,
            "stage": o.stage,
            "estimated_value_inr": o.estimated_value_inr,
            "service_offering": o.service_offering,
            "owner_name": o.owner_name,
            "expected_close_date": o.expected_close_date,
            "won_lost_reason": o.won_lost_reason,
            "notes": o.notes,
        })
    return success_response(items)


@router.post("/opportunities", status_code=201)
def create_opportunity(payload: OpportunityCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales"))):
    lead = db.get(Lead, payload.lead_id)
    if not lead:
        raise NotFoundError("Lead", str(payload.lead_id))
    stage = payload.stage.strip().lower()
    if stage not in _VALID_OPP_STAGES:
        raise AppError("INVALID_STAGE", f"Stage must be one of: {', '.join(sorted(_VALID_OPP_STAGES))}", 400)
    opp = Opportunity(
        lead_id=lead.id,
        title=payload.title.strip(),
        stage=stage,
        estimated_value_inr=payload.estimated_value_inr,
        service_offering=payload.service_offering,
        owner_name=user.full_name,
        expected_close_date=payload.expected_close_date,
        notes=payload.notes,
    )
    db.add(opp)
    lead.status = LeadStatus.OPPORTUNITY.value
    db.add(Activity(lead_id=lead.id, activity_type="opportunity_created", summary=f"Opportunity created: {opp.title}", actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="opportunity.created", resource_type="opportunity", details={"title": opp.title}))
    db.commit()
    db.refresh(opp)
    return success_response({"id": str(opp.id), "title": opp.title, "stage": opp.stage, "estimated_value_inr": opp.estimated_value_inr})


@router.patch("/opportunities/{opportunity_id}")
def update_opportunity(opportunity_id: UUID, payload: OpportunityUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales"))):
    opp = db.get(Opportunity, opportunity_id)
    if not opp:
        raise NotFoundError("Opportunity", str(opportunity_id))
    if payload.stage is not None:
        stage = payload.stage.strip().lower()
        if stage not in _VALID_OPP_STAGES:
            raise AppError("INVALID_STAGE", f"Stage must be one of: {', '.join(sorted(_VALID_OPP_STAGES))}", 400)
        opp.stage = stage
        lead = db.get(Lead, opp.lead_id)
        if lead and stage in {OpportunityStage.WON.value, OpportunityStage.LOST.value}:
            lead.status = stage
    if payload.estimated_value_inr is not None:
        opp.estimated_value_inr = payload.estimated_value_inr
    if payload.won_lost_reason is not None:
        opp.won_lost_reason = payload.won_lost_reason
    if payload.notes is not None:
        opp.notes = payload.notes
    db.add(AuditLog(actor_email=user.email, action="opportunity.updated", resource_type="opportunity", resource_id=str(opp.id)))
    db.commit()
    return success_response({"id": str(opp.id), "stage": opp.stage, "estimated_value_inr": opp.estimated_value_inr})


@router.get("/activities")
def list_activities(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    acts = db.scalars(select(Activity).order_by(Activity.created_at.desc()).limit(50)).all()
    return success_response([
        {"id": str(a.id), "lead_id": str(a.lead_id) if a.lead_id else None, "activity_type": a.activity_type, "summary": a.summary, "actor_name": a.actor_name, "created_at": a.created_at.isoformat()}
        for a in acts
    ])


@router.get("/tasks")
def list_tasks(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    tasks = db.scalars(select(Task).order_by(Task.created_at.desc())).all()
    return success_response([
        {"id": str(t.id), "lead_id": str(t.lead_id) if t.lead_id else None, "title": t.title, "due_date": t.due_date, "status": t.status, "assignee_name": t.assignee_name}
        for t in tasks
    ])


@router.post("/tasks", status_code=201)
def create_task(payload: TaskCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales"))):
    task = Task(title=payload.title.strip(), lead_id=payload.lead_id, opportunity_id=payload.opportunity_id, due_date=payload.due_date, assignee_name=user.full_name)
    db.add(task)
    db.commit()
    db.refresh(task)
    return success_response({"id": str(task.id), "title": task.title, "status": task.status, "due_date": task.due_date})


@router.patch("/tasks/{task_id}")
def update_task(task_id: UUID, payload: TaskUpdate, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "owner", "sales"))):
    task = db.get(Task, task_id)
    if not task:
        raise NotFoundError("Task", str(task_id))
    status = payload.status.strip().lower()
    if status not in _VALID_TASK_STATUSES:
        raise AppError("INVALID_STATUS", f"Task status must be one of: {', '.join(sorted(_VALID_TASK_STATUSES))}", 400)
    task.status = status
    db.commit()
    return success_response({"id": str(task.id), "status": task.status})


@router.get("/meetings")
def list_meetings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    meetings = db.scalars(select(Meeting).order_by(Meeting.created_at.desc()).limit(200)).all()
    items = []
    for m in meetings:
        lead = db.get(Lead, m.lead_id)
        items.append({
            "id": str(m.id),
            "lead_id": str(m.lead_id),
            "business_name": lead.business_name if lead else "Unknown",
            "title": m.title,
            "scheduled_at": m.scheduled_at,
            "timezone": m.timezone,
            "status": m.status,
            "meeting_link": m.meeting_link,
        })
    return success_response(items)


@router.post("/meetings", status_code=201)
def create_meeting(payload: MeetingCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales"))):
    if not db.get(Lead, payload.lead_id):
        raise NotFoundError("Lead", str(payload.lead_id))
    meeting = Meeting(
        lead_id=payload.lead_id,
        opportunity_id=payload.opportunity_id,
        title=payload.title.strip(),
        scheduled_at=payload.scheduled_at,
        timezone=payload.timezone,
        meeting_link=_validate_http_url(payload.meeting_link),
    )
    db.add(meeting)
    db.add(Activity(lead_id=payload.lead_id, activity_type="meeting", summary=f"Scheduled meeting: {meeting.title}", actor_name=user.full_name))
    db.commit()
    db.refresh(meeting)
    return success_response({"id": str(meeting.id), "title": meeting.title, "scheduled_at": meeting.scheduled_at, "status": meeting.status})
