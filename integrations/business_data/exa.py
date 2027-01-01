from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from integrations.business_data.base import BusinessRecord
from integrations.business_data.normalizer import clean_brand_name
from integrations.search.duckduckgo import _is_aggregator

logger = logging.getLogger("aka.discovery.exa")


class ExaSearchProvider:
    """
    Semantic web discovery adapter using Exa API (free $10/month credits, no card required).
    Finds business websites across any industry directly from natural-language ICP queries.
    """

    name = "exa"

    def __init__(self, api_key: str, timeout_seconds: float = 15.0):
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    async def search(
        self,
        query: str,
        location: str,
        specialty: str = "general",
        limit: int = 10,
    ) -> list[BusinessRecord]:
        if not self.api_key:
            return []
        headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "query": f"{query} in {location} India official website",
            "numResults": min(max(limit * 2, 5), 25),
            "type": "auto",
            "contents": {"text": {"maxCharacters": 500}},
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post("https://api.exa.ai/search", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            logger.warning("exa.search_failed query=%r error=%s", query, exc)
            return []

        records: list[BusinessRecord] = []
        seen_hosts: set[str] = set()
        for item in data.get("results") or []:
            url = str(item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")) or _is_aggregator(url):
                continue
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            host_clean = host[4:] if host.startswith("www.") else host
            if not host_clean or host_clean in seen_hosts:
                continue
            seen_hosts.add(host_clean)
            raw_title = str(item.get("title") or host_clean)
            cleaned_title = clean_brand_name(raw_title, url, location)
            records.append(
                BusinessRecord(
                    provider=self.name,
                    external_id=str(item.get("id") or f"exa:{host_clean}"),
                    business_name=cleaned_title[:140] or host_clean,
                    business_type="business",
                    specialty=specialty,
                    city=location,
                    country="India",
                    website_url=f"{parsed.scheme}://{parsed.netloc}",
                    source_url=url,
                    raw_reference={
                        "title": item.get("title", ""),
                        "score": item.get("score"),
                        "excerpt": str(item.get("text") or "")[:300],
                    },
                )
            )
            if len(records) >= limit:
                break
        return records

    async def health_check(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "status": "configured" if self.api_key else "not_configured",
            "requires_api_key": True,
            "free_tier": "$10/mo credits (no credit card)",
        }
