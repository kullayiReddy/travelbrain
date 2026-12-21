"""TravelBrain MCP Server (Model Context Protocol).

Exposes TravelBrain's 7-agent LangGraph travel planner, live Wikivoyage /
Wikipedia / Wikimedia Commons / OpenStreetMap listings & photos, multi-mode
route comparison (Flight / Train / Drive / Bus), live weather, live FX rates,
and SQLite trip persistence to any MCP client (Antigravity, Claude Desktop,
Cursor, etc.).

Run over stdio:
    .venv/Scripts/python.exe mcp_server.py
"""

from __future__ import annotations

import logging
import sys
from typing import Any

# CRITICAL for MCP stdio transport: keep all logs strictly on stderr.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
# Prevent httpx INFO logs from leaking query-param API keys (e.g. AviationStack).
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from src.agents.clarify_agent import analyze_clarification
from src.clients.cache import cache
from src.clients.storage import db_stats, delete_trip, get_trip, list_trips
from src.config.session import credential_status
from src.graph.runner import run_travel_agent
from src.tools.aviation import estimate_route_metrics
from src.tools.currency import get_exchange_rates
from src.tools.geo_weather import geocode_place, get_live_weather, reverse_geocode
from src.tools.live_places import (
    enrich_items_with_images,
    fetch_destination_overview,
    fetch_live_attractions_and_dining,
    fetch_live_hotels,
)

mcp = _MCPServer(
    "travelbrain",
    instructions=(
        "TravelBrain is a multi-agent AI travel planner with live Wikivoyage, "
        "Wikipedia, Wikimedia Commons, OpenStreetMap (Photon), Open-Meteo / "
        "OpenWeather, and live FX exchange rates. Use `clarify_trip_request` "
        "when a request is missing key details, `plan_trip` to generate a full "
        "day-by-day itinerary and save it, or call the individual live tools "
        "for weather, hotels, attractions, dining, route comparison, and currency."
    ),
)


@mcp.tool()
def plan_trip(
    query: str,
    origin: str = "",
    trip_id: str = "",
    origin_lat: float | None = None,
    origin_lon: float | None = None,
    duration_days: int = 0,
    travelers: int = 0,
    budget_tier: str = "",
    pace: str = "",
) -> dict[str, Any]:
    """Run TravelBrain's full 7-agent LangGraph pipeline and save the trip to SQLite.

    Supports follow-up refinements when `trip_id` is passed. Optionally supply
    `origin_lat` and `origin_lon` to calculate exact GPS route comparisons.
    """
    hints: dict[str, Any] = {}
    if origin.strip():
        hints["origin"] = origin.strip()
    if duration_days and duration_days > 0:
        hints["duration_days"] = min(14, max(1, duration_days))
    if travelers and travelers > 0:
        hints["travelers"] = min(12, max(1, travelers))
    if budget_tier.strip().lower() in ("budget", "mid-range", "luxury"):
        hints["budget_tier"] = budget_tier.strip().lower()
    if pace.strip().lower() in ("relaxed", "balanced", "packed"):
        hints["pace"] = pace.strip().lower()

    user_location: dict[str, Any] | None = None
    if origin_lat is not None and origin_lon is not None:
        rev = reverse_geocode(origin_lat, origin_lon)
        user_location = rev or {
            "city": origin.strip() or "Current Location",
            "lat": origin_lat,
            "lon": origin_lon,
            "label": origin.strip() or f"{origin_lat:.3f}, {origin_lon:.3f}",
        }
    elif origin.strip():
        user_location = {"city": origin.strip(), "label": origin.strip()}

    return run_travel_agent(
        user_input=query,
        trip_id=trip_id.strip() or None,
        builder_hints=hints or None,
        user_location=user_location,
    )


@mcp.tool()
def clarify_trip_request(
    query: str,
    origin_city: str = "",
    origin_lat: float | None = None,
    origin_lon: float | None = None,
) -> dict[str, Any]:
    """Analyze a trip prompt and return 2-4 targeted clarifying questions if details are missing."""
    user_location: dict[str, Any] | None = None
    if origin_lat is not None and origin_lon is not None:
        user_location = reverse_geocode(origin_lat, origin_lon) or {
            "city": origin_city or "Current Location",
            "lat": origin_lat,
            "lon": origin_lon,
        }
    elif origin_city.strip():
        user_location = {"city": origin_city.strip(), "label": origin_city.strip()}
    return analyze_clarification(query, user_location=user_location)


@mcp.tool()
def compare_routes(
    origin: str,
    destination: str,
    origin_lat: float | None = None,
    origin_lon: float | None = None,
    origin_country: str = "",
) -> dict[str, Any]:
    """Compare Flight, Train, Drive, and Bus from origin to destination and recommend the best way to go."""
    origin_geo = geocode_place(origin) if (origin and (origin_lat is None or origin_lon is None)) else None
    dest_geo = geocode_place(destination)

    o_coords = (
        (origin_lat, origin_lon)
        if origin_lat is not None and origin_lon is not None
        else ((origin_geo["latitude"], origin_geo["longitude"]) if origin_geo else None)
    )
    d_coords = (dest_geo["latitude"], dest_geo["longitude"]) if dest_geo else None

    return estimate_route_metrics(
        origin=origin,
        destination=destination,
        origin_coords=o_coords,
        dest_coords=d_coords,
        origin_country=origin_country or (origin_geo.get("country", "") if origin_geo else ""),
        dest_country=dest_geo.get("country", "") if dest_geo else "",
    )


