from __future__ import annotations

from typing import Any
import httpx

from integrations.business_data.base import BusinessRecord


class OpenStreetMapProvider:
    """OpenStreetMap Overpass/Nominatim adapter (works without API keys)."""

    name = "openstreetmap"

    async def search(self, query: str, location: str, specialty: str = "general", limit: int = 20) -> list[BusinessRecord]:
        search_term = f"{query} {location}".strip()
        url = "https://nominatim.openstreetmap.org/search"
        params = {"q": search_term, "format": "jsonv2", "addressdetails": 1, "extratags": 1, "limit": min(limit, 30)}
        headers = {"User-Agent": "AKA-Growth-Engine/0.1 (business-development-research)"}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params=params, headers=headers)
                resp.raise_for_status()
                items = resp.json()
        except Exception:
            return []

        records: list[BusinessRecord] = []
        for item in items:
            extratags = item.get("extratags") or {}
            addr = item.get("address") or {}
            display_name = item.get("name") or (item.get("display_name", "").split(",")[0].strip())
            if not display_name:
                continue
            city = addr.get("city") or addr.get("town") or addr.get("county") or location
            records.append(
                BusinessRecord(
                    provider=self.name,
                    external_id=str(item.get("osm_id", "")),
                    business_name=display_name,
                    business_type="clinic" if "clinic" in str(item.get("type", "")).lower() else "hospital",
                    specialty=specialty,
                    city=city,
                    state=addr.get("state", ""),
                    country=addr.get("country", "India"),
                    address=item.get("display_name", ""),
                    phone=extratags.get("phone") or extratags.get("contact:phone") or "",
                    email=extratags.get("email") or extratags.get("contact:email") or "",
                    website_url=extratags.get("website") or extratags.get("contact:website") or "",
                    source_url=f"https://www.openstreetmap.org/{item.get('osm_type', 'node')}/{item.get('osm_id', '')}",
                    raw_reference={"osm_type": item.get("osm_type"), "class": item.get("class"), "type": item.get("type")},
                )
            )
        return records

    async def health_check(self) -> dict[str, Any]:
        return {"provider": self.name, "status": "available", "requires_api_key": False}
