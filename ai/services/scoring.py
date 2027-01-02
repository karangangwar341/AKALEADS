from __future__ import annotations

from typing import Any


WEIGHTS: dict[str, int] = {
    "industry_relevance": 20,
    "website_gap": 25,
    "service_fit": 20,
    "contact_quality": 15,
    "geographic_fit": 10,
    "business_viability": 10,
}

PRIORITY_CITIES = {"lucknow", "delhi", "new delhi", "noida", "gurugram", "gurgaon", "ghaziabad", "faridabad", "dehradun"}
HIGH_FIT_CATEGORIES = {
    "school", "preschool", "college", "coaching",
    "pharmacy", "plastic_surgery", "dermatology", "dental", "orthopedics", "ophthalmology", "ivf", "cardiology", "cosmetic",
    "restaurant", "hotel", "cafe", "salon", "gym",
    "real_estate", "interior_design", "jewellery", "retail", "supermarket",
    "law_firm", "accounting", "manufacturing", "logistics",
}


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
    """Deterministic weighted scoring engine adaptable across any industry."""
    spec_key = (specialty or "general").lower().replace(" ", "_")
    city_key = (city or "").lower().strip()

    industry_relevance = 92.0 if spec_key in HIGH_FIT_CATEGORIES else 75.0
    if not website_url:
        website_gap = 98.0
        website_reason = "No website URL on record — highest-priority opportunity for a new website or portal"
    elif audit_score is None:
        website_gap = 60.0
        website_reason = "Website present but not yet audited"
    else:
        website_gap = round(max(15.0, min(100.0, 100.0 - audit_score + 15.0)), 1)
        website_reason = f"Audit score {audit_score}/100 indicates measurable improvement potential"

    service_fit = 95.0 if not website_url else (90.0 if (audit_score is not None and audit_score < 75) else 70.0)
    contact_quality = 95.0 if (has_email and has_phone) else 72.0 if has_email else 50.0 if has_phone else 20.0
    geographic_fit = 95.0 if city_key in PRIORITY_CITIES else 65.0
    business_viability = 85.0 if verified else 68.0

    factors = {
        "industry_relevance": industry_relevance,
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
            "industry_relevance": f"Category '{specialty}' in AKA target B2B segment",
            "website_gap": website_reason,
            "service_fit": "Strong fit for website, portal, or software development" if service_fit >= 85 else "Moderate optimization fit",
            "contact_quality": "Both email and phone available" if (has_email and has_phone) else "Partial contact data available",
            "geographic_fit": f"{city or 'Unknown'} is a priority launch market" if geographic_fit >= 90 else f"{city or 'Unknown'} is outside primary launch cities",
            "business_viability": "Record manually verified" if verified else "Pending manual verification",
        },
        "total": total,
    }
    return total, breakdown
