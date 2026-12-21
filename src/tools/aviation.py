"""Global airport directory, route duration/fare estimator, and optional AviationStack tool."""

from __future__ import annotations

import logging
import math
from typing import Any

import httpx

from src.clients.cache import cache
from src.config.session import get_setting
from src.config.settings import CACHE_TTL_AVIATION, HTTP_TIMEOUT_SECONDS
from src.tools.geo_weather import geocode_place

logger = logging.getLogger("travelbrain.tools.aviation")

# Curated major global airports: keyword -> (IATA, airport name, city, lat, lon, regional airlines)
MAJOR_AIRPORTS: dict[str, dict[str, Any]] = {
    "delhi": {"iata": "DEL", "name": "Indira Gandhi International", "city": "New Delhi", "lat": 28.5562, "lon": 77.1000},
    "new delhi": {"iata": "DEL", "name": "Indira Gandhi International", "city": "New Delhi", "lat": 28.5562, "lon": 77.1000},
    "india": {"iata": "DEL", "name": "Indira Gandhi International", "city": "New Delhi", "lat": 28.5562, "lon": 77.1000},
    "mumbai": {"iata": "BOM", "name": "Chhatrapati Shivaji Maharaj Intl", "city": "Mumbai", "lat": 19.0896, "lon": 72.8656},
    "bengaluru": {"iata": "BLR", "name": "Kempegowda International", "city": "Bengaluru", "lat": 13.1986, "lon": 77.7066},
    "bangalore": {"iata": "BLR", "name": "Kempegowda International", "city": "Bengaluru", "lat": 13.1986, "lon": 77.7066},
    "hyderabad": {"iata": "HYD", "name": "Rajiv Gandhi International", "city": "Hyderabad", "lat": 17.2403, "lon": 78.4294},
    "chennai": {"iata": "MAA", "name": "Chennai International", "city": "Chennai", "lat": 12.9941, "lon": 80.1709},
    "kolkata": {"iata": "CCU", "name": "Netaji Subhas Chandra Bose Intl", "city": "Kolkata", "lat": 22.6547, "lon": 88.4467},
    "goa": {"iata": "GOI", "name": "Dabolim / Mopa Airport (GOI/GOX)", "city": "Goa", "lat": 15.3808, "lon": 73.8314},
    "kochi": {"iata": "COK", "name": "Cochin International", "city": "Kochi", "lat": 10.1520, "lon": 76.4019},
    "kerala": {"iata": "COK", "name": "Cochin International", "city": "Kochi", "lat": 10.1520, "lon": 76.4019},
    "jaipur": {"iata": "JAI", "name": "Jaipur International", "city": "Jaipur", "lat": 26.8242, "lon": 75.8122},
    "paris": {"iata": "CDG", "name": "Charles de Gaulle Airport", "city": "Paris", "lat": 49.0097, "lon": 2.5479},
    "france": {"iata": "CDG", "name": "Charles de Gaulle Airport", "city": "Paris", "lat": 49.0097, "lon": 2.5479},
    "europe": {"iata": "CDG", "name": "Charles de Gaulle / Hub", "city": "Paris", "lat": 49.0097, "lon": 2.5479},
    "london": {"iata": "LHR", "name": "Heathrow Airport", "city": "London", "lat": 51.4700, "lon": -0.4543},
    "rome": {"iata": "FCO", "name": "Leonardo da Vinci–Fiumicino", "city": "Rome", "lat": 41.8003, "lon": 12.2389},
    "florence": {"iata": "FLR", "name": "Peretola Airport", "city": "Florence", "lat": 43.8100, "lon": 11.2051},
    "milan": {"iata": "MXP", "name": "Malpensa Airport", "city": "Milan", "lat": 45.6306, "lon": 8.7281},
    "venice": {"iata": "VCE", "name": "Marco Polo Airport", "city": "Venice", "lat": 45.5053, "lon": 12.3519},
    "italy": {"iata": "FCO", "name": "Leonardo da Vinci–Fiumicino", "city": "Rome", "lat": 41.8003, "lon": 12.2389},
    "amsterdam": {"iata": "AMS", "name": "Schiphol Airport", "city": "Amsterdam", "lat": 52.3105, "lon": 4.7683},
    "barcelona": {"iata": "BCN", "name": "Barcelona–El Prat Airport", "city": "Barcelona", "lat": 41.2974, "lon": 2.0833},
    "madrid": {"iata": "MAD", "name": "Adolfo Suárez Madrid–Barajas", "city": "Madrid", "lat": 40.4983, "lon": -3.5676},
    "lisbon": {"iata": "LIS", "name": "Humberto Delgado Airport", "city": "Lisbon", "lat": 38.7756, "lon": -9.1354},
    "zurich": {"iata": "ZRH", "name": "Zurich Airport", "city": "Zurich", "lat": 47.4647, "lon": 8.5492},
    "switzerland": {"iata": "ZRH", "name": "Zurich Airport", "city": "Zurich", "lat": 47.4647, "lon": 8.5492},
    "geneva": {"iata": "GVA", "name": "Geneva Airport", "city": "Geneva", "lat": 46.2370, "lon": 6.1092},
    "athens": {"iata": "ATH", "name": "Athens International", "city": "Athens", "lat": 37.9364, "lon": 23.9445},
    "santorini": {"iata": "JTR", "name": "Santorini (Thira) Airport", "city": "Santorini", "lat": 36.3992, "lon": 25.4793},
    "tokyo": {"iata": "HND", "name": "Haneda / Narita (HND/NRT)", "city": "Tokyo", "lat": 35.5494, "lon": 139.7798},
    "kyoto": {"iata": "KIX", "name": "Kansai International Airport", "city": "Osaka / Kyoto", "lat": 34.4320, "lon": 135.2304},
    "osaka": {"iata": "KIX", "name": "Kansai International Airport", "city": "Osaka", "lat": 34.4320, "lon": 135.2304},
    "japan": {"iata": "HND", "name": "Haneda / Narita (HND/NRT)", "city": "Tokyo", "lat": 35.5494, "lon": 139.7798},
    "seoul": {"iata": "ICN", "name": "Incheon International", "city": "Seoul", "lat": 37.4602, "lon": 126.4407},
    "bangkok": {"iata": "BKK", "name": "Suvarnabhumi Airport", "city": "Bangkok", "lat": 13.6900, "lon": 100.7501},
    "singapore": {"iata": "SIN", "name": "Singapore Changi Airport", "city": "Singapore", "lat": 1.3644, "lon": 103.9915},
    "bali": {"iata": "DPS", "name": "Ngurah Rai International", "city": "Denpasar (Bali)", "lat": -8.7482, "lon": 115.1672},
    "dubai": {"iata": "DXB", "name": "Dubai International", "city": "Dubai", "lat": 25.2532, "lon": 55.3657},
    "istanbul": {"iata": "IST", "name": "Istanbul Airport", "city": "Istanbul", "lat": 41.2753, "lon": 28.7519},
    "new york": {"iata": "JFK", "name": "John F. Kennedy Intl", "city": "New York", "lat": 40.6413, "lon": -73.7781},
    "san francisco": {"iata": "SFO", "name": "San Francisco International", "city": "San Francisco", "lat": 37.6213, "lon": -122.3790},
    "los angeles": {"iata": "LAX", "name": "Los Angeles International", "city": "Los Angeles", "lat": 33.9416, "lon": -118.4085},
    "chicago": {"iata": "ORD", "name": "O'Hare International", "city": "Chicago", "lat": 41.9742, "lon": -87.9073},
    "toronto": {"iata": "YYZ", "name": "Toronto Pearson Intl", "city": "Toronto", "lat": 43.6777, "lon": -79.6248},
    "sydney": {"iata": "SYD", "name": "Sydney Kingsford Smith", "city": "Sydney", "lat": -33.9399, "lon": 151.1753},
    "melbourne": {"iata": "MEL", "name": "Melbourne Airport", "city": "Melbourne", "lat": -37.6690, "lon": 144.8410},
    "reykjavik": {"iata": "KEF", "name": "Keflavík International", "city": "Reykjavik", "lat": 63.9850, "lon": -22.6056},
    "iceland": {"iata": "KEF", "name": "Keflavík International", "city": "Reykjavik", "lat": 63.9850, "lon": -22.6056},
    "cairo": {"iata": "CAI", "name": "Cairo International", "city": "Cairo", "lat": 30.1219, "lon": 31.4056},
    "marrakech": {"iata": "RAK", "name": "Marrakesh Menara Airport", "city": "Marrakech", "lat": 31.6069, "lon": -8.0363},
    "male": {"iata": "MLE", "name": "Velana International", "city": "Malé (Maldives)", "lat": 4.1918, "lon": 73.5291},
    "maldives": {"iata": "MLE", "name": "Velana International", "city": "Malé (Maldives)", "lat": 4.1918, "lon": 73.5291},
    "hanoi": {"iata": "HAN", "name": "Noi Bai International", "city": "Hanoi", "lat": 21.2187, "lon": 105.8042},
    "prague": {"iata": "PRG", "name": "Václav Havel Airport", "city": "Prague", "lat": 50.1008, "lon": 14.2600},
    "vienna": {"iata": "VIE", "name": "Vienna International", "city": "Vienna", "lat": 48.1103, "lon": 16.5697},
    "munich": {"iata": "MUC", "name": "Munich Airport", "city": "Munich", "lat": 48.3538, "lon": 11.7861},
    "berlin": {"iata": "BER", "name": "Berlin Brandenburg", "city": "Berlin", "lat": 52.3667, "lon": 13.5033},
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def lookup_airport(place: str) -> dict[str, Any]:
    raw = (place or "").strip()
    lower = raw.lower()
    for key, info in MAJOR_AIRPORTS.items():
        if key in lower or lower in key:
            return dict(info)
    # Fall back to geocoding coordinates
    geo = geocode_place(raw)
    if geo:
        code = "".join(ch for ch in geo["name"].upper() if ch.isalpha())[:3] or "APT"
        return {
            "iata": code,
            "name": f"{geo['name']} International Airport (nearest hub)",
            "city": geo["name"],
            "lat": geo["latitude"],
            "lon": geo["longitude"],
        }
    return {"iata": "INT", "name": f"{raw or 'Origin'} Hub Airport", "city": raw or "Origin", "lat": None, "lon": None}


def fetch_aviationstack_airlines(limit: int = 12) -> list[str]:
    """Optional live airline list from AviationStack if API key is configured."""
    key = get_setting("AVIATIONSTACK_API_KEY")
    if not key:
        return []
    cache_key = f"airlines:{limit}"
    cached = cache.get("aviation", cache_key)
    if cached is not None:
        return cached
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            resp = client.get(
                "http://api.aviationstack.com/v1/airlines",
                params={"access_key": key, "limit": limit},
            )
        resp.raise_for_status()
        data = resp.json().get("data") or []
        names = [a.get("airline_name") for a in data if a.get("airline_name")]
        cache.set("aviation", cache_key, names, CACHE_TTL_AVIATION)
        return names
    except Exception as exc:
        logger.warning("AviationStack fetch failed: %s", exc)
        return []


def _fmt_hours(hours: float) -> str:
    h = int(hours)
    m = int(round((hours - h) * 60 / 15) * 15)
    if m == 60:
        h += 1
        m = 0
    return f"{h}h {m:02d}m" if h else f"{m}m"


def compare_transport_modes(
    distance_km: int | None,
    origin_label: str,
    destination_label: str,
    origin_country: str = "",
    dest_country: str = "",
    origin_coords: tuple[float, float] | None = None,
    dest_coords: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Compare Flight, Train, Drive, and Bus options from the user's location and recommend the best mode."""
    from urllib.parse import quote_plus

    orig_q = f"{origin_coords[0]},{origin_coords[1]}" if origin_coords else (origin_label or "")
    dest_q = f"{dest_coords[0]},{dest_coords[1]}" if dest_coords else (destination_label or "")
    maps_url = (
        f"https://www.google.com/maps/dir/?api=1&origin={quote_plus(orig_q)}&destination={quote_plus(dest_q)}"
        if orig_q and dest_q
        else ""
    )

    if distance_km is None:
        return {
            "recommended_mode": "Flight",
            "recommendation_reason": "Share your live location or departure city so TravelBrain can compare driving, train, bus, and flights.",
            "transport_options": [],
            "maps_url": maps_url,
        }

    same_country = bool(
        origin_country and dest_country
        and origin_country.strip().lower() == dest_country.strip().lower()
    )
    road_km = round(distance_km * 1.24)  # Realistic road/rail detour factor

    options: list[dict[str, Any]] = []

    # 1. Flight (door-to-door includes ~2.5h airport buffer)
    if distance_km >= 180:
        air_hrs = max(1.0, distance_km / 780.0 + 0.65)
        d2d_hrs = air_hrs + 2.5
        if distance_km < 1000:
            fl_low, fl_high = 90, 260
        elif distance_km < 2500:
            fl_low, fl_high = 180, 460
        elif distance_km < 5500:
            fl_low, fl_high = 360, 780
        elif distance_km < 9500:
            fl_low, fl_high = 580, 1180
        else:
            fl_low, fl_high = 850, 1650
        options.append({
            "mode": "Flight",
            "icon": "✈️",
            "available": True,
            "distance_km": distance_km,
            "duration": f"{_fmt_hours(air_hrs)} in air (~{_fmt_hours(d2d_hrs)} door-to-door)",
            "cost_low_usd": fl_low,
            "cost_high_usd": fl_high,
            "cost_note": "Round-trip est. / person",
            "pros": "Fastest for long distances" if distance_km > 650 else "Quickest option across barriers",
            "cons": "Airport security, transfers & baggage fees",
            "maps_url": f"{maps_url}&travelmode=flying" if maps_url else "",
        })

    # 2. Train / Rail
    train_available = distance_km <= (1800 if same_country else 1200)
    if train_available:
        rail_speed = 95 if distance_km > 250 else 65
        rail_hrs = max(0.75, road_km / rail_speed + 0.35)
        tr_low = max(8, round(road_km * 0.04))
        tr_high = max(18, round(road_km * 0.14))
        options.append({
            "mode": "Train",
            "icon": "🚆",
            "available": True,
            "distance_km": road_km,
            "duration": f"~{_fmt_hours(rail_hrs)}",
            "cost_low_usd": tr_low,
            "cost_high_usd": tr_high,
            "cost_note": "Round-trip est. / person",
            "pros": "City-center to city-center, scenic & relaxed",
            "cons": "Less direct on some regional routes" if distance_km > 500 else "Check seat availability in peak hours",
            "maps_url": f"{maps_url}&travelmode=transit" if maps_url else "",
        })

    # 3. Drive / Road
    drive_available = distance_km <= (1600 if same_country else 1100)
    if drive_available:
        drv_hrs = max(0.5, road_km / 68.0)
        # Fuel + tolls rough estimate (total vehicle round-trip)
        dv_low = max(10, round(road_km * 2 * 0.09))
        dv_high = max(25, round(road_km * 2 * 0.22))
        options.append({
            "mode": "Drive",
            "icon": "🚗",
            "available": True,
            "distance_km": road_km,
            "duration": f"~{_fmt_hours(drv_hrs)} each way",
            "cost_low_usd": dv_low,
            "cost_high_usd": dv_high,
            "cost_note": "Fuel & tolls est. (round-trip)",
            "pros": "Full flexibility & great for groups/stops",
            "cons": "Traffic, parking & driver fatigue" if drv_hrs > 4 else "City parking can be tight",
            "maps_url": f"{maps_url}&travelmode=driving" if maps_url else "",
        })

    # 4. Bus / Coach
    bus_available = distance_km <= (1200 if same_country else 900)
    if bus_available:
        bus_hrs = max(0.75, road_km / 56.0 + 0.3)
        bs_low = max(6, round(road_km * 0.03))
        bs_high = max(16, round(road_km * 0.08))
        options.append({
            "mode": "Bus",
            "icon": "🚌",
            "available": True,
            "distance_km": road_km,
            "duration": f"~{_fmt_hours(bus_hrs)} each way",
            "cost_low_usd": bs_low,
            "cost_high_usd": bs_high,
            "cost_note": "Round-trip est. / person",
            "pros": "Most budget-friendly direct option",
            "cons": "Slower & less legroom than rail/flights",
            "maps_url": f"{maps_url}&travelmode=transit" if maps_url else "",
        })

    # Pick the smartest recommendation
    if distance_km < 160:
        rec = "Drive" if any(o["mode"] == "Drive" for o in options) else "Train"
        reason = (
            f"At only ~{road_km} km by road from {origin_label}, driving or taking a local train "
            f"is faster and far more convenient than flying."
        )
    elif distance_km < 550 and same_country:
        rec = "Train" if any(o["mode"] == "Train" for o in options) else "Drive"
        reason = (
            f"For ~{road_km} km within {origin_country}, rail or road usually matches or beats flights "
            f"door-to-door once airport security and transfers are counted."
        )
    elif distance_km < 650 and not same_country and any(o["mode"] == "Train" for o in options):
        rec = "Train"
        reason = (
            f"At ~{distance_km} km, a direct/regional train can be smoother city-center to city-center; "
            f"compare against flights if ticket prices drop."
        )
    else:
        rec = "Flight"
        reason = (
            f"At ~{distance_km:,} km from {origin_label} to {destination_label}, flying is clearly the fastest "
            f"and most practical way to go."
        )

    for opt in options:
        opt["recommended"] = opt["mode"] == rec

    return {
        "recommended_mode": rec,
        "recommendation_reason": reason,
        "transport_options": options,
        "maps_url": maps_url,
    }


def estimate_route_metrics(
    origin: str,
    destination: str,
    origin_coords: tuple[float, float] | None = None,
    dest_coords: tuple[float, float] | None = None,
    origin_country: str = "",
    dest_country: str = "",
) -> dict[str, Any]:
    """Calculate airport pair, distance, duration, fare estimate, and multi-mode comparison."""
    dep = lookup_airport(origin) if origin else None
    arr = lookup_airport(destination)

    o_coords = origin_coords or (
        (dep["lat"], dep["lon"]) if dep and dep.get("lat") is not None and dep.get("lon") is not None else None
    )
    d_coords = dest_coords or (
        (arr["lat"], arr["lon"]) if arr and arr.get("lat") is not None and arr.get("lon") is not None else None
    )

    distance_km = None
    duration_text = "Varies by origin"
    fare_low, fare_high = 250, 950

    if o_coords and d_coords:
        distance_km = round(haversine_km(o_coords[0], o_coords[1], d_coords[0], d_coords[1]))
        if distance_km < 150:
            duration_text = f"~{_fmt_hours(max(0.5, (distance_km * 1.24) / 62.0))} by train / road"
            fare_low, fare_high = 20, 110
        else:
            hours = max(1.2, distance_km / 780.0 + 0.7)
            duration_text = f"{_fmt_hours(hours)} (nonstop est.)" if distance_km < 9000 else f"{_fmt_hours(hours)}+ (often 1 stop)"
            if distance_km < 1000:
                fare_low, fare_high = 90, 260
            elif distance_km < 2500:
                fare_low, fare_high = 180, 460
            elif distance_km < 5500:
                fare_low, fare_high = 360, 780
            elif distance_km < 9500:
                fare_low, fare_high = 580, 1180
            else:
                fare_low, fare_high = 850, 1650

    live_airlines = fetch_aviationstack_airlines(8)
    comparison = compare_transport_modes(
        distance_km=distance_km,
        origin_label=origin or (dep["city"] if dep else "Your Location"),
        destination_label=destination or (arr["city"] if arr else "Destination"),
        origin_country=origin_country,
        dest_country=dest_country,
        origin_coords=o_coords,
        dest_coords=d_coords,
    )
    return {
        "departure": dep,
        "arrival": arr,
        "distance_km": distance_km,
        "estimated_duration": duration_text,
        "estimated_fare_usd_low": fare_low,
        "estimated_fare_usd_high": fare_high,
        "source": "AviationStack + Route Model" if live_airlines else "TravelBrain Route Estimator",
        "live_airlines_sample": live_airlines,
        **comparison,
    }
