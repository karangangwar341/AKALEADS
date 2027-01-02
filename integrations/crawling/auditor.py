from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from integrations.crawling.campaign_checks import (
    build_campaign_checklist,
    compute_campaign_fit_score,
    evaluate_campaign_checklist,
    extract_searchable_text_and_hrefs,
    is_social_or_directory_url,
)
from integrations.crawling.crawl4ai_crawler import crawl_with_crawl4ai
from integrations.crawling.online_presence import run_online_presence_audit
from integrations.crawling.pagespeed import PageSpeedMetrics, fetch_pagespeed_metrics
from integrations.crawling.ssrf import UnsafeURLError, validate_safe_url

_EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_IGNORED_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "sentry.io", "wixpress.com",
    "schema.org", "yourdomain.com", "domain.com", "email.com", "yoursite.com",
    "placeholder.com", "localhost",
}
_IGNORED_EMAIL_LOCAL_PREFIXES = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster")
_ROLE_EMAIL_PRIORITY = (
    "appointments", "appointment", "booking", "care", "reception", "clinic",
    "contact", "enquiry", "inquiry", "info", "hello", "desk", "help", "admin", "dr",
)


def _is_valid_business_email(addr: str) -> bool:
    email = addr.lower().strip().strip(".,;:()<>[]\"'")
    if not email or "@" not in email or ".." in email:
        return False
    local, domain = email.split("@", 1)
    if not local or not domain or "." not in domain:
        return False
    if any(domain == d or domain.endswith("." + d) for d in _IGNORED_EMAIL_DOMAINS):
        return False
    if domain.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")):
        return False
    if local.startswith(_IGNORED_EMAIL_LOCAL_PREFIXES):
        return False
    return len(email) <= 120


def _email_rank(email: str) -> tuple[int, int, str]:
    local = email.split("@", 1)[0]
    for idx, prefix in enumerate(_ROLE_EMAIL_PRIORITY):
        if local == prefix or local.startswith(prefix + ".") or local.startswith(prefix + "_"):
            return (0, idx, email)
    return (1, 99, email)


def extract_contact_emails(html: str, soup: BeautifulSoup | None = None) -> list[str]:
    """Extract and rank publicly listed business contact emails from HTML (mailto: + visible text)."""
    parsed = soup or BeautifulSoup(html, "html.parser")
    found: set[str] = set()

    for a in parsed.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if href.lower().startswith("mailto:"):
            raw = href[7:].split("?", 1)[0]
            for part in raw.split(","):
                cand = part.lower().strip().strip(".,;:()<>[]\"'")
                if _is_valid_business_email(cand):
                    found.add(cand)

    visible_text = parsed.get_text(" ", strip=True)
    for match in _EMAIL_REGEX.findall(visible_text):
        cand = match.lower().strip().strip(".,;:()<>[]\"'")
        if _is_valid_business_email(cand):
            found.add(cand)

    return sorted(found, key=_email_rank)[:10]


_DM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Doctor / Specialist", re.compile(r"\b(Dr\.?\s+[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,2})")),
    ("Principal / Head", re.compile(r"\b(?:Principal|Headmaster|Dean)[:\s\-]+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,2})")),
    ("Founder / Director", re.compile(r"\b(?:Founder|Co-Founder|Director|CEO|Managing Director|Proprietor)[:\s\-]+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,2})")),
    ("Pharmacist", re.compile(r"\b(?:Pharmacist|Chief Pharmacist)[:\s\-]+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,2})")),
]
_BAD_DM_WORDS = {"read more", "learn more", "book now", "contact us", "view profile", "know more", "our team"}


def extract_decision_maker_hints(html: str, soup: BeautifulSoup | None = None) -> list[dict[str, str]]:
    """Extract explicitly named public leaders/roles from HTML text (never invented; always unverified)."""
    parsed = soup or BeautifulSoup(html, "html.parser")
    text = parsed.get_text(" ", strip=True)
    seen: set[str] = set()
    results: list[dict[str, str]] = []
    for role, pattern in _DM_PATTERNS:
        for match in pattern.findall(text):
            name = re.sub(r"\s+", " ", match).strip(" ,.;:-")
            low = name.lower()
            if len(name) < 6 or len(name) > 50 or low in seen or any(b in low for b in _BAD_DM_WORDS):
                continue
            seen.add(low)
            results.append({"full_name": name, "role_title": role})
            if len(results) >= 6:
                return results
    return results

HIGH_VALUE_KEYWORDS = (
    "service",
    "treatment",
    "specialt",
    "department",
    "procedure",
    "program",
    "course",
    "admission",
    "menu",
    "product",
    "pricing",
    "price",
    "mrp",
    "fee",
    "catalog",
    "catalogue",
    "medicine",
    "pharmacist",
    "pharmacy",
    "drug",
    "license",
    "licence",
    "disclosure",
    "mandatory",
    "compliance",
    "certificate",
    "accredit",
    "policy",
    "gst",
    "rera",
    "appointment",
    "book",
    "enquir",
    "inquir",
    "contact",
    "about",
    "doctor",
    "team",
    "faculty",
)

_BOT_CHALLENGE_TITLE_MARKERS = (
    "just a moment",
    "checking your browser",
    "attention required",
    "access denied",
    "403 forbidden",
    "verify you are human",
    "one more step",
    "security check",
    "ddos protection",
    "bot verification",
)

_BOT_CHALLENGE_BODY_MARKERS = (
    "cf-browser-verification",
    "cf-challenge",
    "__cf_chl_",
    "checking your browser before accessing",
    "enable javascript and cookies to continue",
    "ki-cf-botcl",
    "managed challenge",
    "hcdn-challenge",
    "verify you are human",
)


def _detect_bot_challenge(http_status: int | None, html: str, soup: BeautifulSoup | None = None) -> str | None:
    """Detect Cloudflare/Hostinger/WAF bot-challenge pages so we never grade them as real websites."""
    parsed = soup or BeautifulSoup(html, "html.parser")
    title = (parsed.title.get_text(" ", strip=True) if parsed.title else "").lower()
    lower_html = (html or "").lower()
    if any(m in title for m in _BOT_CHALLENGE_TITLE_MARKERS):
        return f"Bot protection / WAF challenge page detected (title: '{title[:60]}')"
    if http_status in {403, 429, 503} and len(parsed.get_text(" ", strip=True)) < 1200:
        if any(m in lower_html for m in _BOT_CHALLENGE_BODY_MARKERS) or "cloudflare" in lower_html or "forbidden" in title:
            return f"Bot protection / HTTP {http_status} block page detected"
    if len(parsed.get_text(" ", strip=True)) < 900 and any(m in lower_html for m in ("__cf_chl_", "cf-browser-verification", "checking your browser before accessing")):
        return "Browser verification challenge page detected"
    return None


