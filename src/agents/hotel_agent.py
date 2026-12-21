"""Accommodation / Hotel Agent — live Wikivoyage + OSM + optional Tavily stays with real photos."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import live_hotels_fallback
from src.agents.prompts import HOTEL_PROMPT, HOTEL_SYSTEM
from src.clients.llm import call_llm_json
from src.tools.live_places import enrich_items_with_images, fetch_live_hotels
from src.tools.web_search import tavily_search


def _attach_live_metadata(recs: list[dict[str, Any]], live_pool: list[dict[str, Any]], search_hits: list[dict[str, Any]]) -> None:
    by_name = {(it.get("name") or "").strip().lower(): it for it in live_pool}
    for idx, rec in enumerate(recs):
        nm = (rec.get("name") or "").strip().lower()
        match = by_name.get(nm)
        if not match:
            for k, v in by_name.items():
                if k and nm and (k in nm or nm in k):
                    match = v
                    break
        if match:
            if not rec.get("url") and match.get("url"):
                rec["url"] = match["url"]
            if not rec.get("address") and match.get("address"):
                rec["address"] = match["address"]
            if not rec.get("image_file") and match.get("image_file"):
                rec["image_file"] = match["image_file"]
            if not rec.get("image_url") and match.get("image_url"):
                rec["image_url"] = match["image_url"]
            if not rec.get("source"):
                rec["source"] = match.get("source", "Live Listing")
        if not rec.get("image_url") and idx < len(search_hits) and search_hits[idx].get("image_url"):
            rec["image_url"] = search_hits[idx]["image_url"]


def run_hotel_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = state.get("trip_brief") or {}
    user_query = state.get("user_query", "")
    dest = brief.get("destination", "")
    tier = brief.get("budget_tier", "mid-range")
    coords = brief.get("coordinates") or {}

    live_hotels = fetch_live_hotels(dest, lat=coords.get("lat"), lon=coords.get("lon"), limit=12)
    search_hits = tavily_search(f"best {tier} hotels in {dest}", max_results=6, include_images=True)

    compact_live = [
        {
            "name": h.get("name"),
            "neighborhood": h.get("neighborhood"),
            "address": h.get("address"),
            "price": h.get("price"),
            "description": h.get("description", "")[:220],
            "url": h.get("url"),
            "source": h.get("source"),
        }
        for h in live_hotels
    ]

    prompt = HOTEL_PROMPT.format(
        trip_brief=json.dumps({k: v for k, v in brief.items() if k != "image_url"}, ensure_ascii=False),
        live_listings=json.dumps(compact_live, ensure_ascii=False) if compact_live else "No live hotel records returned",
        search_results=json.dumps(search_hits, ensure_ascii=False) if search_hits else "No live web search configured",
        user_query=user_query,
    )

    llm_res = call_llm_json(HOTEL_SYSTEM, prompt, temperature=0.3)
    used_ai = False
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and llm_res["data"].get("recommendations"):
        hotel_data = llm_res["data"]
        _attach_live_metadata(hotel_data["recommendations"], live_hotels, search_hits)
        src_bits = [llm_res["provider"].title()]
        if live_hotels:
            src_bits.append("Wikivoyage/OSM Live")
        if search_hits:
            src_bits.append("Tavily Live")
        hotel_data["source"] = " + ".join(src_bits)
        used_ai = True
    else:
        hotel_data = live_hotels_fallback(brief, live_hotels, search_hits)

    recs = hotel_data.get("recommendations") or []
    dest_img = brief.get("image_url") or ""
    enrich_items_with_images(
        recs,
        destination=dest,
        kind_hint="hotel architecture room",
        max_items=8,
        used_urls={dest_img} if dest_img else set(),
    )
    if search_hits:
        hotel_data.setdefault("web_links", search_hits[:4])

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "hotels",
        "label": "Accommodation Agent",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": hotel_data.get("source", "Live Listings"),
        "used_ai": used_ai,
        "summary": f"Fetched {len(recs)} live stays with photos in {dest}",
    }
    return {
        "hotel_data": hotel_data,
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
