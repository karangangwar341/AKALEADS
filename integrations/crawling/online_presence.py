from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from integrations.crawling.campaign_checks import is_social_or_directory_url
from integrations.search.duckduckgo import search_web

logger = logging.getLogger("aka.auditor.online_presence")

_SOCIAL_PLATFORMS: list[tuple[str, str]] = [
    ("instagram.com", "Instagram"),
    ("facebook.com", "Facebook"),
    ("fb.com", "Facebook"),
    ("linkedin.com", "LinkedIn"),
    ("youtube.com", "YouTube"),
    ("youtu.be", "YouTube"),
    ("twitter.com", "X / Twitter"),
    ("x.com", "X / Twitter"),
]

_DIRECTORY_PLATFORMS: list[tuple[str, str]] = [
    ("justdial.com", "Justdial"),
    ("practo.com", "Practo"),
    ("lybrate.com", "Lybrate"),
    ("indiamart.com", "IndiaMART"),
    ("sulekha.com", "Sulekha"),
    ("1mg.com", "Tata 1mg"),
    ("pharmeasy.in", "PharmEasy"),
    ("apollopharmacy.in", "Apollo Pharmacy"),
    ("zomato.com", "Zomato"),
    ("swiggy.com", "Swiggy"),
    ("magicbricks.com", "MagicBricks"),
    ("99acres.com", "99acres"),
    ("mouthshut.com", "MouthShut"),
    ("trustpilot.com", "Trustpilot"),
]

_FREE_WEBMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "yahoo.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "msn.com",
    "rediffmail.com",
    "icloud.com",
    "aol.com",
    "protonmail.com",
    "proton.me",
    "zoho.com",
}

_SHARE_URL_FRAGMENTS = (
    "/sharer",
    "/share?",
    "/share.php",
    "/intent/tweet",
    "dialog/share",
    "/plugins/",
    "/embed/",
    "addthis.com",
    "sharethis.com",
)