def _detect_placeholder_site(html: str, soup: BeautifulSoup | None = None) -> str | None:
    """Detect GoDaddy/Starfield/Namecheap 'Launching Soon' or parked placeholder websites."""
    parsed = soup or BeautifulSoup(html, "html.parser")
    for tag in parsed(["script", "style", "noscript", "svg"]):
        tag.decompose()
    visible = parsed.get_text(" ", strip=True).lower()
    headings = " ".join(h.get_text(" ", strip=True).lower() for h in parsed.find_all(["h1", "h2"]))
    lower_html = (html or "").lower()

    if len(visible) < 1600:
        for marker in ("launching soon", "coming soon", "under construction", "domain is for sale", "buy this domain", "parked free", "this domain is parked", "welcome to nginx", "apache2 ubuntu default page"):
            if marker in headings or marker in visible:
                return f"Placeholder / '{marker}' page detected ({len(visible)} chars visible text)"
    if len(visible) < 900 and ("starfield technologies" in lower_html or "godaddy" in lower_html):
        return f"Registrar placeholder / parking page detected ({len(visible)} chars visible text)"
    return None


@dataclass
class AuditFindingData:
    category: str
    severity: str
    title: str
    description: str
    page_url: str
    evidence: dict[str, Any] = field(default_factory=dict)
    fact_type: str = "observed"
    confidence: float = 0.92


@dataclass
class WebsiteAuditResult:
    target_url: str
    final_url: str
    status: str
    http_status: int | None
    has_ssl: bool
    overall_score: float
    category_scores: dict[str, float]
    page_metadata: dict[str, Any]
    pages_crawled: int
    recommended_service: str
    summary: str
    findings: list[AuditFindingData] = field(default_factory=list)
    error_message: str | None = None


def _normalize_internal_url(base_url: str, href: str) -> str | None:
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
        return None
    full, _ = urldefrag(urljoin(base_url, href.strip()))
    parsed = urlparse(full)
    if parsed.scheme not in {"http", "https"}:
        return None
    lower_path = parsed.path.lower()
    if any(
        lower_path.endswith(ext)
        for ext in (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".css", ".js", ".zip")
    ):
        return None
    return full.rstrip("/") if parsed.path in {"", "/"} else full


async def _fetch_sitemap_links(
    client: httpx.AsyncClient,
    base_url: str,
    max_bytes: int = 500_000,
    max_urls: int = 120,
) -> list[str]:
    """Fetch same-domain priority URLs from /sitemap.xml (SSRF-safe, skips assets/blog archives)."""
    parsed = urlparse(base_url)
    base_host = (parsed.hostname or "").lower()
    if not base_host:
        return []
    sitemap_url = f"{parsed.scheme}://{parsed.netloc}/sitemap.xml"
    try:
        safe_sm = validate_safe_url(sitemap_url)
        resp = await client.get(safe_sm, follow_redirects=False, timeout=6.0)
        if resp.status_code != 200 or not resp.content:
            return []
        raw = resp.content[:max_bytes].decode("utf-8", errors="ignore")
        locs = re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", raw, flags=re.IGNORECASE)
        urls: list[str] = []
        seen: set[str] = set()
        for loc in locs:
            norm = _normalize_internal_url(base_url, loc)
            if not norm or norm in seen:
                continue
            if (urlparse(norm).hostname or "").lower() != base_host:
                continue
            low = norm.lower()
            if any(skip in low for skip in ("/blog/", "/news/", "/tag/", "/author/", "/wp-content/", "/category/", "sitemap")):
                continue
            seen.add(norm)
            urls.append(norm)
            if len(urls) >= max_urls:
                break
        return urls
    except Exception:
        return []


def select_priority_internal_links(
    base_url: str,
    html: str,
    max_extra: int = 11,
    *,
    sitemap_urls: list[str] | None = None,
    extra_keywords: list[str] | None = None,
) -> list[str]:
    """Select high-value same-domain internal links from homepage anchors + sitemap.xml, prioritized by campaign keywords."""
    if max_extra <= 0:
        return []
    soup = BeautifulSoup(html, "html.parser")
    base_host = (urlparse(base_url).hostname or "").lower()
    base_norm = base_url.rstrip("/")
    extra_kw_set = {k.lower() for k in (extra_keywords or []) if len(k) >= 3}
    kw_pool = tuple(dict.fromkeys(list(HIGH_VALUE_KEYWORDS) + list(extra_kw_set)))

    def _score_hay(hay: str) -> int:
        return sum((4 if kw in extra_kw_set else 2) for kw in kw_pool if kw in hay)

    scored: dict[str, int] = {}
    for a in soup.find_all("a", href=True):
        candidate = _normalize_internal_url(base_url, a["href"])
        if not candidate:
            continue
        if (urlparse(candidate).hostname or "").lower() != base_host:
            continue
        if candidate.rstrip("/") == base_norm:
            continue
        text = a.get_text(" ", strip=True).lower()
        score = _score_hay(f"{candidate.lower()} {text}")
        if score > scored.get(candidate, -1):
            scored[candidate] = score

    for sm_url in sitemap_urls or []:
        if sm_url.rstrip("/") == base_norm:
            continue
        score = _score_hay(sm_url.lower())
        if score > scored.get(sm_url, -1):
            scored[sm_url] = score

    ranked = sorted(scored.items(), key=lambda item: (-item[1], len(item[0])))
    return [url for url, _ in ranked[:max_extra]]


