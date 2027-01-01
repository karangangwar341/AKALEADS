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
