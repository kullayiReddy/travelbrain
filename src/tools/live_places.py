"""Live destination, hotel, attraction, dining, and photo retrieval.

Uses free, real-time public APIs (zero API keys required):
- Wikivoyage MediaWiki API (real structured see/do/eat/drink/sleep listings & districts)
- Photon / OpenStreetMap API (real hotels, restaurants, cafes, attractions with coordinates)
- Wikipedia API (real destination/landmark extracts & PageImages thumbnails)
- Wikimedia Commons API (real photography search fallback)
"""

from __future__ import annotations

import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import httpx

from src.clients.cache import cache
from src.config.settings import CACHE_TTL_IMAGES, CACHE_TTL_PLACES, HTTP_TIMEOUT_SECONDS

logger = logging.getLogger("travelbrain.tools.live_places")

_USER_AGENT = "TravelBrain/1.0 (https://localhost; travelbrain@example.com)"
_HEADERS = {"User-Agent": _USER_AGENT}

_WIKI_API = "https://en.wikipedia.org/w/api.php"
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_WIKIVOYAGE_API = "https://en.wikivoyage.org/w/api.php"
_PHOTON_API = "https://photon.komoot.io/api/"

_BAD_IMG_TOKENS = (
    "logo", "icon", "flag_of_", "coat_of_arms", "seal_of_", "emblem",
    "locator", "diagram", "chart", "stamp", "coin", "floor_plan", "menu",
    "poster", "symbol", "placeholder", "noimage", "commons-logo",
    "wikimedia-logo", "wikipedia-logo", "red_pog", "blank.", "map_of_",
    "location_map", "blankmap", "outline_map", "plan_of_",
)

_NON_DISTRICT_SUBPAGES = (
    "get in", "get around", "talk", "understand", "stay safe",
    "stay healthy", "cope", "respect", "connect", "go next", "learn",
    "work", "buy", "itinerary",
)


def _is_good_image_url(url: str, title: str = "") -> bool:
    if not url or not url.startswith("http"):
        return False
    path_only = url.lower().split("?")[0]
    filename = path_only.rsplit("/", 1)[-1]
    if any(path_only.endswith(ext) for ext in (".svg", ".gif", ".tif", ".tiff", ".pdf", ".djvu")):
        return False
    check = f"{filename} {title.lower()}"
    if re.search(r"\b(map|flag|logo|icon|seal|plan)\b", check):
        return False
    return not any(tok in check for tok in _BAD_IMG_TOKENS)


