"""Streaming and synchronous entry points for TravelBrain's LangGraph pipeline."""

from __future__ import annotations

import time
from typing import Any, Iterator

from src.clients.storage import create_trip_id, get_trip, save_trip_result
from src.config.session import resolve_active_provider
from src.graph.graph import NODE_META, get_travel_graph
from src.graph.state import initial_state


def _build_payload(
    trip_id: str,
    merged: dict[str, Any],
    total_ms: int,
    provider_info: dict[str, str],
) -> dict[str, Any]:
    used_provider = merged.get("provider_used") or provider_info["provider"]
    if used_provider == "fallback":
        provider_label = "Live Data Planner (Local)"
    elif used_provider == "openrouter":
        provider_label = "OpenRouter"
    elif used_provider == "gemini":
        provider_label = "Google Gemini"
    elif used_provider == "groq":
        provider_label = "Groq"
    elif used_provider == "openai":
        provider_label = "OpenAI"
    else:
        provider_label = used_provider.title()

    return {
        "success": True,
        "trip_id": trip_id,
        "answer": merged.get("answer", ""),
        "trip_brief": merged.get("trip_brief") or {},
        "flight_data": merged.get("flight_data") or {},
        "hotel_data": merged.get("hotel_data") or {},
        "weather_data": merged.get("weather_data") or {},
        "activities_data": merged.get("activities_data") or {},
        "itinerary_data": merged.get("itinerary_data") or {},
        "agent_traces": merged.get("agent_traces") or [],
        "llm_calls": int(merged.get("llm_calls") or 0),
        "provider": used_provider,
        "provider_label": provider_label,
        "model": merged.get("model_used") or provider_info["model"],
        "total_elapsed_ms": total_ms,
    }


def stream_travel_agent(
    user_input: str,
    trip_id: str | None = None,
    builder_hints: dict[str, Any] | None = None,
    user_location: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Run TravelBrain graph and yield live SSE-friendly events for each agent stage."""
    t_start = time.perf_counter()
    provider_info = resolve_active_provider()

    is_followup = False
    previous_brief: dict[str, Any] = {}
    if trip_id:
        existing = get_trip(trip_id)
        if existing and isinstance(existing.get("plan"), dict):
            previous_brief = existing["plan"].get("trip_brief") or {}
            is_followup = bool(previous_brief)
    else:
        trip_id = create_trip_id()

    yield {
        "event": "init",
        "data": {
            "trip_id": trip_id,
            "is_followup": is_followup,
            "provider_label": provider_info["label"],
            "model": provider_info["model"],
            "nodes": NODE_META,
        },
    }
    yield {
        "event": "agent_start",
        "data": {"agent": "destination", "label": "Destination Agent", "phase": 1},
    }

    graph = get_travel_graph()
    state_input = initial_state(
        user_input,
        previous_brief=previous_brief,
        builder_hints=builder_hints,
        user_location=user_location,
    )

    merged: dict[str, Any] = {
        "trip_brief": {},
        "flight_data": {},
        "hotel_data": {},
        "weather_data": {},
        "activities_data": {},
        "itinerary_data": {},
        "answer": "",
        "provider_used": "fallback",
        "model_used": "deterministic-v1",
        "llm_calls": 0,
        "agent_traces": [],
    }
    phase2_started = False
    phase2_done: set[str] = set()
    phase3_started = False
    phase4_started = False

    for chunk in graph.stream(state_input, stream_mode="updates"):
        for node_name, update in chunk.items():
            if not isinstance(update, dict):
                continue
            for key, val in update.items():
                if key == "agent_traces" and isinstance(val, list):
                    merged["agent_traces"].extend(val)
                elif key == "llm_calls" and isinstance(val, (int, float)):
                    merged["llm_calls"] += int(val)
                elif val is not None:
                    merged[key] = val

            traces = update.get("agent_traces") or []
            for tr in traces:
                yield {"event": "agent_done", "data": tr}

            if node_name == "destination_agent" and not phase2_started:
                phase2_started = True
                for agent_id, lbl in (
                    ("flights", "Transportation Agent"),
                    ("hotels", "Accommodation Agent"),
                    ("weather", "Weather Agent"),
                    ("activities", "Activities & Dining Agent"),
                ):
                    yield {"event": "agent_start", "data": {"agent": agent_id, "label": lbl, "phase": 2}}
                yield {"event": "brief_ready", "data": {"trip_brief": merged["trip_brief"]}}

            if node_name in ("flight_agent", "hotel_agent", "weather_agent", "activities_agent"):
                phase2_done.add(node_name)
                if len(phase2_done) == 4 and not phase3_started:
                    phase3_started = True
                    yield {
                        "event": "agent_start",
                        "data": {"agent": "itinerary", "label": "Itinerary & Budget Agent", "phase": 3},
                    }

            if node_name == "itinerary_agent" and not phase4_started:
                phase4_started = True
                yield {
                    "event": "agent_start",
                    "data": {"agent": "final", "label": "Final Synthesizer", "phase": 4},
                }

    total_ms = int((time.perf_counter() - t_start) * 1000)
    payload = _build_payload(trip_id, merged, total_ms, provider_info)
    saved = save_trip_result(trip_id, user_input, payload, is_followup=is_followup)
    payload["trip_title"] = saved["title"]
    payload["is_followup"] = is_followup

    yield {"event": "complete", "data": payload}


def run_travel_agent(
    user_input: str,
    trip_id: str | None = None,
    builder_hints: dict[str, Any] | None = None,
    user_location: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run TravelBrain synchronously and return the final complete payload."""
    final_payload: dict[str, Any] = {}
    for evt in stream_travel_agent(
        user_input,
        trip_id=trip_id,
        builder_hints=builder_hints,
        user_location=user_location,
    ):
        if evt["event"] == "complete":
            final_payload = evt["data"]
    return final_payload
