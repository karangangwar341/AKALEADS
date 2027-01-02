from __future__ import annotations

import re
from typing import Any


_PLACEHOLDER_PATTERNS = [
    r"\[\s*your\s+name\s*\]",
    r"\[\s*your\s+position\s*\]",
    r"\[\s*your\s+title\s*\]",
    r"\[\s*your\s+role\s*\]",
    r"\[\s*your\s+contact[^\]]*\]",
    r"\[\s*your\s+phone[^\]]*\]",
    r"\[\s*your\s+email[^\]]*\]",
    r"\[\s*your\s+company[^\]]*\]",
    r"\[\s*sender['’]?s?\s+name\s*\]",
    r"\[\s*name\s*\]",
    r"\[\s*position\s*\]",
    r"\[\s*title\s*\]",
    r"\[\s*contact\s+info(?:rmation)?\s*\]",
]


def _clean_business_label(business_name: str) -> str:
    """Trim duplicated trailing city tokens or noisy comma suffixes (e.g. 'Apollo Pharmacy INDRA NAGAR LUCKNOW, Lucknow')."""
    name = re.sub(r"\s+", " ", (business_name or "").strip())
    if "," in name:
        head, tail = name.rsplit(",", 1)
        if tail.strip() and tail.strip().lower() in head.lower():
            name = head.strip()
    return name


def _resolve_greeting(business_name: str, recipient_name: str = "") -> str:
    clean_rec = (recipient_name or "").strip()
    if clean_rec and "[" not in clean_rec and "]" not in clean_rec and "@" not in clean_rec:
        return f"Hello {clean_rec},"
    return f"Hello Team {_clean_business_label(business_name)},"


