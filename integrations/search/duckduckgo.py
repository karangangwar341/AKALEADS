from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlparse

from integrations.business_data.base import BusinessRecord

logger = logging.getLogger("aka.search.duckduckgo")

AGGREGATOR_DOMAINS = {
    "practo.com",
    "justdial.com",
    "lybrate.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "youtube.com",
    "twitter.com",
    "x.com",
    "wikipedia.org",
    "indiamart.com",
    "sulekha.com",
    "yelp.com",
    "google.com",
    "google.co.in",
    "maps.google.com",
    "tripadvisor.in",
    "magicpin.in",
    "hexahealth.com",
    "credihealth.com",
    "medindia.net",
    "healthfrog.in",
    "doctor360.in",
    "bajajfinservhealth.in",
    "tata1mg.com",
    "1mg.com",
    "skedoc.com",
    "bharata.directory",
    "grotal.com",
    "asklaila.com",
    "locanto.in",
    "mouthshut.com",
    "quora.com",
    "reddit.com",
    "zaubacorp.com",
    "tofler.in",
    "opencorporates.com",
    "whatclinic.com",
    "threebestrated.in",
    "docindia.org",
    "myupchar.com",
    "medibuddy.in",
    "mfine.co",
    "quickerala.com",
    "yellowpages.in",
    "tradeindia.com",
    "exportersindia.com",
    "sehat.com",
    "drlogy.com",
}
_DIRECTORY_HOST_KEYWORDS = ("directory", "yellowpages", "listings", "catalog", "classifieds")


def _matches_business_name(business_name: str, url: str, title: str) -> bool:
    """Require a meaningful token from business_name in the domain or page title to avoid random directories."""
    stop = {"the", "and", "clinic", "hospital", "center", "centre", "care", "health", "healthcare", "medical", "doctor", "doctors", "school", "college", "academy", "institute", "restaurant", "hotel", "salon", "store", "shop", "india", "dr", "pvt", "ltd", "llp"}
    tokens = [t for t in business_name.lower().replace("-", " ").split() if len(t) >= 3 and t not in stop]
    if not tokens:
        return True
    hay = f"{_host_of(url)} {title.lower()}"
    return any(tok in hay for tok in tokens)


def is_ddgs_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("ddgs") is not None or importlib.util.find_spec("duckduckgo_search") is not None
    except Exception:
        return False


def _get_ddgs_class():
    try:
        from ddgs import DDGS

        return DDGS
    except ImportError:
        from duckduckgo_search import DDGS

        return DDGS


def _host_of(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _is_aggregator(url: str) -> bool:
    host = _host_of(url)
    if not host:
        return True
    if any(kw in host for kw in _DIRECTORY_HOST_KEYWORDS):
        return True
    return any(host == agg or host.endswith("." + agg) for agg in AGGREGATOR_DOMAINS)


def search_web(query: str, *, max_results: int = 5, timeout: int = 10) -> list[dict[str, str]]:
    """
    Free, no-API-key web search via DuckDuckGo (`ddgs`).
    Treats all results as untrusted public data; fails softly if rate-limited.
    """
    if not query.strip() or not is_ddgs_available():
        return []
    try:
        DDGS = _get_ddgs_class()
        with DDGS(timeout=timeout) as ddgs:
            raw = list(ddgs.text(query.strip(), max_results=max_results))
        results: list[dict[str, str]] = []
        for item in raw:
            href = str(item.get("href") or item.get("url") or "").strip()
            if not href.lower().startswith(("http://", "https://")):
                continue
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("body") or item.get("snippet") or "").strip()
            if href and title:
                results.append({"title": title[:200], "url": href[:500], "snippet": snippet[:400]})
        return results
    except Exception as exc:
        logger.warning("duckduckgo.search_failed query=%r error=%s", query, exc)
        return []


def find_official_website(business_name: str, city: str, specialty: str = "") -> str | None:
    """Locate a business's likely official domain while filtering out aggregator directories."""
    if not business_name.strip():
        return None
    spec_hint = specialty.replace("_", " ").strip()
    query = f'"{business_name.strip()}" {spec_hint} {city.strip()} official website'
    results = search_web(query, max_results=5)
    for r in results:
        url = r["url"]
        if not url.startswith(("http://", "https://")):
            continue
        if _is_aggregator(url):
            continue
        if not _matches_business_name(business_name, url, r.get("title", "")):
            continue
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}"
    return None


def search_business_signals(
    business_name: str,
    city: str,
    specialty: str = "",
    *,
    max_results: int = 5,
) -> list[dict[str, str]]:
    """Fetch public web snippets (services, branches, leadership, reviews/mentions) for AI research."""
    if not business_name.strip():
        return []
    spec_hint = specialty.replace("_", " ").strip()
    if spec_hint.lower() in {"general", "other"}:
        spec_hint = ""
    query = f"{business_name.strip()} {spec_hint} {city.strip()}".strip()
    return search_web(query, max_results=max_results)


class DuckDuckGoDiscoveryProvider:
    """Free fallback BusinessProvider discovering clinic websites directly from DuckDuckGo."""

    name = "duckduckgo"

    async def search(
        self,
        query: str,
        location: str,
        specialty: str = "general",
        limit: int = 10,
    ) -> list[BusinessRecord]:
        search_term = f"{query} {location} official website".strip()
        rows = search_web(search_term, max_results=min(limit * 2, 20))
        records: list[BusinessRecord] = []
        seen_hosts: set[str] = set()
        for r in rows:
            url = r["url"]
            if not url.startswith(("http://", "https://")) or _is_aggregator(url):
                continue
            host = _host_of(url)
            if not host or host in seen_hosts:
                continue
            seen_hosts.add(host)
            raw_title = r["title"].split("|")[0].split(" - ")[0].strip()
            name = raw_title[:120] if len(raw_title) >= 3 else host
            parsed = urlparse(url)
            base_site = f"{parsed.scheme}://{parsed.netloc}"
            records.append(
                BusinessRecord(
                    provider=self.name,
                    external_id=f"ddg:{host}",
                    business_name=name,
                    business_type="clinic",
                    specialty=specialty,
                    city=location,
                    country="India",
                    website_url=base_site,
                    source_url=url,
                    raw_reference={"title": r["title"], "snippet": r["snippet"]},
                )
            )
            if len(records) >= limit:
                break
        if rows:
            time.sleep(0.15)
        return records

    async def health_check(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "status": "available" if is_ddgs_available() else "not_installed",
            "requires_api_key": False,
        }
