from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

WEIGHTS: dict[str, int] = {
    "digital_gap": 30,
    "service_fit": 20,
    "industry_relevance": 15,
    "contact_quality": 15,
    "geographic_fit": 10,
    "business_viability": 10,
}

PRIORITY_CITIES = {
    "lucknow",
    "delhi",
    "new delhi",
    "noida",
    "gurugram",
    "gurgaon",
    "ghaziabad",
    "faridabad",
    "dehradun",
}

HIGH_FIT_CATEGORIES = {
    "school", "preschool", "college", "coaching",
    "pharmacy", "plastic_surgery", "dermatology", "dental", "orthopedics", "ophthalmology", "ivf", "cardiology", "cosmetic",
    "restaurant", "hotel", "cafe", "salon", "gym",
    "real_estate", "interior_design", "jewellery", "retail", "supermarket",
    "law_firm", "accounting", "manufacturing", "logistics",
}

# Multi-city national chains & aggregators unlikely to buy bespoke SMB portals
_CHAIN_DOMAIN_MARKERS = (
    "apollopharmacy.in",
    "apollohospitals.com",
    "pharmeasy.in",
    "1mg.com",
    "netmeds.com",
    "medplusmart.com",
    "dawaadost.com",
    "truemeds.in",
    "wellnessforever.com",
    "fortishealthcare.com",
    "maxhealthcare.in",
    "medanta.org",
    "manipalhospitals.com",
    "narayanahealth.org",
    "practo.com",
    "justdial.com",
    "indiamart.com",
    "zomato.com",
    "swiggy.com",
    "dominos.co.in",
    "mcdonaldsindia.com",
    "starbucks.in",
)

_CHAIN_NAME_MARKERS = (
    "apollo pharmacy",
    "apollo hospital",
    "pharmeasy",
    "tata 1mg",
    "medplus",
    "netmeds",
    "dawaa dost",
    "dawaadost",
    "wellness forever",
    "fortis hospital",
    "max hospital",
    "max healthcare",
    "medanta",
    "order medicine online",
    "truemeds",
    "dominos",
    "domino's",
    "mcdonald",
    "starbucks",
    "kfc",
)

_CHAIN_PENALTY = 22.0