def analyze_html_document(url: str, html: str, http_status: int, has_ssl: bool, *, is_subpage: bool = False) -> WebsiteAuditResult:
    """Deterministic, evidence-backed analyzer for a single crawled HTML page (industry-agnostic)."""
    soup = BeautifulSoup(html, "html.parser")
    findings: list[AuditFindingData] = []
    parsed_host = (urlparse(url).hostname or "").lower()
    scope_label = "subpage HTML" if is_subpage else "homepage HTML"

    # 1) Stop immediately if the response is a WAF / bot-protection challenge page
    bot_reason = _detect_bot_challenge(http_status, html, soup)
    if bot_reason:
        return WebsiteAuditResult(
            target_url=url,
            final_url=url,
            status="blocked",
            http_status=http_status,
            has_ssl=has_ssl,
            overall_score=0.0,
            category_scores={},
            page_metadata={"blocked_reason": bot_reason, "http_status": http_status},
            pages_crawled=1,
            recommended_service="Manual Review Required (Site Protected by Bot Filter)",
            summary=f"Audit paused for {url}: {bot_reason}. Do not cite automated findings until manually verified.",
            findings=[
                AuditFindingData(
                    category="technical",
                    severity="info",
                    title="Site blocked automated crawler (bot/WAF challenge)",
                    description="The site returned a firewall or browser verification page, so automated SEO/UX scoring was skipped to avoid false findings.",
                    page_url=url,
                    evidence={"observed": bot_reason, "source": "HTTP response", "scope": scope_label},
                    confidence=0.98,
                )
            ],
            error_message=bot_reason,
        )

    title_tag = soup.find("title")
    title_text = title_tag.get_text(strip=True) if title_tag else ""
    meta_desc_tag = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "description"})
    meta_desc = (meta_desc_tag.get("content") or "").strip() if meta_desc_tag else ""
    viewport_tag = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "viewport"})
    canonical_tag = soup.find(
        "link",
        attrs={
            "rel": lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])]
        },
    )
    og_title = soup.find("meta", attrs={"property": lambda v: v and v.lower() == "og:title"})
    og_image = soup.find("meta", attrs={"property": lambda v: v and v.lower() == "og:image"})
    has_schema_org = "application/ld+json" in html.lower() or "schema.org" in html.lower()
    script_count = len(soup.find_all("script"))
    html_kb = round(len(html.encode("utf-8", errors="ignore")) / 1024.0, 1)

    h1_tags = [h.get_text(" ", strip=True) for h in soup.find_all("h1") if h.get_text(" ", strip=True)]
    images = soup.find_all("img")
    missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())

    # 2) Detect parked / "Launching Soon" placeholder sites before normal scoring
    placeholder_reason = _detect_placeholder_site(html, BeautifulSoup(html, "html.parser")) if not is_subpage else None
    if placeholder_reason:
        return WebsiteAuditResult(
            target_url=url,
            final_url=url,
            status="completed",
            http_status=http_status,
            has_ssl=has_ssl,
            overall_score=20.0,
            category_scores={
                "technical": 60.0 if has_ssl else 20.0,
                "seo": 15.0,
                "mobile": 50.0 if viewport_tag else 10.0,
                "conversion": 0.0,
                "content": 0.0,
                "accessibility": 40.0,
                "trust": 10.0,
            },
            page_metadata={
                "title": title_text,
                "meta_description": meta_desc,
                "has_viewport": bool(viewport_tag),
                "has_canonical": bool(canonical_tag),
                "h1_count": len(h1_tags),
                "html_kb": html_kb,
                "script_count": script_count,
                "is_placeholder": True,
                "placeholder_reason": placeholder_reason,
                "extracted_emails": extract_contact_emails(html, soup),
            "decision_maker_hints": extract_decision_maker_hints(html, soup),
            },
            pages_crawled=1,
            recommended_service="New Website Design & Launch",
            summary=f"Audited {url}: {placeholder_reason}. High-priority lead for a complete website launch.",
            findings=[
                AuditFindingData(
                    category="content",
                    severity="high",
                    title="Website appears to be a placeholder / coming-soon page",
                    description="Visitors landing on this domain do not see real services, offerings, pricing, or enquiry options yet.",
                    page_url=url,
                    evidence={"observed": placeholder_reason, "source": scope_label, "scope": scope_label},
                    confidence=0.96,
                ),
                AuditFindingData(
                    category="conversion",
                    severity="high",
                    title="No live enquiry or contact journey on domain",
                    description="The placeholder page provides no clear way for prospective customers to enquire, book, or reach the business.",
                    page_url=url,
                    evidence={"observed": "Placeholder page detected with minimal content", "source": scope_label, "scope": scope_label},
                    confidence=0.95,
                ),
            ],
        )

    links = soup.find_all("a", href=True)
    internal_links: list[str] = []
    nav_texts: list[str] = []
    href_lowers: list[str] = []
    for a in links:
        href = a["href"].strip()
        href_lowers.append(href.lower())
        txt = a.get_text(" ", strip=True).lower()
        nav_texts.append(txt)
        full = urljoin(url, href)
        if (urlparse(full).hostname or "").lower() == parsed_host:
            internal_links.append(full)

    body_text = soup.get_text(" ", strip=True).lower()
    has_whatsapp = any(("wa.me/" in h or "api.whatsapp.com" in h) for h in href_lowers)
    has_cta_journey = (
        any(
            kw in t
            for t in nav_texts
            for kw in ("appointment", "book", "consult", "schedule", "enquiry", "inquiry", "admission", "quote", "demo", "order", "reserve", "get started")
        )
        or has_whatsapp
    )
    has_contact_link = (
        any(kw in t for t in nav_texts for kw in ("contact", "call", "reach", "locate", "visit"))
        or "tel:" in html.lower()
        or "mailto:" in html.lower()
        or has_whatsapp
    )
    has_service_pages = any(
        kw in lnk.lower()
        for lnk in internal_links
        for kw in ("service", "treatment", "specialt", "department", "procedure", "program", "course", "product", "solution", "menu", "admission", "pricing")
    )
    trust_markers = (
        "mbbs", "md,", "ms,", "dnb", "bds", "mds", "years of experience", "established",
        "since 19", "since 20", "iso ", "nabh", "cbse", "icse", "accredited", "certified",
        "privacy policy", "terms of service", "testimonials", "reviews", "gst", "license", "licensed",
    )
    has_trust_signals = sum(1 for kw in trust_markers if kw in body_text) >= 1 or has_schema_org

    scores = {
        "technical": 100.0,
        "seo": 100.0,
        "mobile": 100.0,
        "conversion": 100.0,
        "content": 100.0,
        "accessibility": 100.0,
        "trust": 100.0,
    }

    if not has_ssl:
        scores["technical"] -= 40
        findings.append(
            AuditFindingData(
                category="technical",
                severity="high",
                title="Website does not enforce HTTPS/SSL",
                description="Serving the site over plain HTTP triggers browser security warnings and reduces visitor trust.",
                page_url=url,
                evidence={"observed": f"Final URL scheme is not https ({url})", "source": "HTTP response", "scope": scope_label},
                confidence=0.99,
            )
        )
    if http_status >= 400:
        scores["technical"] -= 50
        findings.append(
            AuditFindingData(
                category="technical",
                severity="high",
                title=f"Page returned HTTP {http_status}",
                description="Prospective customers cannot reliably access this page.",
                page_url=url,
                evidence={"observed": f"HTTP status {http_status}", "source": "HTTP response", "scope": scope_label},
                confidence=0.99,
            )
        )
    if html_kb >= 350 or script_count >= 25:
        bloat_pen = 20 if (html_kb >= 600 or script_count >= 35) else 10
        scores["technical"] -= bloat_pen
        findings.append(
            AuditFindingData(
                category="technical",
                severity="medium" if bloat_pen >= 20 else "low",
                title=f"Heavy page payload ({html_kb} KB HTML, {script_count} scripts)",
                description="Large HTML documents and excessive script tags slow down initial page load on mobile connections.",
                page_url=url,
                evidence={"observed": f"{html_kb} KB raw HTML, {script_count} <script> tags", "source": scope_label, "scope": scope_label},
                confidence=0.95,
            )
        )

    if not viewport_tag:
        scores["mobile"] -= 45
        findings.append(
            AuditFindingData(
                category="mobile",
                severity="high",
                title="Missing mobile viewport meta tag",
                description="The page may not scale properly on smartphones, where most local customers browse.",
                page_url=url,
                evidence={"observed": 'No <meta name="viewport"> found in HTML head', "source": scope_label, "scope": scope_label},
                confidence=0.97,
            )
        )

    if not title_text or len(title_text) < 10:
        scores["seo"] -= 25
        findings.append(
            AuditFindingData(
                category="seo",
                severity="medium",
                title="Missing or overly short page title",
                description="The HTML <title> tag is missing or lacks descriptive category and location terms.",
                page_url=url,
                evidence={"observed": f"title='{title_text}'", "source": scope_label, "scope": scope_label},
                confidence=0.95,
            )
        )
    elif len(title_text) > 70:
        scores["seo"] -= 5
        findings.append(
            AuditFindingData(
                category="seo",
                severity="low",
                title=f"Page title is long ({len(title_text)} chars)",
                description="Search engines typically truncate titles longer than ~60–65 characters.",
                page_url=url,
                evidence={"observed": f"title='{title_text[:90]}' ({len(title_text)} chars)", "source": scope_label, "scope": scope_label},
                confidence=0.90,
            )
        )
    if not meta_desc:
        scores["seo"] -= 20
        findings.append(
            AuditFindingData(
                category="seo",
                severity="medium",
                title="Missing meta description",
                description="Adding a concise meta description helps prospective customers understand offerings in search snippets.",
                page_url=url,
                evidence={"observed": 'No <meta name="description"> tag detected', "source": scope_label, "scope": scope_label},
                confidence=0.95,
            )
        )
    if not canonical_tag:
        scores["seo"] -= 10
        findings.append(
            AuditFindingData(
                category="seo",
                severity="low",
                title="Canonical link tag not present",
                description="A canonical tag helps prevent duplicate URL indexing across www/non-www or parameter variants.",
                page_url=url,
                evidence={"observed": 'No <link rel="canonical"> found', "source": scope_label, "scope": scope_label},
                confidence=0.90,
            )
        )
    if len(h1_tags) == 0:
        scores["seo"] -= 20
        findings.append(
            AuditFindingData(
                category="seo",
                severity="medium",
                title="No primary H1 heading found",
                description="A clear H1 heading communicates the business's main offering and value proposition immediately.",
                page_url=url,
                evidence={"observed": "0 <h1> elements found on page", "source": scope_label, "scope": scope_label},
                confidence=0.95,
            )
        )
    elif len(h1_tags) > 1:
        scores["seo"] -= 5
        findings.append(
            AuditFindingData(
                category="seo",
                severity="low",
                title=f"Multiple H1 headings ({len(h1_tags)}) found",
                description="Using one primary H1 heading keeps page hierarchy clearer for search engines and screen readers.",
                page_url=url,
                evidence={"observed": f"Found {len(h1_tags)} <h1> tags: {', '.join(h1_tags[:3])[:120]}", "source": scope_label, "scope": scope_label},
                confidence=0.90,
            )
        )
    if not has_schema_org:
        scores["seo"] -= 8
        findings.append(
            AuditFindingData(
                category="seo",
                severity="low",
                title="No structured data (Schema.org / JSON-LD) detected",
                description="Adding LocalBusiness/Organization JSON-LD helps search engines display accurate address, hours, and category details.",
                page_url=url,
                evidence={"observed": "No application/ld+json block found", "source": scope_label, "scope": scope_label},
                confidence=0.90,
            )
        )
    if not og_title or not og_image:
        scores["seo"] -= 5
        findings.append(
            AuditFindingData(
                category="seo",
                severity="low",
                title="Incomplete Open Graph social preview tags",
                description="Missing og:title or og:image makes links look plain when shared on WhatsApp, LinkedIn, or social apps.",
                page_url=url,
                evidence={"observed": f"og:title={bool(og_title)}, og:image={bool(og_image)}", "source": scope_label, "scope": scope_label},
                confidence=0.92,
            )
        )

    if not is_subpage:
        if not has_cta_journey:
            scores["conversion"] -= 35
            findings.append(
                AuditFindingData(
                    category="conversion",
                    severity="high",
                    title="Clear enquiry or booking CTA not found",
                    description="Primary links do not expose an obvious enquiry, booking, admission, quote, or WhatsApp call-to-action.",
                    page_url=url,
                    evidence={"observed": "No booking/enquiry/quote/admission/WhatsApp CTA detected in anchor tags", "source": scope_label, "scope": scope_label},
                    confidence=0.90,
                )
            )
        if not has_contact_link:
            scores["conversion"] -= 25
            findings.append(
                AuditFindingData(
                    category="conversion",
                    severity="medium",
                    title="Contact or call link not clearly exposed",
                    description="Prospective customers looking for hours, directions, or phone contact may face unnecessary friction.",
                    page_url=url,
                    evidence={"observed": "No contact link, tel:, mailto:, or WhatsApp link detected on homepage", "source": scope_label, "scope": scope_label},
                    confidence=0.89,
                )
            )
        if not has_service_pages:
            scores["content"] -= 30
            findings.append(
                AuditFindingData(
                    category="content",
                    severity="medium",
                    title="No dedicated service, program, or offering pages linked",
                    description="Dedicated pages for individual services, programs, or products improve clarity and search discovery.",
                    page_url=url,
                    evidence={
                        "observed": f"Checked {len(internal_links)} internal links; none matched dedicated offering paths",
                        "source": scope_label,
                        "scope": scope_label,
                    },
                    confidence=0.86,
                )
            )

    if images and missing_alt > 0:
        ratio = missing_alt / len(images)
        penalty = min(60.0, round(ratio * 60.0, 1)) if len(images) >= 5 else min(35.0, round(ratio * 40.0, 1))
        scores["accessibility"] -= penalty
        findings.append(
            AuditFindingData(
                category="accessibility",
                severity="high" if (len(images) >= 8 and ratio >= 0.8) else "medium" if ratio > 0.35 else "low",
                title=f"{missing_alt} of {len(images)} images missing alt text",
                description="Alt descriptions improve accessibility for screen-reader users and give search engines image context.",
                page_url=url,
                evidence={"observed": f"{missing_alt}/{len(images)} <img> elements lack non-empty alt attributes", "source": scope_label, "scope": scope_label},
                confidence=0.98,
            )
        )

    if not is_subpage and not has_trust_signals:
        scores["trust"] -= 25
        findings.append(
            AuditFindingData(
                category="trust",
                severity="low",
                title="Limited visible trust or credibility signals",
                description="Highlighting credentials, accreditations, established history, customer reviews, or policies strengthens visitor trust.",
                page_url=url,
                evidence={"observed": "No explicit accreditation, credential, policy, review, or Schema.org signals detected", "source": scope_label, "scope": scope_label},
                fact_type="hypothesis",
                confidence=0.72,
            )
        )

    clamped = {k: round(max(0.0, min(100.0, v)), 1) for k, v in scores.items()}
    overall = round(sum(clamped.values()) / len(clamped), 1)
    recommended = (
        "Website Redesign & Conversion Flow"
        if overall < 65
        else "Performance, Technical SEO & Architecture Optimization"
        if overall < 82
        else "Conversion Rate & Performance Refinement"
    )
    high_count = sum(1 for f in findings if f.severity == "high")
    summary = (
        f"Audited {url}: overall score {overall}/100 with {len(findings)} structured findings "
        f"({high_count} high severity). Recommended AKA offering: {recommended}."
    )
    return WebsiteAuditResult(
        target_url=url,
        final_url=url,
        status="completed",
        http_status=http_status,
        has_ssl=has_ssl,
        overall_score=overall,
        category_scores=clamped,
        page_metadata={
            "title": title_text,
            "meta_description": meta_desc,
            "has_viewport": bool(viewport_tag),
            "has_canonical": bool(canonical_tag),
            "has_schema_org": has_schema_org,
            "has_og_tags": bool(og_title and og_image),
            "has_whatsapp_cta": has_whatsapp,
            "h1_count": len(h1_tags),
            "html_kb": html_kb,
            "script_count": script_count,
            "internal_links_count": len(set(internal_links)),
            "images_total": len(images),
            "images_missing_alt": missing_alt,
            "extracted_emails": extract_contact_emails(html, soup),
            "decision_maker_hints": extract_decision_maker_hints(html, soup),
        },
        pages_crawled=1,
        recommended_service=recommended,
        summary=summary,
        findings=findings,
    )


