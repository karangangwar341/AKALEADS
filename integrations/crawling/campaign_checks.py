from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

_SOCIAL_OR_DIRECTORY_HOSTS: list[tuple[str, str]] = [
    ("facebook.com", "Facebook page"),
    ("fb.com", "Facebook page"),
    ("instagram.com", "Instagram profile"),
    ("linkedin.com", "LinkedIn profile"),
    ("twitter.com", "X / Twitter profile"),
    ("x.com", "X / Twitter profile"),
    ("youtube.com", "YouTube channel"),
    ("youtu.be", "YouTube link"),
    ("justdial.com", "Justdial listing"),
    ("indiamart.com", "IndiaMART listing"),
    ("sulekha.com", "Sulekha listing"),
    ("practo.com", "Practo listing"),
    ("lybrate.com", "Lybrate listing"),
    ("zomato.com", "Zomato listing"),
    ("swiggy.com", "Swiggy listing"),
    ("linktr.ee", "Linktree page"),
    ("google.com", "Google listing"),
    ("business.site", "deprecated Google Business site"),
]


def is_social_or_directory_url(url: str) -> str | None:
    """Return a friendly platform label if URL is a social profile or directory listing rather than a standalone site."""
    if not url:
        return None
    host = (urlparse(url.strip()).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m."):
        host = host[2:]
    for domain, label in _SOCIAL_OR_DIRECTORY_HOSTS:
        if host == domain or host.endswith("." + domain):
            return label
    return None


def build_campaign_context_dict(campaign: Any | None) -> dict[str, Any] | None:
    """Extract a plain serializable dict from a Campaign ORM row."""
    if not campaign:
        return None
    return {
        "id": str(getattr(campaign, "id", "") or ""),
        "name": str(getattr(campaign, "name", "") or "").strip(),
        "description": str(getattr(campaign, "description", "") or "").strip(),
        "service_offering": str(getattr(campaign, "service_offering", "") or "").strip(),
        "target_industry": str(getattr(campaign, "target_industry", "") or "").strip(),
        "specialties": list(getattr(campaign, "specialties", None) or []),
        "qualification_criteria": dict(getattr(campaign, "qualification_criteria", None) or {}),
    }


def _has_any(hay: str, terms: tuple[str, ...]) -> bool:
    return any(t in hay for t in terms)


def _match_terms(text: str, keywords: list[str], extra_hrefs: str = "") -> list[str]:
    """Match keywords accurately using word boundaries so 'rs.' doesn't hit 'orders.' and 'd pharm' doesn't hit 'and pharmacy'."""
    combined = f"{text}\n{extra_hrefs}"
    hits: list[str] = []
    for kw in keywords:
        k = kw.lower().strip()
        if not k:
            continue
        if k in {"₹", "wa.me", "tel:", "mailto:"}:
            if k in combined:
                hits.append(kw)
        elif k in {"rs.", "inr"}:
            # Must look like an actual price figure (e.g. 'Rs. 120', 'Rs 50', 'INR 250')
            if re.search(rf"(?<![a-z]){re.escape(k)}\s*\d", combined):
                hits.append(kw)
        else:
            pattern = re.sub(r"\s+", r"\\s+", re.escape(k))
            if re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", combined):
                hits.append(kw)
    return hits


def _normalize_custom_checklist(raw_items: Any) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if not isinstance(raw_items, list):
        return checks
    for idx, item in enumerate(raw_items[:10]):
        if isinstance(item, str) and item.strip():
            label = item.strip()[:140]
            words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", label) if w.lower() not in {"the", "and", "for", "with", "public", "online", "page", "info", "list", "details", "show", "showing"}]
            if words:
                checks.append({
                    "key": f"custom_{idx + 1}",
                    "label": label,
                    "severity": "high",
                    "keywords": words[:10],
                    "recommendation": f"Add a clear, publicly accessible section for '{label}'.",
                })
        elif isinstance(item, dict) and str(item.get("label") or "").strip():
            label = str(item["label"]).strip()[:140]
            kws = [str(k).strip().lower() for k in (item.get("keywords") or []) if str(k).strip()]
            if not kws:
                kws = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", label)]
            sev = str(item.get("severity") or "high").lower()
            if sev not in {"high", "medium", "low"}:
                sev = "high"
            checks.append({
                "key": str(item.get("key") or f"custom_{idx + 1}")[:60],
                "label": label,
                "severity": sev,
                "keywords": kws[:16],
                "recommendation": str(item.get("recommendation") or f"Add a clear, publicly accessible section for '{label}'.").strip()[:240],
            })
    return checks


_PHARMACY_CHECKS: list[dict[str, Any]] = [
    {
        "key": "medicine_catalog",
        "label": "Public medicine catalog / available stock list",
        "severity": "high",
        "keywords": ["medicine catalog", "medicine catalogue", "catalogue", "catalog", "drug list", "search medicine", "search medicines", "order medicine", "order medicines", "buy medicine", "buy medicines", "generic medicine", "add to cart", "pharma product", "otc", "tablets", "syrups", "capsules"],
        "recommendation": "Publish a searchable, easy-to-update list of available medicines and OTC stock so customers can check availability online.",
    },
    {
        "key": "price_transparency",
        "label": "Medicine price / MRP / buying-selling rate transparency",
        "severity": "high",
        "keywords": ["mrp", "buying price", "selling price", "rate list", "price list", "unit price", "₹", "rs.", "inr", "price transparency"],
        "recommendation": "Display transparent pricing (MRP and applicable buying/selling price details where relevant) alongside listed medicines.",
    },
    {
        "key": "pharmacist_credentials",
        "label": "Registered pharmacist name & credentials displayed",
        "severity": "high",
        "keywords": ["registered pharmacist", "chief pharmacist", "pharmacist name", "b.pharm", "b pharm", "d.pharm", "d pharm", "m.pharm", "m pharm", "pharmacy council", "pci reg", "pharmacist"],
        "recommendation": "Display the registered pharmacist's name, qualification, and registration details prominently to build customer trust and transparency readiness.",
    },
    {
        "key": "drug_license_compliance",
        "label": "Drug license / regulatory compliance & disclosure details",
        "severity": "high",
        "keywords": ["drug license", "drug licence", "dl no", "license no", "licence no", "form 20", "form 21", "gstin", "gst no", "cdsco", "public disclosure", "retail drug license"],
        "recommendation": "Add a dedicated store compliance section showing drug license / registration info and store policies (verify applicable official guidelines before publishing).",
    },
    {
        "key": "pharmacy_convenience",
        "label": "Store timings, prescription upload & direct WhatsApp / order flow",
        "severity": "medium",
        "keywords": ["upload prescription", "prescription", "store timing", "opening hours", "open now", "24x7", "24/7", "home delivery", "whatsapp", "wa.me", "order online", "refill"],
        "recommendation": "Expose store hours, prescription upload or enquiry, and a direct WhatsApp/call CTA for faster local orders.",
    },
]

_SCHOOL_CHECKS: list[dict[str, Any]] = [
    {
        "key": "fee_structure",
        "label": "Public fee structure / tuition transparency",
        "severity": "high",
        "keywords": ["fee structure", "tuition fee", "annual fee", "fees", "fee schedule", "prospectus", "₹", "rs."],
        "recommendation": "Publish a clear annual fee structure and downloadable prospectus for prospective parents.",
    },
    {
        "key": "mandatory_disclosure",
        "label": "Mandatory public disclosure & board affiliation details",
        "severity": "high",
        "keywords": ["mandatory disclosure", "mandatory public disclosure", "cbse", "icse", "isc", "affiliation no", "affiliation number", "school code", "udise", "noc", "recognition certificate", "appendix ix"],
        "recommendation": "Add a dedicated Mandatory Public Disclosure page with affiliation, recognition, and statutory documents.",
    },
    {
        "key": "online_admissions",
        "label": "Online admissions & enquiry workflow",
        "severity": "high",
        "keywords": ["admission", "admissions", "apply online", "enquiry form", "enrollment", "enrolment", "registration form"],
        "recommendation": "Offer a guided online admission enquiry form with clear age criteria, dates, and WhatsApp follow-up.",
    },
    {
        "key": "faculty_principal",
        "label": "Principal message & faculty directory",
        "severity": "medium",
        "keywords": ["principal", "faculty", "teachers", "headmaster", "management committee", "staff"],
        "recommendation": "Showcase the principal profile, leadership, and qualified faculty to build parent confidence.",
    },
    {
        "key": "parent_portal",
        "label": "Parent / student login portal or ERP access",
        "severity": "medium",
        "keywords": ["parent portal", "student portal", "erp login", "login", "fee payment", "online fee", "student login", "lms"],
        "recommendation": "Link an integrated parent/student portal for attendance, notices, report cards, and online fee payment.",
    },
]

_CLINIC_CHECKS: list[dict[str, Any]] = [
    {
        "key": "appointment_booking",
        "label": "Online appointment booking / scheduling CTA",
        "severity": "high",
        "keywords": ["book appointment", "appointment", "book now", "schedule", "consultation", "teleconsult", "video consult", "wa.me"],
        "recommendation": "Add a prominent mobile-friendly appointment booking or WhatsApp consultation CTA above the fold.",
    },
    {
        "key": "doctor_credentials",
        "label": "Doctor profiles, qualifications & medical registration",
        "severity": "high",
        "keywords": ["mbbs", "md", "ms", "bds", "mds", "dnb", "fellowship", "dr.", "our doctors", "medical council", "registration no", "mci", "nmc"],
        "recommendation": "List each doctor's qualifications, specialty, years of experience, and registration details clearly.",
    },
    {
        "key": "treatments_services",
        "label": "Dedicated treatments / specialties overview",
        "severity": "medium",
        "keywords": ["treatment", "treatments", "procedure", "procedures", "services", "specialties", "department", "conditions treated"],
        "recommendation": "Create focused pages explaining key treatments, patient preparation, and expected care timelines.",
    },
    {
        "key": "clinic_hours_fees",
        "label": "Consultation timings, location & fee/package clarity",
        "severity": "medium",
        "keywords": ["timings", "hours", "consultation fee", "opd", "location", "directions", "google maps", "address", "fee"],
        "recommendation": "Publish clear OPD hours, map directions, and consultation fee or package guidance.",
    },
]

_RESTAURANT_CHECKS: list[dict[str, Any]] = [
    {
        "key": "menu_pricing",
        "label": "Public digital menu with prices",
        "severity": "high",
        "keywords": ["menu", "dishes", "starter", "main course", "₹", "rs.", "price", "veg", "non-veg"],
        "recommendation": "Publish a mobile-friendly HTML menu with clear pricing instead of hard-to-read images or PDFs.",
    },
    {
        "key": "ordering_reservation",
        "label": "Table reservation or direct ordering CTA",
        "severity": "high",
        "keywords": ["order online", "reserve", "reservation", "book a table", "delivery", "takeaway", "wa.me"],
        "recommendation": "Add direct table booking or commission-free WhatsApp/online ordering.",
    },
    {
        "key": "food_compliance",
        "label": "FSSAI license / hygiene & store timings",
        "severity": "medium",
        "keywords": ["fssai", "license", "hygiene", "open daily", "timings", "hours", "address"],
        "recommendation": "Display FSSAI registration details, operating hours, and location map prominently.",
    },
]

_REAL_ESTATE_CHECKS: list[dict[str, Any]] = [
    {
        "key": "property_catalog",
        "label": "Public property listings / floor plans",
        "severity": "high",
        "keywords": ["bhk", "floor plan", "property", "properties", "apartment", "villa", "plot", "project", "listings"],
        "recommendation": "Provide searchable project/property listings with clear layouts and availability status.",
    },
    {
        "key": "rera_disclosure",
        "label": "RERA registration & pricing transparency",
        "severity": "high",
        "keywords": ["rera", "price", "starting from", "sq.ft", "sq ft", "crore", "lakh", "₹", "brochure", "disclosure"],
        "recommendation": "Display RERA registration numbers, pricing ranges, and downloadable brochures for buyer trust.",
    },
    {
        "key": "site_visit_cta",
        "label": "Site visit booking & direct WhatsApp enquiry",
        "severity": "medium",
        "keywords": ["site visit", "book visit", "enquire", "callback", "wa.me", "contact"],
        "recommendation": "Enable one-tap site-visit scheduling and WhatsApp enquiry capture.",
    },
]

_GENERIC_TERM_BANK: list[tuple[tuple[str, ...], dict[str, Any]]] = [
    (("catalog", "catalogue", "inventory", "product list", "listing"), {
        "key": "public_catalog",
        "label": "Public searchable product/service catalog",
        "severity": "high",
        "keywords": ["catalog", "catalogue", "products", "inventory", "search", "browse", "categories", "list"],
        "recommendation": "Add a clean, searchable catalog so visitors can immediately browse available offerings.",
    }),
    (("price", "pricing", "rate", "cost", "fee", "transparency"), {
        "key": "price_transparency",
        "label": "Clear pricing / fee transparency",
        "severity": "high",
        "keywords": ["price", "pricing", "fee", "fees", "rate", "cost", "tariff", "₹", "rs.", "$", "inr", "mrp"],
        "recommendation": "Display clear pricing ranges, rates, or transparent fee guidance online.",
    }),
    (("license", "licence", "compliance", "guideline", "government", "disclosure", "registration", "certified"), {
        "key": "compliance_disclosure",
        "label": "Credentials, license & transparency disclosure section",
        "severity": "high",
        "keywords": ["license", "licence", "registration", "reg. no", "gstin", "certified", "accredited", "disclosure", "compliance", "policy"],
        "recommendation": "Include a dedicated section listing official credentials, registration numbers, and applicable public disclosures.",
    }),
    (("portal", "dashboard", "login", "erp", "self-service"), {
        "key": "customer_portal",
        "label": "Online portal / self-service access",
        "severity": "medium",
        "keywords": ["portal", "login", "dashboard", "sign in", "account", "self-service", "erp"],
        "recommendation": "Provide a simple customer or member portal for updates, requests, and records.",
    }),
    (("booking", "appointment", "schedule", "demo", "enquiry", "inquiry"), {
        "key": "booking_enquiry",
        "label": "Direct booking / enquiry workflow",
        "severity": "medium",
        "keywords": ["book", "booking", "appointment", "schedule", "demo", "enquire", "enquiry", "inquiry", "wa.me"],
        "recommendation": "Expose a frictionless online booking or enquiry form paired with direct contact options.",
    }),
]


def build_campaign_checklist(campaign_context: dict[str, Any] | None) -> list[dict[str, Any]]:
    """
    Build an industry-agnostic observable website checklist from campaign metadata.
    1) Honors explicit qualification_criteria['audit_checklist'] if configured.
    2) Adds matching domain preset checks (pharmacy, school, clinic, restaurant, real estate).
    3) Falls back to campaign-keyword derived checks for any custom campaign.
    """
    if not campaign_context:
        return []

    criteria = campaign_context.get("qualification_criteria") or {}
    custom = _normalize_custom_checklist(criteria.get("audit_checklist"))
    if custom:
        return custom

    blob = " ".join([
        str(campaign_context.get("name") or ""),
        str(campaign_context.get("service_offering") or ""),
        str(campaign_context.get("description") or ""),
        str(campaign_context.get("target_industry") or ""),
        " ".join(str(s) for s in (campaign_context.get("specialties") or [])),
    ]).lower()

    if _has_any(blob, ("pharmacy", "medical store", "medical shop", "chemist", "medicine", "pharmacist", "drug store", "drugstore", "apothecary")):
        return [dict(c) for c in _PHARMACY_CHECKS]
    if _has_any(blob, ("school", "academy", "college", "university", "cbse", "icse", "education", "student", "skoolconnect", "erp")):
        return [dict(c) for c in _SCHOOL_CHECKS]
    if _has_any(blob, ("clinic", "doctor", "dermatology", "dental", "dentist", "hospital", "orthopedic", "plastic surgery", "health connect", "patient")):
        return [dict(c) for c in _CLINIC_CHECKS]
    if _has_any(blob, ("restaurant", "cafe", "bakery", "catering", "food", "dining")):
        return [dict(c) for c in _RESTAURANT_CHECKS]
    if _has_any(blob, ("real estate", "property", "builder", "broker", "rera", "apartment")):
        return [dict(c) for c in _REAL_ESTATE_CHECKS]

    derived: list[dict[str, Any]] = []
    for triggers, spec in _GENERIC_TERM_BANK:
        if _has_any(blob, triggers):
            derived.append(dict(spec))
    return derived


def extract_searchable_text_and_hrefs(html: str) -> tuple[str, str]:
    """Return lowercased visible text + href values from HTML for accurate checklist evaluation."""
    if not html:
        return "", ""
    soup = BeautifulSoup(html, "html.parser")
    hrefs = " ".join((a.get("href") or "").lower() for a in soup.find_all("a", href=True))
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).lower()
    return text, hrefs


