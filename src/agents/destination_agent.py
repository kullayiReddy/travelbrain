"""Destination & Trip Intake Agent — parses user intent, preferences, and enriches destination context."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import parse_trip_brief_fallback
from src.agents.prompts import DESTINATION_PROMPT, DESTINATION_SYSTEM
from src.clients.llm import call_llm_json
from src.tools.geo_weather import geocode_place
from src.tools.live_places import fetch_destination_overview


def run_destination_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    user_query = state.get("user_query", "")
    previous_brief = state.get("previous_brief") or {}
    builder_hints = state.get("builder_hints") or {}
    user_location = state.get("user_location") or {}

    loc_note = (
        f"User live GPS location: {user_location.get('label') or user_location.get('city')}"
        if user_location.get("city")
        else ""
    )
    prompt = DESTINATION_PROMPT.format(
        user_query=f"{user_query}\n({loc_note})" if loc_note else user_query,
        previous_brief=json.dumps(previous_brief, ensure_ascii=False) if previous_brief else "None (new trip)",
        builder_hints=json.dumps(builder_hints, ensure_ascii=False) if builder_hints else "None",
    )

    llm_res = call_llm_json(DESTINATION_SYSTEM, prompt, temperature=0.2)
    used_ai = False
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and llm_res["data"].get("destination"):
        brief = llm_res["data"]
        used_ai = True
        source = f"{llm_res['provider'].title()} ({llm_res['model']})"
    else:
        brief = parse_trip_brief_fallback(user_query, previous_brief or None, builder_hints or None)
        source = "Live Data Parser + Wiki"

    # Use live GPS location as origin automatically when user didn't specify one
    if not (brief.get("origin") or "").strip() and user_location.get("city"):
        brief["origin"] = user_location["city"]
        brief["origin_source"] = "live_gps"
        if user_location.get("country"):
            brief["origin_country"] = user_location["country"]
        if user_location.get("lat") is not None and user_location.get("lon") is not None:
            brief["origin_coords"] = {"lat": float(user_location["lat"]), "lon": float(user_location["lon"])}
        brief["origin_label"] = user_location.get("label") or user_location["city"]
    elif brief.get("origin") and user_location.get("city") and brief["origin"].lower() in (user_location.get("label") or user_location["city"]).lower():
        brief["origin_source"] = "live_gps"
        if user_location.get("country"):
            brief["origin_country"] = user_location["country"]
        if user_location.get("lat") is not None and user_location.get("lon") is not None:
            brief["origin_coords"] = {"lat": float(user_location["lat"]), "lon": float(user_location["lon"])}
        brief["origin_label"] = user_location.get("label") or brief["origin"]
    else:
        brief.setdefault("origin_source", "query" if brief.get("origin") else "none")

    # Normalize critical numeric/enum fields
    brief["duration_days"] = max(1, min(14, int(brief.get("duration_days") or 5)))
    brief["travelers"] = max(1, min(12, int(brief.get("travelers") or 2)))
    if brief.get("budget_tier") not in ("budget", "mid-range", "luxury"):
        brief["budget_tier"] = "mid-range"
    if brief.get("pace") not in ("relaxed", "balanced", "packed"):
        brief["pace"] = "balanced"
    if not brief.get("interests"):
        brief["interests"] = ["culture", "food"]

    # Enrich with real coordinates/timezone via Open-Meteo geocoding (free)
    geo = geocode_place(brief["destination"])
    if geo:
        brief["coordinates"] = {"lat": geo["latitude"], "lon": geo["longitude"]}
        if not brief.get("country") and geo.get("country"):
            brief["country"] = geo["country"]
        if not brief.get("timezone") and geo.get("timezone"):
            brief["timezone"] = geo["timezone"]

    # Enrich with live Wikipedia/Wikivoyage overview, hero photo, and real districts
    live_info = fetch_destination_overview(brief["destination"], brief.get("country", ""))
    if live_info:
        if live_info.get("image_url"):
            brief["image_url"] = live_info["image_url"]
        if live_info.get("wiki_url"):
            brief["wiki_url"] = live_info["wiki_url"]
        if not used_ai and live_info.get("extract"):
            brief["overview"] = live_info["extract"]
        if live_info.get("districts") and not used_ai:
            brief["top_neighborhoods"] = [
                {
                    "name": d,
                    "vibe": f"Live Wikivoyage district guide in {brief['destination']}",
                    "best_for": "Exploring & staying nearby",
                }
                for d in live_info["districts"][:4]
            ]

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "destination",
        "label": "Destination Agent",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": f"{source} + Open-Meteo + Wiki",
        "used_ai": used_ai,
        "summary": (
            f"Parsed {brief['duration_days']}-day {brief['budget_tier']} trip to "
            f"{brief['destination']} for {brief['travelers']} traveler(s)"
        ),
    }
    return {
        "trip_brief": brief,
        "provider_used": llm_res["provider"] if used_ai else state.get("provider_used", "fallback"),
        "model_used": llm_res["model"] if used_ai else state.get("model_used", "deterministic-v1"),
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