async def _fetch_html_safe(client: httpx.AsyncClient, raw_url: str, max_bytes: int) -> tuple[str, int, str]:
    safe_url = validate_safe_url(raw_url)
    resp = await client.get(safe_url, follow_redirects=False)
    hops = 0
    while resp.is_redirect and hops < 3:
        location = resp.headers.get("location")
        if not location:
            break
        next_url = validate_safe_url(urljoin(str(resp.url), location))
        resp = await client.get(next_url, follow_redirects=False)
        hops += 1
    final_url = str(resp.url)
    content = resp.content[:max_bytes].decode("utf-8", errors="ignore")
    return final_url, resp.status_code, content


def _looks_like_js_shell(html: str) -> bool:
    """Detect SPA / JS-rendered shells where static httpx HTML lacks real patient-facing content."""
    if not html or len(html) < 40:
        return True
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    visible_text = soup.get_text(" ", strip=True)
    if len(visible_text) < 250:
        lower = html.lower()
        spa_markers = ('id="root"', "id='root'", 'id="__next"', 'id="app"', "id='app'", "__nuxt", "data-reactroot", "ng-version")
        if any(m in lower for m in spa_markers) or len(visible_text) < 80:
            return True
    return False


_CATEGORY_WEIGHTS: dict[str, float] = {
    "campaign_fit": 22.0,
    "online_presence": 16.0,
    "performance": 20.0,
    "conversion": 14.0,
    "seo": 10.0,
    "technical": 10.0,
    "mobile": 8.0,
    "accessibility": 6.0,
    "content": 4.0,
    "trust": 4.0,
}