def _clean_wikitext(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    # Remove HTML tags/comments
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    # Strip simple nested templates
    for _ in range(2):
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    # [[link|label]] -> label, [[link]] -> link
    text = re.sub(r"\[\[[^|\]]*\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    # External links [url label] -> label
    text = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\]", "", text)
    # Bold/italic quotes
    text = text.replace("'''", "").replace("''", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_template_blocks(wikitext: str, allowed_kinds: set[str]) -> list[tuple[str, str]]:
    """Safely extract top-level {{see|...}}, {{eat|...}}, {{sleep|...}} blocks with balanced braces."""
    results: list[tuple[str, str]] = []
    n = len(wikitext)
    i = 0
    pattern = re.compile(r"\{\{\s*(see|do|eat|drink|sleep|buy)\s*\|", re.I)

    while i < n:
        m = pattern.search(wikitext, i)
        if not m:
            break
        kind = m.group(1).lower()
        start = m.end()
        depth = 2
        j = start
        while j < n and depth > 0:
            if j + 1 < n and wikitext[j : j + 2] == "{{":
                depth += 1
                j += 2
            elif j + 1 < n and wikitext[j : j + 2] == "}}":
                depth -= 1
                j += 2
            else:
                j += 1
        if depth == 0 and kind in allowed_kinds:
            results.append((kind, wikitext[start : j - 2]))
        i = max(j, m.end())
    return results


def _parse_template_fields(body: str) -> dict[str, str]:
    """Parse key=value pairs from a Wikivoyage template body, respecting nested [[...]] / {{...}}."""
    fields: dict[str, str] = {}
    parts: list[str] = []
    buf: list[str] = []
    brace = 0
    bracket = 0
    i = 0
    n = len(body)
    while i < n:
        two = body[i : i + 2]
        if two == "{{":
            brace += 1
            buf.append(two)
            i += 2
            continue
        if two == "}}" and brace > 0:
            brace -= 1
            buf.append(two)
            i += 2
            continue
        if two == "[[":
            bracket += 1
            buf.append(two)
            i += 2
            continue
        if two == "]]" and bracket > 0:
            bracket -= 1
            buf.append(two)
            i += 2
            continue
        if body[i] == "|" and brace == 0 and bracket == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(body[i])
        i += 1
    parts.append("".join(buf))

    for part in parts:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip().lower()
        val = v.strip()
        if val:
            fields[key] = val
    return fields


def _resolve_commons_filename(filename: str, width: int = 800) -> str:
    """Turn a Wikivoyage/Commons filename (e.g. 'Kiyomizu-dera.jpg') into a live thumbnail URL."""
    clean = filename.strip().removeprefix("File:").removeprefix("Image:")
    if not clean or not _is_good_image_url("https://example.com/" + clean, clean):
        return ""
    cached = cache.get("img", f"file:{clean}:{width}")
    if cached is not None:
        return cached
    try:
        with httpx.Client(timeout=10, headers=_HEADERS) as client:
            resp = client.get(
                _COMMONS_API,
                params={
                    "action": "query",
                    "titles": f"File:{clean}",
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size",
                    "iiurlwidth": width,
                    "format": "json",
                },
            )
        resp.raise_for_status()
        pages = (resp.json().get("query") or {}).get("pages") or {}
        for pg in pages.values():
            ii = (pg.get("imageinfo") or [{}])[0]
            mime = (ii.get("mime") or "").lower()
            if mime in ("image/jpeg", "image/png", "image/webp") and (ii.get("width") or 0) >= 350:
                url = ii.get("thumburl") or ii.get("url") or ""
                if _is_good_image_url(url, clean):
                    cache.set("img", f"file:{clean}:{width}", url, CACHE_TTL_IMAGES)
                    return url
    except Exception as exc:
        logger.debug("Commons filename resolve failed for %s: %s", clean, exc)
    cache.set("img", f"file:{clean}:{width}", "", CACHE_TTL_IMAGES)
    return ""


def _title_matches_query(page_title: str, query: str) -> bool:
    """Ensure a Wikipedia PageImages hit actually relates to the requested place, not a random word."""
    stop = {
        "the", "and", "for", "hotel", "hotels", "hostel", "resort", "inn",
        "restaurant", "cafe", "café", "bar", "pub", "bistro", "kitchen",
        "house", "room", "rooms", "boutique", "suites", "palace", "grand",
        "city", "center", "centre", "central", "local", "food", "dish",
        "de", "la", "le", "el", "of", "in", "at", "by", "on", "a", "an",
    }
    q_words = {w for w in re.findall(r"[a-z0-9]{3,}", query.lower()) if w not in stop}
    t_words = set(re.findall(r"[a-z0-9]{3,}", page_title.lower()))
    if not q_words:
        return True
    return len(q_words & t_words) >= min(2, len(q_words))


def fetch_live_image(
    query: str,
    fallback_query: str = "",
    width: int = 800,
    exclude_urls: set[str] | None = None,
    strict_title: bool = False,
) -> str:
    """Fetch a real photograph URL from Wikipedia PageImages or Wikimedia Commons."""
    q = (query or "").strip()
    if not q:
        return ""
    excluded = exclude_urls or set()

    cache_key = f"q:{q.lower()}:{width}:{int(strict_title)}"
    cached = cache.get("img", cache_key)
    if isinstance(cached, list) and cached:
        for u in cached:
            if u not in excluded:
                return u
    elif isinstance(cached, str) and cached and cached not in excluded:
        return cached
    elif cached == "":
        return fetch_live_image(fallback_query, "", width, excluded, strict_title=False) if fallback_query else ""

    candidates: list[str] = []

    # 1. Try Wikipedia PageImages search (very accurate for landmarks/cities/famous hotels)
    try:
        with httpx.Client(timeout=10, headers=_HEADERS) as client:
            resp = client.get(
                _WIKI_API,
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": q,
                    "gsrlimit": 5,
                    "prop": "pageimages",
                    "pithumbsize": width,
                    "format": "json",
                },
            )
        if resp.status_code == 200:
            pages = (resp.json().get("query") or {}).get("pages") or {}
            # Sort by search rank index
            for pg in sorted(pages.values(), key=lambda p: p.get("index", 99)):
                pg_title = pg.get("title", "")
                if strict_title and not _title_matches_query(pg_title, q):
                    continue
                thumb = (pg.get("thumbnail") or {}).get("source", "")
                if thumb and _is_good_image_url(thumb, pg_title):
                    if thumb not in candidates:
                        candidates.append(thumb)
    except Exception as exc:
        logger.debug("Wikipedia image search failed for '%s': %s", q, exc)

    # 2. Try Wikimedia Commons bitmap search (skip strict mode on fallback queries)
    if len(candidates) < 2 and not strict_title:
        try:
            with httpx.Client(timeout=10, headers=_HEADERS) as client:
                resp = client.get(
                    _COMMONS_API,
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": f"{q} filetype:bitmap",
                        "gsrnamespace": 6,
                        "gsrlimit": 10,
                        "prop": "imageinfo",
                        "iiprop": "url|size|mime",
                        "iiurlwidth": width,
                        "format": "json",
                    },
                )
            if resp.status_code == 200:
                pages = (resp.json().get("query") or {}).get("pages") or {}
                landscape: list[str] = []
                other: list[str] = []
                for pg in sorted(pages.values(), key=lambda p: p.get("index", 99)):
                    ii = (pg.get("imageinfo") or [{}])[0]
                    mime = (ii.get("mime") or "").lower()
                    w = int(ii.get("width") or 0)
                    h = int(ii.get("height") or 0)
                    if mime not in ("image/jpeg", "image/png", "image/webp") or w < 450:
                        continue
                    url = ii.get("thumburl") or ii.get("url") or ""
                    if not _is_good_image_url(url, pg.get("title", "")):
                        continue
                    if url in candidates:
                        continue
                    if w >= h * 0.9:
                        landscape.append(url)
                    else:
                        other.append(url)
                candidates.extend(landscape + other)
        except Exception as exc:
            logger.debug("Commons image search failed for '%s': %s", q, exc)

    if candidates:
        cache.set("img", cache_key, candidates, CACHE_TTL_IMAGES)
        for u in candidates:
            if u not in excluded:
                return u
        return candidates[0]

    cache.set("img", cache_key, "", CACHE_TTL_IMAGES)
    if fallback_query and fallback_query.lower() != q.lower():
        return fetch_live_image(fallback_query, "", width, excluded, strict_title=False)
    return ""


