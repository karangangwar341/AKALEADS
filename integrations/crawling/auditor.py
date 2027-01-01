from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from integrations.crawling.crawl4ai_crawler import crawl_with_crawl4ai
from integrations.crawling.pagespeed import fetch_pagespeed_metrics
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

HIGH_VALUE_KEYWORDS = (
    "service",
    "treatment",
    "specialt",
    "department",
    "procedure",
    "appointment",
    "book",
    "contact",
    "about",
    "doctor",
    "team",
)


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


def select_priority_internal_links(base_url: str, html: str, max_extra: int = 3) -> list[str]:
    """Select high-value same-domain internal links (services, booking, contact, doctors)."""
    if max_extra <= 0:
        return []
    soup = BeautifulSoup(html, "html.parser")
    base_host = (urlparse(base_url).hostname or "").lower()
    base_norm = base_url.rstrip("/")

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
        hay = f"{candidate.lower()} {text}"
        score = sum(2 for kw in HIGH_VALUE_KEYWORDS if kw in hay)
        if score > scored.get(candidate, -1):
            scored[candidate] = score

    ranked = sorted(scored.items(), key=lambda item: (-item[1], len(item[0])))
    return [url for url, _ in ranked[:max_extra]]


def analyze_html_document(url: str, html: str, http_status: int, has_ssl: bool) -> WebsiteAuditResult:
    """Deterministic, evidence-backed analyzer for a single crawled HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    findings: list[AuditFindingData] = []
    parsed_host = (urlparse(url).hostname or "").lower()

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
    h1_tags = [h.get_text(strip=True) for h in soup.find_all("h1") if h.get_text(strip=True)]
    images = soup.find_all("img")
    missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())

    links = soup.find_all("a", href=True)
    internal_links: list[str] = []
    nav_texts: list[str] = []
    for a in links:
        href = a["href"].strip()
        txt = a.get_text(" ", strip=True).lower()
        nav_texts.append(txt)
        full = urljoin(url, href)
        if (urlparse(full).hostname or "").lower() == parsed_host:
            internal_links.append(full)

    body_text = soup.get_text(" ", strip=True).lower()
    has_appointment_journey = any(
        kw in t for t in nav_texts for kw in ("appointment", "book", "consult", "schedule", "enquiry", "inquiry")
    )
    has_contact_link = (
        any(kw in t for t in nav_texts for kw in ("contact", "call", "reach")) or "tel:" in html.lower()
    )
    has_service_pages = any(
        kw in lnk.lower()
        for lnk in internal_links
        for kw in ("service", "treatment", "specialt", "department", "procedure")
    )
    has_trust_signals = any(
        kw in body_text for kw in ("mbbs", "md", "ms", "experience", "qualified", "dr.", "board", "hospital", "clinic")
    )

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
                description="Serving a healthcare clinic site over plain HTTP triggers browser warnings and reduces visitor trust.",
                page_url=url,
                evidence={"observed": f"Final URL scheme is not https ({url})", "source": "HTTP response"},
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
                description="Prospective patients cannot reliably access this page.",
                page_url=url,
                evidence={"observed": f"HTTP status {http_status}", "source": "HTTP response"},
                confidence=0.99,
            )
        )

    if not viewport_tag:
        scores["mobile"] -= 45
        findings.append(
            AuditFindingData(
                category="mobile",
                severity="high",
                title="Missing mobile viewport meta tag",
                description="The page may not scale properly on smartphones, where most patients search for local doctors.",
                page_url=url,
                evidence={"observed": 'No <meta name="viewport"> found in HTML head', "source": "page HTML"},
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
                description="The HTML <title> tag is missing or lacks descriptive specialty and location terms.",
                page_url=url,
                evidence={"observed": f"title='{title_text}'", "source": "page HTML"},
                confidence=0.95,
            )
        )
    if not meta_desc:
        scores["seo"] -= 20
        findings.append(
            AuditFindingData(
                category="seo",
                severity="medium",
                title="Missing meta description",
                description="Adding a concise meta description helps prospective patients understand services in search snippets.",
                page_url=url,
                evidence={"observed": 'No <meta name="description"> tag detected', "source": "page HTML"},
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
                evidence={"observed": 'No <link rel="canonical"> found', "source": "page HTML"},
                confidence=0.90,
            )
        )
    if len(h1_tags) == 0:
        scores["seo"] -= 15
        findings.append(
            AuditFindingData(
                category="seo",
                severity="medium",
                title="No primary H1 heading found",
                description="A clear H1 heading communicates the doctor's specialty and primary value proposition immediately.",
                page_url=url,
                evidence={"observed": "0 <h1> elements found on page", "source": "page HTML"},
                confidence=0.95,
            )
        )

    if not has_appointment_journey:
        scores["conversion"] -= 35
        findings.append(
            AuditFindingData(
                category="conversion",
                severity="high",
                title="Appointment journey is difficult to locate",
                description="Primary links do not expose an obvious appointment booking or enquiry call-to-action.",
                page_url=url,
                evidence={"observed": "No appointment/book/consult/enquiry link detected in anchor tags", "source": "page HTML"},
                confidence=0.91,
            )
        )
    if not has_contact_link:
        scores["conversion"] -= 25
        findings.append(
            AuditFindingData(
                category="conversion",
                severity="medium",
                title="Contact or call link not clearly exposed",
                description="Patients looking for clinic hours, directions, or phone contact may face unnecessary friction.",
                page_url=url,
                evidence={"observed": "No contact link or tel: href detected on page", "source": "page HTML"},
                confidence=0.89,
            )
        )

    if not has_service_pages:
        scores["content"] -= 30
        findings.append(
            AuditFindingData(
                category="content",
                severity="medium",
                title="No dedicated service or specialty pages linked",
                description="Linking individual treatments/departments improves patient clarity and service discovery.",
                page_url=url,
                evidence={
                    "observed": f"Checked {len(internal_links)} internal links; none matched service/treatment paths",
                    "source": "page HTML",
                },
                confidence=0.86,
            )
        )

    if images and missing_alt > 0:
        ratio = missing_alt / len(images)
        penalty = min(35.0, round(ratio * 40.0, 1))
        scores["accessibility"] -= penalty
        findings.append(
            AuditFindingData(
                category="accessibility",
                severity="medium" if ratio > 0.4 else "low",
                title=f"{missing_alt} of {len(images)} images missing alt text",
                description="Alt descriptions improve accessibility for screen-reader users and image context.",
                page_url=url,
                evidence={"observed": f"{missing_alt}/{len(images)} <img> elements lack non-empty alt attributes", "source": "page HTML"},
                confidence=0.98,
            )
        )

    if not has_trust_signals:
        scores["trust"] -= 25
        findings.append(
            AuditFindingData(
                category="trust",
                severity="low",
                title="Limited visible professional credentials on page",
                description="Highlighting doctor qualifications, registration, and experience reinforces patient trust.",
                page_url=url,
                evidence={"observed": "No standard credential markers (MBBS/MD/MS/experience) found in text", "source": "page HTML"},
                fact_type="hypothesis",
                confidence=0.72,
            )
        )

    clamped = {k: round(max(0.0, min(100.0, v)), 1) for k, v in scores.items()}
    overall = round(sum(clamped.values()) / len(clamped), 1)
    recommended = (
        "Healthcare Website Redesign & Appointment Flow"
        if overall < 65
        else "Service Page Architecture & Technical SEO Optimization"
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
            "h1_count": len(h1_tags),
            "internal_links_count": len(set(internal_links)),
            "images_total": len(images),
            "images_missing_alt": missing_alt,
            "extracted_emails": extract_contact_emails(html, soup),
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


async def run_website_audit(
    raw_url: str,
    timeout_seconds: int = 12,
    max_bytes: int = 2_000_000,
    max_pages: int = 4,
    pagespeed_api_key: str = "",
    use_browser_fallback: bool = True,
    force_browser: bool = False,
    browser_timeout_ms: int = 20000,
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
            recommended_service="New Clinic Website Development",
            summary=f"URL rejected by SSRF safety policy: {exc}",
            error_message=str(exc),
        )

    headers = {"User-Agent": "AKA-Growth-Engine-Auditor/0.2 (+https://akainnovations.in)"}
    crawled_pages: list[dict[str, Any]] = []
    crawler_engine = "httpx"
    markdown_excerpt = ""
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds, headers=headers) as client:
            final_url, status_code, html = await _fetch_html_safe(client, safe_url, max_bytes)

            if force_browser or (use_browser_fallback and _looks_like_js_shell(html)):
                rendered = await crawl_with_crawl4ai(final_url, timeout_ms=browser_timeout_ms)
                if rendered and rendered.html:
                    final_url = rendered.final_url
                    status_code = rendered.http_status or status_code
                    html = rendered.html
                    markdown_excerpt = rendered.markdown_excerpt
                    crawler_engine = "crawl4ai"

            has_ssl = final_url.startswith("https://")
            home_result = analyze_html_document(final_url, html, status_code, has_ssl)
            crawled_pages.append({"url": final_url, "http_status": status_code, "score": home_result.overall_score, "engine": crawler_engine})

            extra_links = select_priority_internal_links(final_url, html, max_extra=max(0, max_pages - 1))
            seen_findings = {(f.category, f.title) for f in home_result.findings}
            all_emails: set[str] = set(home_result.page_metadata.get("extracted_emails") or [])

            for link in extra_links:
                try:
                    sub_final, sub_status, sub_html = await _fetch_html_safe(client, link, max_bytes)
                    sub_res = analyze_html_document(sub_final, sub_html, sub_status, sub_final.startswith("https://"))
                    crawled_pages.append({"url": sub_final, "http_status": sub_status, "score": sub_res.overall_score})
                    all_emails.update(sub_res.page_metadata.get("extracted_emails") or [])
                    for sf in sub_res.findings:
                        if (sf.category, sf.title) not in seen_findings or sf.severity == "high":
                            seen_findings.add((sf.category, sf.title))
                            home_result.findings.append(sf)
                except (UnsafeURLError, Exception):
                    continue

            home_result.page_metadata["extracted_emails"] = sorted(all_emails, key=_email_rank)[:10]

        psi = await fetch_pagespeed_metrics(final_url, api_key=pagespeed_api_key, strategy="mobile")
        if psi.status == "completed":
            home_result.page_metadata["pagespeed"] = psi.raw_summary
            if psi.performance_score is not None:
                home_result.category_scores["performance"] = psi.performance_score
                if psi.lcp_ms is not None and psi.lcp_ms > 2500:
                    home_result.findings.append(
                        AuditFindingData(
                            category="performance",
                            severity="high" if psi.lcp_ms > 4000 else "medium",
                            title=f"Slow Largest Contentful Paint ({round(psi.lcp_ms / 1000, 2)}s on mobile)",
                            description="Mobile visitors may leave before primary clinic information finishes rendering.",
                            page_url=final_url,
                            evidence={
                                "observed": f"LCP={psi.lcp_ms}ms, CLS={psi.cls}, INP={psi.inp_ms}ms",
                                "source": "PageSpeed Insights (mobile)",
                            },
                            confidence=0.96,
                        )
                    )
        else:
            home_result.page_metadata["pagespeed"] = {"status": psi.status, "note": psi.error_message}

        home_result.target_url = safe_url
        home_result.final_url = final_url
        home_result.pages_crawled = len(crawled_pages)
        home_result.page_metadata["crawled_pages"] = crawled_pages
        home_result.page_metadata["crawler_engine"] = crawler_engine
        if markdown_excerpt:
            home_result.page_metadata["markdown_excerpt"] = markdown_excerpt
        if home_result.category_scores:
            home_result.overall_score = round(
                sum(home_result.category_scores.values()) / len(home_result.category_scores), 1
            )
        high_count = sum(1 for f in home_result.findings if f.severity == "high")
        home_result.summary = (
            f"Audited {len(crawled_pages)} page(s) starting at {final_url}: "
            f"overall score {home_result.overall_score}/100 with {len(home_result.findings)} structured findings "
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
            recommended_service="Clinic Website Reliability & Redesign",
            summary=f"Unable to fetch website for audit: {exc}",
            error_message=str(exc),
        )
