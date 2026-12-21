"""Weather & Seasonal Advisor Agent — live Open-Meteo/OpenWeather forecast + packing list."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallback_data import fallback_weather
from src.agents.prompts import WEATHER_PROMPT, WEATHER_SYSTEM
from src.clients.llm import call_llm_json
from src.tools.geo_weather import get_live_weather


def run_weather_agent(state: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = state.get("trip_brief") or {}
    dest = brief.get("destination", "Paris")

    raw_weather = get_live_weather(dest)

    prompt = WEATHER_PROMPT.format(
        trip_brief=json.dumps(brief, ensure_ascii=False),
        weather_raw=json.dumps(raw_weather, ensure_ascii=False),
    )

    llm_res = call_llm_json(WEATHER_SYSTEM, prompt, temperature=0.3)
    used_ai = False
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and llm_res["data"].get("packing_list"):
        advice = llm_res["data"]
        used_ai = True
    else:
        advice = fallback_weather(brief, raw_weather)

    weather_data = {
        **raw_weather,
        "seasonal_outlook": advice.get("seasonal_outlook", ""),
        "best_hours_tip": advice.get("best_hours_tip", ""),
        "packing_list": advice.get("packing_list", []),
        "summary_md": advice.get("summary_md", advice.get("seasonal_outlook", "")),
    }

    cur = raw_weather.get("current")
    summary_text = (
        f"Live: {cur['temp_c']}°C, {cur['condition']} ({len(raw_weather.get('forecast') or [])}-day forecast)"
        if cur
        else f"Seasonal outlook & {len(weather_data['packing_list'])} packing items prepared"
    )
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    trace = {
        "agent": "weather",
        "label": "Weather Agent",
        "status": "done",
        "elapsed_ms": elapsed_ms,
        "source": raw_weather.get("source", "Seasonal Estimate"),
        "used_ai": used_ai,
        "summary": summary_text,
    }
    return {
        "weather_data": weather_data,
        "llm_calls": 1 if used_ai else 0,
        "agent_traces": [trace],
    }
