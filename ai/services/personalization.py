from __future__ import annotations

from typing import Any


def generate_outreach_draft(
    *,
    business_name: str,
    specialty: str,
    city: str,
    service_offering: str,
    audit_findings: list[dict[str, Any]] | None = None,
    has_website: bool = True,
    audit_metrics: dict[str, Any] | None = None,
    company_profile: dict[str, Any] | None = None,
    matched_offering: dict[str, Any] | None = None,
    research_summary: str = "",
    sender_name: str = "",
    email_signature: str = "",
    booking_url: str = "",
) -> dict[str, Any]:
    """
    Evidence-grounded, product-aware outreach generator (deterministic fallback).
    Uses stored Company Profile + matched offering + exact observed audit metrics/findings.
    Zero fabricated stats, rankings, or legal claims; always includes opt-out notice.
    """
    spec_label = specialty.replace("_", " ").strip() if specialty else "business"
    city_label = city.strip() or "your city"
    metrics = audit_metrics or {}
    company_name = (company_profile or {}).get("company_name") or sender_name or "AKA Innovations"
    sig = (email_signature or f"Best regards,\n{company_name}").strip()

    # 1. Concrete observed issues block (specific numbers & evidence, never vague filler)
    bullets: list[str] = []
    if metrics.get("is_placeholder"):
        bullets.append("Your domain currently appears to show a placeholder/coming-soon page instead of a live business website.")
    elif metrics.get("has_ssl") is False:
        bullets.append("The site does not appear to enforce HTTPS/SSL encryption yet.")
    if metrics.get("lcp_ms") is not None and float(metrics["lcp_ms"]) >= 3500:
        perf_note = (
            f" (Lighthouse mobile performance: {metrics['performance_score']}/100)"
            if metrics.get("performance_score") is not None
            else ""
        )
        bullets.append(
            f"On mobile, main content takes ~{float(metrics['lcp_ms']) / 1000:.1f}s to load{perf_note}, which can slow down first impressions."
        )
    for f in (audit_findings or []):
        if len(bullets) >= 3:
            break
        title = str(f.get("title") or "").strip()
        ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        observed = str(ev.get("observed") or f.get("finding") or "").strip()
        if title:
            line = f"{title} — {observed[:140]}" if observed and observed.lower() not in title.lower() else title
            if line not in bullets:
                bullets.append(line)

    if bullets:
        bullet_lines = "\n".join(f"- {pt}" for pt in bullets[:3])
        score_str = f" (audit score: {metrics['overall_score']}/100)" if metrics.get("overall_score") is not None else ""
        observation_block = (
            f"While reviewing {business_name}'s public website in {city_label}{score_str}, we noted a few specific areas worth tightening:\n{bullet_lines}"
        )
        personalization_points = bullets[:3]
    elif not has_website:
        observation_block = (
            f"We couldn't find a dedicated public website listed for {business_name} in {city_label}, "
            f"so prospective customers searching online may not easily find your core offerings, details, or enquiry path."
        )
        personalization_points = ["No public website listed", f"{spec_label} in {city_label}"]
    else:
        observation_block = (
            f"We came across {business_name} ({spec_label} in {city_label}) and wanted to share a practical idea "
            f"focused on streamlining digital discovery and customer enquiries."
        )
        personalization_points = [f"{spec_label} in {city_label}"]

    # 2. Matched product / offering value block
    off_name = (matched_offering or {}).get("name") or service_offering
    off_url = (matched_offering or {}).get("url") or ""
    features = [str(x).strip() for x in ((matched_offering or {}).get("key_features") or [])[:3] if str(x).strip()]
    benefits = [str(x).strip() for x in ((matched_offering or {}).get("benefits") or [])[:2] if str(x).strip()]
    if features or benefits:
        help_lines = "\n".join(f"- {item}" for item in (benefits + features)[:3])
        url_line = f" (details: {off_url})" if off_url else ""
        solution_block = (
            f"At {company_name}, our {off_name}{url_line} is built specifically to help {spec_label} teams address these gaps:\n{help_lines}"
        )
    else:
        url_line = f" ({off_url})" if off_url else ""
        solution_block = (
            f"At {company_name}, we help {spec_label} organizations with {off_name}{url_line} — "
            f"turning those gaps into a clearer, faster experience that makes it simple for visitors to reach your team."
        )

    # 3. Low-friction CTA
    if booking_url:
        cta_block = (
            f"If useful, I can send over the 1-page breakdown of what we found, or you can pick a quick 15-min slot here: {booking_url}"
        )
    else:
        cta_block = (
            "If useful, simply reply and I'll send over the concise 1-page breakdown of what we noticed (and how we'd prioritize the quickest wins)."
        )

    subj_hook = (
        f"Quick note on {business_name}'s website speed"
        if metrics.get("lcp_ms") is not None and float(metrics["lcp_ms"]) >= 4000
        else f"{off_name} idea for {business_name}"
        if matched_offering and matched_offering.get("name")
        else f"Specific website & digital note for {business_name}"
    )

    body = (
        f"Hello Team {business_name},\n\n"
        f"{observation_block}\n\n"
        f"{solution_block}\n\n"
        f"{cta_block}\n\n"
        f"{sig}\n"
        f"If you prefer not to receive future emails from us, simply reply 'unsubscribe'."
    )
    return {
        "value_proposition": f"Matched {off_name} to {business_name}'s observed {spec_label} needs",
        "personalization_points": personalization_points,
        "email_subject": subj_hook[:150],
        "email_body": body,
        "matched_offering_name": off_name,
        "match_reason": (matched_offering or {}).get("match_reason", "campaign service offering"),
    }
