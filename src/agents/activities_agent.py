"""Activities, Culture & Dining Agent — live Wikivoyage/Wikipedia/OSM listings with real photos."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import live_activities_fallback
from src.agents.prompts import ACTIVITIES_PROMPT, ACTIVITIES_SYSTEM
from src.clients.llm import call_llm_json
from src.tools.live_places import (
    enrich_items_with_images,
    fetch_live_attractions_and_dining,
)
from src.tools.web_search import tavily_search


def _attach_meta(items: list[dict[str, Any]], pool: list[dict[str, Any]]) -> None:
    by_name = {(p.get("name") or "").strip().lower(): p for p in pool}
    for it in items:
        nm = (it.get("name") or "").strip().lower()
        match = by_name.get(nm)
        if not match:
            for k, v in by_name.items():
                if k and nm and (k in nm or nm in k):
                    match = v
                    break
        if match:
            if not it.get("url") and match.get("url"):
                it["url"] = match["url"]
            if not it.get("image_url") and match.get("image_url"):
                it["image_url"] = match["image_url"]
            if not it.get("image_file") and match.get("image_file"):
                it["image_file"] = match["image_file"]
            if not it.get("source"):
                it["source"] = match.get("source", "Live Listing")


def run_activities_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = state.get("trip_brief") or {}
    user_query = state.get("user_query", "")
    dest = brief.get("destination", "")
    coords = brief.get("coordinates") or {}
    interests = ", ".join(brief.get("interests") or ["culture", "food"])

    live_attr, live_dining = fetch_live_attractions_and_dining(
        dest, lat=coords.get("lat"), lon=coords.get("lon")
    )
    search_hits = tavily_search(
        f"top attractions and local restaurants in {dest} for {interests}",
        max_results=6,
        include_images=True,
    )

    compact_attr = [
        {
            "name": a.get("name"),
            "neighborhood": a.get("neighborhood"),
            "price": a.get("price"),
            "description": a.get("description", "")[:220],
            "url": a.get("url"),
            "image_url": a.get("image_url", ""),
            "source": a.get("source"),
        }
        for a in live_attr
    ]
    compact_din = [
        {
            "name": d.get("name"),
            "neighborhood": d.get("neighborhood"),
            "price": d.get("price"),
            "description": d.get("description", "")[:200],
            "url": d.get("url"),
            "source": d.get("source"),
        }
        for d in live_dining
    ]

    prompt = ACTIVITIES_PROMPT.format(
        trip_brief=json.dumps({k: v for k, v in brief.items() if k != "image_url"}, ensure_ascii=False),
        live_attractions=json.dumps(compact_attr, ensure_ascii=False) if compact_attr else "No live attractions returned",
        live_dining=json.dumps(compact_din, ensure_ascii=False) if compact_din else "No live dining records returned",
        search_results=json.dumps(search_hits, ensure_ascii=False) if search_hits else "No live web search configured",
        user_query=user_query,
    )

    llm_res = call_llm_json(ACTIVITIES_SYSTEM, prompt, temperature=0.35)
    used_ai = False
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and llm_res["data"].get("experiences"):
        activities_data = llm_res["data"]
        _attach_meta(activities_data.get("experiences") or [], live_attr)
        _attach_meta(activities_data.get("dining") or [], live_dining)
        src_bits = [llm_res["provider"].title()]
        if live_attr or live_dining:
            src_bits.append("Wikivoyage/Wiki/OSM Live")
        if search_hits:
            src_bits.append("Tavily Live")
        activities_data["source"] = " + ".join(src_bits)
        used_ai = True
    else:
        activities_data = live_activities_fallback(brief, live_attr, live_dining, search_hits)

    dest_img = brief.get("image_url") or ""
    used = {dest_img} if dest_img else set()
    exps_list = activities_data.get("experiences") or []
    din_list = activities_data.get("dining") or []
    enrich_items_with_images(exps_list, destination=dest, kind_hint="landmark attraction", max_items=10, used_urls=used)
    for e in exps_list:
        if e.get("image_url"):
            used.add(e["image_url"])
    enrich_items_with_images(din_list, destination=dest, kind_hint="local food restaurant dish", max_items=6, used_urls=used)

    exps = len(exps_list)
    dining = len(din_list)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "activities",
        "label": "Activities & Dining Agent",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": activities_data.get("source", "Live Listings"),
        "used_ai": used_ai,
        "summary": f"Fetched {exps} live experiences & {dining} dining spots with photos",
    }
    return {
        "activities_data": activities_data,
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