@mcp.tool()
def get_destination_overview(destination: str, country: str = "") -> dict[str, Any]:
    """Fetch live Wikipedia summary, hero image URL, Wikipedia link, coordinates, and Wikivoyage districts."""
    geo = geocode_place(destination)
    resolved_country = country or (geo.get("country", "") if geo else "")
    overview = fetch_destination_overview(destination, resolved_country)
    if geo:
        overview["coordinates"] = {"lat": geo["latitude"], "lon": geo["longitude"]}
        overview["country"] = resolved_country
        overview["timezone"] = geo.get("timezone", "")
    return overview


@mcp.tool()
def get_destination_weather(destination: str) -> dict[str, Any]:
    """Fetch live current conditions and 7-day forecast (OpenWeather if configured, else free Open-Meteo)."""
    return get_live_weather(destination)


@mcp.tool()
def search_live_hotels(
    destination: str,
    limit: int = 8,
    include_images: bool = True,
) -> dict[str, Any]:
    """Fetch live hotel/hostel/guesthouse listings from Wikivoyage and OpenStreetMap (Photon)."""
    geo = geocode_place(destination)
    hotels = fetch_live_hotels(
        destination,
        lat=geo["latitude"] if geo else None,
        lon=geo["longitude"] if geo else None,
        limit=max(1, min(15, limit)),
    )
    if include_images and hotels:
        enrich_items_with_images(hotels, destination=destination, kind_hint="hotel", max_items=min(8, len(hotels)))
    return {"destination": destination, "count": len(hotels), "hotels": hotels}


@mcp.tool()
def search_live_attractions_and_dining(
    destination: str,
    include_images: bool = True,
) -> dict[str, Any]:
    """Fetch live attractions and dining spots from Wikivoyage, Wikipedia Geosearch, and OpenStreetMap."""
    geo = geocode_place(destination)
    attractions, dining = fetch_live_attractions_and_dining(
        destination,
        lat=geo["latitude"] if geo else None,
        lon=geo["longitude"] if geo else None,
    )
    if include_images:
        used: set[str] = set()
        enrich_items_with_images(attractions, destination=destination, kind_hint="landmark attraction", max_items=10, used_urls=used)
        for a in attractions:
            if a.get("image_url"):
                used.add(a["image_url"])
        enrich_items_with_images(dining, destination=destination, kind_hint="local restaurant food", max_items=6, used_urls=used)
    return {
        "destination": destination,
        "attractions_count": len(attractions),
        "dining_count": len(dining),
        "attractions": attractions,
        "dining": dining,
    }


@mcp.tool()
def get_currency_rates(
    amount_usd: float = 0.0,
    target_currency: str = "",
) -> dict[str, Any]:
    """Fetch live USD exchange rates for 20 travel currencies and optionally convert a USD amount."""
    data = get_exchange_rates()
    code = target_currency.strip().upper()
    if code and code in data["rates"] and amount_usd:
        rate = data["rates"][code]
        return {
            **data,
            "conversion": {
                "amount_usd": amount_usd,
                "target_currency": code,
                "rate": rate,
                "converted_amount": round(amount_usd * rate, 2),
            },
        }
    return data


@mcp.tool()
def reverse_geocode_location(lat: float, lon: float) -> dict[str, Any]:
    """Reverse-geocode live GPS latitude/longitude into a city, state, country, and ISO country code."""
    res = reverse_geocode(lat, lon)
    if not res:
        return {"success": False, "error": "Could not resolve location for those coordinates."}
    return {"success": True, "location": res}


@mcp.tool()
def list_saved_trips(search: str = "", limit: int = 20) -> dict[str, Any]:
    """List or search saved trips stored in TravelBrain's local SQLite database."""
    return {"trips": list_trips(limit=max(1, min(100, limit)), search=search)}


@mcp.tool()
def get_saved_trip(trip_id: str) -> dict[str, Any]:
    """Load a full saved trip (metadata, structured plan, and message history) by ID."""
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "error": f"Trip '{trip_id}' not found."}
    return {"success": True, "trip": trip}


@mcp.tool()
def delete_saved_trip(trip_id: str) -> dict[str, Any]:
    """Delete a saved trip and its conversation history from SQLite."""
    ok = delete_trip(trip_id)
    return {"success": ok, "trip_id": trip_id}


@mcp.tool()
def get_provider_status() -> dict[str, Any]:
    """Inspect active LLM provider, live weather/places backends, database, and cache stats (no secrets)."""
    return {
        **credential_status(),
        "database_stats": db_stats(),
        "cache_stats": cache.stats(),
    }


@mcp.resource("travelbrain://trips")
def resource_trips() -> str:
    """Summary list of all saved TravelBrain trips."""
    trips = list_trips(limit=50)
    if not trips:
        return "No saved trips yet."
    lines = ["# Saved TravelBrain Trips", ""]
    for t in trips:
        lines.append(
            f"- **{t['title']}** (`{t['id']}`) — {t.get('duration_days', '?')} days · "
            f"{t.get('budget_tier', '')} · {t.get('travelers', 1)} traveler(s) · {t.get('provider_label', '')}"
        )
    return "\n".join(lines)


@mcp.resource("travelbrain://trip/{trip_id}")
def resource_trip_guide(trip_id: str) -> str:
    """Markdown travel guide for a saved trip."""
    trip = get_trip(trip_id)
    if not trip:
        return f"Trip `{trip_id}` not found."
    plan = trip.get("plan") or {}
    return plan.get("answer") or f"# {trip['title']}\n\nNo guide content stored."


if __name__ == "__main__":
    mcp.run(transport="stdio")