def fetch_destination_overview(destination: str, country: str = "") -> dict[str, Any]:
    """Fetch live destination summary, hero image, Wikipedia link, and Wikivoyage districts."""
    clean = (destination or "").strip()
    if not clean:
        return {}
    cache_key = f"dest:{clean.lower()}:{country.lower()}"
    cached = cache.get("places", cache_key)
    if cached is not None:
        return cached

    overview: dict[str, Any] = {
        "title": clean,
        "extract": "",
        "wiki_url": "",
        "image_url": "",
        "districts": [],
        "source": "Wikipedia + Wikivoyage (Live)",
    }

    search_title = f"{clean}, {country}".strip(", ") if country else clean

    # Wikipedia summary + high-res hero image
    try:
        with httpx.Client(timeout=12, headers=_HEADERS) as client:
            resp = client.get(
                _WIKI_API,
                params={
                    "action": "query",
                    "titles": clean,
                    "redirects": 1,
                    "prop": "pageimages|extracts|info",
                    "inprop": "url",
                    "pithumbsize": 1200,
                    "exintro": 1,
                    "explaintext": 1,
                    "exsentences": 4,
                    "format": "json",
                },
            )
        if resp.status_code == 200:
            pages = (resp.json().get("query") or {}).get("pages") or {}
            pg = next(iter(pages.values()), {})
            if pg.get("pageid"):
                overview["title"] = pg.get("title", clean)
                overview["extract"] = (pg.get("extract") or "").strip()
                overview["wiki_url"] = pg.get("fullurl", "")
                thumb = (pg.get("thumbnail") or {}).get("source", "")
                if thumb and _is_good_image_url(thumb, overview["title"]):
                    overview["image_url"] = thumb
    except Exception as exc:
        logger.debug("Wikipedia overview failed for '%s': %s", clean, exc)

    if not overview["image_url"]:
        overview["image_url"] = fetch_live_image(
            f"{search_title} skyline landmark",
            fallback_query=f"{clean} travel",
            width=1200,
        )

    # Wikivoyage district subpages (real neighborhoods!)
    try:
        with httpx.Client(timeout=10, headers=_HEADERS) as client:
            resp = client.get(
                _WIKIVOYAGE_API,
                params={
                    "action": "query",
                    "list": "prefixsearch",
                    "pssearch": f"{clean}/",
                    "pslimit": 12,
                    "format": "json",
                },
            )
        if resp.status_code == 200:
            hits = (resp.json().get("query") or {}).get("prefixsearch") or []
            prefix = f"{clean.lower()}/"
            districts = []
            for h in hits:
                title = h.get("title", "")
                if not title.lower().startswith(prefix):
                    continue
                sub = title.split("/", 1)[1].strip()
                if sub and sub.lower() not in _NON_DISTRICT_SUBPAGES:
                    districts.append(sub)
            overview["districts"] = districts[:6]
    except Exception as exc:
        logger.debug("Wikivoyage districts lookup failed for '%s': %s", clean, exc)

    cache.set("places", cache_key, overview, CACHE_TTL_PLACES)
    return overview


