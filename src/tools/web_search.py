"""Optional live web search tool via Tavily API for hotels & activities."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from src.clients.cache import cache
from src.config.session import get_setting
from src.config.settings import CACHE_TTL_SEARCH, HTTP_TIMEOUT_SECONDS

logger = logging.getLogger("travelbrain.tools.search")


def tavily_search(
    query: str,
    max_results: int = 5,
    include_images: bool = False,
) -> list[dict[str, Any]]:
    """Search the web via Tavily REST API if TAVILY_API_KEY is configured."""
    api_key = get_setting("TAVILY_API_KEY")
    if not api_key:
        return []

    cache_key = f"tavily:{max_results}:{int(include_images)}:{query}"
    cached = cache.get("search", cache_key)
    if cached is not None:
        return cached

    try:
        payload: dict[str, Any] = {
            "api_key": api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": max_results,
        }
        if include_images:
            payload["include_images"] = True
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            resp = client.post("https://api.tavily.com/search", json=payload)
        resp.raise_for_status()
        data = resp.json()
        images = [u for u in (data.get("images") or []) if isinstance(u, str) and u.startswith("http")]
        results = [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "content": (r.get("content") or "")[:360],
                "image_url": images[idx] if include_images and idx < len(images) else "",
            }
            for idx, r in enumerate(data.get("results") or [])
        ]
        cache.set("search", cache_key, results, CACHE_TTL_SEARCH)
        return results
    except Exception as exc:
        logger.warning("Tavily search failed for '%s': %s", query, exc)
        return []