def compute_weighted_overall_score(category_scores: dict[str, float]) -> float:
    """Compute a weighted overall score emphasizing real performance, conversion, SEO, and technical health."""
    if not category_scores:
        return 0.0
    total_w = 0.0
    weighted_sum = 0.0
    for cat, val in category_scores.items():
        w = _CATEGORY_WEIGHTS.get(cat, 8.0)
        weighted_sum += float(val) * w
        total_w += w
    return round(weighted_sum / total_w, 1) if total_w > 0 else 0.0


def _finding_group_key(f: AuditFindingData) -> str:
    """Normalize dynamic numeric prefixes so repeated subpage findings group cleanly."""
    t = f.title.lower()
    if t.startswith("heavy page payload"):
        return f"{f.category}:heavy_payload"
    if t.startswith("page title is long"):
        return f"{f.category}:long_title"
    if t.startswith("multiple h1 headings"):
        return f"{f.category}:multiple_h1"
    if "images missing alt text" in t:
        return f"{f.category}:missing_alt"
    return f"{f.category}:{t}"


def _dedupe_findings(findings: list[AuditFindingData]) -> list[AuditFindingData]:
    """Group repeated identical finding classes across pages while preserving affected URLs."""
    sev_rank = {"high": 3, "medium": 2, "low": 1, "info": 0}
    grouped: dict[str, list[AuditFindingData]] = {}
    order: list[str] = []
    for f in findings:
        key = _finding_group_key(f)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(f)

    result: list[AuditFindingData] = []
    for key in order:
        items = grouped[key]
        if len(items) == 1:
            result.append(items[0])
            continue
        primary = sorted(
            items,
            key=lambda x: (
                0 if (x.evidence or {}).get("scope") == "homepage HTML" else 1,
                -sev_rank.get(x.severity, 0),
            ),
        )[0]
        extra_urls = [x.page_url for x in items if x.page_url != primary.page_url]
        unique_extra = list(dict.fromkeys(extra_urls))
        if unique_extra:
            obs = str((primary.evidence or {}).get("observed") or "")
            suffix = f" (+{len(unique_extra)} other page(s): {', '.join(unique_extra[:3])})"
            ev = dict(primary.evidence or {})
            ev["observed"] = f"{obs}{suffix}" if obs else suffix.strip()
            ev["affected_pages"] = [primary.page_url, *unique_extra]
            primary.evidence = ev
            if max(sev_rank.get(x.severity, 0) for x in items) > sev_rank.get(primary.severity, 0):
                primary.severity = max(items, key=lambda x: sev_rank.get(x.severity, 0)).severity
        result.append(primary)
    return result


def pick_recommended_service(
    overall_score: float,
    *,
    is_placeholder: bool = False,
    is_social_only: bool = False,
    psi_performance_score: float | None = None,
    psi_lcp_ms: float | None = None,
    campaign_offering: str = "",
    missing_campaign_checks: int = 0,
) -> str:
    if (is_social_only or is_placeholder) and campaign_offering:
        return campaign_offering
    if is_social_only:
        return "Dedicated Business Website & Launch"
    if is_placeholder:
        return "New Website Design & Launch"
    if missing_campaign_checks > 0 and campaign_offering:
        return campaign_offering
    if overall_score < 65:
        return "Website Redesign & Conversion Flow"
    if (psi_performance_score is not None and psi_performance_score < 70) or (psi_lcp_ms is not None and psi_lcp_ms > 4000):
        return "Performance & Mobile Speed Optimization"
    if overall_score < 82:
        return "Performance, Technical SEO & Architecture Optimization"
    return "Conversion Rate & Performance Refinement"


