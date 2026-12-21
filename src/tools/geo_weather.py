"""Live geocoding and weather tools powered by Open-Meteo (free, no key) with optional OpenWeather support."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from src.clients.cache import cache
from src.config.session import get_setting
from src.config.settings import CACHE_TTL_GEO, CACHE_TTL_WEATHER, HTTP_TIMEOUT_SECONDS

logger = logging.getLogger("travelbrain.tools.weather")

WMO_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear sky", "sun"),
    1: ("Mainly clear", "sun"),
    2: ("Partly cloudy", "cloud-sun"),
    3: ("Overcast", "cloud"),
    45: ("Foggy", "fog"),
    48: ("Depositing rime fog", "fog"),
    51: ("Light drizzle", "rain"),
    53: ("Moderate drizzle", "rain"),
    55: ("Dense drizzle", "rain"),
    61: ("Slight rain", "rain"),
    63: ("Moderate rain", "rain"),
    65: ("Heavy rain", "rain"),
    71: ("Light snow", "snow"),
    73: ("Moderate snow", "snow"),
    75: ("Heavy snow", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Slight rain showers", "rain"),
    81: ("Moderate rain showers", "rain"),
    82: ("Violent rain showers", "rain"),
    85: ("Slight snow showers", "snow"),
    86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm with slight hail", "storm"),
    99: ("Thunderstorm with heavy hail", "storm"),
}

# Fallback aliases for broad regions / countries so geocoding always lands on a real hub city
REGION_FALLBACKS: dict[str, str] = {
    "europe": "Paris",
    "japan": "Tokyo",
    "italy": "Rome",
    "france": "Paris",
    "spain": "Barcelona",
    "greece": "Athens",
    "switzerland": "Zurich",
    "swiss alps": "Interlaken",
    "thailand": "Bangkok",
    "indonesia": "Denpasar",
    "bali": "Denpasar",
    "vietnam": "Hanoi",
    "india": "New Delhi",
    "goa": "Panaji",
    "kerala": "Kochi",
    "rajasthan": "Jaipur",
    "iceland": "Reykjavik",
    "portugal": "Lisbon",
    "uk": "London",
    "united kingdom": "London",
    "usa": "New York",
    "united states": "New York",
    "australia": "Sydney",
    "new zealand": "Auckland",
    "turkey": "Istanbul",
    "maldives": "Male",
    "egypt": "Cairo",
    "morocco": "Marrakech",
    "south korea": "Seoul",
    "korea": "Seoul",
    "singapore": "Singapore",
    "dubai": "Dubai",
    "uae": "Dubai",
    "canada": "Toronto",
    "mexico": "Mexico City",
    "peru": "Cusco",
    "brazil": "Rio de Janeiro",
    "amalfi coast": "Amalfi",
    "scottish highlands": "Inverness",
    "patagonia": "El Calafate",
}


def _candidate_place_names(raw: str) -> list[str]:
    clean = (raw or "").strip()
    if not clean:
        return []
    candidates = [clean]
    # Split multi-city strings like "Rome and Florence" or "Tokyo, Kyoto"
    for sep in (" and ", " & ", ",", "/", " to ", " - "):
        if sep in clean.lower():
            first = clean.split(sep)[0].strip()
            if first and first not in candidates:
                candidates.insert(0, first)
    lower = clean.lower()
    for key, mapped in REGION_FALLBACKS.items():
        if key == lower or key in lower:
            if mapped not in candidates:
                candidates.append(mapped)
    return candidates


def geocode_place(place: str) -> dict[str, Any] | None:
    """Resolve a city/region name to latitude, longitude, country, and timezone via Open-Meteo."""
    candidates = _candidate_place_names(place)
    for name in candidates:
        cached = cache.get("geo", name)
        if cached is not None:
            return cached
        try:
            with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
                resp = client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": name, "count": 3, "language": "en", "format": "json"},
                )
            resp.raise_for_status()
            results = resp.json().get("results") or []
            if results:
                top = results[0]
                geo = {
                    "name": top.get("name", name),
                    "country": top.get("country", ""),
                    "country_code": top.get("country_code", ""),
                    "latitude": top["latitude"],
                    "longitude": top["longitude"],
                    "timezone": top.get("timezone", "UTC"),
                    "admin1": top.get("admin1", ""),
                }
                cache.set("geo", name, geo, CACHE_TTL_GEO)
                cache.set("geo", place, geo, CACHE_TTL_GEO)
                return geo
        except Exception as exc:
            logger.warning("Geocoding failed for %s: %s", name, exc)
    return None


def _fetch_open_meteo(lat: float, lon: float, timezone: str) -> dict[str, Any] | None:
    cache_key = f"om:{lat:.2f},{lon:.2f}"
    cached = cache.get("weather", cache_key)
    if cached is not None:
        return cached
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            resp = client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": (
                        "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "weather_code,wind_speed_10m,precipitation"
                    ),
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max,uv_index_max,sunrise,sunset"
                    ),
                    "timezone": timezone or "auto",
                    "forecast_days": 7,
                },
            )
        resp.raise_for_status()
        data = resp.json()
        current_raw = data.get("current") or {}
        daily_raw = data.get("daily") or {}

        w_code = int(current_raw.get("weather_code", 0) or 0)
        cond_label, cond_icon = WMO_CODES.get(w_code, ("Variable conditions", "cloud-sun"))

        forecast = []
        dates = daily_raw.get("time") or []
        for idx, day in enumerate(dates):
            code = int((daily_raw.get("weather_code") or [0])[idx] or 0)
            label, icon = WMO_CODES.get(code, ("Variable", "cloud-sun"))
            tmax = (daily_raw.get("temperature_2m_max") or [None])[idx]
            tmin = (daily_raw.get("temperature_2m_min") or [None])[idx]
            rain = (daily_raw.get("precipitation_probability_max") or [0])[idx]
            uv = (daily_raw.get("uv_index_max") or [None])[idx]
            forecast.append(
                {
                    "date": day,
                    "temp_max_c": round(float(tmax), 1) if tmax is not None else None,
                    "temp_min_c": round(float(tmin), 1) if tmin is not None else None,
                    "rain_prob": int(rain) if rain is not None else 0,
                    "uv_max": round(float(uv), 1) if uv is not None else None,
                    "condition": label,
                    "icon": icon,
                }
            )

        result = {
            "source": "Open-Meteo (Live)",
            "timezone": data.get("timezone", timezone),
            "current": {
                "temp_c": round(float(current_raw.get("temperature_2m", 0)), 1),
                "feels_like_c": round(float(current_raw.get("apparent_temperature", 0)), 1),
                "humidity": int(current_raw.get("relative_humidity_2m", 0) or 0),
                "wind_kmh": round(float(current_raw.get("wind_speed_10m", 0)), 1),
                "precipitation_mm": round(float(current_raw.get("precipitation", 0) or 0), 1),
                "condition": cond_label,
                "icon": cond_icon,
            },
            "forecast": forecast,
        }
        cache.set("weather", cache_key, result, CACHE_TTL_WEATHER)
        return result
    except Exception as exc:
        logger.warning("Open-Meteo fetch failed: %s", exc)
        return None


def _fetch_openweather(city: str, api_key: str) -> dict[str, Any] | None:
    cache_key = f"owm:{city.lower()}"
    cached = cache.get("weather", cache_key)
    if cached is not None:
        return cached
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            cur = client.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={"q": city, "appid": api_key, "units": "metric"},
            )
            cur.raise_for_status()
            cur_data = cur.json()

            fc = client.get(
                "https://api.openweathermap.org/data/2.5/forecast",
                params={"q": city, "appid": api_key, "units": "metric"},
            )
            fc.raise_for_status()
            fc_data = fc.json()

        desc = ((cur_data.get("weather") or [{}])[0]).get("description", "Clear").title()
        main_w = ((cur_data.get("weather") or [{}])[0]).get("main", "").lower()
        icon = (
            "rain" if "rain" in main_w or "drizzle" in main_w
            else "snow" if "snow" in main_w
            else "storm" if "thunder" in main_w
            else "cloud" if "cloud" in main_w
            else "sun"
        )

        # Group 3-hour forecast into daily buckets
        buckets: dict[str, dict[str, Any]] = {}
        for item in fc_data.get("list") or []:
            day = item["dt_txt"].split(" ")[0]
            temp = float(item["main"]["temp"])
            pop = int(round(float(item.get("pop", 0)) * 100))
            if day not in buckets:
                buckets[day] = {
                    "date": day,
                    "temp_max_c": temp,
                    "temp_min_c": temp,
                    "rain_prob": pop,
                    "uv_max": None,
                    "condition": ((item.get("weather") or [{}])[0]).get("description", "").title(),
                    "icon": icon,
                }
            else:
                buckets[day]["temp_max_c"] = max(buckets[day]["temp_max_c"], temp)
                buckets[day]["temp_min_c"] = min(buckets[day]["temp_min_c"], temp)
                buckets[day]["rain_prob"] = max(buckets[day]["rain_prob"], pop)

        forecast = []
        for day in sorted(buckets.keys())[:7]:
            b = buckets[day]
            b["temp_max_c"] = round(b["temp_max_c"], 1)
            b["temp_min_c"] = round(b["temp_min_c"], 1)
            forecast.append(b)

        result = {
            "source": "OpenWeather (Live)",
            "timezone": "local",
            "location": f"{cur_data.get('name', city)}, {cur_data.get('sys', {}).get('country', '')}".strip(", "),
            "current": {
                "temp_c": round(float(cur_data["main"]["temp"]), 1),
                "feels_like_c": round(float(cur_data["main"]["feels_like"]), 1),
                "humidity": int(cur_data["main"]["humidity"]),
                "wind_kmh": round(float(cur_data.get("wind", {}).get("speed", 0)) * 3.6, 1),
                "precipitation_mm": 0.0,
                "condition": desc,
                "icon": icon,
            },
            "forecast": forecast,
        }
        cache.set("weather", cache_key, result, CACHE_TTL_WEATHER)
        return result
    except Exception as exc:
        logger.warning("OpenWeather fetch failed for %s: %s", city, exc)
        return None


def get_live_weather(destination: str) -> dict[str, Any]:
    """Fetch live weather and 7-day forecast using OpenWeather (if key set) or Open-Meteo (free)."""
    owm_key = get_setting("OPENWEATHER_API_KEY")
    geo = geocode_place(destination)

    if owm_key:
        city_label = geo["name"] if geo else destination
        owm = _fetch_openweather(city_label, owm_key)
        if owm:
            if geo:
                owm["geo"] = geo
            return owm

    if geo:
        meteo = _fetch_open_meteo(geo["latitude"], geo["longitude"], geo["timezone"])
        if meteo:
            meteo["location"] = f"{geo['name']}, {geo['country']}".strip(", ")
            meteo["geo"] = geo
            return meteo

    return {
        "source": "Seasonal Estimate",
        "location": destination,
        "timezone": "local",
        "geo": geo,
        "current": None,
        "forecast": [],
    }


def reverse_geocode(lat: float, lon: float) -> dict[str, Any] | None:
    """Reverse-geocode live GPS coordinates into a human-readable city/region/country via Photon."""
    cache_key = f"rev:{lat:.2f},{lon:.2f}"
    cached = cache.get("geo", cache_key)
    if cached is not None:
        return cached
    try:
        with httpx.Client(timeout=10, headers={"User-Agent": "TravelBrain/1.0 (https://localhost)"}) as client:
            resp = client.get(
                "https://photon.komoot.io/reverse",
                params={"lat": lat, "lon": lon, "lang": "en"},
            )
        resp.raise_for_status()
        feats = resp.json().get("features") or []
        if not feats:
            return None
        p = feats[0].get("properties") or {}
        city = (
            p.get("city")
            or p.get("town")
            or p.get("village")
            or (p.get("name") if p.get("type") in ("city", "town", "village") else "")
            or p.get("county")
            or p.get("state")
            or "Current Location"
        )
        state = p.get("state") or ""
        country = p.get("country") or ""
        parts = [city]
        if state and state.lower() != city.lower():
            parts.append(state)
        if country and country.lower() not in (city.lower(), state.lower()):
            parts.append(country)
        result = {
            "city": city,
            "region": state,
            "country": country,
            "country_code": (p.get("countrycode") or "").upper(),
            "lat": round(float(lat), 5),
            "lon": round(float(lon), 5),
            "label": ", ".join(parts),
            "source": "Photon / OpenStreetMap (Live GPS)",
        }
        cache.set("geo", cache_key, result, 3600)
        return result
    except Exception as exc:
        logger.warning("Reverse geocoding failed for (%s, %s): %s", lat, lon, exc)
        return None