def evaluate_campaign_checklist(
    checklist: list[dict[str, Any]],
    *,
    combined_text: str,
    combined_hrefs: str,
    homepage_url: str,
    pages_checked: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Evaluate observable website presence of each campaign checklist item.
    Returns (campaign_checks, missing_finding_dicts).
    Never asserts legal non-compliance or unverified circular numbers.
    """
    if not checklist:
        return [], []

    checks_out: list[dict[str, Any]] = []
    finding_dicts: list[dict[str, Any]] = []
    scope = f"{pages_checked} crawled page(s)"

    for spec in checklist:
        hits = _match_terms(combined_text, spec["keywords"], combined_hrefs)
        found = len(hits) > 0
        if found:
            sample = ", ".join(hits[:4])
            ev_text = f"Detected on crawled pages (matched: {sample})"
        else:
            ev_text = f"Not detected in visible content across {scope}"

        record = {
            "key": spec["key"],
            "label": spec["label"],
            "status": "found" if found else "missing",
            "severity": spec["severity"],
            "category": "campaign_fit",
            "evidence": ev_text,
            "matched_terms": hits[:5],
            "recommendation": spec["recommendation"],
        }
        checks_out.append(record)

        if not found:
            finding_dicts.append({
                "category": "campaign_fit",
                "severity": spec["severity"],
                "title": f"Missing: {spec['label']}",
                "description": (
                    f"{spec['recommendation']} "
                    "(Observed website gap — verify exact official guidelines before claiming any statutory requirement.)"
                ),
                "page_url": homepage_url,
                "evidence": {
                    "observed": ev_text,
                    "source": "campaign checklist scan",
                    "scope": scope,
                    "check_key": spec["key"],
                    "keywords_checked": spec["keywords"][:8],
                },
                "fact_type": "observed",
                "confidence": 0.85,
            })

    return checks_out, finding_dicts


def compute_campaign_fit_score(checks: list[dict[str, Any]]) -> float | None:
    if not checks:
        return None
    found = sum(1 for c in checks if c.get("status") == "found")
    return round((found / len(checks)) * 100.0, 1)


def summarize_campaign_checks_for_prompt(checks: list[dict[str, Any]] | None) -> str:
    if not checks:
        return ""
    missing = [c for c in checks if c.get("status") != "found"]
    present = [c for c in checks if c.get("status") == "found"]
    lines = [
        f"Campaign Website Checklist ({len(present)}/{len(checks)} items detected on public website):"
    ]
    for c in missing:
        lines.append(f"- [MISSING / {str(c.get('severity') or 'medium').upper()}] {c.get('label')} — {c.get('evidence', '')}")
    for c in present:
        lines.append(f"- [FOUND] {c.get('label')} — {c.get('evidence', '')}")
    return "\n".join(lines)
