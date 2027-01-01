from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from ai.model_gateway.gateway import ModelGateway
from ai.services.market_researcher import run_market_research_agent
from config import get_settings
from integrations.business_data.apify import ApifyGoogleMapsProvider
from integrations.business_data.base import BusinessRecord
from integrations.business_data.exa import ExaSearchProvider
from integrations.business_data.google_places import GooglePlacesProvider
from integrations.business_data.normalizer import extract_domain, normalize_business_name
from integrations.business_data.openstreetmap import OpenStreetMapProvider
from integrations.search.duckduckgo import DuckDuckGoDiscoveryProvider, is_ddgs_available

logger = logging.getLogger("aka.langgraph.discovery_graph")


def _run_coro_sync(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class DiscoveryState(TypedDict, total=False):
    user_prompt: str
    company_website_url: str
    requested_provider: str
    limit_per_query: int
    campaign_id: str | None
    plan: dict[str, Any]
    model: str
    research_provider: str
    research_tokens: int
    research_cost_inr: float
    queries: list[str]
    primary_city: str
    primary_specialty: str
    selected_providers: list[str]
    providers_used: list[str]
    raw_records: list[dict[str, Any]]
    merged_records: list[dict[str, Any]]
    needs_fallback: bool
    fallback_triggered: bool


def _build_gateway() -> ModelGateway:
    settings = get_settings()
    return ModelGateway(
        default_provider=settings.default_ai_provider,
        api_keys={
            "openai": settings.openai_api_key,
            "gemini": settings.gemini_api_key,
            "groq": settings.groq_api_key,
            "openrouter": settings.openrouter_api_key,
        },
        openai_model=settings.openai_model,
    )


def _record_to_dict(r: BusinessRecord) -> dict[str, Any]:
    return {
        "provider": r.provider,
        "external_id": r.external_id,
        "business_name": r.business_name,
        "business_type": r.business_type,
        "specialty": r.specialty,
        "city": r.city,
        "state": r.state,
        "country": r.country,
        "address": r.address,
        "phone": r.phone,
        "email": r.email,
        "website_url": r.website_url,
        "source_url": r.source_url,
        "raw_reference": r.raw_reference,
    }


def _select_active_providers(requested: str) -> list[str]:
    """
    Agentic provider router matching Explee-style multi-source discovery:
    - 'auto': fans across EVERY configured/free provider (Exa + Apify + Google Places + OpenStreetMap Overpass).
    - Specific provider name: uses that provider when available, falling back safely to OpenStreetMap if unconfigured.
    """
    settings = get_settings()
    req = (requested or "auto").lower().strip()
    available: dict[str, bool] = {
        "exa": bool(settings.exa_api_key),
        "apify": bool(settings.apify_api_key),
        "google_places": bool(settings.google_places_api_key),
        "openstreetmap": True,
        "duckduckgo": settings.search_enable_ddgs and is_ddgs_available(),
    }
    if req == "auto":
        chosen = [p for p in ("exa", "apify", "google_places", "openstreetmap") if available.get(p)]
        return chosen or ["openstreetmap"]
    if available.get(req):
        return [req]
    return ["openstreetmap"]


def _execute_provider_search(provider_name: str, query: str, city: str, specialty: str, limit: int) -> list[BusinessRecord]:
    settings = get_settings()
    if provider_name == "exa":
        provider = ExaSearchProvider(api_key=settings.exa_api_key)
    elif provider_name == "apify":
        provider = ApifyGoogleMapsProvider(
            api_key=settings.apify_api_key,
            actor_id=settings.apify_google_maps_actor,
        )
    elif provider_name == "google_places":
        provider = GooglePlacesProvider(api_key=settings.google_places_api_key)
    elif provider_name == "duckduckgo":
        provider = DuckDuckGoDiscoveryProvider()
    else:
        provider = OpenStreetMapProvider()
    try:
        return _run_coro_sync(provider.search(query, city, specialty, limit))
    except Exception as exc:
        logger.warning("discovery_graph.provider_failed provider=%s query=%r error=%s", provider_name, query, exc)
        return []


# ── LangGraph Nodes ──────────────────────────────────────────────────────────

def _node_plan_icp(state: DiscoveryState) -> dict[str, Any]:
    gw = _build_gateway()
    research = run_market_research_agent(
        state.get("user_prompt", ""),
        gateway=gw,
        company_website_url=state.get("company_website_url", ""),
    )
    plan = research["plan"]
    cities = plan.get("cities") or ["Lucknow"]
    specs = plan.get("specialties") or ["dermatology"]
    queries = (plan.get("search_queries") or [])[:3]
    selected = _select_active_providers(state.get("requested_provider", "auto"))
    return {
        "plan": plan,
        "model": research.get("model", "deterministic-v1"),
        "research_provider": research.get("provider", "local"),
        "research_tokens": int(research.get("tokens") or 0),
        "research_cost_inr": float(research.get("cost_inr") or 0.0),
        "primary_city": cities[0],
        "primary_specialty": specs[0],
        "queries": queries,
        "selected_providers": selected,
        "raw_records": [],
        "providers_used": [],
        "fallback_triggered": False,
    }


def _node_run_selected_providers(state: DiscoveryState) -> dict[str, Any]:
    city = state.get("primary_city") or "Lucknow"
    specialty = state.get("primary_specialty") or "dermatology"
    queries = state.get("queries") or [f"{specialty.replace('_', ' ')} clinic"]
    limit = max(1, min(int(state.get("limit_per_query") or 6), 20))
    selected = state.get("selected_providers") or ["openstreetmap"]

    raw: list[dict[str, Any]] = []
    used: list[str] = []
    for pname in selected:
        used.append(pname)
        # Paid/credit providers run only the top 1-2 queries to conserve monthly free credits
        q_slice = queries[:1] if pname in {"apify", "google_places"} else queries[:2] if pname == "exa" else queries[:2]
        for q in q_slice:
            recs = _execute_provider_search(pname, q, city, specialty, limit)
            raw.extend(_record_to_dict(r) for r in recs)

    return {"raw_records": raw, "providers_used": used}


def _node_check_coverage(state: DiscoveryState) -> dict[str, Any]:
    settings = get_settings()
    target_min = max(3, int(state.get("limit_per_query") or 6) // 2)
    raw = state.get("raw_records") or []
    unique_names = {normalize_business_name(r.get("business_name", "")) for r in raw if r.get("business_name")}
    can_fallback = (
        settings.search_enable_ddgs
        and is_ddgs_available()
        and "duckduckgo" not in (state.get("providers_used") or [])
    )
    needs_fb = len(unique_names) < target_min and can_fallback
    return {"needs_fallback": needs_fb}


def _node_fallback_ddgs_search(state: DiscoveryState) -> dict[str, Any]:
    city = state.get("primary_city") or "Lucknow"
    specialty = state.get("primary_specialty") or "dermatology"
    queries = state.get("queries") or [f"{specialty.replace('_', ' ')} clinic"]
    limit = max(1, min(int(state.get("limit_per_query") or 6), 15))
    raw = list(state.get("raw_records") or [])
    used = list(state.get("providers_used") or [])
    used.append("duckduckgo")
    for q in queries[:2]:
        recs = _execute_provider_search("duckduckgo", q, city, specialty, limit)
        raw.extend(_record_to_dict(r) for r in recs)
    return {"raw_records": raw, "providers_used": used, "fallback_triggered": True}


def _node_dedupe_and_rank(state: DiscoveryState) -> dict[str, Any]:
    raw = state.get("raw_records") or []
    seen_domains: set[str] = set()
    seen_names: set[str] = set()
    merged: list[dict[str, Any]] = []

    for r in raw:
        name = str(r.get("business_name") or "").strip()
        if not name:
            continue
        norm_name = normalize_business_name(name)
        domain = extract_domain(r.get("website_url") or "")
        if domain and domain in seen_domains:
            continue
        if norm_name and norm_name in seen_names:
            continue
        if domain:
            seen_domains.add(domain)
        if norm_name:
            seen_names.add(norm_name)
        merged.append(r)

    # Prioritize prospects that already carry a website URL or email/phone
    merged.sort(
        key=lambda r: (
            0 if r.get("website_url") else 1,
            0 if r.get("email") else 1,
            0 if r.get("phone") else 1,
            str(r.get("business_name") or "").lower(),
        )
    )
    return {"merged_records": merged}


def _route_after_coverage(state: DiscoveryState) -> Literal["fallback_ddgs", "dedupe"]:
    if state.get("needs_fallback"):
        return "fallback_ddgs"
    return "dedupe"


def compile_discovery_graph():
    builder = StateGraph(DiscoveryState)
    builder.add_node("plan_icp", _node_plan_icp)
    builder.add_node("run_selected_providers", _node_run_selected_providers)
    builder.add_node("check_coverage", _node_check_coverage)
    builder.add_node("fallback_ddgs_search", _node_fallback_ddgs_search)
    builder.add_node("dedupe_and_rank", _node_dedupe_and_rank)

    builder.add_edge(START, "plan_icp")
    builder.add_edge("plan_icp", "run_selected_providers")
    builder.add_edge("run_selected_providers", "check_coverage")
    builder.add_conditional_edges(
        "check_coverage",
        _route_after_coverage,
        {"fallback_ddgs": "fallback_ddgs_search", "dedupe": "dedupe_and_rank"},
    )
    builder.add_edge("fallback_ddgs_search", "dedupe_and_rank")
    builder.add_edge("dedupe_and_rank", END)
    return builder.compile()


def get_discovery_graph_topology() -> dict[str, Any]:
    compiled = compile_discovery_graph()
    graph_repr = compiled.get_graph()
    return {
        "engine": "langgraph",
        "graph_name": "multi_provider_discovery_orchestrator",
        "nodes": [n for n in graph_repr.nodes.keys()],
        "edges": [
            {"source": e.source, "target": e.target, "conditional": bool(e.conditional)}
            for e in graph_repr.edges
        ],
    }


def run_discovery_orchestrator(
    prompt: str,
    *,
    requested_provider: str = "auto",
    company_website_url: str = "",
    limit_per_query: int = 6,
    campaign_id: str | None = None,
) -> dict[str, Any]:
    """Run the autonomous multi-provider LangGraph Discovery Orchestrator."""
    compiled = compile_discovery_graph()
    result = compiled.invoke({
        "user_prompt": prompt.strip(),
        "requested_provider": requested_provider,
        "company_website_url": company_website_url.strip(),
        "limit_per_query": limit_per_query,
        "campaign_id": campaign_id,
    })
    return {
        "plan": result.get("plan") or {},
        "model": result.get("model", "deterministic-v1"),
        "research_provider": result.get("research_provider", "local"),
        "research_tokens": int(result.get("research_tokens") or 0),
        "research_cost_inr": float(result.get("research_cost_inr") or 0.0),
        "primary_city": result.get("primary_city", "Lucknow"),
        "primary_specialty": result.get("primary_specialty", "dermatology"),
        "queries_executed": result.get("queries") or [],
        "providers_used": result.get("providers_used") or [],
        "fallback_triggered": bool(result.get("fallback_triggered")),
        "raw_count": len(result.get("raw_records") or []),
        "records": result.get("merged_records") or [],
    }
