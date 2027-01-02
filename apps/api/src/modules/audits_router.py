from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai.services.scoring import calculate_opportunity_score
from config import get_settings
from core.exceptions import AppError, NotFoundError, UnauthorizedError
from core.responses import success_response
from database.models import Activity, AnalyticsEvent, AuditFinding, AuditLog, Campaign, CampaignLead, Conversation, EmailEvent, Lead, LeadSource, Message, ProviderUsage, SuppressionEntry, User, UserSession, WebsiteAudit
from database.session import get_db
from dependencies import extract_auth_token, get_current_user, require_roles
from security.auth import decode_access_token
from integrations.crawling.auditor import run_website_audit
from integrations.crawling.campaign_checks import build_campaign_context_dict
from integrations.crawling.report import render_audit_html_report
from integrations.email.policy import is_recipient_suppressed

router = APIRouter(tags=["audits"])


class RunAuditRequest(BaseModel):
    url: str | None = None
    campaign_id: UUID | None = None
    max_pages: int = Field(default=12, ge=1, le=25)
    include_pagespeed: bool = True
    force_browser: bool = False


from security.share_links import (
    create_short_audit_share_link,
    resolve_audit_share_token,
    revoke_audit_share_links,
)


_PUBLIC_PSI_ALLOWLIST = (
    "performance_score",
    "seo_score",
    "accessibility_score",
    "lcp_ms",
    "cls",
    "inp_ms",
    "strategy",
    "status",
)


def _audit_view_count(db: Session, audit_id: UUID) -> int:
    return int(
        db.scalar(
            select(func.count(AnalyticsEvent.id)).where(
                AnalyticsEvent.type == "audit_report_viewed",
                AnalyticsEvent.path == f"/r/{audit_id}",
            )
        ) or 0
    )


def _serialize_audit(audit: WebsiteAudit, include_findings: bool = False, view_count: int | None = None) -> dict:
    data = {
        "id": str(audit.id),
        "lead_id": str(audit.lead_id),
        "target_url": audit.target_url,
        "final_url": audit.final_url,
        "status": audit.status,
        "http_status": audit.http_status,
        "has_ssl": audit.has_ssl,
        "overall_score": audit.overall_score,
        "category_scores": audit.category_scores,
        "page_metadata": audit.page_metadata,
        "pages_crawled": audit.pages_crawled,
        "recommended_service": audit.recommended_service,
        "summary": audit.summary,
        "error_message": audit.error_message,
        "completed_at": audit.completed_at.isoformat() if audit.completed_at else None,
        "created_at": audit.created_at.isoformat() if audit.created_at else None,
        "finding_count": len(audit.findings),
        "view_count": view_count if view_count is not None else 0,
    }
    if include_findings:
        data["findings"] = [
            {
                "id": str(f.id),
                "category": f.category,
                "severity": f.severity,
                "title": f.title,
                "description": f.description,
                "page_url": f.page_url,
                "evidence": f.evidence,
                "fact_type": f.fact_type,
                "confidence": f.confidence,
                "verified": f.verified,
            }
            for f in audit.findings
        ]
    return data


