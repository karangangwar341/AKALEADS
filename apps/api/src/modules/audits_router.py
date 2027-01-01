from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.services.scoring import calculate_opportunity_score
from config import get_settings
from core.exceptions import AppError, NotFoundError
from core.responses import success_response
from database.models import Activity, AuditFinding, AuditLog, Lead, ProviderUsage, SuppressionEntry, User, WebsiteAudit
from database.session import get_db
from dependencies import get_current_user
from integrations.crawling.auditor import run_website_audit
from integrations.crawling.report import render_audit_html_report
from integrations.email.policy import is_recipient_suppressed

router = APIRouter(tags=["audits"])


class RunAuditRequest(BaseModel):
    url: str | None = None
    max_pages: int = Field(default=4, ge=1, le=10)
    include_pagespeed: bool = True
    force_browser: bool = False


def _serialize_audit(audit: WebsiteAudit, include_findings: bool = False) -> dict:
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
def list_audits(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    audits = db.scalars(select(WebsiteAudit).order_by(WebsiteAudit.created_at.desc()).limit(100)).all()
    items = []
    for a in audits:
        lead = db.get(Lead, a.lead_id)
        d = _serialize_audit(a)
        d["business_name"] = lead.business_name if lead else "Unknown"
        items.append(d)
    return success_response(items)


@router.get("/audits/{audit_id}")
def get_audit(audit_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("WebsiteAudit", str(audit_id))
    lead = db.get(Lead, audit.lead_id)
    d = _serialize_audit(audit, include_findings=True)
    d["business_name"] = lead.business_name if lead else "Unknown"
    return success_response(d)


@router.get("/audits/{audit_id}/report", response_class=HTMLResponse)
def get_audit_html_report(audit_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("WebsiteAudit", str(audit_id))
    lead = db.get(Lead, audit.lead_id)
    data = _serialize_audit(audit, include_findings=True)
    data["business_name"] = lead.business_name if lead else "Healthcare Clinic"
    return HTMLResponse(content=render_audit_html_report(data))


@router.get("/leads/{lead_id}/audits")
def list_lead_audits(lead_id: UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    if not db.get(Lead, lead_id):
        raise NotFoundError("Lead", str(lead_id))
    audits = db.scalars(select(WebsiteAudit).where(WebsiteAudit.lead_id == lead_id).order_by(WebsiteAudit.created_at.desc())).all()
    return success_response([_serialize_audit(a, include_findings=True) for a in audits])


@router.post("/leads/{lead_id}/audits", status_code=201)
async def create_lead_audit(lead_id: UUID, payload: RunAuditRequest | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise NotFoundError("Lead", str(lead_id))
    target_url = (payload.url if payload and payload.url else lead.website_url).strip()
    if not target_url:
        raise AppError("MISSING_URL", "Lead does not have a website URL to audit", 400)

    settings = get_settings()
    max_pages = payload.max_pages if payload else 4
    psi_key = settings.pagespeed_api_key if (not payload or payload.include_pagespeed) else ""
    result = await run_website_audit(
        target_url,
        timeout_seconds=settings.crawl_timeout_seconds,
        max_bytes=settings.crawl_max_bytes,
        max_pages=max_pages,
        pagespeed_api_key=psi_key,
        use_browser_fallback=settings.crawl_use_browser_fallback,
        force_browser=bool(payload and payload.force_browser),
        browser_timeout_ms=settings.crawl_browser_timeout_ms,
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
        opp, brk = calculate_opportunity_score(
            specialty=lead.specialty, city=lead.city, website_url=lead.website_url,
            audit_score=result.overall_score, has_email=bool(lead.email), has_phone=bool(lead.phone), verified=lead.verified,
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
