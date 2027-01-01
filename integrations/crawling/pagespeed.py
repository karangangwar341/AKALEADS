from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class PageSpeedMetrics:
    status: str
    strategy: str = "mobile"
    performance_score: float | None = None
    seo_score: float | None = None
    accessibility_score: float | None = None
    lcp_ms: float | None = None
    cls: float | None = None
    inp_ms: float | None = None
    raw_summary: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None


def parse_pagespeed_response(data: dict[str, Any], strategy: str = "mobile") -> PageSpeedMetrics:
    """Parse Google PageSpeed Insights v5 JSON into normalized Core Web Vitals metrics."""
    lh = data.get("lighthouseResult") or {}
    categories = lh.get("categories") or {}
    audits = lh.get("audits") or {}

    def _cat_score(key: str) -> float | None:
        raw = (categories.get(key) or {}).get("score")
        return round(float(raw) * 100.0, 1) if raw is not None else None

    def _audit_num(key: str) -> float | None:
        raw = (audits.get(key) or {}).get("numericValue")
        return round(float(raw), 3) if raw is not None else None

    lcp = _audit_num("largest-contentful-paint")
    cls = _audit_num("cumulative-layout-shift")
    inp = _audit_num("interaction-to-next-paint") or _audit_num("total-blocking-time")

    return PageSpeedMetrics(
        status="completed",
        strategy=strategy,
        performance_score=_cat_score("performance"),
        seo_score=_cat_score("seo"),
        accessibility_score=_cat_score("accessibility"),
        lcp_ms=lcp,
        cls=cls,
        inp_ms=inp,
        raw_summary={
            "performance_score": _cat_score("performance"),
            "seo_score": _cat_score("seo"),
            "accessibility_score": _cat_score("accessibility"),
            "lcp_ms": lcp,
            "cls": cls,
            "inp_ms": inp,
            "strategy": strategy,
        },
    )


async def fetch_pagespeed_metrics(
    url: str,
    api_key: str = "",
    strategy: str = "mobile",
    timeout_seconds: int = 20,
) -> PageSpeedMetrics:
    """Fetch Core Web Vitals via Google PageSpeed Insights API; skips cleanly when unconfigured."""
    if not api_key:
        return PageSpeedMetrics(
            status="skipped",
            strategy=strategy,
            error_message="PAGESPEED_API_KEY not configured",
        )

    endpoint = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
    params: list[tuple[str, str]] = [
        ("url", url),
        ("strategy", strategy),
        ("key", api_key),
        ("category", "performance"),
        ("category", "seo"),
        ("category", "accessibility"),
    ]
    last_err = ""
    attempts = [timeout_seconds, max(timeout_seconds, 60)]
    for attempt_idx, cur_timeout in enumerate(attempts):
        try:
            async with httpx.AsyncClient(timeout=cur_timeout) as client:
                resp = await client.get(endpoint, params=params)
                resp.raise_for_status()
                return parse_pagespeed_response(resp.json(), strategy=strategy)
        except httpx.TimeoutException as exc:
            last_err = f"{type(exc).__name__} after {cur_timeout}s"
            if attempt_idx == 0:
                continue
        except httpx.HTTPStatusError as exc:
            last_err = f"HTTP {exc.response.status_code} from PageSpeed API"
            break
        except Exception as exc:
            # Never persist raw str(exc) because HTTP client errors can contain request URLs with ?key=...
            last_err = f"{type(exc).__name__} contacting PageSpeed API"
            break
    return PageSpeedMetrics(
        status="failed",
        strategy=strategy,
        error_message=last_err or "Unknown PageSpeed error",
    )