@router.get("/audits")
def list_audits(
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
    stmt = select(WebsiteAudit)
    if status and status.strip():
        stmt = stmt.where(WebsiteAudit.status == status.strip().lower())
    audits, meta = apply_time_and_pagination(
        db,
        stmt,
        WebsiteAudit.created_at,
        (WebsiteAudit.created_at.desc(),),
        limit=capped_limit,
        offset=capped_offset,
        days=days,
        since=since,
        until=until,
    )
    lead_ids = {a.lead_id for a in audits}
    lead_names = (
        {l.id: l.business_name for l in db.scalars(select(Lead).where(Lead.id.in_(lead_ids))).all()}
        if lead_ids
        else {}
    )
    audit_ids = [a.id for a in audits]
    finding_counts = (
        {
            aid: int(cnt)
            for aid, cnt in db.execute(
                select(AuditFinding.audit_id, func.count(AuditFinding.id))
                .where(AuditFinding.audit_id.in_(audit_ids))
                .group_by(AuditFinding.audit_id)
            ).all()
        }
        if audit_ids
        else {}
    )
    items = []
    for a in audits:
        items.append({
            "id": str(a.id),
            "lead_id": str(a.lead_id),
            "business_name": lead_names.get(a.lead_id, "Unknown"),
            "target_url": a.target_url,
            "final_url": a.final_url,
            "status": a.status,
            "http_status": a.http_status,
            "has_ssl": a.has_ssl,
            "overall_score": a.overall_score,
            "category_scores": a.category_scores,
            "page_metadata": a.page_metadata,
            "pages_crawled": a.pages_crawled,
            "recommended_service": a.recommended_service,
            "summary": a.summary,
            "error_message": a.error_message,
            "completed_at": a.completed_at.isoformat() if a.completed_at else None,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "finding_count": finding_counts.get(a.id, 0),
            "view_count": 0,
        })
    return success_response(items, meta=meta)


@router.get("/audits/{audit_id}")
def get_audit(audit_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("WebsiteAudit", str(audit_id))
    lead = db.get(Lead, audit.lead_id)
    d = _serialize_audit(audit, include_findings=True, view_count=_audit_view_count(db, audit.id))
    d["business_name"] = lead.business_name if lead else "Unknown"
    return success_response(d)


@router.post("/audits/{audit_id}/share-link")
def create_audit_share_link(
    audit_id: UUID,
    ttl_days: int = 30,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner", "sales", "reviewer")),
):
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("WebsiteAudit", str(audit_id))
    lead = db.get(Lead, audit.lead_id)
    capped_days = max(1, min(int(ttl_days), 90))
    token, exp = create_short_audit_share_link(
        db,
        audit_id=audit.id,
        business_name=lead.business_name if lead else "report",
        ttl_days=capped_days,
        created_by=user.email,
    )
    db.add(AuditLog(
        actor_email=user.email,
        action="audit.share_link_created",
        resource_type="website_audit",
        resource_id=str(audit.id),
        details={"ttl_days": capped_days, "format": "short_opaque_sha256"},
    ))
    db.commit()
    return success_response({
        "audit_id": str(audit.id),
        "token": token,
        "share_path": f"/r/{token}",
        "expires_at": exp.isoformat(),
        "view_count": _audit_view_count(db, audit.id),
    })


@router.delete("/audits/{audit_id}/share-links")
def revoke_all_audit_share_links(
    audit_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "owner", "sales", "reviewer")),
):
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("WebsiteAudit", str(audit_id))
    revoked = revoke_audit_share_links(db, audit_id=audit.id)
    db.add(AuditLog(
        actor_email=user.email,
        action="audit.share_links_revoked",
        resource_type="website_audit",
        resource_id=str(audit.id),
        details={"revoked_count": revoked},
    ))
    db.commit()
    return success_response({"audit_id": str(audit.id), "revoked_count": revoked})


def _is_authenticated_internal_viewer(request: Request, db: Session) -> bool:
    """Return True if the request carries a valid active workspace session (cookie or Bearer token)."""
    auth_header = request.headers.get("authorization") or ""
    bearer_token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else None
    settings = get_settings()
    token = bearer_token or (request.cookies.get(settings.auth_cookie_name) or "").strip() or None
    if not token:
        return False
    try:
        payload = decode_access_token(token)
        user_id = UUID(str(payload["sub"]))
        jti = str(payload.get("jti") or "").strip()
    except Exception:
        return False
    if not jti:
        return False
    session_row = db.scalar(select(UserSession).where(UserSession.jti == jti))
    if session_row is None or session_row.revoked or session_row.user_id != user_id:
        return False
    if session_row.expires_at is not None:
        exp = session_row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            return False
    user = db.get(User, user_id)
    return bool(user and user.is_active)


