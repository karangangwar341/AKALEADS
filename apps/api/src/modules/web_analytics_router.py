from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.responses import success_response
from database.models import AnalyticsEvent, Lead, User
from database.session import get_db
from dependencies import get_current_user

router = APIRouter(prefix="/analytics/web", tags=["web-analytics"])

JOURNEY_NODES_DEF: list[dict[str, str]] = [
    {"id": "home", "name": "Homepage Hub", "path": "/", "stage": "entry", "category": "core"},
    {"id": "industries", "name": "Industries", "path": "/industries", "stage": "entry", "category": "core"},
    {"id": "school-erp", "name": "AI School ERP", "path": "/school-erp", "stage": "exploration", "category": "school_erp"},
    {"id": "agentic-school-erp", "name": "Agentic School ERP", "path": "/agentic-school-erp", "stage": "exploration", "category": "school_erp"},
    {"id": "attendance-management", "name": "Smart Attendance", "path": "/attendance-management", "stage": "exploration", "category": "school_erp"},
    {"id": "examination-management", "name": "Exams & Timetable", "path": "/examination-management", "stage": "exploration", "category": "school_erp"},
    {"id": "school-fee-management", "name": "Fee & Ledger", "path": "/school-fee-management", "stage": "exploration", "category": "school_erp"},
    {"id": "parent-app", "name": "Parent Mobile App", "path": "/parent-app", "stage": "exploration", "category": "school_erp"},
    {"id": "principal-dashboard", "name": "Principal Command", "path": "/principal-dashboard", "stage": "exploration", "category": "school_erp"},
    {"id": "school-india", "name": "School System India", "path": "/school-management-system-india", "stage": "exploration", "category": "school_erp"},
    {"id": "services", "name": "Engineering Services", "path": "/services", "stage": "exploration", "category": "services"},
    {"id": "healthcare-dev", "name": "Healthcare Software", "path": "/services/healthcare-software-development", "stage": "exploration", "category": "services"},
    {"id": "products", "name": "Products Ecosystem", "path": "/products", "stage": "exploration", "category": "services"},
    {"id": "producthealth", "name": "Architecture Audits", "path": "/producthealth", "stage": "evaluation", "category": "services"},
    {"id": "blog", "name": "Technical Essays", "path": "/blog", "stage": "evaluation", "category": "resources"},
    {"id": "compare-manual", "name": "Manual vs AI School", "path": "/compare/manual-vs-ai-school", "stage": "evaluation", "category": "resources"},
    {"id": "compare-traditional", "name": "Traditional ERP vs AI", "path": "/compare/traditional-school-erp", "stage": "evaluation", "category": "resources"},
    {"id": "guide-what-is", "name": "What is School ERP", "path": "/guides/what-is-school-erp", "stage": "evaluation", "category": "resources"},
    {"id": "guide-ai-changes", "name": "How AI Changes Schools", "path": "/guides/how-ai-is-changing-schools", "stage": "evaluation", "category": "resources"},
    {"id": "guide-choose", "name": "Buyer's Guide to ERP", "path": "/guides/choose-school-erp", "stage": "evaluation", "category": "resources"},
    {"id": "contact", "name": "Demo & Inquiries", "path": "/contact", "stage": "conversion", "category": "conversion"},
]


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _normalize_journey_path(raw: str | None) -> str:
    if not raw or raw == "/":
        return "home"
    clean = raw.lower().split("?", 1)[0].rstrip("/")
    if not clean or clean == "":
        return "home"
    if clean == "/industries":
        return "industries"
    if clean in {"/school-erp", "/ai-school-erp"}:
        return "school-erp"
    if clean == "/agentic-school-erp":
        return "agentic-school-erp"
    if clean == "/attendance-management":
        return "attendance-management"
    if clean == "/examination-management":
        return "examination-management"
    if clean == "/school-fee-management":
        return "school-fee-management"
    if clean == "/parent-app":
        return "parent-app"
    if clean == "/principal-dashboard":
        return "principal-dashboard"
    if clean == "/school-management-system-india":
        return "school-india"
    if clean == "/services":
        return "services"
    if "healthcare" in clean:
        return "healthcare-dev"
    if clean == "/products":
        return "products"
    if clean == "/producthealth":
        return "producthealth"
    if clean.startswith("/blog"):
        return "blog"
    if "manual-vs-ai" in clean:
        return "compare-manual"
    if "traditional-school" in clean:
        return "compare-traditional"
    if "what-is-school-erp" in clean:
        return "guide-what-is"
    if "how-ai-is-changing" in clean:
        return "guide-ai-changes"
    if "choose-school-erp" in clean:
        return "guide-choose"
    if clean == "/contact":
        return "contact"
    return "home"


