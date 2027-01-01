from __future__ import annotations

import logging
from typing import Any
import httpx

from integrations.business_data.base import BusinessRecord

logger = logging.getLogger("aka.discovery.openstreetmap")

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "AKA-Growth-Engine/0.2 (business-development-research)"


def _parse_overpass_elements(
    elements: list[dict[str, Any]],
    location: str,
    specialty: str,
    limit: int,
) -> list[BusinessRecord]:
    records: list[BusinessRecord] = []
    seen_ids: set[str] = set()
    spec_terms = [t for t in specialty.lower().replace("_", " ").split() if len(t) > 2]

    for el in elements:
        tags = el.get("tags") or {}
        name = str(tags.get("name") or "").strip()
        if not name:
            continue
        osm_id = str(el.get("id") or "")
        if not osm_id or osm_id in seen_ids:
            continue
        seen_ids.add(osm_id)

        # Lightly prefer elements matching specialty when tags contain healthcare:speciality or name hints
        hay = f"{name} {tags.get('healthcare:speciality', '')} {tags.get('amenity', '')} {tags.get('description', '')}".lower()
        spec_match = not spec_terms or any(t in hay for t in spec_terms)

        city = tags.get("addr:city") or tags.get("addr:district") or location
        state = tags.get("addr:state") or ""
        street_parts = [tags.get("addr:housenumber", ""), tags.get("addr:street", ""), tags.get("addr:suburb", "")]
        address = ", ".join(p for p in street_parts if p) or tags.get("addr:full") or city
        amenity = str(tags.get("amenity") or tags.get("healthcare") or tags.get("shop") or tags.get("tourism") or tags.get("office") or tags.get("leisure") or "business").lower()
        if "pharmacy" in amenity or "chemist" in amenity:
            btype = "pharmacy"
        elif "hospital" in amenity:
            btype = "hospital"
        elif "clinic" in amenity or "doctor" in amenity or "dentist" in amenity:
            btype = "clinic"
        elif any(k in amenity for k in ("school", "kindergarten", "college", "university")):
            btype = "school" if "college" not in amenity and "university" not in amenity else "college"
        elif any(k in amenity for k in ("restaurant", "cafe", "bakery")):
            btype = "restaurant"
        elif any(k in amenity for k in ("hotel", "guest_house", "hostel")):
            btype = "hotel"
        elif any(k in amenity for k in ("hairdresser", "beauty", "spa")):
            btype = "salon"
        elif any(k in amenity for k in ("fitness", "gym")):
            btype = "gym"
        elif tags.get("shop"):
            btype = "retail"
        else:
            btype = "business"
        osm_type = el.get("type", "node")

        rec = BusinessRecord(
            provider="openstreetmap",
            external_id=f"overpass-{osm_type}-{osm_id}",
            business_name=name,
            business_type=btype,
            specialty=specialty,
            city=city,
            state=state,
            country=tags.get("addr:country", "India") if tags.get("addr:country") not in (None, "IN") else "India",
            address=address,
            phone=tags.get("phone") or tags.get("contact:phone") or "",
            email=tags.get("email") or tags.get("contact:email") or "",
            website_url=tags.get("website") or tags.get("contact:website") or "",
            source_url=f"https://www.openstreetmap.org/{osm_type}/{osm_id}",
            raw_reference={
                "source_api": "overpass",
                "amenity": amenity,
                "healthcare_speciality": tags.get("healthcare:speciality", ""),
                "spec_match": spec_match,
            },
        )
        records.append(rec)

    # Sort specialty matches and entries with website/phone first
    records.sort(
        key=lambda r: (
            0 if r.raw_reference.get("spec_match") else 1,
            0 if r.website_url else 1,
            0 if r.phone else 1,
            r.business_name.lower(),
        )
    )
    return records[:limit]