def sanitize_outreach_body(
    body: str,
    *,
    business_name: str,
    recipient_name: str = "",
    company_name: str = "AKA Innovations",
    company_url: str = "",
    audit_report_url: str = "",
) -> str:
    """
    Guarantee zero leaked template brackets ([Your Name], [Your Position], [Recipient's Name]),
    no literal markdown **bold** markers in plain-text emails, company-only sign-off,
    live view-only audit report link when available, and mandatory opt-out notice.
    """
    text = (body or "").strip()
    greeting = _resolve_greeting(business_name, recipient_name)

    # Strip markdown bold/heading syntax so plain-text emails never show literal '**' or '###'
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"(?m)^#{1,4}\s+", "", text)

    # Replace recipient placeholders with real greeting
    text = re.sub(
        r"^(?:dear|hello|hi)\s+\[[^\]]*\]\s*,?",
        greeting,
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\[\s*recipient['’]?s?\s+name\s*\]", recipient_name.strip() or f"Team {business_name}", text, flags=re.IGNORECASE)
    text = re.sub(r"\[\s*(?:clinic|business|school|company|client)['’]?s?\s+name\s*\]", business_name, text, flags=re.IGNORECASE)

    # Remove filler opener if LLM still sneaks it in
    text = re.sub(r"\bI hope this (?:email|message|note) finds you well\.?\s*", "", text, flags=re.IGNORECASE)

    # Strip any [Your Name] / [Your Position] / [Your Title] lines cleanly
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        low = line.strip()
        if any(re.fullmatch(pat, low, flags=re.IGNORECASE) for pat in _PLACEHOLDER_PATTERNS):
            continue
        new_line = line
        for pat in _PLACEHOLDER_PATTERNS:
            new_line = re.sub(pat, "", new_line, flags=re.IGNORECASE)
        cleaned_lines.append(new_line.rstrip())
    text = "\n".join(cleaned_lines)

    # Catch any remaining generic bracket placeholders except harmless citations
    text = re.sub(r"\[(?:insert|add|your|enter|link|url|date|time)[^\]]*\]", "", text, flags=re.IGNORECASE)

    # Strip old trailing sign-off & opt-out FIRST so we never accidentally strip the audit link
    opt_out = "If you prefer not to receive future emails from us, simply reply 'unsubscribe'."
    text = re.sub(r"(?i)best regards\s*,?[\s\S]*$", "", text).rstrip()
    text = re.sub(r"(?i)warm regards\s*,?[\s\S]*$", "", text).rstrip()
    text = re.sub(r"(?i)if you prefer not to receive future emails[\s\S]*$", "", text).rstrip()

    # Guarantee the live view-only audit report link is present above the sign-off whenever an audit exists
    if audit_report_url and audit_report_url not in text:
        text = text.rstrip() + f"\n\nFull View-Only Audit Report (no login required):\n{audit_report_url}"

    sig_lines = ["Best regards,", company_name.strip() or "AKA Innovations"]
    if company_url.strip():
        sig_lines.append(company_url.strip())
    sig_lines.append("")
    sig_lines.append(opt_out)

    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return f"{text}\n\n" + "\n".join(sig_lines)


def generate_outreach_draft(
    *,
    business_name: str,
    specialty: str,
    city: str,
    service_offering: str,
    audit_findings: list[dict[str, Any]] | None = None,
    has_website: bool = True,
    audit_metrics: dict[str, Any] | None = None,
    campaign_checks: list[dict[str, Any]] | None = None,
    online_presence: dict[str, Any] | None = None,
    messaging_prompt: str = "",
    reference_links: list[str] | None = None,
    company_profile: dict[str, Any] | None = None,
    matched_offering: dict[str, Any] | None = None,
    research_summary: str = "",
    sender_name: str = "",
    email_signature: str = "",
    booking_url: str = "",
    recipient_name: str = "",
    audit_report_url: str = "",
) -> dict[str, Any]:
    """
    Detailed, mini-proposal outreach generator (deterministic fallback).
    Zero placeholders, plain-text clean (no markdown **), company-only sign-off,
    campaign-fit readiness gaps prioritized first, live view-only audit link,
    and matched product/service deliverables from Company Brain.
    """
    clean_biz = _clean_business_label(business_name)
    spec_label = specialty.replace("_", " ").strip() if specialty else "business"
    city_label = city.strip() or "your city"
    metrics = audit_metrics or {}
    company_name = (company_profile or {}).get("company_name") or sender_name or "AKA Innovations"
    company_url = (company_profile or {}).get("website_url") or ""
    greeting = _resolve_greeting(clean_biz, recipient_name)

    missing_checks = [c for c in (campaign_checks or []) if c.get("status") != "found"]

    # 1. Context & View-Only Audit Summary (Campaign-fit & high-severity gaps FIRST)
    bullets: list[str] = []
    if metrics.get("is_social_only"):
        plat = metrics.get("social_platform") or "social media profile"
        bullets.append(
            f"[HIGH] No dedicated standalone website — only a {plat} is publicly listed, leaving no structured portal for offerings or disclosures."
        )
    elif metrics.get("is_placeholder"):
        bullets.append("[HIGH] Placeholder / Coming-Soon Page — the domain currently displays a placeholder screen instead of live services and enquiry details.")
    elif metrics.get("has_ssl") is False:
        bullets.append("[HIGH] Missing HTTPS/SSL — browsers can warn visitors that the site is not secure.")

    for c in missing_checks:
        if len(bullets) >= 4:
            break
        sev = str(c.get("severity") or "high").upper()
        lbl = str(c.get("label") or "").strip()
        if lbl:
            line = f"[{sev}] Missing {lbl} — not detected across crawled pages."
            if line not in bullets:
                bullets.append(line)

    if metrics.get("lcp_ms") is not None and float(metrics["lcp_ms"]) >= 3500 and len(bullets) < 5:
        perf_note = f", Lighthouse mobile performance {metrics['performance_score']}/100" if metrics.get("performance_score") is not None else ""
        bullets.append(
            f"[HIGH] Slow Mobile Load — main content takes ~{float(metrics['lcp_ms']) / 1000:.1f}s to appear{perf_note}, causing friction on mobile connections."
        )

    ordered_findings = sorted(
        list(audit_findings or []),
        key=lambda x: (
            0 if x.get("category") == "campaign_fit" else (1 if x.get("category") == "online_presence" else 2),
            {"high": 0, "medium": 1, "low": 2, "info": 3}.get(str(x.get("severity") or "info").lower(), 3),
        ),
    )
    for f in ordered_findings:
        if len(bullets) >= 4:
            break
        sev_lower = str(f.get("severity") or "info").lower()
        # Don't pad emails with low-severity SEO nits when campaign-fit gaps already tell the real story
        if missing_checks and sev_lower in {"low", "info"} and f.get("category") not in {"campaign_fit", "online_presence"}:
            continue
        title = str(f.get("title") or "").strip()
        if any(title.lower().replace("missing:", "").strip() in b.lower() for b in bullets):
            continue
        sev = sev_lower.upper()
        ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        observed = str(ev.get("observed") or f.get("finding") or "").strip()
        if title:
            line = f"[{sev}] {title}" + (f" — {observed[:140]}" if observed and observed.lower() not in title.lower() else "")
            if line not in bullets:
                bullets.append(line)

    if bullets:
        score_str = f" (overall audit score: {metrics['overall_score']}/100)" if metrics.get("overall_score") is not None else ""
        readiness_clause = (
            " and readiness for public transparency expectations"
            if missing_checks
            else ""
        )
        scope_label = "website and online presence" if online_presence else "online presence"
        intro = (
            f"We completed an automated review of {clean_biz}'s {scope_label} in {city_label}{score_str} "
            f"focused on {service_offering}{readiness_clause}. "
            f"Below is a short proposal outlining the gaps observed and how {company_name} can help."
        )
        findings_section = "Key Findings Observed:\n" + "\n".join(f"- {b}" for b in bullets[:4])
        if audit_report_url:
            findings_section += f"\n\nView Full Interactive Audit Report (view-only, no login required):\n{audit_report_url}"
        personalization_points = bullets[:4]
    elif not has_website:
        intro = (
            f"We noticed {clean_biz} ({spec_label} in {city_label}) does not currently have a dedicated public website listed, "
            f"so potential customers searching online cannot easily review your offerings, timings, or enquiry flow. "
            f"Below is a brief proposal on how {company_name} can help."
        )
        findings_section = (
            "Key Opportunity:\n"
            f"- No dedicated public website listed for {clean_biz} in {city_label}.\n"
            "- Visitors looking to compare services or reach out directly have limited online visibility."
        )
        personalization_points = ["No public website listed", f"{spec_label} in {city_label}"]
    else:
        intro = (
            f"We reviewed {clean_biz}'s online presence in {city_label} and put together a brief proposal "
            f"showing how {company_name} supports {spec_label} teams with faster digital operations and clearer customer journeys."
        )
        findings_section = (
            f"Full View-Only Audit Report:\n{audit_report_url}"
            if audit_report_url
            else f"Focus Area: Streamlining digital presence and customer workflows for {spec_label} operations."
        )
        personalization_points = [f"{spec_label} in {city_label}"]

    # 2. Matched Product / Proposed Solution
    off_name = (matched_offering or {}).get("name") or service_offering
    off_url = (matched_offering or {}).get("url") or ""
    off_summary = (matched_offering or {}).get("summary") or ""
    features = [str(x).strip() for x in ((matched_offering or {}).get("key_features") or [])[:4] if str(x).strip()]
    benefits = [str(x).strip() for x in ((matched_offering or {}).get("benefits") or [])[:3] if str(x).strip()]
    if missing_checks:
        plan_items = [str(c.get("recommendation") or "").strip() for c in missing_checks[:4] if str(c.get("recommendation") or "").strip()]
    else:
        plan_items = list(dict.fromkeys(benefits + features))[:4]
    if not plan_items:
        plan_items = [
            f"Fix the highest-impact gaps identified above for {clean_biz}",
            "Mobile-first experience with clear enquiry / WhatsApp actions",
            "Clean technical SEO, performance & security baseline",
        ]
    url_line = f"\nOffering Details: {off_url}" if off_url else ""
    summary_line = f"{off_summary}\n" if off_summary else ""
    proposal_section = (
        f"Proposed Solution — {off_name}:\n"
        f"{summary_line}"
        + "\n".join(f"- {item}" for item in plan_items[:4])
        + url_line
    )

    # 3. Clear Next Step
    clean_refs = [str(u).strip() for u in (reference_links or [])[:5] if str(u).strip().lower().startswith(("http://", "https://"))]
    ref_section = ""
    if clean_refs:
        ref_section = "Reference Guidelines:\n" + "\n".join(f"- {u}" for u in clean_refs)
    elif messaging_prompt.strip():
        ref_section = f"Focus Note:\n{messaging_prompt.strip()[:320]}"

    if booking_url:
        cta = (
            f"Next Step:\n"
            f"Reply 'yes' if you would like a tailored scope & timeline for {clean_biz}, "
            f"or schedule a brief 15-minute walkthrough here: {booking_url}"
        )
    else:
        cta = (
            f"Next Step:\n"
            f"Simply reply 'yes' to this email and we'll share a tailored scope, timeline, and priority fix list for {clean_biz} — no obligation."
        )

    subject = (
        f"{off_name} Proposal for {clean_biz}"
        if missing_checks
        else f"Website Proposal & Audit Report for {clean_biz}"
        if audit_report_url
        else f"{off_name} Proposal for {clean_biz}"
    )

    parts = [greeting, intro, findings_section, proposal_section]
    if ref_section:
        parts.append(ref_section)
    parts.append(cta)
    raw_body = "\n\n".join(parts)
    body = sanitize_outreach_body(
        raw_body,
        business_name=clean_biz,
        recipient_name=recipient_name,
        company_name=company_name,
        company_url=company_url,
        audit_report_url=audit_report_url,
    )

    return {
        "value_proposition": f"Short proposal matching {off_name} to {clean_biz}'s observed findings",
        "personalization_points": personalization_points,
        "email_subject": subject[:150],
        "email_body": body,
        "matched_offering_name": off_name,
        "match_reason": (matched_offering or {}).get("match_reason", "campaign service offering"),
    }


def normalize_whatsapp_digits(phone: str) -> str:
    """Normalize a phone number into digits suitable for wa.me links (defaults 10-digit Indian numbers to 91)."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10 and digits[0] in "6789":
        return f"91{digits}"
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return f"91{digits[1:]}"
    return digits if len(digits) >= 10 else ""


def generate_whatsapp_proposal(
    *,
    business_name: str,
    specialty: str,
    city: str,
    service_offering: str,
    campaign_checks: list[dict[str, Any]] | None = None,
    online_presence: dict[str, Any] | None = None,
    has_website: bool = False,
    messaging_prompt: str = "",
    reference_links: list[str] | None = None,
    company_name: str = "AKA Innovations",
    company_url: str = "https://www.akainnovations.com",
    audit_report_url: str = "",
) -> dict[str, Any]:
    """
    Concise, plain-text WhatsApp proposal (70-140 words) designed for direct outreach when a business
    has NO email (or NO website yet). Frames missing website positively as a growth opportunity
    and includes any campaign-defined messaging guidance & verified reference links.
    """
    clean_biz = _clean_business_label(business_name)
    city_label = city.strip() or "your city"
    missing_labels = [str(c.get("label") or "").strip() for c in (campaign_checks or []) if c.get("status") != "found" and c.get("label")]
    feature_bullets = missing_labels[:3] if missing_labels else [
        "Mobile-first website with your services, timings & location",
        "Direct WhatsApp enquiry & customer trust signals",
        "Search visibility on Google for local customers",
    ]
    if not has_website:
        opener = (
            f"Hi Team {clean_biz}, this is {company_name}. "
            f"We noticed you're growing in {city_label} and don't have a dedicated website listed yet — "
            f"which is a great opportunity to capture more local customers online."
        )
    else:
        opener = (
            f"Hi Team {clean_biz}, this is {company_name}. "
            f"We reviewed your online presence in {city_label} and spotted a few quick ways to strengthen "
            f"your digital visibility and customer trust."
        )

    bullets = "\n".join(f"- {item}" for item in feature_bullets)
    clean_refs = [str(u).strip() for u in (reference_links or [])[:3] if str(u).strip().lower().startswith(("http://", "https://"))]
    guidance_line = ""
    if messaging_prompt.strip():
        guidance_line = f"\n\n{messaging_prompt.strip()[:280]}"
    ref_line = ""
    if clean_refs:
        ref_line = "\nReference link" + ("s" if len(clean_refs) > 1 else "") + ":\n" + "\n".join(clean_refs)
    report_line = f"\n\nQuick view-only report: {audit_report_url}" if audit_report_url else ""
    url_line = f"\n{company_url}" if company_url else ""
    body = (
        f"{opener}"
        f"{guidance_line}"
        f"{ref_line}\n\n"
        f"We help businesses like yours launch {service_offering}:\n"
        f"{bullets}"
        f"{report_line}\n\n"
        f"Reply YES if you'd like a quick preview & timeline — no obligation.\n\n"
        f"{company_name}{url_line}\n"
        f"(Reply STOP to opt out.)"
    )
    return {
        "value_proposition": f"WhatsApp proposal for {service_offering} targeting {clean_biz}",
        "personalization_points": [
            "No dedicated website yet" if not has_website else "Online presence review",
            *feature_bullets[:2],
        ],
        "email_subject": f"WhatsApp Proposal: {clean_biz}"[:150],
        "email_body": body,
        "matched_offering_name": service_offering,
        "match_reason": "no-website WhatsApp-first outreach" if not has_website else "WhatsApp outreach",
        "channel": "whatsapp",
    }
