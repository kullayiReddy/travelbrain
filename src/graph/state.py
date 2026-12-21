"""Shared LangGraph state for TravelBrain's parallel multi-agent pipeline."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class TravelState(TypedDict, total=False):
    user_query: str
    previous_brief: dict[str, Any]
    builder_hints: dict[str, Any]
    user_location: dict[str, Any]
    trip_brief: dict[str, Any]
    flight_data: dict[str, Any]
    hotel_data: dict[str, Any]
    weather_data: dict[str, Any]
    activities_data: dict[str, Any]
    itinerary_data: dict[str, Any]
    answer: str
    provider_used: str
    model_used: str
    llm_calls: Annotated[int, operator.add]
    agent_traces: Annotated[list[dict[str, Any]], operator.add]


def initial_state(
    user_query: str,
    previous_brief: dict[str, Any] | None = None,
    builder_hints: dict[str, Any] | None = None,
    user_location: dict[str, Any] | None = None,
) -> TravelState:
    return {
        "user_query": user_query,
        "previous_brief": previous_brief or {},
        "builder_hints": builder_hints or {},
        "user_location": user_location or {},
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
