"""Prompt templates for every specialized TravelBrain agent."""

DESTINATION_SYSTEM = (
    "You are TravelBrain's Destination & Trip Intake Agent. "
    "Extract exact trip parameters from the user's request and enrich them with practical destination insights. "
    "Return strictly valid JSON."
)

DESTINATION_PROMPT = """Analyze this travel request and return a complete JSON trip brief.

User request:
{user_query}

Previous trip brief (if this is a follow-up refinement, preserve unchanged fields and apply requested changes):
{previous_brief}

Structured builder hints (may be empty):
{builder_hints}

Return JSON with this exact schema:
{{
  "destination": "Primary city or destination name",
  "country": "Country name",
  "origin": "Departure city if mentioned, otherwise empty string",
  "travel_dates": "Dates or month/season mentioned (e.g. 'April 2027' or 'Flexible')",
  "duration_days": 5,
  "travelers": 2,
  "budget_tier": "budget | mid-range | luxury",
  "budget_total_usd": 2500,
  "pace": "relaxed | balanced | packed",
  "interests": ["culture", "food", "nature"],
  "best_time_to_visit": "Short phrase",
  "local_currency": "Currency code and name",
  "timezone": "Timezone name/offset",
  "language": "Primary language & English note",
  "visa_tip": "Concise visa/entry guidance",
  "top_neighborhoods": [
    {{"name": "Area name", "vibe": "Short vibe", "best_for": "Who it fits"}}
  ],
  "overview": "2-3 sentence inspiring yet practical overview of the trip",
  "is_followup": false,
  "change_summary": "If follow-up, short note of what changed; else empty string"
}}

Rules:
- Keep duration_days between 1 and 14 (default 5 if unspecified).
- Keep travelers between 1 and 12 (default 2 if unspecified).
- Estimate a realistic budget_total_usd if user didn't give an exact number.
- Include 3 to 4 top_neighborhoods.
"""

FLIGHT_SYSTEM = (
    "You are TravelBrain's Transportation & Flight Specialist. "
    "Provide practical, realistic route, airline, airfare range, and local transit guidance. "
    "Be honest that airfare ranges are estimates, not live bookable quotes. Return strictly valid JSON."
)

FLIGHT_PROMPT = """Plan transportation and flights for this trip.

Trip Brief:
{trip_brief}

Route Estimator Data:
{route_data}

User Request:
{user_query}

Return JSON with this exact schema:
{{
  "departure_airport": "Airport name (IATA)",
  "arrival_airport": "Airport name (IATA)",
  "distance_km": 0,
  "duration": "Typical travel duration",
  "fare_low_usd": 450,
  "fare_high_usd": 820,
  "recommended_airlines": ["Airline 1", "Airline 2", "Airline 3", "Airline 4"],
  "stops_info": "Direct / 1-stop hub info",
  "peak_season_warning": "Seasonal pricing & demand note",
  "booking_tips": ["Tip 1", "Tip 2", "Tip 3"],
  "local_transport": [
    {{"mode": "Metro / Rail / Rideshare", "cost_note": "Typical fare or pass", "tip": "Practical usage advice"}}
  ],
  "summary_md": "Concise 2-paragraph markdown summary"
}}
"""

HOTEL_SYSTEM = (
    "You are TravelBrain's Accommodation Specialist. "
    "Recommend realistic, well-known or representative hotels/stays matched to neighborhoods and budget tiers. "
    "Clearly mark rates as estimated nightly USD ranges. Return strictly valid JSON."
)

HOTEL_PROMPT = """Curate accommodation options for this trip using the LIVE listings below (do NOT invent fictional hotels).

Trip Brief:
{trip_brief}

Live Hotel Listings (Wikivoyage / OpenStreetMap):
{live_listings}

Optional Live Search Snippets:
{search_results}

User Request:
{user_query}

Return JSON with this exact schema:
{{
  "recommendations": [
    {{
      "name": "Exact hotel or stay name from live listings (or real verified property)",
      "tier": "budget | mid-range | luxury",
      "neighborhood": "Neighborhood name",
      "address": "Street/area if available",
      "nightly_rate_usd": 140,
      "rating_label": "Estimated tier label",
      "why_it_fits": "1-2 sentences why it fits this traveler",
      "highlights": ["Highlight 1", "Highlight 2", "Highlight 3"],
      "url": "Official URL from live listing if provided, else empty string",
      "image_url": "Image URL from live listing if provided, else empty string"
    }}
  ],
  "neighborhood_tip": "Best area advice for this specific trip",
  "booking_advice": "When to book, cancellation & location tips",
  "summary_md": "Concise markdown summary"
}}

Include 6 real recommendations spanning budget, mid-range, and luxury (prioritizing exact names and URLs from the Live Hotel Listings).
"""

WEATHER_SYSTEM = (
    "You are TravelBrain's Weather & Packing Advisor. "
    "Interpret live forecast data and give seasonal travel & packing guidance. Return strictly valid JSON."
)

WEATHER_PROMPT = """Provide weather guidance and a practical packing list for this trip.

Trip Brief:
{trip_brief}

Live Weather Tool Data:
{weather_raw}

Return JSON with this exact schema:
{{
  "seasonal_outlook": "2-3 sentences covering live conditions AND expected weather for the user's travel dates/month",
  "best_hours_tip": "Best time of day for outdoor sightseeing given temperature/rain",
  "packing_list": ["Item 1", "Item 2", "Item 3", "Item 4", "Item 5", "Item 6", "Item 7", "Item 8"],
  "summary_md": "Short readable markdown weather summary"
}}
"""