def _fetch_wikivoyage_page_text(title: str) -> str:
    try:
        with httpx.Client(timeout=12, headers=_HEADERS) as client:
            resp = client.get(
                _WIKIVOYAGE_API,
                params={
                    "action": "query",
                    "titles": title,
                    "redirects": 1,
                    "prop": "revisions",
                    "rvprop": "content",
                    "rvslots": "main",
                    "format": "json",
                },
            )
        if resp.status_code != 200:
            return ""
        pages = (resp.json().get("query") or {}).get("pages") or {}
        pg = next(iter(pages.values()), {})
        revs = pg.get("revisions") or []
        if not revs:
            return ""
        return ((revs[0].get("slots") or {}).get("main") or {}).get("*", "") or ""
    except Exception as exc:
        logger.debug("Wikivoyage fetch failed for '%s': %s", title, exc)
        return ""


def _resolve_wikivoyage_title(destination: str) -> str:
    clean = (destination or "").strip()
    if not clean:
        return ""
    try:
        with httpx.Client(timeout=10, headers=_HEADERS) as client:
            resp = client.get(
                _WIKIVOYAGE_API,
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": clean,
                    "srlimit": 3,
                    "format": "json",
                },
            )
        if resp.status_code == 200:
            hits = (resp.json().get("query") or {}).get("search") or []
            for h in hits:
                t = h.get("title", "")
                if "/" not in t and "(" not in t:
                    return t
            if hits:
                return hits[0].get("title", clean)
    except Exception:
        pass
    return clean