@router.get("/public/audits/{token}")
def get_public_shared_audit(
    token: str,
    request: Request,
    response: Response,
    preview: bool = False,
    db: Session = Depends(get_db),
):
    """Read-only public audit report resolved via short hashed opaque token; never leaks IDs, PII, or expiry oracles."""
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"

    is_internal = bool(preview) or _is_authenticated_internal_viewer(request, db)
    audit_id = resolve_audit_share_token(db, token, record_view=not is_internal)
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("AuditReport", "unavailable")
    lead = db.get(Lead, audit.lead_id)

    # Record view event only for external viewers (never count logged-in owner/admin previews)
    if not is_internal:
        now = datetime.now(timezone.utc)
        recent_act = db.scalars(
            select(Activity)
            .where(
                Activity.lead_id == audit.lead_id,
                Activity.activity_type == "audit_viewed",
                Activity.created_at >= now - timedelta(minutes=15),
            )
            .limit(1)
        ).first()
        if not recent_act:
            db.add(AnalyticsEvent(
                type="audit_report_viewed",
                path=f"/r/{audit.id}",
                metadata_json={"audit_id": str(audit.id), "lead_id": str(audit.lead_id)},
            ))
            db.add(Activity(
                lead_id=audit.lead_id,
                activity_type="audit_viewed",
                summary=f"Shared audit report for {audit.target_url} was opened (buyer intent signal).",
                actor_name="Shared Report",
            ))
            # Record a read-receipt event on outbound messages for this lead so Inbox & Approvals mark them as opened/read
            outbound_msgs = db.scalars(
                select(Message)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(
                    Conversation.lead_id == audit.lead_id,
                    Message.direction == "outbound",
                    Message.status.in_(["sent", "delivered", "read"]),
                )
            ).all()
            for om in outbound_msgs:
                db.add(EmailEvent(
                    message_id=om.id,
                    event_type="report_opened",
                    provider="share_link",
                    payload={"audit_id": str(audit.id), "viewed_at": now.isoformat()},
                ))
        db.commit()

    meta = audit.page_metadata or {}
    raw_psi = meta.get("pagespeed") or {}
    safe_psi = {k: raw_psi[k] for k in _PUBLIC_PSI_ALLOWLIST if k in raw_psi}
    return success_response({
        "business_name": lead.business_name if lead else "Business",
        "is_internal_preview": is_internal,
        "city": lead.city if lead else "",
        "target_url": audit.target_url,
        "status": audit.status,
        "http_status": audit.http_status,
        "has_ssl": audit.has_ssl,
        "overall_score": audit.overall_score,
        "category_scores": audit.category_scores,
        "pages_crawled": audit.pages_crawled,
        "recommended_service": audit.recommended_service,
        "summary": audit.summary,
        "pagespeed": safe_psi,
        "is_placeholder": bool(meta.get("is_placeholder")),
        "is_social_only": bool(meta.get("is_social_only")),
        "social_platform": meta.get("social_platform", ""),
        "campaign_name": meta.get("campaign_name", ""),
        "campaign_checks": list(meta.get("campaign_checks") or []),
        "campaign_fit_score": meta.get("campaign_fit_score"),
        "online_presence": meta.get("online_presence") or None,
        "completed_at": audit.completed_at.isoformat() if audit.completed_at else None,
        "findings": [
            {
                "category": f.category,
                "severity": f.severity,
                "title": f.title,
                "description": f.description,
                "page_url": f.page_url,
                "observed": (f.evidence or {}).get("observed", ""),
            }
            for f in audit.findings
        ],
    })


