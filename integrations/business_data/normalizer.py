from __future__ import annotations

import re
from urllib.parse import urlparse


def normalize_business_name(name: str) -> str:
    cleaned = name.lower().strip()
    cleaned = re.sub(r"\b(pvt\.?|ltd\.?|llp|inc\.?|dr\.?|clinic|hospital|centre|center|the)\b", " ", cleaned)
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip() or name.lower().strip()


def extract_domain(url: str) -> str:
    if not url:
        return ""
    candidate = url.strip()
    if not candidate.startswith(("http://", "https://")):
        candidate = f"https://{candidate}"
    try:
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower()
        return host[4:] if host.startswith("www.") else host
    except ValueError:
        return ""


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[-10:]
    return digits


def normalize_url(url: str) -> str:
    if not url:
        return ""
    candidate = url.strip()
    if not candidate.startswith(("http://", "https://")):
        candidate = f"https://{candidate}"
    return candidate


_GENERIC_TITLE_PATTERNS = (
    r"^best\s+",
    r"^top\s+",
    r"^no\.?\s*1\s+",
    r"^#1\s+",
    r"^leading\s+",
)
_GENERIC_ONLY_WORDS = {
    "best", "top", "no", "1", "leading", "dermatologist", "dermatology", "skin", "hair",
    "aesthetic", "treatment", "clinic", "clinics", "hospital", "hospitals", "doctor", "doctors",
    "dental", "dentist", "pharmacy", "medical", "store", "shop", "chemist", "school", "schools",
    "college", "coaching", "restaurant", "hotel", "salon", "gym", "care", "centre", "center",
    "in", "near", "me", "and", "of", "the", "for", "india", "lucknow", "dehradun", "delhi",
    "mumbai", "pune", "noida", "kanpur", "jaipur", "official", "website", "home", "welcome",
}


def _brand_from_domain(website_url: str) -> str:
    domain = extract_domain(website_url)
    if not domain:
        return ""
    base = domain.split(".")[0]
    base = re.sub(r"[-_]+", " ", base).strip()
    if len(base) < 3:
        return ""
    return base.title()


def clean_brand_name(raw_name: str, website_url: str = "", city: str = "") -> str:
    """
    Strip SEO page-title noise ('Best Dermatologist in Lucknow | ...') while preserving
    real business names. Falls back to a readable domain name when the title is purely generic.
    """
    text = (raw_name or "").strip()
    for sep in ("|", "—", "–", " - "):
        if sep in text:
            text = text.split(sep)[0].strip()
    for pat in _GENERIC_TITLE_PATTERNS:
        text = re.sub(pat, "", text, flags=re.IGNORECASE).strip()
    if city:
        text = re.sub(rf"\s+in\s+[^,|—–\-]*{re.escape(city.strip())}\b.*$", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(rf"\s+in\s+{re.escape(city.strip())}\b.*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\s+in\s+[A-Z][a-z]+(?:[,\s]+[A-Z][a-z]+){0,3}$", "", text).strip()

    tokens = [t for t in re.findall(r"[a-zA-Z0-9]+", text.lower()) if t]
    meaningful = [t for t in tokens if t not in _GENERIC_ONLY_WORDS and (not city or t != city.lower())]
    if not meaningful and website_url:
        dom_brand = _brand_from_domain(website_url)
        if dom_brand:
            return dom_brand
    return text[:140].strip() or _brand_from_domain(website_url) or raw_name.strip()
