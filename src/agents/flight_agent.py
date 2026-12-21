"""Flight & Transportation Agent — resolves airports, airlines, durations, fares, and local transit."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import fallback_flights
from src.agents.prompts import FLIGHT_PROMPT, FLIGHT_SYSTEM
from src.clients.llm import call_llm_json
from src.tools.aviation import estimate_route_metrics


def run_flight_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = state.get("trip_brief") or {}
    user_query = state.get("user_query", "")

    o_c = brief.get("origin_coords") or {}
    d_c = brief.get("coordinates") or {}
    origin_coords = (float(o_c["lat"]), float(o_c["lon"])) if o_c.get("lat") is not None and o_c.get("lon") is not None else None
    dest_coords = (float(d_c["lat"]), float(d_c["lon"])) if d_c.get("lat") is not None and d_c.get("lon") is not None else None

    route = estimate_route_metrics(
        origin=brief.get("origin", ""),
        destination=brief.get("destination", ""),
        origin_coords=origin_coords,
        dest_coords=dest_coords,
        origin_country=brief.get("origin_country", ""),
        dest_country=brief.get("country", ""),
    )

    prompt = FLIGHT_PROMPT.format(
        trip_brief=json.dumps({k: v for k, v in brief.items() if k != "image_url"}, ensure_ascii=False),
        route_data=json.dumps(route, ensure_ascii=False),
        user_query=user_query,
    )

    llm_res = call_llm_json(FLIGHT_SYSTEM, prompt, temperature=0.3)
    used_ai = False
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and llm_res["data"].get("arrival_airport"):
        flight_data = llm_res["data"]
        flight_data["distance_km"] = flight_data.get("distance_km") or route.get("distance_km") or 0
        flight_data["fare_low_usd"] = int(flight_data.get("fare_low_usd") or route.get("estimated_fare_usd_low", 280))
        flight_data["fare_high_usd"] = int(flight_data.get("fare_high_usd") or route.get("estimated_fare_usd_high", 780))
        flight_data["source"] = f"{llm_res['provider'].title()} + {route.get('source', 'Route Model')}"
        used_ai = True
    else:
        flight_data = fallback_flights(brief, route)

    # Always attach deterministic live multi-mode route comparison from user's location
    flight_data["recommended_mode"] = route.get("recommended_mode", "Flight")
    flight_data["recommendation_reason"] = route.get("recommendation_reason", "")
    flight_data["transport_options"] = route.get("transport_options", [])
    flight_data["maps_url"] = route.get("maps_url", "")
    flight_data["origin_source"] = brief.get("origin_source", "none")
    flight_data["origin_label"] = brief.get("origin_label") or brief.get("origin", "")

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "flights",
        "label": "Transportation Agent",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": flight_data.get("source", "Route Model"),
        "used_ai": used_ai,
        "summary": (
            f"Best way: {flight_data['recommended_mode']} · "
            f"{flight_data.get('departure_airport', 'Origin')} → {flight_data.get('arrival_airport', 'Dest')}"
        ),
    }
    return {
        "flight_data": flight_data,
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
