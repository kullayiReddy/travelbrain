"""Live-data-backed formatters and intent parser for TravelBrain.

No hardcoded destination hotels, restaurants, or attractions are stored here:
all places come from live Wikivoyage, Wikipedia, OpenStreetMap (Photon),
Open-Meteo, and optional Tavily calls. These helpers only parse user intent
and structure live tool output when no LLM API key is configured.
"""

from __future__ import annotations

import re
from typing import Any


def parse_trip_brief_fallback(
    user_query: str,
    previous_brief: dict[str, Any] | None = None,
    builder_hints: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract structured trip parameters from natural language + Trip Builder hints."""
    hints = builder_hints or {}
    q = user_query or ""
    q_lower = q.lower()
    prev = previous_brief or {}

    # Duration
    duration = int(hints.get("duration_days") or 0)
    if not duration:
        m = re.search(r"(\d+)\s*[-\s]?\s*(?:day|days|night|nights)\b", q_lower)
        duration = int(m.group(1)) if m else int(prev.get("duration_days") or 5)
    duration = max(1, min(14, duration))

    # Travelers
    travelers = int(hints.get("travelers") or 0)
    if not travelers:
        if any(w in q_lower for w in ("solo", "alone", "by myself", "1 person")):
            travelers = 1
        elif any(w in q_lower for w in ("couple", "honeymoon", "two people", "2 people", "partner")):
            travelers = 2
        else:
            m = re.search(r"(\d+)\s*(?:people|travelers|travellers|adults|guests|friends)\b", q_lower)
            travelers = int(m.group(1)) if m else int(prev.get("travelers") or 2)
    travelers = max(1, min(12, travelers))

    # Budget tier (check mid-range before bare "budget")
    budget_tier = (hints.get("budget_tier") or "").lower()
    if budget_tier not in ("budget", "mid-range", "luxury"):
        if any(w in q_lower for w in ("luxury", "splurge", "5-star", "five star", "honeymoon", "upscale")):
            budget_tier = "luxury"
        elif any(w in q_lower for w in ("mid-range", "midrange", "mid range", "moderate", "comfortable")):
            budget_tier = "mid-range"
        elif any(w in q_lower for w in ("low-budget", "low budget", "on a budget", "budget trip", "budget-friendly", "budget escape", "cheap", "backpack", "affordable", "low cost")):
            budget_tier = "budget"
        else:
            budget_tier = prev.get("budget_tier") or "mid-range"

    # Pace
    pace = (hints.get("pace") or "").lower()
    if pace not in ("relaxed", "balanced", "packed"):
        if any(w in q_lower for w in ("relaxed", "slow", "chill", "easy", "leisurely")):
            pace = "relaxed"
        elif any(w in q_lower for w in ("packed", "fast", "see everything", "intensive", "busy")):
            pace = "packed"
        else:
            pace = prev.get("pace") or "balanced"

    # Destination (generic extraction — no hardcoded city dictionary)
    dest = (hints.get("destination") or "").strip()
    if not dest:
        m = re.search(
            r"\b(?:to|in|visit|explore)\s+([A-Za-z][A-Za-z\s'-]{1,28}?)"
            r"(?=\s+(?:from|in|for|on|with|during|under|around|by|over|,|\.|!|\?)|$)",
            q,
            re.IGNORECASE,
        )
        if m:
            candidate = m.group(1).strip().title()
            months = {
                "january", "february", "march", "april", "may", "june", "july",
                "august", "september", "october", "november", "december",
                "summer", "winter", "spring", "autumn", "fall", "budget", "trip",
            }
            if candidate.lower() not in months:
                dest = candidate
    if not dest:
        dest = prev.get("destination") or "Paris"

    # Origin
    origin = (hints.get("origin") or "").strip()
    if not origin:
        m = re.search(
            r"\bfrom\s+([A-Za-z][a-zA-Z\s'-]{1,22}?)(?:\s+(?:in|for|on|to|with|,|\.)|$)",
            q,
            re.IGNORECASE,
        )
        if m:
            origin = m.group(1).strip().title()
    if not origin:
        origin = prev.get("origin") or ""

    # Travel dates
    travel_dates = (hints.get("travel_dates") or "").strip()
    if not travel_dates:
        m = re.search(
            r"\b(january|february|march|april|may|june|july|august|september|october|november|december)(?:\s+\d{4})?\b",
            q_lower,
        )
        travel_dates = m.group(0).title() if m else (prev.get("travel_dates") or "Flexible")

    # Interests
    interests = list(hints.get("interests") or [])
    if not interests:
        keyword_map = {
            "culture": ("culture", "history", "temple", "museum", "heritage", "art"),
            "food": ("food", "foodie", "dining", "cuisine", "street food", "vegetarian", "cafe"),
            "nature": ("nature", "hiking", "mountain", "alps", "forest", "park", "scenic"),
            "beaches": ("beach", "island", "coast", "ocean", "sea"),
            "nightlife": ("nightlife", "bars", "club", "music", "party"),
            "shopping": ("shopping", "market", "boutique"),
            "relaxation": ("relax", "spa", "wellness", "yoga", "calm"),
        }
        for tag, words in keyword_map.items():
            if any(w in q_lower for w in words):
                interests.append(tag)
    if not interests:
        interests = prev.get("interests") or ["culture", "food", "local sights"]

    # Budget total heuristic
    budget_total = int(hints.get("budget_total_usd") or 0)
    if not budget_total:
        m = re.search(r"\$\s*([\d,]+)", q)
        if m:
            budget_total = int(m.group(1).replace(",", ""))
        else:
            per_day = 95 if budget_tier == "budget" else 210 if budget_tier == "mid-range" else 480
            flight_est = 650 if origin else 450
            budget_total = round((per_day * duration * max(1, travelers * 0.85)) + flight_est * travelers, -1)

    return {
        "destination": dest,
        "country": prev.get("country", ""),
        "origin": origin,
        "travel_dates": travel_dates,
        "duration_days": duration,
        "travelers": travelers,
        "budget_tier": budget_tier,
        "budget_total_usd": budget_total,
        "pace": pace,
        "interests": interests,
        "best_time_to_visit": "Shoulder seasons (spring & autumn) typically offer balanced weather and crowds.",
        "local_currency": "Local destination currency",
        "timezone": "",
        "language": "Local language (English available in major travel hubs).",
        "visa_tip": "Verify passport validity (6+ months) and entry/visa requirements for your nationality.",
        "top_neighborhoods": [],
        "overview": (
            f"A {duration}-day {budget_tier} trip to {dest} for {travelers} traveler(s), "
            f"built from live Open-Meteo, Wikivoyage, Wikipedia, and OpenStreetMap data."
        ),
        "is_followup": bool(previous_brief),
        "change_summary": f"Updated plan based on: {user_query[:90]}" if previous_brief else "",
    }


def _estimate_nightly_usd(price_str: str, tier: str) -> int:
    """Parse a rough USD nightly price from a live listing price string if possible."""
    if price_str:
        m = re.search(r"\$\s*(\d{2,4})", price_str)
        if m:
            return int(m.group(1))
        m_eur = re.search(r"€\s*(\d{2,4})", price_str)
        if m_eur:
            return round(int(m_eur.group(1)) * 1.08)
        m_gbp = re.search(r"£\s*(\d{2,4})", price_str)
        if m_gbp:
            return round(int(m_gbp.group(1)) * 1.27)
    return 65 if tier == "budget" else 165 if tier == "mid-range" else 390


def _infer_tier(price_str: str, idx: int) -> str:
    low = (price_str or "").lower()
    if any(w in low for w in ("hostel", "budget", "cheap", "dorm")):
        return "budget"
    if any(w in low for w in ("luxury", "suite", "resort", "5-star")):
        return "luxury"
    usd = _estimate_nightly_usd(price_str, "mid-range") if price_str else 0
    if usd:
        if usd < 100:
            return "budget"
        if usd > 280:
            return "luxury"
        return "mid-range"
    return ("budget", "budget", "mid-range", "mid-range", "luxury", "luxury")[idx % 6]


def live_hotels_fallback(
    brief: dict[str, Any],
    live_hotels: list[dict[str, Any]],
    search_hits: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Structure real live Wikivoyage/OSM/Tavily hotel listings without preconfigured data."""
    dest = brief["destination"]
    recs: list[dict[str, Any]] = []
    sources: set[str] = set()

    for idx, h in enumerate(live_hotels[:6]):
        name = (h.get("name") or "").strip()
        if not name:
            continue
        tier = _infer_tier(h.get("price", "") + " " + name, idx)
        nightly = _estimate_nightly_usd(h.get("price", ""), tier)
        src = h.get("source", "Live Listing")
        sources.add(src)
        desc = (h.get("description") or "").strip()
        recs.append(
            {
                "name": name,
                "tier": tier,
                "neighborhood": h.get("neighborhood") or dest,
                "address": h.get("address") or "",
                "nightly_rate_usd": nightly,
                "rating_label": f"Live · {src.split(' ')[0]}",
                "why_it_fits": desc or f"Real {tier} stay located in {h.get('neighborhood') or dest} (retrieved live).",
                "highlights": [
                    x for x in (
                        h.get("neighborhood") or "",
                        h.get("price")[:28] if h.get("price") else "Check live rate",
                        "Official site" if h.get("url") else "Open map listing",
                    ) if x
                ][:3],
                "url": h.get("url", ""),
                "image_file": h.get("image_file", ""),
                "image_url": h.get("image_url", ""),
                "source": src,
            }
        )

    # Supplement from Tavily web search hits if OSM/Wikivoyage returned very few
    if len(recs) < 4 and search_hits:
        for idx, hit in enumerate(search_hits[: 6 - len(recs)]):
            recs.append(
                {
                    "name": (hit.get("title") or f"{dest} Hotel").split(" - ")[0].split(" | ")[0][:70],
                    "tier": brief.get("budget_tier", "mid-range"),
                    "neighborhood": dest,
                    "address": "",
                    "nightly_rate_usd": _estimate_nightly_usd("", brief.get("budget_tier", "mid-range")),
                    "rating_label": "Live · Web",
                    "why_it_fits": (hit.get("content") or "")[:200],
                    "highlights": ["Live web result", "Verify current rates"],
                    "url": hit.get("url", ""),
                    "image_url": hit.get("image_url", ""),
                    "source": "Tavily (Live)",
                }
            )
            sources.add("Tavily (Live)")

    source_label = " + ".join(sorted(sources)) if sources else "Live Search Unavailable"
    return {
        "recommendations": recs,
        "neighborhood_tip": (
            f"Focus on **{brief['top_neighborhoods'][0]['name']}** for central transit and walkability."
            if brief.get("top_neighborhoods")
            else f"Choose a transit-connected district in {dest} to cut commute time."
        ),
        "booking_advice": "Click any listing's official link to verify live availability, room rates, and cancellation rules.",
        "source": source_label,
        "summary_md": (
            f"Retrieved **{len(recs)} live accommodation listings** in **{dest}** from **{source_label}**. "
            "Nightly USD values are rough planning estimates when exact prices aren't published in the source."
        ),
    }


def _guess_category(item: dict[str, Any]) -> str:
    txt = ((item.get("name") or "") + " " + (item.get("description") or "")).lower()
    if any(w in txt for w in ("museum", "gallery", "art")):
        return "Art"
    if any(w in txt for w in ("park", "garden", "mountain", "beach", "lake", "river", "falls", "forest", "hike", "hill")):
        return "Nature"
    if any(w in txt for w in ("market", "food", "cooking", "tea", "wine", "bakery", "cafe")):
        return "Food"
    if any(w in txt for w in ("bar", "club", "pub", "night", "jazz")):
        return "Nightlife"
    if any(w in txt for w in ("shop", "mall", "bazaar", "boutique")):
        return "Shopping"
    if any(w in txt for w in ("spa", "onsen", "bath", "yoga")):
        return "Relaxation"
    if any(w in txt for w in ("tour", "kayak", "bike", "climb", "dive")):
        return "Adventure"
    return "Culture"


def _parse_cost_usd(price_str: str) -> int:
    if not price_str:
        return 0
    low = price_str.lower()
    if "free" in low:
        return 0
    m = re.search(r"\$\s*(\d{1,3})", price_str)
    if m:
        return int(m.group(1))
    m_eur = re.search(r"€\s*(\d{1,3})", price_str)
    if m_eur:
        return round(int(m_eur.group(1)) * 1.08)
    m_gbp = re.search(r"£\s*(\d{1,3})", price_str)
    if m_gbp:
        return round(int(m_gbp.group(1)) * 1.27)
    return 0


def live_activities_fallback(
    brief: dict[str, Any],
    live_attr: list[dict[str, Any]],
    live_dining: list[dict[str, Any]],
    search_hits: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Structure real live attractions and dining spots without hardcoded mock data."""
    dest = brief["destination"]
    exps: list[dict[str, Any]] = []
    dining: list[dict[str, Any]] = []
    sources: set[str] = set()
    best_times = ("Morning", "Afternoon", "Sunset", "Evening")

    for idx, a in enumerate(live_attr[:10]):
        name = (a.get("name") or "").strip()
        if not name:
            continue
        src = a.get("source", "Live Listing")
        sources.add(src)
        exps.append(
            {
                "name": name,
                "category": _guess_category(a),
                "neighborhood": a.get("neighborhood") or dest,
                "duration": "1.5–3 hrs",
                "cost_usd": _parse_cost_usd(a.get("price", "")),
                "best_time": best_times[idx % len(best_times)],
                "description": (a.get("description") or f"Popular attraction in {a.get('neighborhood') or dest} (live listing).")[:240],
                "tip": (a.get("hours") or a.get("directions") or "Check live opening hours before visiting.")[:120],
                "url": a.get("url", ""),
                "image_file": a.get("image_file", ""),
                "image_url": a.get("image_url", ""),
                "source": src,
            }
        )

    for idx, d in enumerate(live_dining[:6]):
        name = (d.get("name") or "").strip()
        if not name:
            continue
        src = d.get("source", "Live Listing")
        sources.add(src)
        price_str = d.get("price", "")
        level = "$$$" if "$$$" in price_str else "$" if ("$" in price_str and "$$" not in price_str) else "$$"
        dining.append(
            {
                "name": name,
                "cuisine": "Local / Regional" if not d.get("osm_value") else d["osm_value"].replace("_", " ").title(),
                "price_level": level,
                "neighborhood": d.get("neighborhood") or dest,
                "signature_dish": "Ask for the house specialty",
                "note": (d.get("description") or d.get("address") or "Live restaurant/cafe listing.")[:140],
                "url": d.get("url", ""),
                "image_file": d.get("image_file", ""),
                "image_url": d.get("image_url", ""),
                "source": src,
            }
        )

    if not exps and search_hits:
        for hit in search_hits[:6]:
            exps.append(
                {
                    "name": (hit.get("title") or f"Explore {dest}").split(" - ")[0][:65],
                    "category": "Culture",
                    "neighborhood": dest,
                    "duration": "2 hrs",
                    "cost_usd": 0,
                    "best_time": "Morning",
                    "description": (hit.get("content") or "")[:220],
                    "tip": "Live web discovery.",
                    "url": hit.get("url", ""),
                    "image_url": hit.get("image_url", ""),
                    "source": "Tavily (Live)",
                }
            )
            sources.add("Tavily (Live)")

    source_label = " + ".join(sorted(sources)) if sources else "Live Search Unavailable"
    return {
        "experiences": exps,
        "dining": dining,
        "hidden_gems": [
            f"Explore side streets in {brief['top_neighborhoods'][0]['name']} early before crowds arrive."
            if brief.get("top_neighborhoods")
            else f"Explore quiet residential lanes around {dest}'s historic core early in the morning.",
            "Look for neighborhood bakeries, cafes, or markets two blocks off main tourist squares.",
            "Leave one open 2-hour block each day for spontaneous local finds.",
        ],
        "source": source_label,
        "summary_md": f"Retrieved **{len(exps)} live attractions** and **{len(dining)} live dining spots** in **{dest}** from **{source_label}**.",
    }


def fallback_flights(brief: dict[str, Any], route: dict[str, Any]) -> dict[str, Any]:
    dep = route.get("departure")
    arr = route.get("arrival") or {"name": f"{brief['destination']} Airport", "iata": "DST"}
    dep_label = f"{dep['name']} ({dep['iata']})" if dep else "Your nearest international hub"
    arr_label = f"{arr['name']} ({arr['iata']})"
    airlines = route.get("live_airlines_sample") or [
        "Major Flag Carrier (direct/hub)",
        "Regional Full-Service Airline",
        "Value / Low-Cost Option",
        "Alliance Partner (1-stop)",
    ]
    return {
        "departure_airport": dep_label,
        "arrival_airport": arr_label,
        "distance_km": route.get("distance_km") or 0,
        "duration": route.get("estimated_duration") or "Varies by origin",
        "fare_low_usd": route.get("estimated_fare_usd_low", 280),
        "fare_high_usd": route.get("estimated_fare_usd_high", 820),
        "recommended_airlines": airlines[:5],
        "stops_info": "Compare nonstop flights for speed vs. 1-stop hub itineraries for 20–35% savings.",
        "peak_season_warning": f"Travel around {brief.get('travel_dates', 'peak season')} can raise fares by 20–45% if booked inside 4 weeks.",
        "booking_tips": [
            "Book international routes 6–10 weeks ahead; Tuesday/Wednesday departures are often cheaper.",
            "Set fare alerts and compare open-jaw tickets if visiting multiple cities.",
            "Check baggage policies carefully on low-cost carriers before comparing base fares.",
        ],
        "local_transport": [
            {"mode": "Airport Express / Rail", "cost_note": "$5–$22 est.", "tip": "Usually the fastest, traffic-proof transfer into downtown."},
            {"mode": "City Metro / Transit Pass", "cost_note": "$8–$18 / day", "tip": "Grab a reloadable transit card or 24h–72h pass on arrival."},
            {"mode": "Walk + Rideshare", "cost_note": "$5–$20 / ride", "tip": "Use rideshare apps for late evenings or cross-district hops."},
        ],
        "source": route.get("source", "TravelBrain Route Estimator"),
        "summary_md": (
            f"Estimated route from **{dep_label}** to **{arr_label}** takes around "
            f"**{route.get('estimated_duration', 'varies')}**, with typical economy round-trip estimates of "
            f"**${route.get('estimated_fare_usd_low', 280)}–${route.get('estimated_fare_usd_high', 820)} per person** "
            f"(not live bookable quotes)."
        ),
    }


def fallback_weather(brief: dict[str, Any], raw_weather: dict[str, Any]) -> dict[str, Any]:
    cur = raw_weather.get("current")
    dest = brief["destination"]
    if cur:
        temp = cur["temp_c"]
        outlook = (
            f"Right now in {raw_weather.get('location', dest)}, it is {temp}°C ({cur['condition']}) "
            f"with {cur['humidity']}% humidity and {cur['wind_kmh']} km/h winds. "
            f"If your trip in {brief.get('travel_dates', 'your chosen dates')} is more than 7 days away, "
            f"use this live forecast as a baseline and verify closer to departure."
        )
        warm = temp >= 22
        cold = temp <= 12
    else:
        outlook = (
            f"Seasonal conditions in {dest} vary noticeably by month ({brief.get('travel_dates', 'flexible dates')}). "
            f"Best overall comfort typically occurs during {brief.get('best_time_to_visit', 'shoulder seasons')}."
        )
        warm, cold = True, False

    packing = [
        "Comfortable broken-in walking shoes",
        "Universal power adapter & portable power bank",
        "Compact packable rain jacket or travel umbrella",
        "Reusable water bottle & daypack",
        "Sunscreen, sunglasses & lip balm",
        "Breathable layers for shifting day/night temps" if warm else "Warm mid-layer fleece & thermal base" if cold else "Light sweater & versatile jacket",
        "Digital & printed copies of passport/bookings",
        "Small travel first-aid & basic medications",
    ]
    return {
        "seasonal_outlook": outlook,
        "best_hours_tip": "Schedule outdoor sightseeing early in the morning (8:00–11:00 AM) and late afternoon to dodge midday crowds or heat.",
        "packing_list": packing,
        "summary_md": outlook,
    }


def fallback_itinerary(
    brief: dict[str, Any],
    flight_data: dict[str, Any],
    hotel_data: dict[str, Any],
    activities_data: dict[str, Any],
) -> dict[str, Any]:
    days_count = max(1, min(14, int(brief.get("duration_days") or 5)))
    travelers = max(1, int(brief.get("travelers") or 2))
    tier = brief.get("budget_tier", "mid-range")
    dest = brief["destination"]
    exps = activities_data.get("experiences") or []
    dining = activities_data.get("dining") or []

    days = []
    for d in range(1, days_count + 1):
        exp_a = exps[(d * 2 - 2) % len(exps)] if exps else {"name": f"Explore {dest} Center", "neighborhood": dest, "cost_usd": 0, "tip": "Take it slow", "image_url": ""}
        exp_b = exps[(d * 2 - 1) % len(exps)] if exps else {"name": f"Local Walk & Views", "neighborhood": dest, "cost_usd": 0, "tip": "Great for photos", "image_url": ""}
        meal = dining[(d - 1) % len(dining)] if dining else {"name": f"Local {dest} eatery", "signature_dish": "Regional specialty", "neighborhood": dest}

        if d == 1:
            title = f"Arrival & First Taste of {dest}"
            theme = "Arrival & Orientation"
            slots = [
                {"period": "Morning", "time": "10:00", "activity": f"Arrive at {flight_data.get('arrival_airport', dest)} & transfer to hotel", "location": exp_a["neighborhood"], "transit_tip": "Airport rail or rideshare (30–50 min)", "cost_usd": 20, "notes": "Drop bags early if check-in is in the afternoon."},
                {"period": "Afternoon", "time": "14:00", "activity": exp_a["name"], "location": exp_a["neighborhood"], "transit_tip": "Walkable or short transit ride", "cost_usd": int(exp_a.get("cost_usd", 0)), "notes": exp_a.get("tip", "")},
                {"period": "Evening", "time": "19:00", "activity": f"Welcome dinner at {meal['name']}", "location": meal.get("neighborhood", dest), "transit_tip": "Short walk or metro ride", "cost_usd": 38 if tier == "mid-range" else 22 if tier == "budget" else 80, "notes": f"Try: {meal.get('signature_dish', 'local specialty')}"},
            ]
        elif d == days_count:
            title = "Final Highlights & Departure"
            theme = "Relaxed Farewell"
            slots = [
                {"period": "Morning", "time": "09:00", "activity": f"Morning visit to {exp_a['name']}", "location": exp_a["neighborhood"], "transit_tip": "Easy walk from stay", "cost_usd": int(exp_a.get("cost_usd", 0)), "notes": "Pick up local souvenirs nearby."},
                {"period": "Afternoon", "time": "12:30", "activity": f"Farewell lunch at {meal['name']}", "location": meal.get("neighborhood", dest), "transit_tip": "Keep luggage stored at hotel", "cost_usd": 32 if tier == "mid-range" else 18 if tier == "budget" else 65, "notes": "Confirm airport traffic buffer."},
                {"period": "Evening", "time": "16:30", "activity": f"Head to {flight_data.get('arrival_airport', 'airport')} for return flight", "location": "Airport", "transit_tip": "Leave 3 hours ahead for international departures", "cost_usd": 20, "notes": "Safe travels!"},
            ]
        else:
            title = f"{exp_a['neighborhood']} & {exp_b.get('category', 'Local')} Highlights"
            theme = f"{exp_a.get('category', 'Culture')} & {exp_b.get('category', 'Explore')}"
            slots = [
                {"period": "Morning", "time": "09:00", "activity": exp_a["name"], "location": exp_a["neighborhood"], "transit_tip": "Metro or walk (15–25 min)", "cost_usd": int(exp_a.get("cost_usd", 0)), "notes": exp_a.get("tip", "")},
                {"period": "Afternoon", "time": "13:30", "activity": exp_b["name"], "location": exp_b["neighborhood"], "transit_tip": "Clustered transit hop (10–20 min)", "cost_usd": int(exp_b.get("cost_usd", 0)), "notes": exp_b.get("tip", "")},
                {"period": "Evening", "time": "19:00", "activity": f"Dinner at {meal['name']} & evening stroll", "location": meal.get("neighborhood", exp_b["neighborhood"]), "transit_tip": "Walkable evening loop", "cost_usd": 38 if tier == "mid-range" else 20 if tier == "budget" else 85, "notes": f"Must-try: {meal.get('signature_dish', 'house dish')}"},
            ]

        daily_cost = sum(s["cost_usd"] for s in slots)
        days.append(
            {
                "day": d,
                "title": title,
                "theme": theme,
                "neighborhood_focus": exp_a["neighborhood"],
                "image_url": exp_a.get("image_url") or exp_b.get("image_url") or "",
                "daily_cost_usd": daily_cost * travelers,
                "slots": slots,
                "dining_tip": f"Recommended spot: {meal['name']} ({meal.get('signature_dish', 'local specialty')})",
            }
        )

    avg_fare = round((flight_data.get("fare_low_usd", 300) + flight_data.get("fare_high_usd", 700)) / 2)
    flights_total = avg_fare * travelers
    tier_recs = [r for r in (hotel_data.get("recommendations") or []) if r.get("tier") == tier]
    all_recs = hotel_data.get("recommendations") or []
    sample_recs = tier_recs or all_recs
    nightly = (
        round(sum(r.get("nightly_rate_usd", 140) for r in sample_recs) / len(sample_recs))
        if sample_recs
        else (65 if tier == "budget" else 175 if tier == "mid-range" else 460)
    )
    rooms = max(1, (travelers + 1) // 2)
    nights = max(1, days_count - 1) if days_count > 1 else 1
    accommodation_total = nightly * nights * rooms
    food_pp_day = 28 if tier == "budget" else 55 if tier == "mid-range" else 120
    food_total = food_pp_day * days_count * travelers
    act_pp_day = 18 if tier == "budget" else 35 if tier == "mid-range" else 75
    activities_total = act_pp_day * days_count * travelers
    transit_total = (10 if tier == "budget" else 18 if tier == "mid-range" else 42) * days_count * travelers
    subtotal = flights_total + accommodation_total + food_total + activities_total + transit_total
    buffer_amt = round(subtotal * 0.1)

    return {
        "days": days,
        "budget_breakdown": {
            "flights": flights_total,
            "accommodation": accommodation_total,
            "food": food_total,
            "activities": activities_total,
            "local_transport": transit_total,
            "buffer": buffer_amt,
            "saving_tips": [
                "Book key attractions & flights early to lock in lower advance tiers.",
                "Mix one sit-down signature dinner with local street food/market lunches each day.",
                "Use multi-day transit passes instead of single rideshare trips.",
            ],
        },
        "summary_md": f"Balanced **{days_count}-day itinerary** for **{travelers} traveler(s)** in **{dest}**, assembled from live attractions and dining listings.",
    }


def fallback_final_markdown(
    brief: dict[str, Any],
    flight_data: dict[str, Any],
    hotel_data: dict[str, Any],
    weather_data: dict[str, Any],
    itinerary_data: dict[str, Any],
) -> str:
    dest = brief["destination"]
    bb = itinerary_data.get("budget_breakdown") or {}
    total = bb.get("total", 0)
    per_person = bb.get("per_person", 0)
    cur = weather_data.get("current")
    weather_line = (
        f"**Live right now ({weather_data.get('source', 'Open-Meteo')}):** {cur['temp_c']}°C, {cur['condition']} "
        f"(Humidity {cur['humidity']}%, Wind {cur['wind_kmh']} km/h)."
        if cur
        else weather_data.get("seasonal_outlook", "")
    )
    neighborhoods_md = "\n".join(
        f"- **{n['name']}** — {n['vibe']} *(best for: {n['best_for']})*"
        for n in (brief.get("top_neighborhoods") or [])
    ) or f"- Explore central {dest} and its surrounding transit-connected districts."
    hotels_md = "\n".join(
        f"- **{h['name']}** ({h['tier'].title()}, ~${h['nightly_rate_usd']}/night est.) — {h['neighborhood']}"
        for h in (hotel_data.get("recommendations") or [])[:4]
    ) or "- Open the **Hotels** tab to review live accommodation options."
    return f"""## Trip Summary
{brief.get('overview', '')}

- **Destination:** {dest}{(', ' + brief['country']) if brief.get('country') else ''}
- **Duration:** {brief.get('duration_days')} days · **Travelers:** {brief.get('travelers')} · **Pace:** {brief.get('pace', 'balanced').title()}
- **Budget Tier:** {brief.get('budget_tier', 'mid-range').title()} · **When:** {brief.get('travel_dates', 'Flexible')}
- **Timezone:** {brief.get('timezone', 'Local time')}

## Highlights & Neighborhoods
{neighborhoods_md}

## Flight & Transportation Guide
- **Route:** {flight_data.get('departure_airport')} → {flight_data.get('arrival_airport')}
- **Typical Duration:** {flight_data.get('duration')}
- **Estimated Economy Fare:** ${flight_data.get('fare_low_usd')}–${flight_data.get('fare_high_usd')} per person *(estimate only — not a live bookable quote)*
- **Peak Warning:** {flight_data.get('peak_season_warning', '')}

## Recommended Stays *(Live Listings)*
{hotels_md}

> *{hotel_data.get('booking_advice', '')}*

## Weather & Packing Snapshot
{weather_line}

- {weather_data.get('best_hours_tip', '')}
- **Pack:** {', '.join((weather_data.get('packing_list') or [])[:6])}

## Budget Estimate
| Category | Estimated Total ({brief.get('travelers')} traveler(s)) |
|---|---:|
| Flights (round-trip est.) | ${bb.get('flights', 0):,} |
| Accommodation | ${bb.get('accommodation', 0):,} |
| Food & Dining | ${bb.get('food', 0):,} |
| Activities & Entry | ${bb.get('activities', 0):,} |
| Local Transport | ${bb.get('local_transport', 0):,} |
| Contingency Buffer (10%) | ${bb.get('buffer', 0):,} |
| **Estimated Grand Total** | **${total:,}** (~${per_person:,} / person) |

## Essential Tips & Next Steps
- **Visa / Entry:** {brief.get('visa_tip', '')}
- **Try asking next:** *"Make Day 2 more relaxed and add vegetarian restaurants"*, *"Switch hotels to boutique stays under $180/night"*, or *"Convert this into a lower-budget plan"*.
"""