def run_no_website_online_presence_audit(
    *,
    lead_context: dict[str, Any],
    campaign_context: dict[str, Any] | None = None,
) -> WebsiteAuditResult:
    """
    Create a factual Online Presence audit for businesses with NO website yet.
    Frames the missing website positively as a top launch opportunity for the campaign offering.
    """
    biz = str(lead_context.get("business_name") or "Business").strip()
    city = str(lead_context.get("city") or "").strip()
    specialty = str(lead_context.get("specialty") or "").strip()
    campaign_offering = str((campaign_context or {}).get("service_offering") or "").strip()
    campaign_name = str((campaign_context or {}).get("name") or "").strip()
    checklist = build_campaign_checklist(campaign_context)

    checks_out = [
        {
            "key": spec["key"],
            "label": spec["label"],
            "status": "missing",
            "severity": spec["severity"],
            "category": "campaign_fit",
            "evidence": "No website listed yet — launching a dedicated site enables this directly.",
            "matched_terms": [],
            "recommendation": spec["recommendation"],
        }
        for spec in checklist
    ]

    findings: list[AuditFindingData] = [
        AuditFindingData(
            category="campaign_fit",
            severity="high",
            title="No dedicated business website listed yet (high-growth opportunity)",
            description=(
                f"{biz} does not currently have a public website listed, meaning local customers searching online "
                "cannot browse offerings, timings, pricing, or transparency details directly."
            ),
            page_url=f"no-website:{biz}",
            evidence={"observed": "No website URL on record for this business", "source": "online presence audit"},
            confidence=0.95,
        )
    ]

    presence_meta, pres_dicts = run_online_presence_audit(
        business_name=biz,
        city=city,
        specialty=specialty,
        website_url="",
        website_html="",
        business_email=str(lead_context.get("email") or ""),
        lead_sources=lead_context.get("lead_sources") or [],
        enable_web_search=bool(lead_context.get("enable_web_search", True)),
        enable_dns_check=False,
    )
    for fd in pres_dicts:
        findings.append(
            AuditFindingData(
                category=fd["category"],
                severity=fd["severity"],
                title=fd["title"],
                description=fd["description"],
                page_url=fd["page_url"],
                evidence=fd["evidence"],
                fact_type=fd["fact_type"],
                confidence=fd["confidence"],
            )
        )

    cat_scores: dict[str, float] = {"technical": 0.0, "seo": 0.0, "conversion": 0.0, "content": 0.0}
    if checks_out:
        cat_scores["campaign_fit"] = 0.0
    if presence_meta.get("score") is not None:
        cat_scores["online_presence"] = float(presence_meta["score"])

    recommended = campaign_offering or "New Website Design & Launch"
    overall = compute_weighted_overall_score(cat_scores)
    return WebsiteAuditResult(
        target_url=f"no-website://{re.sub(r'[^a-z0-9]+', '-', biz.lower()).strip('-') or 'business'}",
        final_url="",
        status="completed",
        http_status=None,
        has_ssl=False,
        overall_score=overall,
        category_scores=cat_scores,
        page_metadata={
            "is_no_website": True,
            "campaign_name": campaign_name,
            "campaign_offering": campaign_offering,
            "campaign_checks": checks_out,
            "campaign_fit_score": 0.0 if checks_out else None,
            "online_presence": presence_meta,
            "crawled_pages": [],
            "crawler_engine": "online_presence_only",
        },
        pages_crawled=0,
        recommended_service=recommended,
        summary=(
            f"Online presence audit for {biz} ({city}): no dedicated website listed yet (high-opportunity launch lead). "
            + (f"Online presence score: {presence_meta.get('score')}/100. " if presence_meta.get("score") is not None else "")
            + f"Recommended offering: {recommended}."
        ),
        findings=findings,
    )