@router.get("/overview")
def web_analytics_overview(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    start = _since(days)

    def _cnt(ev_type: str) -> int:
        return int(
            db.scalar(
                select(func.count(AnalyticsEvent.id)).where(
                    AnalyticsEvent.type == ev_type, AnalyticsEvent.created_at >= start
                )
            )
            or 0
        )

    page_views = _cnt("page_view")
    submissions = _cnt("contact_submission")
    cta_clicks = _cnt("cta_click")
    external_clicks = _cnt("external_link")
    inbound_leads = int(
        db.scalar(
            select(func.count(Lead.id)).where(
                Lead.direction == "inbound", Lead.created_at >= start
            )
        )
        or 0
    )
    conversion_rate = round((inbound_leads / page_views) * 100.0, 2) if page_views > 0 else 0.0

    return success_response(
        {
            "days": days,
            "page_views": page_views,
            "submissions": submissions,
            "cta_clicks": cta_clicks,
            "external_clicks": external_clicks,
            "inbound_leads": inbound_leads,
            "conversion_rate": conversion_rate,
        }
    )


@router.get("/traffic")
def web_traffic_by_day(
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    start = _since(days)
    now_date = datetime.now(timezone.utc).date()
    buckets: dict[str, int] = {
        (now_date - timedelta(days=i)).isoformat(): 0 for i in range(days - 1, -1, -1)
    }
    rows = db.scalars(
        select(AnalyticsEvent.created_at).where(
            AnalyticsEvent.type == "page_view", AnalyticsEvent.created_at >= start
        )
    ).all()
    for ts in rows:
        key = ts.date().isoformat()
        if key in buckets:
            buckets[key] += 1
    return success_response([{"date": d, "count": c} for d, c in buckets.items()])


@router.get("/breakdowns")
def web_breakdowns(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    start = _since(days)

    def _top(ev_type: str, limit: int = 8) -> list[dict[str, Any]]:
        rows = db.execute(
            select(AnalyticsEvent.path, func.count(AnalyticsEvent.id))
            .where(
                AnalyticsEvent.type == ev_type,
                AnalyticsEvent.created_at >= start,
                AnalyticsEvent.path.is_not(None),
            )
            .group_by(AnalyticsEvent.path)
            .order_by(func.count(AnalyticsEvent.id).desc())
            .limit(limit)
        ).all()
        return [{"label": r[0] or "—", "count": int(r[1])} for r in rows]

    cta_rows = db.scalars(
        select(AnalyticsEvent.metadata_json).where(
            AnalyticsEvent.type == "cta_click", AnalyticsEvent.created_at >= start
        )
    ).all()
    cta_counter: Counter[str] = Counter()
    for meta in cta_rows:
        lbl = str((meta or {}).get("label") or "unlabelled")
        cta_counter[lbl] += 1

    # Inbound leads breakdowns
    inbound_leads = db.scalars(select(Lead).where(Lead.direction == "inbound")).all()
    source_counter = Counter(l.source or "Direct / unknown" for l in inbound_leads)
    utm_counter = Counter(l.utm_source or "Direct / unknown" for l in inbound_leads)
    discipline_counter = Counter(l.project_type or l.specialty or "Unspecified" for l in inbound_leads)

    week_ago = _since(7)
    month_ago = _since(30)
    leads_week = sum(1 for l in inbound_leads if l.created_at.replace(tzinfo=timezone.utc) >= week_ago)
    leads_month = sum(1 for l in inbound_leads if l.created_at.replace(tzinfo=timezone.utc) >= month_ago)

    return success_response(
        {
            "top_paths": _top("page_view", 8),
            "top_services": _top("service_view", 6),
            "top_projects": _top("project_view", 6),
            "top_posts": _top("blog_view", 6),
            "cta_breakdown": [{"label": k, "count": v} for k, v in cta_counter.most_common(8)],
            "sources": [{"label": k, "count": v} for k, v in source_counter.most_common(8)],
            "utm_campaigns": [{"label": k, "count": v} for k, v in utm_counter.most_common(8)],
            "leads_by_service": [{"label": k, "count": v} for k, v in discipline_counter.most_common(8)],
            "inbound_stats": {
                "week": leads_week,
                "month": leads_month,
                "total": len(inbound_leads),
            },
        }
    )


@router.get("/journey")
def web_user_journey(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    start = _since(days)
    events = db.scalars(
        select(AnalyticsEvent)
        .where(AnalyticsEvent.type == "page_view", AnalyticsEvent.created_at >= start)
        .order_by(AnalyticsEvent.created_at.desc())
        .limit(1000)
    ).all()

    transition_counts: Counter[tuple[str, str]] = Counter()
    page_visits: Counter[str] = Counter()
    acq_counts: Counter[str] = Counter()

    for ev in events:
        if ev.path and (ev.path.startswith("/admin") or ev.path.startswith("/api")):
            continue
        to_node = _normalize_journey_path(ev.path)
        page_visits[to_node] += 1

        prev_raw = (ev.metadata_json or {}).get("prevPath")
        if isinstance(prev_raw, str) and prev_raw:
            from_node = _normalize_journey_path(prev_raw)
            if from_node != to_node:
                transition_counts[(from_node, to_node)] += 1

        src = "Direct"
        if ev.utm_source:
            src = ev.utm_source
        elif ev.referrer:
            ref = ev.referrer.lower()
            if "google" in ref:
                src = "Google Search"
            elif "linkedin" in ref:
                src = "LinkedIn"
            elif "twitter" in ref or "x.com" in ref:
                src = "X / Twitter"
            elif "whatsapp" in ref:
                src = "WhatsApp"
            else:
                src = "Referral"
        acq_counts[src] += 1

    inflow: Counter[str] = Counter()
    outflow: Counter[str] = Counter()
    total_transitions = 0
    for (src_n, tgt_n), weight in transition_counts.items():
        outflow[src_n] += weight
        inflow[tgt_n] += weight
        total_transitions += weight

    name_by_id = {n["id"]: n["name"] for n in JOURNEY_NODES_DEF}
    links = []
    top_paths = []
    for (src_n, tgt_n), weight in transition_counts.items():
        pct = round((weight / (outflow[src_n] or 1)) * 100)
        links.append({"source": src_n, "target": tgt_n, "weight": weight, "percentage": pct})
        top_paths.append({
            "from": name_by_id.get(src_n, src_n),
            "to": name_by_id.get(tgt_n, tgt_n),
            "count": weight,
            "pct": pct,
        })
    top_paths.sort(key=lambda x: -x["count"])

    nodes = []
    for n in JOURNEY_NODES_DEF:
        nid = n["id"]
        visits = page_visits[nid]
        nodes.append({
            **n,
            "visits": visits,
            "inflow": inflow[nid],
            "outflow": outflow[nid],
            "dropoffs": max(0, visits - outflow[nid]),
        })

    total_src = sum(acq_counts.values()) or 1
    channels = [
        {"name": k, "count": v, "pct": round((v / total_src) * 100)}
        for k, v in acq_counts.most_common()
    ]

    return success_response({
        "nodes": nodes,
        "links": links,
        "total_journeys": total_transitions,
        "top_paths_summary": top_paths[:6],
        "acquisition_channels": channels,
    })