def detect_large_chain(business_name: str, website_url: str = "") -> str | None:
    """Return a short reason if the business looks like a national chain/aggregator unlikely to buy SMB services."""
    low_name = (business_name or "").lower().strip()
    for marker in _CHAIN_NAME_MARKERS:
        if marker in low_name:
            return f"Matches large chain/aggregator name ('{marker}')"
    if website_url:
        raw = website_url.strip()
        if "://" not in raw:
            raw = f"https://{raw}"
        host = (urlparse(raw).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        for dom in _CHAIN_DOMAIN_MARKERS:
            if host == dom or host.endswith("." + dom):
                return f"Matches national chain/aggregator domain ('{dom}')"
    return None


def calculate_opportunity_score(
    *,
    specialty: str = "general",
    city: str = "",
    website_url: str = "",
    audit_score: float | None = None,
    has_email: bool = False,
    has_phone: bool = False,
    verified: bool = False,
    business_name: str = "",
    campaign_fit_score: float | None = None,
    online_presence_score: float | None = None,
    google_rating: float | None = None,
    google_reviews: int | None = None,
    is_social_only: bool = False,
) -> tuple[float, dict[str, Any]]:
    """
    Deterministic, transparent opportunity scorer v2 (0-100), adaptable across any industry.
    Directly incorporates:
      - Website / no-website / social-only gap
      - Campaign checklist gap (campaign_fit_score) when audited
      - Whole online presence gap (online_presence_score) when audited
      - Contact reachability (email + phone)
      - Google Maps review volume / business activity when available
      - National chain / aggregator penalty so independent local businesses rank first
    """
    spec_key = (specialty or "general").lower().replace(" ", "_")
    city_key = (city or "").lower().strip()
    has_standalone_web = bool((website_url or "").strip()) and not is_social_only

    industry_relevance = 92.0 if spec_key in HIGH_FIT_CATEGORIES else 75.0

    # 1) Digital gap: blends website gap + campaign_fit gap + online_presence gap
    gap_parts: list[tuple[float, float]] = []
    reasons: list[str] = []
    if not has_standalone_web:
        gap_parts.append((0.6, 98.0))
        reasons.append(
            "Social-only page listed — no dedicated standalone website"
            if is_social_only
            else "No website URL on record — highest-priority launch opportunity"
        )
    elif audit_score is None:
        gap_parts.append((1.0, 62.0))
        reasons.append("Website present but not yet audited")
    else:
        web_gap = max(15.0, min(100.0, 100.0 - float(audit_score) + 15.0))
        gap_parts.append((0.45, web_gap))
        reasons.append(f"Audit score {audit_score}/100")

    if campaign_fit_score is not None:
        cf_gap = max(0.0, min(100.0, 100.0 - float(campaign_fit_score)))
        gap_parts.append((0.35, cf_gap))
        reasons.append(f"campaign-fit {round(float(campaign_fit_score))}% (gap {round(cf_gap)}%)")

    if online_presence_score is not None:
        op_gap = max(0.0, min(100.0, 100.0 - float(online_presence_score)))
        gap_parts.append((0.20, op_gap))
        reasons.append(f"online presence {round(float(online_presence_score))}/100")

    total_gw = sum(w for w, _ in gap_parts)
    digital_gap = round(sum(w * v for w, v in gap_parts) / total_gw, 1) if total_gw > 0 else 60.0

    # 2) Service fit
    if not has_standalone_web:
        service_fit = 96.0
    elif campaign_fit_score is not None and float(campaign_fit_score) < 60.0:
        service_fit = 94.0
    elif audit_score is not None and float(audit_score) < 75.0:
        service_fit = 90.0
    elif online_presence_score is not None and float(online_presence_score) < 60.0:
        service_fit = 86.0
    else:
        service_fit = 70.0

    # 3) Contact quality (reachable email or phone/WhatsApp)
    contact_quality = 95.0 if (has_email and has_phone) else (80.0 if has_email else (60.0 if has_phone else 20.0))

    # 4) Geographic fit
    geographic_fit = 95.0 if city_key in PRIORITY_CITIES else 65.0

    # 5) Business viability (manual verification + real Google Maps activity when present)
    business_viability = 86.0 if verified else 70.0
    viability_note = "Manually verified" if verified else "Unverified record"
    if google_reviews is not None:
        if google_reviews >= 50:
            business_viability = max(business_viability, 95.0)
        elif google_reviews >= 15:
            business_viability = max(business_viability, 88.0)
        elif google_reviews >= 3:
            business_viability = max(business_viability, 78.0)
        viability_note = f"{google_reviews} Google reviews" + (f" ({google_rating}★)" if google_rating is not None else "")

    factors = {
        "digital_gap": digital_gap,
        "service_fit": service_fit,
        "industry_relevance": industry_relevance,
        "contact_quality": contact_quality,
        "geographic_fit": geographic_fit,
        "business_viability": business_viability,
    }
    raw_total = sum(factors[k] * w / 100.0 for k, w in WEIGHTS.items())

    chain_reason = detect_large_chain(business_name, website_url)
    penalty = _CHAIN_PENALTY if chain_reason else 0.0
    total = round(max(0.0, min(100.0, raw_total - penalty)), 2)

    breakdown: dict[str, Any] = {
        "version": 2,
        "factors": factors,
        "weights": WEIGHTS,
        "is_large_chain": bool(chain_reason),
        "chain_penalty": penalty,
        "chain_reason": chain_reason or "",
        "explanations": {
            "digital_gap": " · ".join(reasons),
            "service_fit": "Strong fit for campaign offering" if service_fit >= 86 else "Moderate optimization fit",
            "industry_relevance": f"Category '{specialty}' in AKA target B2B segment",
            "contact_quality": "Both email and phone available" if (has_email and has_phone) else ("Email available" if has_email else ("Phone/WhatsApp available" if has_phone else "No direct contact stored")),
            "geographic_fit": f"{city or 'Unknown'} is a priority launch market" if geographic_fit >= 90 else f"{city or 'Unknown'} is outside primary launch cities",
            "business_viability": viability_note,
        },
        "total": total,
    }
    return total, breakdown