def _norm_host(url: str) -> str:
    if not url:
        return ""
    raw = url.strip()
    if "://" not in raw:
        raw = f"https://{raw}"
    host = (urlparse(raw).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _classify_host(host: str, table: list[tuple[str, str]]) -> str | None:
    if not host:
        return None
    for domain, label in table:
        if host == domain or host.endswith("." + domain):
            return label
    return None


def _is_relevant_result(business_name: str, title: str, url: str) -> bool:
    """Ensure a search result genuinely references this business (prevents random directory noise)."""
    tokens = [
        t
        for t in re.findall(r"[a-z0-9]{3,}", (business_name or "").lower())
        if t not in {"the", "and", "for", "with", "pvt", "ltd", "clinic", "hospital", "store", "medical", "shop", "center", "centre", "lucknow", "india"}
    ]
    if not tokens:
        return True
    hay = f"{title} {url}".lower()
    matched = sum(1 for t in tokens[:4] if t in hay)
    return matched >= 1


def extract_social_links_from_html(html: str) -> list[dict[str, str]]:
    """Extract genuine business social profile links from HTML (skipping generic share buttons)."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    seen_platforms: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href.lower().startswith(("http://", "https://")):
            continue
        low = href.lower()
        if any(frag in low for frag in _SHARE_URL_FRAGMENTS):
            continue
        host = _norm_host(href)
        platform = _classify_host(host, _SOCIAL_PLATFORMS)
        if not platform or platform in seen_platforms:
            continue
        parsed = urlparse(href)
        if not parsed.path or parsed.path.strip("/") == "":
            continue
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
        seen_platforms[platform] = clean_url
    return [{"platform": p, "url": u, "source": "website"} for p, u in seen_platforms.items()]


def check_domain_email_and_dns(domain: str, business_email: str = "") -> dict[str, Any]:
    """
    Inspect business email domain type & DNS trust signals (MX / SPF / DMARC).
    Never returns the raw email address so public shared reports stay PII-free.
    """
    email = (business_email or "").strip().lower()
    email_type = "none_listed"
    if "@" in email:
        edomain = email.split("@", 1)[1].strip()
        if edomain in _FREE_WEBMAIL_DOMAINS:
            email_type = "free_webmail"
        elif edomain:
            email_type = "custom_domain"

    result: dict[str, Any] = {
        "email_type": email_type,
        "uses_free_webmail": email_type == "free_webmail",
        "domain_checked": "",
        "dns_status": "skipped",
        "has_mx": None,
        "has_spf": None,
        "has_dmarc": None,
    }

    target_domain = _norm_host(domain)
    if not target_domain or is_social_or_directory_url(f"https://{target_domain}"):
        return result

    result["domain_checked"] = target_domain
    try:
        import dns.resolver  # type: ignore[import-not-found]
    except Exception:
        result["dns_status"] = "unavailable"
        return result

    resolver = dns.resolver.Resolver()
    resolver.timeout = 2.5
    resolver.lifetime = 3.5

    def _has_txt(name: str, marker: str) -> bool:
        try:
            answers = resolver.resolve(name, "TXT")
            return any(marker in b"".join(r.strings).decode("utf-8", errors="ignore").lower() for r in answers)
        except Exception:
            return False

    try:
        mx_ans = resolver.resolve(target_domain, "MX")
        has_mx = len(mx_ans) > 0
    except Exception:
        has_mx = False

    has_spf = _has_txt(target_domain, "v=spf1")
    has_dmarc = _has_txt(f"_dmarc.{target_domain}", "v=dmarc1")

    result.update({
        "dns_status": "checked",
        "has_mx": has_mx,
        "has_spf": has_spf,
        "has_dmarc": has_dmarc,
    })
    return result


def extract_google_maps_signal(lead_sources: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Read factual Google Maps rating/review counts from LeadSource.raw_reference (never invented)."""
    for src in lead_sources or []:
        raw = src.get("raw_reference") if isinstance(src, dict) else None
        if not isinstance(raw, dict):
            continue
        rating = raw.get("rating")
        reviews = raw.get("reviews_count") if raw.get("reviews_count") is not None else raw.get("reviewsCount")
        if rating is not None or reviews is not None:
            try:
                rating_f = round(float(rating), 2) if rating is not None else None
            except Exception:
                rating_f = None
            try:
                reviews_i = int(reviews) if reviews is not None else None
            except Exception:
                reviews_i = None
            if rating_f is not None or reviews_i is not None:
                return {
                    "status": "available",
                    "source": str(src.get("provider") or "google_maps"),
                    "rating": rating_f,
                    "reviews_count": reviews_i,
                    "maps_url": str(src.get("source_url") or "")[:300],
                }
    return {"status": "not_available", "source": "", "rating": None, "reviews_count": None, "maps_url": ""}


def run_online_presence_audit(
    *,
    business_name: str,
    city: str = "",
    specialty: str = "",
    website_url: str = "",
    website_html: str = "",
    business_email: str = "",
    lead_sources: list[dict[str, Any]] | None = None,
    enable_web_search: bool = True,
    enable_dns_check: bool = True,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Audit a business's WHOLE online presence factually (zero fabricated metrics):
      1. Social profiles (website links + search)
      2. Third-party directory/review listings (Justdial, Practo, IndiaMART, etc.)
      3. Brand search visibility (does own site appear in top results, or do directories outrank it?)
      4. Email & domain DNS trust (free webmail vs custom domain, MX / SPF / DMARC)
      5. Google Maps rating & reviews (only when real discovery data exists)
    Returns (online_presence_dict, finding_dicts).
    """
    biz = (business_name or "").strip()
    if "," in biz:
        head, tail = biz.rsplit(",", 1)
        if tail.strip() and tail.strip().lower() in head.lower():
            biz = head.strip()
    site_host = _norm_host(website_url)
    is_social_site = bool(website_url and is_social_or_directory_url(website_url))

    # 1. Social profiles from website HTML
    socials_map: dict[str, dict[str, str]] = {}
    for item in extract_social_links_from_html(website_html):
        socials_map[item["platform"]] = item

    if is_social_site:
        plat = _classify_host(site_host, _SOCIAL_PLATFORMS)
        if plat and plat not in socials_map:
            socials_map[plat] = {"platform": plat, "url": website_url[:300], "source": "listed_url"}

    # 2. Brand search visibility + directories + social discovery via free DuckDuckGo
    directories_map: dict[str, dict[str, str]] = {}
    if is_social_site:
        dplat = _classify_host(site_host, _DIRECTORY_PLATFORMS)
        if dplat and dplat not in directories_map:
            directories_map[dplat] = {"platform": dplat, "url": website_url[:300], "source": "listed_url"}

    search_status = "skipped"
    official_rank: int | None = None
    relevant_hits = 0
    first_dir_rank: int | None = None
    top_mentions: list[dict[str, str]] = []

    if enable_web_search and biz:
        query = f"{biz} {city.strip()}".strip()
        rows = search_web(query, max_results=8, timeout=8)
        search_status = "checked" if rows else "no_results"
        for idx, r in enumerate(rows, 1):
            r_url = r.get("url") or ""
            r_title = r.get("title") or ""
            r_host = _norm_host(r_url)
            if not _is_relevant_result(biz, r_title, r_url):
                continue
            relevant_hits += 1
            if len(top_mentions) < 5:
                top_mentions.append({"rank": str(idx), "title": r_title[:120], "domain": r_host})
            if site_host and not is_social_site and r_host == site_host and official_rank is None:
                official_rank = idx
            sp = _classify_host(r_host, _SOCIAL_PLATFORMS)
            if sp and sp not in socials_map:
                socials_map[sp] = {"platform": sp, "url": r_url[:300], "source": "web_search"}
            dp = _classify_host(r_host, _DIRECTORY_PLATFORMS)
            if dp and dp not in directories_map:
                directories_map[dp] = {"platform": dp, "url": r_url[:300], "source": "web_search"}
                if first_dir_rank is None:
                    first_dir_rank = idx

    social_list = list(socials_map.values())
    dir_list = list(directories_map.values())
    directory_outranks = bool(
        first_dir_rank is not None and (official_rank is None or first_dir_rank < official_rank)
    )

    # 3. Domain email & DNS trust (MX / SPF / DMARC)
    email_dns = (
        check_domain_email_and_dns(site_host, business_email)
        if enable_dns_check
        else {
            "email_type": "free_webmail"
            if "@" in (business_email or "") and business_email.split("@", 1)[1].lower().strip() in _FREE_WEBMAIL_DOMAINS
            else ("custom_domain" if "@" in (business_email or "") else "none_listed"),
            "uses_free_webmail": "@" in (business_email or "") and business_email.split("@", 1)[1].lower().strip() in _FREE_WEBMAIL_DOMAINS,
            "domain_checked": site_host if site_host and not is_social_site else "",
            "dns_status": "skipped",
            "has_mx": None,
            "has_spf": None,
            "has_dmarc": None,
        }
    )

    # 4. Google Maps / Reviews signal (only real stored data)
    gbp = extract_google_maps_signal(lead_sources)

    # 5. Calculate factual weighted online presence score (0–100)
    pillars: list[tuple[float, float]] = []  # (weight, score)

    # Website & brand search pillar
    if is_social_site or not website_url:
        pillars.append((30.0, 15.0))
    elif search_status == "checked":
        vis_score = 100.0 if (official_rank is not None and official_rank <= 2) else (80.0 if official_rank is not None else 35.0)
        pillars.append((30.0, vis_score))
    else:
        pillars.append((25.0, 65.0))

    # Social presence pillar
    soc_score = 100.0 if len(social_list) >= 2 else (65.0 if len(social_list) == 1 else 20.0)
    pillars.append((20.0, soc_score))

    # Directory listings pillar (only scored if web search ran or listed URL is directory)
    if search_status == "checked" or dir_list:
        dir_score = 100.0 if len(dir_list) >= 2 else (70.0 if len(dir_list) == 1 else 30.0)
        pillars.append((15.0, dir_score))

    # Email & domain trust pillar
    trust_score = 0.0
    if email_dns["email_type"] == "custom_domain":
        trust_score += 40.0
    elif email_dns["email_type"] == "none_listed":
        trust_score += 20.0
    if email_dns["dns_status"] == "checked":
        trust_score += 20.0 if email_dns["has_mx"] else 0.0
        trust_score += 20.0 if email_dns["has_spf"] else 0.0
        trust_score += 20.0 if email_dns["has_dmarc"] else 0.0
    else:
        trust_score = 70.0 if email_dns["email_type"] == "custom_domain" else (25.0 if email_dns["uses_free_webmail"] else 45.0)
    pillars.append((20.0, min(100.0, trust_score)))

    # Google Business Profile pillar (only included when real Maps data exists!)
    if gbp["status"] == "available":
        rating = gbp.get("rating") or 0.0
        revs = gbp.get("reviews_count") or 0
        g_score = (60.0 if rating >= 4.2 else (45.0 if rating >= 3.8 else 20.0)) + (40.0 if revs >= 50 else (25.0 if revs >= 15 else 10.0))
        pillars.append((15.0, min(100.0, g_score)))

    total_w = sum(w for w, _ in pillars)
    score = round(sum(w * s for w, s in pillars) / total_w, 1) if total_w > 0 else None

    # 6. Emit concise, factual, PII-free findings
    findings: list[dict[str, Any]] = []
    report_url = website_url or f"brand-search:{biz}"

    if search_status == "checked" and not is_social_site and website_url and official_rank is None:
        findings.append({
            "category": "online_presence",
            "severity": "high",
            "title": "Official website missing from top brand search results",
            "description": (
                f"Searching '{biz} {city}' returned {relevant_hits} relevant listing(s), "
                "but the business's own website did not appear in the top 8 results."
            ),
            "page_url": report_url,
            "evidence": {
                "observed": f"Top domains returned: {', '.join(m['domain'] for m in top_mentions[:4]) or 'none'}",
                "source": "brand web search (DuckDuckGo)",
            },
            "fact_type": "observed",
            "confidence": 0.85,
        })
    elif directory_outranks and official_rank is not None:
        findings.append({
            "category": "online_presence",
            "severity": "medium",
            "title": f"Third-party directories outrank own website in search (site at #{official_rank})",
            "description": (
                f"A directory listing appeared at position #{first_dir_rank} ahead of the official website (#{official_rank}), "
                "diverting prospective customers toward aggregator pages with competitors."
            ),
            "page_url": report_url,
            "evidence": {
                "observed": f"Directory rank #{first_dir_rank} vs official domain #{official_rank} ({site_host})",
                "source": "brand web search (DuckDuckGo)",
            },
            "fact_type": "observed",
            "confidence": 0.84,
        })

    if email_dns["uses_free_webmail"]:
        findings.append({
            "category": "online_presence",
            "severity": "medium",
            "title": "Uses free webmail account instead of a branded business email",
            "description": "Publicly listed email uses a free consumer provider (e.g., Gmail/Yahoo) instead of a custom domain address, reducing brand credibility and trust.",
            "page_url": report_url,
            "evidence": {
                "observed": "Public contact email hosted on a free webmail provider (redacted from public report)",
                "source": "email domain check",
            },
            "fact_type": "observed",
            "confidence": 0.96,
        })

    if email_dns["dns_status"] == "checked" and (not email_dns["has_spf"] or not email_dns["has_dmarc"]):
        missing_dns = [name for name, ok in (("SPF", email_dns["has_spf"]), ("DMARC", email_dns["has_dmarc"])) if not ok]
        findings.append({
            "category": "online_presence",
            "severity": "low",
            "title": f"Missing email security DNS records ({', '.join(missing_dns)})",
            "description": "Without SPF and DMARC records on the business domain, outgoing emails are more likely to hit spam folders and the domain is easier to spoof.",
            "page_url": report_url,
            "evidence": {
                "observed": f"Domain={email_dns['domain_checked']} | MX={email_dns['has_mx']}, SPF={email_dns['has_spf']}, DMARC={email_dns['has_dmarc']}",
                "source": "DNS TXT/MX lookup",
            },
            "fact_type": "observed",
            "confidence": 0.95,
        })

    if len(social_list) == 0:
        findings.append({
            "category": "online_presence",
            "severity": "medium",
            "title": "No official social media profiles detected",
            "description": "No active Instagram, Facebook, LinkedIn, or YouTube profile was linked from the website or surfaced in top brand search results.",
            "page_url": report_url,
            "evidence": {
                "observed": "0 social profile links found on website HTML or brand search",
                "source": "website HTML + brand web search",
            },
            "fact_type": "observed",
            "confidence": 0.80,
        })

    if search_status == "checked" and len(dir_list) == 0:
        findings.append({
            "category": "online_presence",
            "severity": "low",
            "title": "Limited third-party directory visibility",
            "description": "No matching Justdial, Practo, IndiaMART, or similar directory listing appeared in top brand search results.",
            "page_url": report_url,
            "evidence": {
                "observed": f"Checked {relevant_hits} relevant search result(s); 0 recognized directories matched",
                "source": "brand web search (DuckDuckGo)",
            },
            "fact_type": "observed",
            "confidence": 0.78,
        })

    if gbp["status"] == "available":
        rating = gbp.get("rating")
        revs = gbp.get("reviews_count")
        if (rating is not None and rating < 4.0) or (revs is not None and revs < 20):
            findings.append({
                "category": "online_presence",
                "severity": "medium",
                "title": f"Google Maps profile needs review growth ({rating or '—'}★, {revs if revs is not None else '—'} reviews)",
                "description": "Local prospects heavily compare star ratings and review volume before visiting or calling a business.",
                "page_url": gbp.get("maps_url") or report_url,
                "evidence": {
                    "observed": f"Google rating={rating}, reviews_count={revs}",
                    "source": gbp.get("source") or "Google Maps discovery",
                },
                "fact_type": "observed",
                "confidence": 0.92,
            })

    summary_dict: dict[str, Any] = {
        "score": score,
        "social_profiles": social_list,
        "directory_listings": dir_list,
        "search_visibility": {
            "status": search_status,
            "official_site_rank": official_rank,
            "first_directory_rank": first_dir_rank,
            "directory_outranks_site": directory_outranks,
            "relevant_results_count": relevant_hits,
            "top_mentions": top_mentions,
        },
        "email_domain_trust": email_dns,
        "google_business": gbp,
    }
    return summary_dict, findings


def summarize_online_presence_for_prompt(online_presence: dict[str, Any] | None) -> str:
    """Format compact, PII-free online presence signals for LLM outreach drafting."""
    if not online_presence:
        return ""
    lines = [f"Whole Online Presence Audit (score: {online_presence.get('score', '—')}/100):"]
    socials = [s.get("platform") for s in (online_presence.get("social_profiles") or []) if s.get("platform")]
    lines.append(f"- Social Profiles Found: {', '.join(socials) if socials else 'None detected'}")
    dirs = [d.get("platform") for d in (online_presence.get("directory_listings") or []) if d.get("platform")]
    lines.append(f"- Directory Listings Found: {', '.join(dirs) if dirs else 'None in top results'}")
    vis = online_presence.get("search_visibility") or {}
    if vis.get("status") == "checked":
        rank = vis.get("official_site_rank")
        lines.append(
            f"- Brand Search Rank (own site): {'#' + str(rank) if rank else 'Not in top 8 results'}"
            + (" (directories outrank official site)" if vis.get("directory_outranks_site") else "")
        )
    dns_info = online_presence.get("email_domain_trust") or {}
    if dns_info.get("uses_free_webmail"):
        lines.append("- Business Email: Uses free webmail (no custom domain email)")
    elif dns_info.get("email_type") == "custom_domain":
        dns_parts = []
        if dns_info.get("dns_status") == "checked":
            dns_parts = [f"MX={'yes' if dns_info.get('has_mx') else 'no'}", f"SPF={'yes' if dns_info.get('has_spf') else 'no'}", f"DMARC={'yes' if dns_info.get('has_dmarc') else 'no'}"]
        lines.append("- Business Email: Custom domain" + (f" ({', '.join(dns_parts)})" if dns_parts else ""))
    gbp = online_presence.get("google_business") or {}
    if gbp.get("status") == "available":
        lines.append(f"- Google Maps Reviews: {gbp.get('rating', '—')}★ ({gbp.get('reviews_count', '—')} reviews)")
    return "\n".join(lines)