class OpenStreetMapProvider:
    """
    Free, zero-API-key OpenStreetMap adapter combining Overpass API (rich structured
    queries across education, healthcare, hospitality, retail, and general businesses)
    + Nominatim fallback.
    """

    name = "openstreetmap"

    async def _search_overpass(self, query: str, location: str, specialty: str, limit: int) -> list[BusinessRecord]:
        headers = {"User-Agent": USER_AGENT}
        try:
            async with httpx.AsyncClient(timeout=12.0, headers=headers) as client:
                geo = await client.get(
                    NOMINATIM_URL,
                    params={"q": f"{location}, India", "format": "jsonv2", "limit": 1},
                )
                geo.raise_for_status()
                places = geo.json()
                if not places:
                    return []
                bbox = places[0].get("boundingbox")
                if not bbox or len(bbox) != 4:
                    return []
                south, north, west, east = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
                # Guard against oversized bounding boxes (e.g. country-level)
                if abs(north - south) > 1.2 or abs(east - west) > 1.2:
                    lat = float(places[0]["lat"])
                    lon = float(places[0]["lon"])
                    south, north, west, east = lat - 0.2, lat + 0.2, lon - 0.2, lon + 0.2

                spec_lower = f"{specialty} {query}".lower()
                if any(k in spec_lower for k in ("pharmacy", "medical store", "medical shop", "chemist", "drugstore")):
                    selectors = (
                        f'node["amenity"="pharmacy"]({south},{west},{north},{east});'
                        f'way["amenity"="pharmacy"]({south},{west},{north},{east});'
                        f'node["healthcare"="pharmacy"]({south},{west},{north},{east});'
                        f'node["shop"="chemist"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("preschool", "playschool", "kindergarten", "nursery", "montessori")):
                    selectors = (
                        f'node["amenity"="kindergarten"]({south},{west},{north},{east});'
                        f'way["amenity"="kindergarten"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("college", "university", "institute", "polytechnic")):
                    selectors = (
                        f'node["amenity"~"college|university"]({south},{west},{north},{east});'
                        f'way["amenity"~"college|university"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("school", "academy", "coaching", "tuition")):
                    selectors = (
                        f'node["amenity"~"school|college|training"]({south},{west},{north},{east});'
                        f'way["amenity"~"school|college"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("restaurant", "cafe", "bakery", "eatery", "bistro")):
                    selectors = (
                        f'node["amenity"~"restaurant|cafe"]({south},{west},{north},{east});'
                        f'way["amenity"~"restaurant|cafe"]({south},{west},{north},{east});'
                        f'node["shop"="bakery"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("hotel", "resort", "homestay", "lodge")):
                    selectors = (
                        f'node["tourism"~"hotel|guest_house|resort"]({south},{west},{north},{east});'
                        f'way["tourism"~"hotel|guest_house|resort"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("salon", "beauty", "spa", "barber", "parlour", "parlor")):
                    selectors = (
                        f'node["shop"~"hairdresser|beauty"]({south},{west},{north},{east});'
                        f'node["leisure"="spa"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("gym", "fitness", "yoga")):
                    selectors = (
                        f'node["leisure"~"fitness_centre|sports_centre"]({south},{west},{north},{east});'
                        f'way["leisure"~"fitness_centre|sports_centre"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("real estate", "property", "realtor", "builder")):
                    selectors = (
                        f'node["office"="estate_agent"]({south},{west},{north},{east});'
                        f'node["office"="company"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("supermarket", "grocery", "mart", "jewell", "electronics", "retail", "boutique", "store", "shop", "showroom")):
                    selectors = (
                        f'node["shop"~"supermarket|electronics|jewelry|department_store|clothes|furniture|bookshop|optician"]({south},{west},{north},{east});'
                        f'way["shop"~"supermarket|department_store"]({south},{west},{north},{east});'
                    )
                elif "dental" in spec_lower or "dentist" in spec_lower:
                    selectors = (
                        f'node["amenity"="dentist"]({south},{west},{north},{east});'
                        f'way["amenity"="dentist"]({south},{west},{north},{east});'
                        f'node["healthcare"="dentist"]({south},{west},{north},{east});'
                    )
                elif any(k in spec_lower for k in ("dermatolog", "plastic", "orthoped", "ophthalm", "cardiolog", "pediatric", "gynecolog", "diagnostic", "clinic", "doctor", "hospital", "healthcare", "skin")):
                    selectors = (
                        f'node["amenity"~"clinic|doctors|hospital"]({south},{west},{north},{east});'
                        f'way["amenity"~"clinic|hospital"]({south},{west},{north},{east});'
                        f'node["healthcare"~"clinic|doctor|hospital"]({south},{west},{north},{east});'
                    )
                else:
                    # Unknown category: let Nominatim handle the free-text search accurately
                    return []
                ql = f"[out:json][timeout:15];({selectors});out tags center 120;"
                resp = await client.post(OVERPASS_URL, data={"data": ql})
                resp.raise_for_status()
                data = resp.json()
                return _parse_overpass_elements(data.get("elements") or [], location, specialty, limit)
        except Exception as exc:
            logger.warning("osm.overpass_failed location=%s error=%s", location, exc)
            return []

    async def _search_nominatim(self, query: str, location: str, specialty: str, limit: int) -> list[BusinessRecord]:
        search_term = f"{query} {location}".strip()
        params = {"q": search_term, "format": "jsonv2", "addressdetails": 1, "extratags": 1, "limit": min(limit, 30)}
        headers = {"User-Agent": USER_AGENT}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(NOMINATIM_URL, params=params, headers=headers)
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
                    business_type=(str(item.get("type") or "business").lower() if str(item.get("type") or "").lower() in {"clinic", "hospital", "pharmacy", "school", "college", "restaurant", "hotel", "salon", "gym", "retail"} else "business"),
                    specialty=specialty,
                    city=city,
                    state=addr.get("state", ""),
                    country=addr.get("country", "India"),
                    address=item.get("display_name", ""),
                    phone=extratags.get("phone") or extratags.get("contact:phone") or "",
                    email=extratags.get("email") or extratags.get("contact:email") or "",
                    website_url=extratags.get("website") or extratags.get("contact:website") or "",
                    source_url=f"https://www.openstreetmap.org/{item.get('osm_type', 'node')}/{item.get('osm_id', '')}",
                    raw_reference={"source_api": "nominatim", "osm_type": item.get("osm_type"), "class": item.get("class"), "type": item.get("type")},
                )
            )
        return records

    async def search(self, query: str, location: str, specialty: str = "general", limit: int = 20) -> list[BusinessRecord]:
        overpass_recs = await self._search_overpass(query, location, specialty, limit)
        if len(overpass_recs) >= limit:
            return overpass_recs[:limit]
        nom_recs = await self._search_nominatim(query, location, specialty, limit)
        seen_names = {r.business_name.lower().strip() for r in overpass_recs}
        merged = list(overpass_recs)
        for rec in nom_recs:
            if rec.business_name.lower().strip() not in seen_names:
                seen_names.add(rec.business_name.lower().strip())
                merged.append(rec)
            if len(merged) >= limit:
                break
        return merged

    async def health_check(self) -> dict[str, Any]:
        return {"provider": self.name, "status": "available", "requires_api_key": False, "apis": ["overpass", "nominatim"]}
