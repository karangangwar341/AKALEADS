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
) -> dict[str, Any]:
    """
    Evidence-grounded outreach generator obeying Part 5.6 rules:
    - No fabricated rankings, statistics, or medical claims
    - No manipulative urgency
    - Only references verified/observed findings
    """
    spec_label = specialty.replace("_", " ").title() if specialty else "Healthcare"
    city_label = city.strip() or "your area"

    if audit_findings:
        top_points = [f["title"] for f in audit_findings[:2] if f.get("title")]
        bullet_lines = "\n".join(f"- {pt}" for pt in top_points)
        observation_block = (
            f"During a quick review of {business_name}'s public website, we noticed a couple of practical "
            f"areas that could make it easier for prospective patients to explore services and enquire:\n{bullet_lines}"
        )
        personalization_points = top_points
    elif not has_website:
        observation_block = (
            f"We noticed {business_name} in {city_label} doesn't appear to have a dedicated clinic website "
            f"listed publicly yet. Many {spec_label.lower()} patients look up treatments, timings, and doctor "
            f"credentials online before booking an appointment."
        )
        personalization_points = ["No public website listed", f"{spec_label} presence in {city_label}"]
    else:
        observation_block = (
            f"We came across {business_name} while researching {spec_label.lower()} clinics in {city_label} "
            f"and wanted to share a practical idea on improving service discovery and patient enquiry journeys."
        )
        personalization_points = [f"{spec_label} clinic in {city_label}"]

    subject = f"A website improvement note for {business_name}"
    body = (
        f"Hello Team {business_name},\n\n"
        f"{observation_block}\n\n"
        f"At AKA Innovations, we work on {service_offering.lower()} designed specifically for doctors and clinics "
        f"so visitors can clearly understand treatments and reach the clinic without friction.\n\n"
        f"If helpful, I can share a concise one-page summary of the specific observations we noted. "
        f"Please reply if you'd like me to send it over.\n\n"
        f"Best regards,\n"
        f"AKA Innovations\n"
        f"If you prefer not to receive future emails from us, simply reply 'unsubscribe'."
    )
    return {
        "value_proposition": f"Clearer service discovery and enquiry journey for {business_name}",
        "personalization_points": personalization_points,
        "email_subject": subject,
        "email_body": body,
    }