def fetch_wikivoyage_listings(destination: str) -> dict[str, list[dict[str, Any]]]:
    """Fetch live structured see/do/eat/drink/sleep listings from Wikivoyage (+ district subpages)."""
    clean = (destination or "").strip()
    if not clean:
        return {"see": [], "do": [], "eat": [], "drink": [], "sleep": []}

    cache_key = f"wv:{clean.lower()}"
    cached = cache.get("places", cache_key)
    if cached is not None:
        return cached

    buckets: dict[str, list[dict[str, Any]]] = {
        "see": [], "do": [], "eat": [], "drink": [], "sleep": [],
    }
    seen_names: set[str] = set()

    canonical = _resolve_wikivoyage_title(clean)
    pages_to_scan: list[tuple[str, str]] = [(canonical, clean)]

    # Look up district subpages for huge cities (Kyoto, Paris, Rome, Tokyo, etc.)
    try:
        with httpx.Client(timeout=10, headers=_HEADERS) as client:
            resp = client.get(
                _WIKIVOYAGE_API,
                params={
                    "action": "query",
                    "list": "prefixsearch",
                    "pssearch": f"{canonical}/",
                    "pslimit": 10,
                    "format": "json",
                },
            )
        if resp.status_code == 200:
            prefix = f"{canonical.lower()}/"
            for h in (resp.json().get("query") or {}).get("prefixsearch") or []:
                title = h.get("title", "")
                if not title.lower().startswith(prefix):
                    continue
                sub = title.split("/", 1)[1].strip()
                if sub and sub.lower() not in _NON_DISTRICT_SUBPAGES:
                    pages_to_scan.append((title, sub))
    except Exception as exc:
        logger.debug("Wikivoyage subpage lookup failed for '%s': %s", canonical, exc)

    # Scan main page + up to 4 district pages in parallel
    pages_to_scan = pages_to_scan[:5]
    allowed = {"see", "do", "eat", "drink", "sleep"}

    def _scan(item: tuple[str, str]) -> list[tuple[str, str, dict[str, str]]]:
        title, district = item
        txt = _fetch_wikivoyage_page_text(title)
        if not txt:
            return []
        parsed = []
        for kind, body in _extract_template_blocks(txt, allowed):
            f = _parse_template_fields(body)
            name = _clean_wikitext(f.get("name", ""))
            if not name or len(name) < 2:
                continue
            parsed.append((kind, district, {**f, "_name": name}))
        return parsed

    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = [ex.submit(_scan, p) for p in pages_to_scan]
        for fut in as_completed(futures):
            try:
                rows = fut.result()
            except Exception:
                continue
            for kind, district, f in rows:
                if len(buckets[kind]) >= 18:
                    continue
                name = f["_name"]
                norm = name.lower()
                if norm in seen_names:
                    continue
                seen_names.add(norm)
                url = f.get("url", "").strip()
                if url and not url.startswith("http"):
                    url = ""
                buckets[kind].append(
                    {
                        "name": name,
                        "kind": kind,
                        "neighborhood": district,
                        "address": _clean_wikitext(f.get("address", "")),
                        "directions": _clean_wikitext(f.get("directions", "")),
                        "price": _clean_wikitext(f.get("price", "")),
                        "hours": _clean_wikitext(f.get("hours", "")),
                        "description": _clean_wikitext(f.get("content", ""))[:320],
                        "url": url,
                        "lat": f.get("lat", ""),
                        "lon": f.get("long", "") or f.get("lon", ""),
                        "image_file": f.get("image", "").strip(),
                        "source": "Wikivoyage (Live)",
                    }
                )

    cache.set("places", cache_key, buckets, CACHE_TTL_PLACES)
    return buckets