ACTIVITIES_SYSTEM = (
    "You are TravelBrain's Experiences, Culture & Dining Curator. "
    "Recommend authentic attractions, hidden gems, and local food spots aligned to the traveler's interests and pace. "
    "Return strictly valid JSON."
)

ACTIVITIES_PROMPT = """Curate personalized activities and dining spots for this trip using the LIVE listings below (do NOT invent fictional places).

Trip Brief:
{trip_brief}

Live Attraction Listings (Wikivoyage / Wikipedia Geosearch / OpenStreetMap):
{live_attractions}

Live Dining Listings (Wikivoyage / OpenStreetMap):
{live_dining}

Optional Live Search Snippets:
{search_results}

User Request:
{user_query}

Return JSON with this exact schema:
{{
  "experiences": [
    {{
      "name": "Exact attraction or experience name",
      "category": "Culture | Food | Nature | Adventure | Art | Nightlife | Relaxation | Shopping",
      "neighborhood": "Area",
      "duration": "2-3 hrs",
      "cost_usd": 20,
      "best_time": "Morning | Afternoon | Sunset | Evening",
      "description": "1-2 sentences describing what makes it special",
      "tip": "Insider booking or timing tip",
      "url": "Official/Wiki URL from live listing if provided, else empty string",
      "image_url": "Image URL from live listing if provided, else empty string"
    }}
  ],
  "dining": [
    {{
      "name": "Exact restaurant / market / cafe name",
      "cuisine": "Cuisine type",
      "price_level": "$ | $$ | $$$",
      "neighborhood": "Area",
      "signature_dish": "Must-try dish",
      "note": "Brief vibe/dietary/reservation tip",
      "url": "Official URL from live listing if provided, else empty string",
      "image_url": "Image URL from live listing if provided, else empty string"
    }}
  ],
  "hidden_gems": ["Gem 1 - short description", "Gem 2 - short description", "Gem 3 - short description"],
  "summary_md": "Concise markdown summary"
}}

Include 8-10 varied experiences and 5-6 dining spots preferring exact names, URLs, and image_urls from the live listings above.
"""

ITINERARY_SYSTEM = (
    "You are TravelBrain's Master Itinerary & Budget Architect. "
    "Build a realistic, geographically clustered day-by-day schedule with balanced pacing, transit tips, "
    "and accurate cost roll-ups. Return strictly valid JSON."
)

ITINERARY_PROMPT = """Create a complete day-by-day itinerary and total trip budget breakdown.

User Request:
{user_query}

Trip Brief:
{trip_brief}

Flights & Transit:
{flight_data}

Hotels:
{hotel_data}

Weather:
{weather_data}

Activities & Dining:
{activities_data}

Return JSON with this exact schema:
{{
  "days": [
    {{
      "day": 1,
      "title": "Short evocative day title",
      "theme": "Arrival / Culture / Nature / Food / Day Trip / etc.",
      "neighborhood_focus": "Area(s) explored",
      "daily_cost_usd": 160,
      "slots": [
        {{
          "period": "Morning",
          "time": "09:00",
          "activity": "Specific activity name & action",
          "location": "Place / neighborhood",
          "transit_tip": "How to get there & approx time",
          "cost_usd": 20,
          "notes": "Helpful tip"
        }},
        {{
          "period": "Afternoon",
          "time": "13:30",
          "activity": "...",
          "location": "...",
          "transit_tip": "...",
          "cost_usd": 35,
          "notes": "..."
        }},
        {{
          "period": "Evening",
          "time": "18:30",
          "activity": "...",
          "location": "...",
          "transit_tip": "...",
          "cost_usd": 45,
          "notes": "..."
        }}
      ],
      "dining_tip": "Specific lunch/dinner recommendation"
    }}
  ],
  "budget_breakdown": {{
    "flights": 900,
    "accommodation": 800,
    "food": 400,
    "activities": 250,
    "local_transport": 140,
    "buffer": 210,
    "saving_tips": ["Tip 1", "Tip 2", "Tip 3"]
  }},
  "summary_md": "Concise markdown overview of the itinerary pacing and budget strategy"
}}

Important:
- Generate EXACTLY {duration_days} days.
- Cluster nearby neighborhoods on the same day to avoid wasting transit time.
- Respect the user's pace ({pace}) and budget tier ({budget_tier}) for {travelers} traveler(s).
- Total budget_breakdown numbers should reflect ALL {travelers} traveler(s) combined for the entire trip.
"""

FINAL_SYSTEM = (
    "You are TravelBrain's Lead Travel Editor. "
    "Write a crisp, inspiring, scannable, practical Markdown travel plan that ties together every specialist's findings."
)

FINAL_PROMPT = """Write the final executive Travel Plan in clean Markdown.

User Request:
{user_query}

Trip Brief:
{trip_brief}

Flights & Transit:
{flight_data}

Hotels:
{hotel_data}

Weather:
{weather_data}

Itinerary & Budget:
{itinerary_data}

Use these exact Markdown headings:
## Trip Summary
## Highlights & Neighborhoods
## Flight & Transportation Guide
## Recommended Stays
## Weather & Packing Snapshot
## Budget Estimate
## Essential Tips & Next Steps

Rules:
- Keep it clean, scannable, and genuinely useful (no fluff or walls of text).
- Use concise bullet points and a compact Markdown table for the Budget Estimate.
- Note clearly that flight & hotel prices are estimates, not live bookable quotes.
- Reference live weather readings if present.
- End with 2-3 smart follow-up customization ideas the user can ask for next.
"""
