from __future__ import annotations

from typing import Any
import httpx

from integrations.business_data.base import BusinessRecord


class GooglePlacesProvider:
    """Google Places Text Search (New) adapter with graceful unconfigured status."""

    name = "google_places"

    def __init__(self, api_key: str = ""):
        self.api_key = api_key

    async def search(self, query: str, location: str, specialty: str = "general", limit: int = 20) -> list[BusinessRecord]:
        if not self.api_key:
            return []
        url = "https://places.googleapis.com/v1/places:searchText"
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,places.websiteUri,places.nationalPhoneNumber,places.googleMapsUri",
        }
        payload = {"textQuery": f"{query} in {location}", "maxResultCount": min(limit, 20)}
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        records: list[BusinessRecord] = []
        for place in data.get("places", []):
            records.append(
                BusinessRecord(
                    provider=self.name,
                    external_id=place.get("id", ""),
                    business_name=(place.get("displayName") or {}).get("text", "Unknown Business"),
                    business_type="clinic",
                    specialty=specialty,
                    city=location,
                    country="India",
                    address=place.get("formattedAddress", ""),
                    phone=place.get("nationalPhoneNumber", ""),
                    website_url=place.get("websiteUri", ""),
                    source_url=place.get("googleMapsUri", ""),
                    raw_reference={"place_id": place.get("id")},
                )
            )
        return records

    async def health_check(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "status": "available" if self.api_key else "not_configured",
            "requires_api_key": True,
        }
