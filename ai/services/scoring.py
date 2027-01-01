from __future__ import annotations

from typing import Any


WEIGHTS: dict[str, int] = {
    "healthcare_relevance": 20,
    "website_gap": 25,
    "service_fit": 20,
    "contact_quality": 15,
    "geographic_fit": 10,
    "business_viability": 10,
}

PRIORITY_CITIES = {"lucknow", "delhi", "new delhi", "noida", "gurugram", "gurgaon", "ghaziabad", "faridabad", "dehradun"}
HIGH_FIT_SPECIALTIES = {"plastic_surgery", "dermatology", "dental", "orthopedics", "ophthalmology", "ivf", "cardiology", "cosmetic"}


def calculate_opportunity_score(
    *,
    specialty: str = "general",
    city: str = "",
    website_url: str = "",
    audit_score: float | None = None,
    has_email: bool = False,
    has_phone: bool = False,
    verified: bool = False,
) -> tuple[float, dict[str, Any]]:
    """Deterministic weighted scoring engine matching Part 5.5 of the spec."""
    spec_key = (specialty or "general").lower().replace(" ", "_")
    city_key = (city or "").lower().strip()

    healthcare_relevance = 92.0 if spec_key in HIGH_FIT_SPECIALTIES else 75.0
    if not website_url:
        website_gap = 90.0
        website_reason = "No website URL on record — high opportunity for a new clinic site"
    elif audit_score is None:
        website_gap = 60.0
        website_reason = "Website present but not yet audited"
    else:
        website_gap = round(max(15.0, min(100.0, 100.0 - audit_score + 15.0)), 1)
        website_reason = f"Audit score {audit_score}/100 indicates measurable improvement potential"

    service_fit = 90.0 if (not website_url or (audit_score is not None and audit_score < 75)) else 70.0
    contact_quality = 95.0 if (has_email and has_phone) else 72.0 if has_email else 50.0 if has_phone else 20.0
    geographic_fit = 95.0 if city_key in PRIORITY_CITIES else 65.0
    business_viability = 85.0 if verified else 68.0

    factors = {
        "healthcare_relevance": healthcare_relevance,
        "website_gap": website_gap,
        "service_fit": service_fit,
        "contact_quality": contact_quality,
        "geographic_fit": geographic_fit,
        "business_viability": business_viability,
    }
    total = round(sum(factors[k] * w / 100.0 for k, w in WEIGHTS.items()), 2)
    breakdown = {
        "factors": factors,
        "weights": WEIGHTS,
        "explanations": {
            "healthcare_relevance": f"Specialty '{specialty}' in AKA healthcare target segment",
            "website_gap": website_reason,
            "service_fit": "Strong fit for doctor & clinic website development" if service_fit >= 85 else "Moderate optimization fit",
            "contact_quality": "Both email and phone available" if (has_email and has_phone) else "Partial contact data available",
            "geographic_fit": f"{city or 'Unknown'} is a priority launch market" if geographic_fit >= 90 else f"{city or 'Unknown'} is outside primary V1 launch cities",
            "business_viability": "Record manually verified" if verified else "Pending manual verification",
        },
        "total": total,
    }
    return total, breakdown
