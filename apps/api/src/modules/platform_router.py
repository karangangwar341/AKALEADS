from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ai.graphs.checkpointer import get_checkpointer
from ai.graphs.discovery_graph import get_discovery_graph_topology
from ai.graphs.prospect_pipeline import get_prospect_graph_topology
from ai.model_gateway.gateway import ModelGateway
from ai.services.market_researcher import run_market_research_agent
from config import get_settings
from integrations.crawling.crawl4ai_crawler import is_crawl4ai_available
from integrations.search.duckduckgo import is_ddgs_available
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


class MarketResearchRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=1000)
    company_website_url: str = ""
    default_city: str = "Lucknow"


@router.get("/agents/graph")
def get_agent_graph_info(_: User = Depends(get_current_user)):
    """Return live compiled LangGraph topologies (prospect pipeline + discovery orchestrator)."""
    prospect = get_prospect_graph_topology()
    discovery = get_discovery_graph_topology()
    prospect["subgraphs"] = [discovery]
    return success_response(prospect)


@router.post("/ai/market-research")
def market_research(
    payload: MarketResearchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Agent 1 — Market Researcher & Natural-Language ICP Architect (LangGraph StateGraph)."""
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
    res = run_market_research_agent(
        payload.prompt,
        gateway=gw,
        company_website_url=payload.company_website_url,
        default_city=payload.default_city,
    )
    if res["tokens"] > 0 or res["cost_inr"] > 0:
        db.add(
            ProviderUsage(
                provider_name=res["provider"],
                operation="market_research",
                units_consumed=float(res["tokens"]),
                estimated_cost=res["cost_inr"],
                currency="INR",
            )
        )
    db.add(AuditLog(actor_email=user.email, action="agent.market_research", resource_type="agent", details={"model": res["model"], "cities": res["plan"]["cities"]}))
    db.commit()
    return success_response(res)


@router.get("/ai/providers")
def list_ai_providers(_: User = Depends(get_current_user)):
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
    return success_response({
        "default_provider": settings.default_ai_provider,
        "providers": gw.available_providers(),
    })


@router.get("/integrations")
def list_integrations(
    show_all: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    settings = get_settings()
    # Compute live status directly from runtime config so adding a key in .env reflects immediately
    catalog = [
        {"id": "openai", "provider_name": "openai", "category": "ai", "display_name": f"OpenAI ({settings.openai_model})", "status": "configured" if settings.openai_api_key else "not_configured", "enabled": bool(settings.openai_api_key), "config_summary": {"model": settings.openai_model, "active": settings.default_ai_provider == "openai"}},
        {"id": "gemini", "provider_name": "gemini", "category": "ai", "display_name": "Google Gemini", "status": "configured" if settings.gemini_api_key else "not_configured", "enabled": bool(settings.gemini_api_key), "config_summary": {"model": "gemini-2.0-flash", "active": settings.default_ai_provider == "gemini"}},
        {"id": "groq", "provider_name": "groq", "category": "ai", "display_name": "Groq Inference", "status": "configured" if settings.groq_api_key else "not_configured", "enabled": bool(settings.groq_api_key), "config_summary": {"model": "llama-3.3-70b-versatile", "active": settings.default_ai_provider == "groq"}},
        {"id": "openrouter", "provider_name": "openrouter", "category": "ai", "display_name": "OpenRouter", "status": "configured" if settings.openrouter_api_key else "not_configured", "enabled": bool(settings.openrouter_api_key), "config_summary": {"model": "openrouter/auto", "active": settings.default_ai_provider == "openrouter"}},
        {"id": "local_ai", "provider_name": "local_ai", "category": "ai", "display_name": "Local Deterministic Engine", "status": "available", "enabled": True, "config_summary": {"model": "deterministic-v1", "active": settings.default_ai_provider == "local"}},
        {"id": "openstreetmap", "provider_name": "openstreetmap", "category": "business_data", "display_name": "OpenStreetMap (Overpass + Nominatim)", "status": "available", "enabled": True, "config_summary": {"requires_key": False}},
        {"id": "duckduckgo", "provider_name": "duckduckgo", "category": "search", "display_name": "DuckDuckGo Search (ddgs)", "status": "available" if is_ddgs_available() and settings.search_enable_ddgs else "not_configured", "enabled": is_ddgs_available() and settings.search_enable_ddgs, "config_summary": {"requires_key": False}},
        {"id": "exa", "provider_name": "exa", "category": "business_data", "display_name": "Exa Semantic Search", "status": "configured" if settings.exa_api_key else "not_configured", "enabled": bool(settings.exa_api_key), "config_summary": {"free_tier": "$10/mo credits"}},
        {"id": "apify", "provider_name": "apify", "category": "business_data", "display_name": "Apify Google Maps Actor", "status": "configured" if settings.apify_api_key else "not_configured", "enabled": bool(settings.apify_api_key), "config_summary": {"free_tier": "$5/mo credits", "actor": settings.apify_google_maps_actor}},
        {"id": "google_places", "provider_name": "google_places", "category": "business_data", "display_name": "Google Places (New)", "status": "configured" if settings.google_places_api_key else "not_configured", "enabled": bool(settings.google_places_api_key), "config_summary": {"requires_key": True}},
        {"id": "manual_csv", "provider_name": "manual_csv", "category": "business_data", "display_name": "Manual CSV Import", "status": "available", "enabled": True, "config_summary": {"requires_key": False}},
        {"id": "crawl_auditor", "provider_name": "crawl_auditor", "category": "crawling", "display_name": "SSRF-Safe HTML Auditor", "status": "available", "enabled": True, "config_summary": {"timeout_s": settings.crawl_timeout_seconds}},
        {"id": "crawl4ai", "provider_name": "crawl4ai", "category": "crawling", "display_name": "Crawl4AI (Playwright JS)", "status": "available" if is_crawl4ai_available() else "not_configured", "enabled": is_crawl4ai_available() and settings.crawl_use_browser_fallback, "config_summary": {"requires_key": False, "open_source": True}},
        {"id": "pagespeed", "provider_name": "pagespeed", "category": "crawling", "display_name": "PageSpeed Insights", "status": "configured" if settings.pagespeed_api_key else "not_configured", "enabled": bool(settings.pagespeed_api_key), "config_summary": {"requires_key": True}},
        {"id": "resend", "provider_name": "resend", "category": "email", "display_name": "Resend Email", "status": "configured" if settings.resend_api_key else "not_configured", "enabled": bool(settings.resend_api_key), "config_summary": {"from": settings.email_from_address}},
        {"id": "console_email", "provider_name": "console_email", "category": "email", "display_name": "Console Email Adapter (Dev)", "status": "available", "enabled": settings.email_provider == "console", "config_summary": {"from": settings.email_from_address}},
    ]
    if show_all:
        return success_response(catalog)
    # Hide unconfigured AI/provider clutter; keep configured/available providers (hide local_ai if a real AI provider is configured)
    has_live_ai = any(p["category"] == "ai" and p["provider_name"] != "local_ai" and p["status"] == "configured" for p in catalog)
    has_live_email = settings.email_provider == "resend" and bool(settings.resend_api_key)
    filtered = [
        p for p in catalog
        if p["status"] in {"configured", "available"}
        and not (p["provider_name"] == "local_ai" and has_live_ai)
        and not (p["provider_name"] == "console_email" and has_live_email)
    ]
    return success_response(filtered)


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
    settings = get_settings()
    events = db.scalars(select(SystemEvent).order_by(SystemEvent.created_at.desc()).limit(25)).all()
    audits = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(25)).all()
    suppressed_count = db.scalar(select(func.count(SuppressionEntry.id))) or 0
    worker_mode = (
        "celery_redis"
        if settings.celery_broker_url
        else "inline_async (Celery/Redis ready via docker-compose)"
    )
    _, ckpt_backend = get_checkpointer()
    return success_response({
        "api_status": "healthy",
        "graph_engine": "langgraph",
        "checkpointer": ckpt_backend,
        "worker_mode": worker_mode,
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
