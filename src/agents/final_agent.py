"""Final Synthesizer Agent — writes the polished executive Markdown travel guide."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import fallback_final_markdown
from src.agents.prompts import FINAL_PROMPT, FINAL_SYSTEM
from src.clients.llm import call_llm_text


def run_final_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = state.get("trip_brief") or {}
    flight_data = state.get("flight_data") or {}
    hotel_data = state.get("hotel_data") or {}
    weather_data = state.get("weather_data") or {}
    itinerary_data = state.get("itinerary_data") or {}

    prompt = FINAL_PROMPT.format(
        user_query=state.get("user_query", ""),
        trip_brief=json.dumps(brief, ensure_ascii=False),
        flight_data=json.dumps(flight_data, ensure_ascii=False),
        hotel_data=json.dumps(hotel_data, ensure_ascii=False),
        weather_data=json.dumps(
            {
                "source": weather_data.get("source"),
                "location": weather_data.get("location"),
                "current": weather_data.get("current"),
                "seasonal_outlook": weather_data.get("seasonal_outlook"),
                "best_hours_tip": weather_data.get("best_hours_tip"),
                "packing_list": weather_data.get("packing_list"),
            },
            ensure_ascii=False,
        ),
        itinerary_data=json.dumps(itinerary_data, ensure_ascii=False),
    )

    llm_res = call_llm_text(FINAL_SYSTEM, prompt, temperature=0.45)
    used_ai = False
    if llm_res["ok"] and llm_res["text"]:
        answer = llm_res["text"]
        source = f"{llm_res['provider'].title()} ({llm_res['model']})"
        used_ai = True
    else:
        answer = fallback_final_markdown(brief, flight_data, hotel_data, weather_data, itinerary_data)
        source = "TravelBrain Editor (Local)"

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "final",
        "label": "Final Synthesizer",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": source,
        "used_ai": used_ai,
        "summary": "Compiled polished executive travel guide & structured workspace",
    }
    return {
        "answer": answer,
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
