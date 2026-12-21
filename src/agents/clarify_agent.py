"""Interactive intake clarifier — asks smart follow-up questions before planning if details are missing."""

from __future__ import annotations

import json
import re
from typing import Any

from src.agents.fallback_data import parse_trip_brief_fallback
from src.clients.llm import call_llm_json

CLARIFY_SYSTEM = (
    "You are TravelBrain's friendly Trip Intake Assistant. "
    "Inspect a user's travel prompt and decide if 2 to 4 short clarifying questions "
    "would meaningfully improve route choice (flight vs train vs drive), budget, stays, and itinerary. "
    "Do NOT ask for information the user already provided or that live GPS already supplies. "
    "Return strictly valid JSON."
)

CLARIFY_PROMPT = """Evaluate this trip request and decide whether to ask quick clarifying questions.

User request:
{user_query}

User live GPS location (if shared):
{user_location}

Return JSON with this exact schema:
{{
  "needs_clarification": true,
  "summary": "Friendly 1-sentence intro referencing their destination",
  "parsed": {{
    "destination": "detected destination or empty",
    "origin": "detected origin or live GPS city or empty",
    "duration_days": null,
    "travelers": null,
    "budget_tier": "",
    "travel_dates": "",
    "pace": "",
    "interests": []
  }},
  "questions": [
    {{
      "id": "origin",
      "question": "Where are you traveling from? (Helps pick Flight vs Train vs Drive)",
      "type": "text",
      "placeholder": "e.g. Mumbai, London, or click Live Location",
      "options": []
    }},
    {{
      "id": "budget_tier",
      "question": "What's your comfort / budget style?",
      "type": "single",
      "options": [
        {{"label": "Budget", "value": "budget"}},
        {{"label": "Mid-range", "value": "mid-range"}},
        {{"label": "Luxury", "value": "luxury"}}
      ]
    }}
  ]
}}

Rules:
- Ask at most 4 questions (only the MOST useful missing ones: origin, duration_days, budget_tier, travelers, travel_dates, pace, interests, transport_pref).
- If the request already clearly gives destination + (origin or live GPS) + duration + budget + travelers/interests, set "needs_clarification": false and "questions": [].
- Prefer "single" or "multi" option pills so answering takes 1 click. Use "text" only for origin or travel dates if helpful.
"""