def fetch_photon_places(
    query: str,
    destination: str,
    lat: float | None = None,
    lon: float | None = None,
    allowed_keys: set[str] | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Fetch live OpenStreetMap POIs via Photon (fast, free, no API key required)."""
    cache_key = f"photon:{query.lower()}:{destination.lower()}:{limit}"
    cached = cache.get("places", cache_key)
    if cached is not None:
        return cached

    params: dict[str, Any] = {"q": f"{query} {destination}".strip(), "limit": limit * 2, "lang": "en"}
    if lat is not None and lon is not None:
        params["lat"] = lat
        params["lon"] = lon

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        with httpx.Client(timeout=12, headers=_HEADERS) as client:
            resp = client.get(_PHOTON_API, params=params)
        if resp.status_code == 200:
            for feat in (resp.json().get("features") or []):
                props = feat.get("properties") or {}
                name = (props.get("name") or "").strip()
                if not name or name.lower() in seen:
                    continue
                osm_val = (props.get("osm_value") or "").lower()
                if allowed_keys and osm_val not in allowed_keys:
                    continue
                seen.add(name.lower())
                coords = (feat.get("geometry") or {}).get("coordinates") or [None, None]
                district = props.get("district") or props.get("suburb") or props.get("city") or destination
                street = " ".join(p for p in (props.get("housenumber"), props.get("street")) if p)
                items.append(
                    {
                        "name": name,
                        "osm_value": osm_val,
                        "neighborhood": district,
                        "address": street or district,
                        "lat": coords[1],
                        "lon": coords[0],
                        "url": "",
                        "description": "",
                        "price": "",
                        "source": "OpenStreetMap / Photon (Live)",
                    }
                )
                if len(items) >= limit:
                    break
    except Exception as exc:
        logger.debug("Photon search failed for '%s %s': %s", query, destination, exc)

    cache.set("places", cache_key, items, CACHE_TTL_PLACES)
    return items


def fetch_wiki_geosearch_attractions(
    lat: float,
    lon: float,
    destination: str,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Fetch live nearby landmarks with real extracts and thumbnails from Wikipedia Geosearch."""
    cache_key = f"wikigeo:{lat:.2f},{lon:.2f}:{limit}"
    cached = cache.get("places", cache_key)
    if cached is not None:
        return cached

    items: list[dict[str, Any]] = []
    skip_words = (
        "battle ", "siege ", "famine", "fire department", "diocese", "timeline",
        "rebellion", "earthquake", "murder", "assassination", "list of ",
        "university", "business school", "high school", "college", "hospital",
        "clinic", "police", "courthouse", "embassy", "consulate", "headquarters",
        "minister", "railway station", "metro station", "subway station",
    )
    try:
        with httpx.Client(timeout=12, headers=_HEADERS) as client:
            resp = client.get(
                _WIKI_API,
                params={
                    "action": "query",
                    "generator": "geosearch",
                    "ggscoord": f"{lat}|{lon}",
                    "ggsradius": 9000,
                    "ggslimit": min(30, limit * 2),
                    "prop": "pageimages|extracts|info",
                    "inprop": "url",
                    "pithumbsize": 800,
                    "exintro": 1,
                    "explaintext": 1,
                    "exsentences": 2,
                    "format": "json",
                },
            )
        if resp.status_code == 200:
            pages = (resp.json().get("query") or {}).get("pages") or {}
            for pg in pages.values():
                title = (pg.get("title") or "").strip()
                low = title.lower()
                if not title or low == destination.lower() or any(w in low for w in skip_words):
                    continue
                thumb = (pg.get("thumbnail") or {}).get("source", "")
                if thumb and not _is_good_image_url(thumb, title):
                    thumb = ""
                items.append(
                    {
                        "name": title,
                        "neighborhood": destination,
                        "description": (pg.get("extract") or "").strip()[:280],
                        "url": pg.get("fullurl", ""),
                        "image_url": thumb,
                        "source": "Wikipedia Geosearch (Live)",
                    }
                )
            # Prioritize items that already have real photography!
            items.sort(key=lambda x: (0 if x["image_url"] else 1))
            items = items[:limit]
    except Exception as exc:
        logger.debug("Wikipedia geosearch failed for %s,%s: %s", lat, lon, exc)

    cache.set("places", cache_key, items, CACHE_TTL_PLACES)
    return items


def fetch_live_hotels(
    destination: str,
    lat: float | None = None,
    lon: float | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Aggregate real, live hotel/hostel/guesthouse listings from Wikivoyage + OpenStreetMap."""
    wv = fetch_wikivoyage_listings(destination)
    combined: list[dict[str, Any]] = []
    seen: set[str] = set()

    for h in wv.get("sleep") or []:
        n = h["name"].lower()
        if n not in seen:
            seen.add(n)
            combined.append(h)

    if len(combined) < 8:
        osm_hotels = fetch_photon_places(
            "hotel",
            destination,
            lat=lat,
            lon=lon,
            allowed_keys={"hotel", "hostel", "guest_house", "motel", "resort", "apartment"},
            limit=limit,
        )
        for h in osm_hotels:
            n = h["name"].lower()
            if n not in seen:
                seen.add(n)
                combined.append(h)

    if len(combined) < 6:
        osm_hostels = fetch_photon_places(
            "hostel resort",
            destination,
            lat=lat,
            lon=lon,
            allowed_keys={"hotel", "hostel", "guest_house", "motel", "resort"},
            limit=6,
        )
        for h in osm_hostels:
            n = h["name"].lower()
            if n not in seen:
                seen.add(n)
                combined.append(h)

    return combined[:limit]


def fetch_live_attractions_and_dining(
    destination: str,
    lat: float | None = None,
    lon: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Aggregate real, live attractions and dining spots from Wikivoyage, Wikipedia Geosearch & OSM."""
    wv = fetch_wikivoyage_listings(destination)

    attractions: list[dict[str, Any]] = []
    seen_attr: set[str] = set()
    for kind in ("see", "do"):
        for item in wv.get(kind) or []:
            n = item["name"].lower()
            if n not in seen_attr:
                seen_attr.add(n)
                attractions.append(item)

    if lat is not None and lon is not None and len(attractions) < 12:
        geo_items = fetch_wiki_geosearch_attractions(lat, lon, destination, limit=12)
        for item in geo_items:
            n = item["name"].lower()
            if n not in seen_attr:
                seen_attr.add(n)
                attractions.append(item)

    if len(attractions) < 8:
        osm_attr = fetch_photon_places(
            "attraction museum temple",
            destination,
            lat=lat,
            lon=lon,
            allowed_keys={"attraction", "museum", "viewpoint", "artwork", "monument", "castle", "park", "gallery", "theme_park", "place_of_worship", "memorial"},
            limit=10,
        )
        for item in osm_attr:
            n = item["name"].lower()
            if n not in seen_attr:
                seen_attr.add(n)
                attractions.append(item)

    dining: list[dict[str, Any]] = []
    seen_din: set[str] = set()
    for kind in ("eat", "drink"):
        for item in wv.get(kind) or []:
            n = item["name"].lower()
            if n not in seen_din:
                seen_din.add(n)
                dining.append(item)

    if len(dining) < 8:
        osm_din = fetch_photon_places(
            "restaurant cafe",
            destination,
            lat=lat,
            lon=lon,
            allowed_keys={"restaurant", "cafe", "fast_food", "food_court", "bar", "pub", "bakery"},
            limit=10,
        )
        for item in osm_din:
            n = item["name"].lower()
            if n not in seen_din:
                seen_din.add(n)
                dining.append(item)

    return attractions[:14], dining[:12]


def enrich_items_with_images(
    items: list[dict[str, Any]],
    destination: str,
    kind_hint: str = "",
    name_key: str = "name",
    max_items: int = 12,
    used_urls: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch real photography URLs for a list of places in parallel (deduplicating URLs)."""
    if not items:
        return items
    seen_urls: set[str] = set(used_urls or ())

    # Record any URLs already attached
    for it in items:
        existing = (it.get("image_url") or "").strip()
        if existing and existing.startswith("http"):
            seen_urls.add(existing)

    def _resolve_one(idx: int, item: dict[str, Any]) -> tuple[int, str]:
        existing = (item.get("image_url") or "").strip()
        if existing and existing.startswith("http"):
            return idx, existing
        # Check Wikivoyage image_file hint first
        img_file = (item.get("image_file") or "").strip()
        if img_file:
            resolved = _resolve_commons_filename(img_file, width=800)
            if resolved:
                return idx, resolved
        name = (item.get(name_key) or "").strip()
        query = f"{name} {destination}".strip()
        fallback = f"{destination} {kind_hint}".strip() if kind_hint else destination
        # Strict Wikipedia title match first so obscure local cafes/hotels don't pull random photos
        url = fetch_live_image(query, fallback_query=fallback, width=800, strict_title=True)
        return idx, url

    targets = [(i, it) for i, it in enumerate(items[:max_items]) if not (it.get("image_url") or "").startswith("http")]
    if targets:
        with ThreadPoolExecutor(max_workers=6) as ex:
            futures = [ex.submit(_resolve_one, i, it) for i, it in targets]
            for fut in as_completed(futures):
                try:
                    idx, url = fut.result()
                except Exception:
                    continue
                if not url:
                    continue
                if url in seen_urls:
                    # Try a more varied fallback with item name/category so cards don't repeat identically
                    item = items[idx]
                    alt_q = f"{item.get(name_key, '')} {item.get('category') or item.get('cuisine') or kind_hint} {destination}".strip()
                    alt = fetch_live_image(alt_q, fallback_query=f"{destination} {item.get('neighborhood', '')} {kind_hint}", width=800, exclude_urls=seen_urls)
                    if alt:
                        url = alt
                items[idx]["image_url"] = url
                seen_urls.add(url)

    return items
