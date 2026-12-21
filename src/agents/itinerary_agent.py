"""Itinerary & Budget Agent — builds cohesive day-by-day plans and accurate budget roll-ups."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import fallback_itinerary
from src.agents.prompts import ITINERARY_PROMPT, ITINERARY_SYSTEM
from src.clients.llm import call_llm_json


def _normalize_budget(itinerary_data: dict[str, Any], brief: dict[str, Any]) -> None:
    bb = itinerary_data.setdefault("budget_breakdown", {})
    for key in ("flights", "accommodation", "food", "activities", "local_transport", "buffer"):
        try:
            bb[key] = max(0, int(round(float(bb.get(key, 0) or 0))))
        except (TypeError, ValueError):
            bb[key] = 0
    total = sum(bb[k] for k in ("flights", "accommodation", "food", "activities", "local_transport", "buffer"))
    travelers = max(1, int(brief.get("travelers") or 1))
    days = max(1, int(brief.get("duration_days") or 1))
    target = int(brief.get("budget_total_usd") or total or 1)

    bb["total"] = total
    bb["per_person"] = round(total / travelers)
    bb["per_day"] = round(total / days)
    bb["target_budget"] = target
    ratio = total / target if target > 0 else 1.0
    if ratio <= 0.96:
        bb["status"] = "under"
    elif ratio <= 1.08:
        bb["status"] = "on_target"
    else:
        bb["status"] = "over"


def run_itinerary_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = state.get("trip_brief") or {}
    flight_data = state.get("flight_data") or {}
    hotel_data = state.get("hotel_data") or {}
    weather_data = state.get("weather_data") or {}
    activities_data = state.get("activities_data") or {}

    prompt = ITINERARY_PROMPT.format(
        user_query=state.get("user_query", ""),
        trip_brief=json.dumps(brief, ensure_ascii=False),
        flight_data=json.dumps(flight_data, ensure_ascii=False),
        hotel_data=json.dumps(hotel_data, ensure_ascii=False),
        weather_data=json.dumps(
            {
                "location": weather_data.get("location"),
                "current": weather_data.get("current"),
                "seasonal_outlook": weather_data.get("seasonal_outlook"),
                "best_hours_tip": weather_data.get("best_hours_tip"),
            },
            ensure_ascii=False,
        ),
        activities_data=json.dumps(activities_data, ensure_ascii=False),
        duration_days=brief.get("duration_days", 5),
        pace=brief.get("pace", "balanced"),
        budget_tier=brief.get("budget_tier", "mid-range"),
        travelers=brief.get("travelers", 2),
    )

    llm_res = call_llm_json(ITINERARY_SYSTEM, prompt, temperature=0.35)
    used_ai = False
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and llm_res["data"].get("days"):
        itinerary_data = llm_res["data"]
        source = f"{llm_res['provider'].title()} ({llm_res['model']})"
        used_ai = True
    else:
        itinerary_data = fallback_itinerary(brief, flight_data, hotel_data, activities_data)
        source = "Smart Itinerary Engine (Local)"

    _normalize_budget(itinerary_data, brief)

    # Attach real live images from experiences/dining to each day card
    exps = activities_data.get("experiences") or []
    dining = activities_data.get("dining") or []
    pool = exps + dining
    for idx, day in enumerate(itinerary_data.get("days") or []):
        if day.get("image_url"):
            continue
        matched_img = ""
        slots_text = " ".join(
            (s.get("activity") or "") + " " + (s.get("location") or "")
            for s in (day.get("slots") or [])
        ).lower()
        for item in pool:
            nm = (item.get("name") or "").strip().lower()
            img = item.get("image_url") or ""
            if nm and img and nm in slots_text:
                matched_img = img
                break
        if not matched_img and exps:
            matched_img = exps[idx % len(exps)].get("image_url") or ""
        if matched_img:
            day["image_url"] = matched_img

    days_count = len(itinerary_data.get("days") or [])
    total = itinerary_data["budget_breakdown"]["total"]

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "itinerary",
        "label": "Itinerary & Budget Agent",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": source,
        "used_ai": used_ai,
        "summary": f"Built {days_count}-day clustered itinerary · Est. total ${total:,}",
    }
    return {
        "itinerary_data": itinerary_data,
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
