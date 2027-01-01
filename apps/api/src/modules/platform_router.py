from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ai.model_gateway.gateway import ModelGateway
from config import get_settings
from core.exceptions import ConflictError, NotFoundError
from core.responses import success_response
from database.models import (
    AgentRun,
    AgentStep,
    AnalyticsEvent,
    Approval,
    AuditLog,
    Campaign,
    Conversation,
    Lead,
    Meeting,
    Opportunity,
    PromptVersion,
    ProviderAccount,
    ProviderUsage,
    SuppressionEntry,
    SystemEvent,
    User,
    WebsiteAudit,
)
from database.session import get_db
from dependencies import get_current_user, require_roles

router = APIRouter(tags=["platform"])


@router.get("/health/live")
def health_live():
    return success_response({"status": "alive"})


@router.get("/health/ready")
def health_ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return success_response({"status": "ready", "database": "ok"})


@router.get("/analytics/overview")
def analytics_overview(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    total_leads = db.scalar(select(func.count(Lead.id))) or 0
    inbound_leads = db.scalar(select(func.count(Lead.id)).where(Lead.direction == "inbound")) or 0
    outbound_leads = db.scalar(select(func.count(Lead.id)).where(Lead.direction != "inbound")) or 0
    web_page_views_30d = db.scalar(select(func.count(AnalyticsEvent.id)).where(AnalyticsEvent.type == "page_view")) or 0
    qualified_leads = db.scalar(select(func.count(Lead.id)).where(Lead.status.in_(["qualified", "ready_for_review", "approved", "contacted", "engaged", "opportunity", "won"]))) or 0
    pending_approvals = db.scalar(select(func.count(Approval.id)).where(Approval.status == "pending")) or 0
    active_campaigns = db.scalar(select(func.count(Campaign.id)).where(Campaign.status == "active")) or 0
    positive_replies = db.scalar(select(func.count(Conversation.id)).where(Conversation.last_reply_category.in_(["interested", "pricing_question", "information_request"]))) or 0
    meetings_booked = db.scalar(select(func.count(Meeting.id))) or 0
    opportunities = db.scalar(select(func.count(Opportunity.id))) or 0
    pipeline_value_inr = float(db.scalar(select(func.coalesce(func.sum(Opportunity.estimated_value_inr), 0.0))) or 0.0)
    audits_completed = db.scalar(select(func.count(WebsiteAudit.id)).where(WebsiteAudit.status == "completed")) or 0
    total_cost_inr = float(db.scalar(select(func.coalesce(func.sum(Campaign.spent_inr), 0.0))) or 0.0)

    # Funnel breakdown
    statuses = db.execute(select(Lead.status, func.count(Lead.id)).group_by(Lead.status)).all()
    status_counts = {row[0]: row[1] for row in statuses}

    # City breakdown
    cities = db.execute(select(Lead.city, func.count(Lead.id)).group_by(Lead.city)).all()
    city_counts = [{"city": row[0] or "Unknown", "count": row[1]} for row in cities]

    # Specialty breakdown
    specs = db.execute(select(Lead.specialty, func.count(Lead.id)).group_by(Lead.specialty)).all()
    specialty_counts = [{"specialty": row[0] or "general", "count": row[1]} for row in specs]

    return success_response({
        "kpis": {
            "total_leads": total_leads,
            "inbound_leads": inbound_leads,
            "outbound_leads": outbound_leads,
            "web_page_views_30d": web_page_views_30d,
            "qualified_leads": qualified_leads,
            "pending_approvals": pending_approvals,
            "active_campaigns": active_campaigns,
            "positive_replies": positive_replies,
            "meetings_booked": meetings_booked,
            "opportunities": opportunities,
            "pipeline_value_inr": pipeline_value_inr,
            "audits_completed": audits_completed,
            "total_cost_inr": total_cost_inr,
        },
        "status_breakdown": status_counts,
        "city_breakdown": city_counts,
        "specialty_breakdown": specialty_counts,
    })


@router.get("/analytics/campaigns")
def analytics_campaigns(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    campaigns = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    return success_response([
        {
            "id": str(c.id),
            "name": c.name,
            "status": c.status,
            "budget_inr": c.budget_inr,
            "spent_inr": c.spent_inr,
            "daily_limit": c.daily_limit,
        }
        for c in campaigns
    ])


@router.get("/analytics/costs")
def analytics_costs(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.scalars(select(ProviderUsage).order_by(ProviderUsage.occurred_at.desc()).limit(100)).all()
    total = round(sum(r.estimated_cost for r in rows), 2)
    return success_response({
        "total_estimated_inr": total,
        "entries": [
            {
                "id": str(r.id), "provider_name": r.provider_name, "operation": r.operation,
                "units_consumed": r.units_consumed, "estimated_cost": r.estimated_cost,
                "currency": r.currency, "occurred_at": r.occurred_at.isoformat(),
            }
            for r in rows
        ],
    })


@router.get("/agents/runs")
def list_agent_runs(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    runs = db.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(50)).all()
    items = []
    for r in runs:
        steps = db.scalars(select(AgentStep).where(AgentStep.run_id == r.id).order_by(AgentStep.started_at.asc())).all()
        items.append({
            "id": str(r.id),
            "workflow_name": r.workflow_name,
            "status": r.status,
            "current_node": r.current_node,
            "model_used": r.model_used,
            "total_tokens": r.total_tokens,
            "estimated_cost_inr": r.estimated_cost_inr,
            "retry_count": r.retry_count,
            "error_message": r.error_message,
            "output_summary": r.output_summary,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "steps": [
                {
                    "id": str(s.id), "node_name": s.node_name, "status": s.status,
                    "execution_time_ms": s.execution_time_ms, "token_usage": s.token_usage,
                }
                for s in steps
            ],
        })
    return success_response(items)


@router.get("/agents/prompts")
def list_prompts(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    prompts = db.scalars(select(PromptVersion).order_by(PromptVersion.agent_name.asc(), PromptVersion.version.desc())).all()
    return success_response([
        {
            "id": str(p.id), "agent_name": p.agent_name, "version": p.version,
            "system_prompt": p.system_prompt, "model_preference": p.model_preference,
            "status": p.status, "description": p.description,
        }
        for p in prompts
    ])


class PromptDraftCreate(BaseModel):
    agent_name: str = Field(min_length=2, max_length=120)
    version: str = Field(min_length=2, max_length=40)
    system_prompt: str = Field(min_length=10, max_length=8000)
    model_preference: str = "local"
    description: str = ""


@router.post("/agents/prompts", status_code=201)
def create_prompt_draft(
    payload: PromptDraftCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    """Create a controlled prompt version strictly in 'draft' status (never mutates live prompts)."""
    existing = db.scalar(
        select(PromptVersion).where(
            PromptVersion.agent_name == payload.agent_name.strip(),
            PromptVersion.version == payload.version.strip(),
        )
    )
    if existing:
        raise ConflictError(f"Prompt version '{payload.agent_name}:{payload.version}' already exists")
    pv = PromptVersion(
        agent_name=payload.agent_name.strip(),
        version=payload.version.strip(),
        system_prompt=payload.system_prompt.strip(),
        model_preference=payload.model_preference.strip(),
        description=payload.description.strip(),
        status="draft",
    )
    db.add(pv)
    db.add(AuditLog(actor_email=user.email, action="prompt.draft_created", resource_type="prompt", details={"agent": pv.agent_name, "version": pv.version}))
    db.commit()
    db.refresh(pv)
    return success_response({
        "id": str(pv.id), "agent_name": pv.agent_name, "version": pv.version,
        "system_prompt": pv.system_prompt, "model_preference": pv.model_preference,
        "status": pv.status, "description": pv.description,
    })


@router.post("/agents/prompts/{prompt_id}/publish")
def publish_prompt_version(
    prompt_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner")),
):
    """Publish a draft prompt version and archive any previously published version for that agent."""
    target = db.get(PromptVersion, prompt_id)
    if not target:
        raise NotFoundError("PromptVersion", str(prompt_id))
    current_live = db.scalars(
        select(PromptVersion).where(
            PromptVersion.agent_name == target.agent_name,
            PromptVersion.status == "published",
        )
    ).all()
    for live in current_live:
        if live.id != target.id:
            live.status = "archived"
    target.status = "published"
    db.add(AuditLog(actor_email=user.email, action="prompt.published", resource_type="prompt", resource_id=str(target.id), details={"agent": target.agent_name, "version": target.version}))
    db.commit()
    return success_response({"id": str(target.id), "agent_name": target.agent_name, "version": target.version, "status": target.status})


@router.get("/ai/providers")
def list_ai_providers(_: User = Depends(get_current_user)):
    settings = get_settings()
    gw = ModelGateway(
        default_provider=settings.default_ai_provider,
        api_keys={
            "gemini": settings.gemini_api_key,
            "groq": settings.groq_api_key,
            "openrouter": settings.openrouter_api_key,
        },
    )
    return success_response({
        "default_provider": settings.default_ai_provider,
        "providers": gw.available_providers(),
    })


@router.get("/integrations")
def list_integrations(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    accounts = db.scalars(select(ProviderAccount).order_by(ProviderAccount.category.asc())).all()
    return success_response([
        {
            "id": str(a.id), "provider_name": a.provider_name, "category": a.category,
            "display_name": a.display_name, "status": a.status, "enabled": a.enabled,
            "config_summary": a.config_summary,
        }
        for a in accounts
    ])


@router.get("/integrations/{provider_name}/health")
def integration_health(provider_name: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    acc = db.scalar(select(ProviderAccount).where(ProviderAccount.provider_name == provider_name))
    return success_response({
        "provider_name": provider_name,
        "status": acc.status if acc else "unknown",
        "healthy": acc.status in {"available", "configured"} if acc else False,
    })


@router.get("/system/monitor")
def system_monitor(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    events = db.scalars(select(SystemEvent).order_by(SystemEvent.created_at.desc()).limit(25)).all()
    audits = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(25)).all()
    suppressed_count = db.scalar(select(func.count(SuppressionEntry.id))) or 0
    return success_response({
        "api_status": "healthy",
        "worker_mode": "inline_async (Celery/Redis ready via docker-compose)",
        "queue_depth": 0,
        "failed_jobs": 0,
        "suppression_count": suppressed_count,
        "events": [
            {"id": str(e.id), "level": e.level, "component": e.component, "message": e.message, "created_at": e.created_at.isoformat()}
            for e in events
        ],
        "audit_logs": [
            {"id": str(a.id), "actor_email": a.actor_email, "action": a.action, "resource_type": a.resource_type, "resource_id": a.resource_id, "created_at": a.created_at.isoformat()}
            for a in audits
        ],
    })
