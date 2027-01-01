from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class BusinessRecord:
    provider: str
    external_id: str
    business_name: str
    business_type: str = "clinic"
    specialty: str = "general"
    city: str = ""
    state: str = ""
    country: str = "India"
    address: str = ""
    phone: str = ""
    email: str = ""
    website_url: str = ""
    source_url: str = ""
    raw_reference: dict[str, Any] = field(default_factory=dict)


class BusinessSearchProvider(Protocol):
    name: str

    async def search(self, query: str, location: str, specialty: str = "general", limit: int = 20) -> list[BusinessRecord]:
        ...

    async def health_check(self) -> dict[str, Any]:
        ...