async def run_website_audit(
    raw_url: str,
    timeout_seconds: int = 12,
    max_bytes: int = 2_000_000,
    max_pages: int = 12,
    pagespeed_api_key: str = "",
    use_browser_fallback: bool = True,
    force_browser: bool = False,
    browser_timeout_ms: int = 20000,
    campaign_context: dict[str, Any] | None = None,
    lead_context: dict[str, Any] | None = None,
) -> WebsiteAuditResult:
    try:
        safe_url = validate_safe_url(raw_url)
    except UnsafeURLError as exc:
        return WebsiteAuditResult(
            target_url=raw_url,
            final_url="",
            status="failed",
            http_status=None,
            has_ssl=False,
            overall_score=0.0,
            category_scores={},
            page_metadata={},
            pages_crawled=0,
            recommended_service="New Website Development",
            summary=f"URL rejected by SSRF safety policy: {exc}",
            error_message=str(exc),
        )

    campaign_offering = str((campaign_context or {}).get("service_offering") or "").strip()
    campaign_name = str((campaign_context or {}).get("name") or "").strip()
    checklist = build_campaign_checklist(campaign_context)

    social_platform = is_social_or_directory_url(safe_url)
    if social_platform:
        checks_out = [
            {
                "key": spec["key"],
                "label": spec["label"],
                "status": "missing",
                "severity": spec["severity"],
                "category": "campaign_fit",
                "evidence": f"No standalone website — only a {social_platform} is listed.",
                "matched_terms": [],
                "recommendation": spec["recommendation"],
            }
            for spec in checklist
        ]
        social_findings = [
            AuditFindingData(
                category="campaign_fit",
                severity="high",
                title=f"No dedicated standalone website (only {social_platform} listed)",
                description=(
                    f"Customers searching online only reach a third-party {social_platform}, which cannot host a structured catalog, "
                    "custom disclosures, or full search-friendly business information."
                ),
                page_url=safe_url,
                evidence={"observed": f"Listed URL resolves to {social_platform}: {safe_url}", "source": "URL classification"},
                confidence=0.98,
            )
        ]
        for c in checks_out[:4]:
            social_findings.append(
                AuditFindingData(
                    category="campaign_fit",
                    severity=c["severity"],
                    title=f"Missing: {c['label']}",
                    description=f"{c['recommendation']} (No standalone website available to host this publicly.)",
                    page_url=safe_url,
                    evidence={"observed": c["evidence"], "source": "campaign checklist scan", "check_key": c["key"]},
                    confidence=0.92,
                )
            )
        recommended = pick_recommended_service(
            15.0,
            is_social_only=True,
            campaign_offering=campaign_offering,
            missing_campaign_checks=len(checks_out),
        )
        cat_scores: dict[str, float] = {"technical": 25.0, "seo": 15.0, "conversion": 20.0, "content": 10.0}
        if checks_out:
            cat_scores["campaign_fit"] = 0.0
        presence_meta: dict[str, Any] = {}
        if lead_context:
            presence_meta, pres_dicts = run_online_presence_audit(
                business_name=str(lead_context.get("business_name") or ""),
                city=str(lead_context.get("city") or ""),
                specialty=str(lead_context.get("specialty") or ""),
                website_url=safe_url,
                website_html="",
                business_email=str(lead_context.get("email") or ""),
                lead_sources=lead_context.get("lead_sources") or [],
                enable_web_search=bool(lead_context.get("enable_web_search", True)),
                enable_dns_check=bool(lead_context.get("enable_dns_check", True)),
            )
            if presence_meta.get("score") is not None:
                cat_scores["online_presence"] = float(presence_meta["score"])
            for fd in pres_dicts:
                social_findings.append(
                    AuditFindingData(
                        category=fd["category"],
                        severity=fd["severity"],
                        title=fd["title"],
                        description=fd["description"],
                        page_url=fd["page_url"],
                        evidence=fd["evidence"],
                        fact_type=fd["fact_type"],
                        confidence=fd["confidence"],
                    )
                )
        return WebsiteAuditResult(
            target_url=safe_url,
            final_url=safe_url,
            status="completed",
            http_status=None,
            has_ssl=safe_url.startswith("https://"),
            overall_score=compute_weighted_overall_score(cat_scores),
            category_scores=cat_scores,
            page_metadata={
                "is_social_only": True,
                "social_platform": social_platform,
                "campaign_name": campaign_name,
                "campaign_offering": campaign_offering,
                "campaign_checks": checks_out,
                "campaign_fit_score": 0.0 if checks_out else None,
                "online_presence": presence_meta,
                "crawled_pages": [],
                "crawler_engine": "url_classifier",
            },
            pages_crawled=0,
            recommended_service=recommended,
            summary=(
                f"No dedicated standalone website found for {safe_url} (only a {social_platform}). "
                + (f"0/{len(checks_out)} campaign requirements met. " if checks_out else "")
                + f"Recommended offering: {recommended}."
            ),
            findings=social_findings,
        )

    headers = {"User-Agent": "AKA-Growth-Engine-Auditor/0.2 (+https://akainnovations.in)"}
    crawled_pages: list[dict[str, Any]] = []
    crawler_engine = "httpx"
    markdown_excerpt = ""
    combined_texts: list[str] = []
    combined_hrefs: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds, headers=headers) as client:
            final_url, status_code, html = await _fetch_html_safe(client, safe_url, max_bytes)

            bot_hit = _detect_bot_challenge(status_code, html)
            if force_browser or (use_browser_fallback and (bot_hit or _looks_like_js_shell(html))):
                rendered = await crawl_with_crawl4ai(final_url, timeout_ms=browser_timeout_ms)
                if rendered and rendered.html:
                    final_url = rendered.final_url
                    status_code = rendered.http_status or status_code
                    html = rendered.html
                    markdown_excerpt = rendered.markdown_excerpt
                    crawler_engine = "crawl4ai"

            has_ssl = final_url.startswith("https://")
            home_html_raw = html
            home_result = analyze_html_document(final_url, html, status_code, has_ssl, is_subpage=False)
            home_text, home_hrefs = extract_searchable_text_and_hrefs(html)
            combined_texts.append(home_text)
            if markdown_excerpt:
                combined_texts.append(markdown_excerpt.lower())
            combined_hrefs.append(home_hrefs)
            crawled_pages.append({"url": final_url, "http_status": status_code, "score": home_result.overall_score, "engine": crawler_engine, "status": home_result.status})

            if home_result.status == "blocked":
                home_result.target_url = safe_url
                home_result.final_url = final_url
                home_result.pages_crawled = 1
                home_result.page_metadata["crawled_pages"] = crawled_pages
                home_result.page_metadata["crawler_engine"] = crawler_engine
                return home_result

            extra_links: list[str] = []
            if not home_result.page_metadata.get("is_placeholder") and max_pages > 1:
                sitemap_urls = await _fetch_sitemap_links(client, final_url, max_bytes=min(500_000, max_bytes))
                camp_kws: list[str] = []
                for spec in checklist:
                    camp_kws.extend(spec.get("keywords") or [])
                extra_links = select_priority_internal_links(
                    final_url,
                    html,
                    max_extra=max(0, max_pages - 1),
                    sitemap_urls=sitemap_urls,
                    extra_keywords=camp_kws,
                )
            seen_findings = {(f.category, f.title) for f in home_result.findings}
            all_emails: set[str] = set(home_result.page_metadata.get("extracted_emails") or [])
            subpage_scores: dict[str, list[float]] = {k: [v] for k, v in home_result.category_scores.items()}

            # Crawl priority subpages concurrently (bounded to 3 to stay polite and fast)
            sub_sem = asyncio.Semaphore(3)

            async def _crawl_sub(link_url: str):
                async with sub_sem:
                    return await _fetch_html_safe(client, link_url, max_bytes)

            sub_results = await asyncio.gather(*(_crawl_sub(lnk) for lnk in extra_links), return_exceptions=True)
            for sub_item in sub_results:
                if isinstance(sub_item, Exception):
                    continue
                sub_final, sub_status, sub_html = sub_item
                try:
                    sub_res = analyze_html_document(sub_final, sub_html, sub_status, sub_final.startswith("https://"), is_subpage=True)
                    if sub_res.status == "blocked":
                        crawled_pages.append({"url": sub_final, "http_status": sub_status, "score": None, "status": "blocked"})
                        continue
                    sub_text, sub_hrefs = extract_searchable_text_and_hrefs(sub_html)
                    combined_texts.append(sub_text)
                    combined_hrefs.append(sub_hrefs)
                    crawled_pages.append({"url": sub_final, "http_status": sub_status, "score": sub_res.overall_score, "status": sub_res.status})
                    all_emails.update(sub_res.page_metadata.get("extracted_emails") or [])
                    for cat, val in sub_res.category_scores.items():
                        if cat in {"seo", "accessibility", "technical", "mobile"}:
                            subpage_scores.setdefault(cat, []).append(val)
                    for sf in sub_res.findings:
                        if (sf.category, sf.title) not in seen_findings or sf.severity == "high":
                            seen_findings.add((sf.category, sf.title))
                            home_result.findings.append(sf)
                except (UnsafeURLError, Exception):
                    continue

            if not home_result.page_metadata.get("is_placeholder"):
                for cat, vals in subpage_scores.items():
                    if len(vals) > 1:
                        weighted_avg = (vals[0] * 2.0 + sum(vals[1:])) / (2.0 + len(vals) - 1)
                        home_result.category_scores[cat] = round(weighted_avg, 1)

            home_result.page_metadata["extracted_emails"] = sorted(all_emails, key=_email_rank)[:10]

        if home_result.page_metadata.get("is_placeholder"):
            home_result.page_metadata["pagespeed"] = {
                "status": "skipped",
                "note": "Skipped for placeholder / coming-soon page",
            }
            psi = PageSpeedMetrics(status="skipped", error_message="Skipped for placeholder page")
        else:
            psi = await fetch_pagespeed_metrics(final_url, api_key=pagespeed_api_key, strategy="mobile", timeout_seconds=45)
        if psi.status == "completed":
            home_result.page_metadata["pagespeed"] = psi.raw_summary
            if psi.performance_score is not None:
                home_result.category_scores["performance"] = psi.performance_score
                if psi.performance_score < 70:
                    home_result.findings.append(
                        AuditFindingData(
                            category="performance",
                            severity="high" if psi.performance_score < 50 else "medium",
                            title=f"Low mobile Lighthouse Performance score ({psi.performance_score}/100)",
                            description="Google PageSpeed Insights indicates sluggish mobile loading that hurts bounce rate and search visibility.",
                            page_url=final_url,
                            evidence={
                                "observed": f"Performance={psi.performance_score}/100, LCP={psi.lcp_ms}ms, CLS={psi.cls}, INP={psi.inp_ms}ms",
                                "source": "PageSpeed Insights (mobile)",
                            },
                            confidence=0.98,
                        )
                    )
            if psi.lcp_ms is not None and psi.lcp_ms > 2500:
                home_result.findings.append(
                    AuditFindingData(
                        category="performance",
                        severity="high" if psi.lcp_ms > 4000 else "medium",
                        title=f"Slow Largest Contentful Paint ({round(psi.lcp_ms / 1000, 2)}s on mobile)",
                        description="Mobile visitors may leave before primary page content finishes rendering (Google 'Good' is <= 2.5s).",
                        page_url=final_url,
                        evidence={
                            "observed": f"LCP={psi.lcp_ms}ms, CLS={psi.cls}, INP={psi.inp_ms}ms",
                            "source": "PageSpeed Insights (mobile)",
                        },
                        confidence=0.98,
                    )
                )
            if psi.cls is not None and psi.cls > 0.1:
                home_result.findings.append(
                    AuditFindingData(
                        category="performance",
                        severity="high" if psi.cls > 0.25 else "medium",
                        title=f"Layout shift detected on mobile (CLS {psi.cls})",
                        description="Visible elements jump while loading, hurting usability (Google 'Good' is <= 0.1).",
                        page_url=final_url,
                        evidence={"observed": f"CLS={psi.cls}", "source": "PageSpeed Insights (mobile)"},
                        confidence=0.97,
                    )
                )
            if psi.seo_score is not None and "seo" in home_result.category_scores and not home_result.page_metadata.get("is_placeholder"):
                home_result.category_scores["seo"] = round(min(home_result.category_scores["seo"], (home_result.category_scores["seo"] + psi.seo_score) / 2.0), 1)
            if psi.accessibility_score is not None and "accessibility" in home_result.category_scores and not home_result.page_metadata.get("is_placeholder"):
                home_result.category_scores["accessibility"] = round(min(home_result.category_scores["accessibility"], (home_result.category_scores["accessibility"] + psi.accessibility_score) / 2.0), 1)
        else:
            home_result.page_metadata["pagespeed"] = {"status": psi.status, "note": psi.error_message}

        # Evaluate campaign-specific checklist items across homepage + crawled internal subpages
        campaign_checks_out: list[dict[str, Any]] = []
        missing_checks_count = 0
        if checklist:
            campaign_checks_out, missing_dicts = evaluate_campaign_checklist(
                checklist,
                combined_text="\n".join(combined_texts),
                combined_hrefs="\n".join(combined_hrefs),
                homepage_url=final_url,
                pages_checked=len(crawled_pages),
            )
            missing_checks_count = sum(1 for c in campaign_checks_out if c.get("status") != "found")
            fit_score = compute_campaign_fit_score(campaign_checks_out)
            if fit_score is not None:
                home_result.category_scores["campaign_fit"] = fit_score
            home_result.page_metadata["campaign_name"] = campaign_name
            home_result.page_metadata["campaign_offering"] = campaign_offering
            home_result.page_metadata["campaign_checks"] = campaign_checks_out
            home_result.page_metadata["campaign_fit_score"] = fit_score
            # Prepend campaign-fit gaps ahead of generic SEO nits so reviewers & AI drafts see them first
            camp_findings = [
                AuditFindingData(
                    category=fd["category"],
                    severity=fd["severity"],
                    title=fd["title"],
                    description=fd["description"],
                    page_url=fd["page_url"],
                    evidence=fd["evidence"],
                    fact_type=fd["fact_type"],
                    confidence=fd["confidence"],
                )
                for fd in missing_dicts
            ]
            home_result.findings = camp_findings + home_result.findings

        # Evaluate WHOLE online presence (social profiles, directories, brand search, email/DNS, Google reviews)
        if lead_context:
            effective_email = str(lead_context.get("email") or "").strip()
            if not effective_email:
                ext_emails = home_result.page_metadata.get("extracted_emails") or []
                effective_email = str(ext_emails[0]) if ext_emails else ""
            presence_meta, pres_dicts = run_online_presence_audit(
                business_name=str(lead_context.get("business_name") or ""),
                city=str(lead_context.get("city") or ""),
                specialty=str(lead_context.get("specialty") or ""),
                website_url=final_url,
                website_html=home_html_raw,
                business_email=effective_email,
                lead_sources=lead_context.get("lead_sources") or [],
                enable_web_search=bool(lead_context.get("enable_web_search", True)),
                enable_dns_check=bool(lead_context.get("enable_dns_check", True)),
            )
            home_result.page_metadata["online_presence"] = presence_meta
            if presence_meta.get("score") is not None:
                home_result.category_scores["online_presence"] = float(presence_meta["score"])
            pres_findings = [
                AuditFindingData(
                    category=fd["category"],
                    severity=fd["severity"],
                    title=fd["title"],
                    description=fd["description"],
                    page_url=fd["page_url"],
                    evidence=fd["evidence"],
                    fact_type=fd["fact_type"],
                    confidence=fd["confidence"],
                )
                for fd in pres_dicts
            ]
            # Place online_presence gaps right after campaign_fit gaps (ahead of generic SEO nits)
            insert_at = 0
            while insert_at < len(home_result.findings) and home_result.findings[insert_at].category == "campaign_fit":
                insert_at += 1
            home_result.findings = home_result.findings[:insert_at] + pres_findings + home_result.findings[insert_at:]

        home_result.target_url = safe_url
        home_result.final_url = final_url
        home_result.pages_crawled = len(crawled_pages)
        home_result.page_metadata["crawled_pages"] = crawled_pages
        home_result.page_metadata["crawler_engine"] = crawler_engine
        if markdown_excerpt:
            home_result.page_metadata["markdown_excerpt"] = markdown_excerpt
        home_result.findings = _dedupe_findings(home_result.findings)
        if home_result.category_scores and not home_result.page_metadata.get("is_placeholder"):
            home_result.overall_score = compute_weighted_overall_score(home_result.category_scores)
        home_result.recommended_service = pick_recommended_service(
            home_result.overall_score,
            is_placeholder=bool(home_result.page_metadata.get("is_placeholder")),
            psi_performance_score=psi.performance_score if psi.status == "completed" else None,
            psi_lcp_ms=psi.lcp_ms if psi.status == "completed" else None,
            campaign_offering=campaign_offering,
            missing_campaign_checks=missing_checks_count,
        )
        high_count = sum(1 for f in home_result.findings if f.severity == "high")
        psi_note = f" | Lighthouse Perf {psi.performance_score}/100" if psi.status == "completed" and psi.performance_score is not None else ""
        camp_note = ""
        if campaign_checks_out:
            found_count = len(campaign_checks_out) - missing_checks_count
            camp_note = f" | Campaign Checklist: {found_count}/{len(campaign_checks_out)} found"
        home_result.summary = (
            f"Audited {len(crawled_pages)} page(s) starting at {final_url}: "
            f"overall score {home_result.overall_score}/100{psi_note}{camp_note} with {len(home_result.findings)} structured findings "
            f"({high_count} high severity). Recommended AKA offering: {home_result.recommended_service}."
        )
        return home_result
    except Exception as exc:
        return WebsiteAuditResult(
            target_url=safe_url,
            final_url=safe_url,
            status="failed",
            http_status=None,
            has_ssl=safe_url.startswith("https://"),
            overall_score=0.0,
            category_scores={},
            page_metadata={"crawled_pages": crawled_pages},
            pages_crawled=len(crawled_pages),
            recommended_service="Website Reliability & Redesign",
            summary=f"Unable to fetch website for audit: {exc}",
            error_message=str(exc),
        )