def _deterministic_clarify(
    user_query: str,
    user_location: dict[str, Any] | None = None,
) -> dict[str, Any]:
    q = (user_query or "").strip()
    q_low = q.lower()
    loc = user_location or {}
    parsed = parse_trip_brief_fallback(q)

    has_dest = bool(
        re.search(r"\b(?:to|in|visit|explore)\s+[A-Za-z]{2,}", q, re.I)
    )
    has_origin = bool(
        re.search(r"\bfrom\s+[A-Za-z]{2,}", q, re.I) or loc.get("city")
    )
    has_duration = bool(re.search(r"\b\d+\s*[-\s]?\s*(?:day|days|night|nights)\b", q_low))
    has_budget = any(
        w in q_low
        for w in (
            "budget", "mid-range", "midrange", "mid range", "luxury",
            "cheap", "splurge", "affordable", "moderate", "upscale", "$",
        )
    )
    has_travelers = bool(
        re.search(
            r"\b(solo|alone|couple|honeymoon|family|friends|\d+\s*(?:people|travelers|travellers|adults|guests))\b",
            q_low,
        )
    )
    has_pace = any(w in q_low for w in ("relaxed", "slow", "chill", "balanced", "packed", "fast", "leisurely"))
    has_dates = bool(
        re.search(
            r"\b(january|february|march|april|may|june|july|august|september|october|november|december|summer|winter|spring|autumn|weekend|next week|next month)\b",
            q_low,
        )
    )

    questions: list[dict[str, Any]] = []

    if not has_origin:
        questions.append({
            "id": "origin",
            "question": "Where are you starting from? (So we can compare Flight vs Train vs Drive)",
            "type": "text",
            "placeholder": "e.g. Mumbai, London — or enable Live Location above",
            "options": [],
        })
    if not has_duration:
        questions.append({
            "id": "duration_days",
            "question": "How many days is this trip?",
            "type": "single",
            "options": [
                {"label": "2–3 days", "value": "3"},
                {"label": "5 days", "value": "5"},
                {"label": "7 days", "value": "7"},
                {"label": "10+ days", "value": "10"},
            ],
        })
    if not has_budget:
        questions.append({
            "id": "budget_tier",
            "question": "What budget style fits best?",
            "type": "single",
            "options": [
                {"label": "Budget", "value": "budget"},
                {"label": "Mid-range", "value": "mid-range"},
                {"label": "Luxury", "value": "luxury"},
            ],
        })
    if not has_travelers:
        questions.append({
            "id": "travelers",
            "question": "Who is traveling?",
            "type": "single",
            "options": [
                {"label": "Solo (1)", "value": "1"},
                {"label": "Couple (2)", "value": "2"},
                {"label": "Small group (4)", "value": "4"},
                {"label": "Family / 5+", "value": "5"},
            ],
        })
    if len(questions) < 4 and not has_pace:
        questions.append({
            "id": "pace",
            "question": "What pace do you prefer?",
            "type": "single",
            "options": [
                {"label": "Relaxed", "value": "relaxed"},
                {"label": "Balanced", "value": "balanced"},
                {"label": "Packed", "value": "packed"},
            ],
        })
    if len(questions) < 4 and not has_dates:
        questions.append({
            "id": "travel_dates",
            "question": "When are you planning to go?",
            "type": "single",
            "options": [
                {"label": "This month / Soon", "value": "Upcoming"},
                {"label": "Spring (Mar–May)", "value": "April"},
                {"label": "Summer (Jun–Aug)", "value": "July"},
                {"label": "Winter (Nov–Feb)", "value": "December"},
            ],
        })

    dest_label = parsed.get("destination", "your trip") if has_dest else "your trip"
    questions = questions[:4]
    return {
        "needs_clarification": len(questions) >= 2,
        "summary": (
            f"A few quick questions to tailor your route, stays, and daily plan for {dest_label}:"
            if questions
            else f"Got everything needed to plan {dest_label}!"
        ),
        "parsed": {
            "destination": parsed.get("destination", "") if has_dest else "",
            "origin": loc.get("city") or parsed.get("origin", ""),
            "duration_days": parsed.get("duration_days") if has_duration else None,
            "travelers": parsed.get("travelers") if has_travelers else None,
            "budget_tier": parsed.get("budget_tier") if has_budget else "",
            "travel_dates": parsed.get("travel_dates") if has_dates else "",
            "pace": parsed.get("pace") if has_pace else "",
            "interests": parsed.get("interests") or [],
        },
        "questions": questions,
        "source": "Smart Intake (Local)",
    }


def analyze_clarification(
    user_query: str,
    user_location: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return smart clarifying questions before running the full 7-agent pipeline."""
    loc = user_location or {}
    loc_str = json.dumps(loc, ensure_ascii=False) if loc.get("city") else "Not shared"
    prompt = CLARIFY_PROMPT.format(user_query=user_query, user_location=loc_str)

    llm_res = call_llm_json(CLARIFY_SYSTEM, prompt, temperature=0.25)
    if llm_res["ok"] and isinstance(llm_res["data"], dict) and "needs_clarification" in llm_res["data"]:
        data = llm_res["data"]
        qs = [
            q for q in (data.get("questions") or [])
            if isinstance(q, dict) and q.get("question") and q.get("id")
        ][:4]
        return {
            "needs_clarification": bool(data.get("needs_clarification")) and bool(qs),
            "summary": data.get("summary") or "A few quick details will make your plan much better:",
            "parsed": data.get("parsed") or {},
            "questions": qs,
            "source": f"{llm_res['provider'].title()} Intake",
        }

    return _deterministic_clarify(user_query, loc)