@router.get("/audits/{audit_id}/report", response_class=HTMLResponse)
def get_audit_html_report(audit_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("WebsiteAudit", str(audit_id))
    lead = db.get(Lead, audit.lead_id)
    data = _serialize_audit(audit, include_findings=True)
    data["business_name"] = lead.business_name if lead else "Business"
    return HTMLResponse(content=render_audit_html_report(data))


@router.get("/leads/{lead_id}/audits")
def list_lead_audits(lead_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    if not db.get(Lead, lead_id):
        raise NotFoundError("Lead", str(lead_id))
    audits = db.scalars(select(WebsiteAudit).where(WebsiteAudit.lead_id == lead_id).order_by(WebsiteAudit.created_at.desc())).all()
    return success_response([_serialize_audit(a, include_findings=True) for a in audits])


@router.post("/leads/{lead_id}/audits", status_code=201)
async def create_lead_audit(lead_id: UUID, payload: RunAuditRequest | None = None, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "owner", "sales", "operator"))):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    target_url = (payload.url if payload and payload.url else lead.website_url).strip()
    if not target_url:
        raise AppError("MISSING_URL", "Lead does not have a website URL to audit", 400)

    settings = get_settings()
    max_pages = payload.max_pages if payload else settings.crawl_max_pages
    psi_key = settings.pagespeed_api_key if (not payload or payload.include_pagespeed) else ""
    camp = db.get(Campaign, payload.campaign_id) if (payload and payload.campaign_id) else None
    if not camp:
        cl = db.scalars(
            select(CampaignLead).where(CampaignLead.lead_id == lead.id).order_by(CampaignLead.created_at.desc())
        ).first()
        if cl:
            camp = db.get(Campaign, cl.campaign_id)
    lead_sources_rows = list(db.scalars(select(LeadSource).where(LeadSource.lead_id == lead.id)).all())
    lead_ctx = {
        "business_name": lead.business_name,
        "city": lead.city,
        "specialty": lead.specialty,
        "email": lead.email or "",
        "lead_sources": [
            {"provider": s.provider, "source_url": s.source_url, "raw_reference": s.raw_reference or {}}
            for s in lead_sources_rows
        ],
        "enable_web_search": bool(settings.search_enable_ddgs),
        "enable_dns_check": True,
    }
    result = await run_website_audit(
        target_url,
        timeout_seconds=settings.crawl_timeout_seconds,
        max_bytes=settings.crawl_max_bytes,
        max_pages=max_pages,
        pagespeed_api_key=psi_key,
        use_browser_fallback=settings.crawl_use_browser_fallback,
        force_browser=bool(payload and payload.force_browser),
        browser_timeout_ms=settings.crawl_browser_timeout_ms,
        campaign_context=build_campaign_context_dict(camp),
        lead_context=lead_ctx,
    )

    audit = WebsiteAudit(
        lead_id=lead.id,
        target_url=result.target_url,
        final_url=result.final_url,
        status=result.status,
        http_status=result.http_status,
        has_ssl=result.has_ssl,
        overall_score=result.overall_score if result.status == "completed" else None,
        category_scores=result.category_scores,
        page_metadata=result.page_metadata,
        pages_crawled=result.pages_crawled,
        recommended_service=result.recommended_service,
        summary=result.summary,
        error_message=result.error_message,
        completed_at=datetime.now(timezone.utc),
    )
    db.add(audit)
    db.flush()
    for f in result.findings:
        db.add(AuditFinding(
            audit_id=audit.id,
            category=f.category,
            severity=f.severity,
            title=f.title,
            description=f.description,
            page_url=f.page_url,
            evidence=f.evidence,
            fact_type=f.fact_type,
            confidence=f.confidence,
            verified=True,
        ))

    if result.status == "completed":
        lead.audit_score = result.overall_score
        extracted_emails = result.page_metadata.get("extracted_emails") or []
        if not lead.email and extracted_emails:
            for cand in extracted_emails:
                if not is_recipient_suppressed(db, cand):
                    lead.email = cand
                    db.add(Activity(
                        lead_id=lead.id,
                        activity_type="enrichment",
                        summary=f"Extracted public contact email '{cand}' from website audit (unverified).",
                        actor_name="Website Auditor",
                    ))
                    break
        res_meta = result.page_metadata or {}
        op_meta = res_meta.get("online_presence") or {}
        gbp_meta = op_meta.get("google_business") or {}
        opp, brk = calculate_opportunity_score(
            specialty=lead.specialty,
            city=lead.city,
            website_url=lead.website_url,
            audit_score=result.overall_score,
            has_email=bool(lead.email),
            has_phone=bool(lead.phone),
            verified=lead.verified,
            business_name=lead.business_name,
            campaign_fit_score=res_meta.get("campaign_fit_score"),
            online_presence_score=op_meta.get("score"),
            google_rating=gbp_meta.get("rating") if gbp_meta.get("status") == "available" else None,
            google_reviews=gbp_meta.get("reviews_count") if gbp_meta.get("status") == "available" else None,
            is_social_only=bool(res_meta.get("is_social_only")),
        )
        lead.opportunity_score = opp
        lead.score_breakdown = brk
        lead.last_activity_at = datetime.now(timezone.utc)

    db.add(ProviderUsage(provider_name="crawl_auditor", operation="website_audit", units_consumed=1.0, estimated_cost=0.0))
    db.add(Activity(lead_id=lead.id, activity_type="audit", summary=result.summary, actor_name=user.full_name))
    db.add(AuditLog(actor_email=user.email, action="audit.executed", resource_type="website_audit", resource_id=str(audit.id)))
    db.commit()
    db.refresh(audit)
    return success_response(_serialize_audit(audit, include_findings=True))
