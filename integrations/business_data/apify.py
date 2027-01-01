from __future__ import annotations

import logging
from typing import Any

import httpx

from integrations.business_data.base import BusinessRecord

logger = logging.getLogger("aka.discovery.apify")


class ApifyGoogleMapsProvider:
    """
    Apify Google Maps Actor adapter (free $5/month credits, no credit card required).
    Executes the configured Google Maps scraper actor synchronously and normalizes results.
    """

    name = "apify"

    def __init__(
        self,
        api_key: str,
        actor_id: str = "compass/crawler-google-places",
        timeout_seconds: float = 45.0,
    ):
        self.api_key = api_key.strip()
        self.actor_id = actor_id.strip() or "compass/crawler-google-places"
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
        actor_slug = self.actor_id.replace("/", "~")
        url = f"https://api.apify.com/v2/acts/{actor_slug}/run-sync-get-dataset-items"
        payload = {
            "searchStringsArray": [f"{query} {location}".strip()],
            "locationQuery": f"{location}, India",
            "maxCrawledPlacesPerSearch": min(max(limit, 1), 25),
            "language": "en",
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=payload,
                )
                resp.raise_for_status()
                items = resp.json()
        except httpx.HTTPStatusError as exc:
            logger.warning("apify.search_failed query=%r status=%s", query, exc.response.status_code)
            return []
        except Exception as exc:
            logger.warning("apify.search_failed query=%r error_type=%s", query, type(exc).__name__)
            return []

        if not isinstance(items, list):
            return []

        records: list[BusinessRecord] = []
        for item in items[:limit]:
            name = str(item.get("title") or item.get("name") or "").strip()
            if not name:
                continue
            place_id = str(item.get("placeId") or item.get("cid") or name)
            emails = item.get("emails") or []
            email = str(emails[0]).strip() if isinstance(emails, list) and emails else str(item.get("email") or "").strip()
            records.append(
                BusinessRecord(
                    provider=self.name,
                    external_id=place_id,
                    business_name=name,
                    business_type="hospital" if "hospital" in str(item.get("categoryName", "")).lower() else "clinic",
                    specialty=specialty,
                    city=str(item.get("city") or location),
                    state=str(item.get("state") or ""),
                    country=str(item.get("countryCode") or "India"),
                    address=str(item.get("address") or ""),
                    phone=str(item.get("phoneUnformatted") or item.get("phone") or ""),
                    email=email,
                    website_url=str(item.get("website") or ""),
                    source_url=str(item.get("url") or ""),
                    raw_reference={
                        "category": item.get("categoryName"),
                        "total_score": item.get("totalScore"),
                        "reviews_count": item.get("reviewsCount"),
                        "actor": self.actor_id,
                    },
                )
            )
        return records

    async def health_check(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "status": "configured" if self.api_key else "not_configured",
            "requires_api_key": True,
            "free_tier": "$5/mo credits (no credit card)",
            "actor": self.actor_id,
        }
