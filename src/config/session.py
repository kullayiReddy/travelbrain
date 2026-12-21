"""Per-request session credentials layered over environment variables.

Secrets are stored in server memory keyed by an HttpOnly session cookie and are
never echoed back to the browser.
"""

from __future__ import annotations

import os
import secrets
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator

from src.config.settings import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GROQ_MODEL,
    DEFAULT_OPENAI_MODEL,
    DEFAULT_OPENROUTER_MODEL,
)

SESSION_COOKIE = "tb_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

KEY_NAMES = (
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "OPENROUTER_WEB_SEARCH",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "TAVILY_API_KEY",
    "AVIATIONSTACK_API_KEY",
    "OPENWEATHER_API_KEY",
    "PREFERRED_PROVIDER",
    "GEMINI_MODEL",
    "GROQ_MODEL",
    "OPENAI_MODEL",
)


@dataclass
class SessionEntry:
    values: dict[str, str] = field(default_factory=dict)
    updated_at: float = field(default_factory=time.time)


_SESSIONS: dict[str, SessionEntry] = {}
_CURRENT_CREDS: ContextVar[dict[str, str] | None] = ContextVar(
    "travelbrain_session_creds", default=None
)


def new_session_id() -> str:
    return secrets.token_urlsafe(24)


def _prune_expired() -> None:
    cutoff = time.time() - SESSION_TTL_SECONDS
    expired = [sid for sid, entry in _SESSIONS.items() if entry.updated_at < cutoff]
    for sid in expired:
        _SESSIONS.pop(sid, None)


def get_session_creds(session_id: str | None) -> dict[str, str]:
    if not session_id:
        return {}
    _prune_expired()
    entry = _SESSIONS.get(session_id)
    if not entry:
        return {}
    entry.updated_at = time.time()
    return dict(entry.values)


def update_session_creds(session_id: str, updates: dict[str, str | None]) -> dict[str, str]:
    _prune_expired()
    entry = _SESSIONS.setdefault(session_id, SessionEntry())
    for k, v in updates.items():
        if k not in KEY_NAMES or v is None:
            continue
        cleaned = v.strip()
        if cleaned == "":
            entry.values.pop(k, None)
        else:
            entry.values[k] = cleaned
    entry.updated_at = time.time()
    return dict(entry.values)


def clear_session_creds(session_id: str | None) -> None:
    if session_id:
        _SESSIONS.pop(session_id, None)


@contextmanager
def use_credentials(creds: dict[str, str] | None) -> Iterator[None]:
    token = _CURRENT_CREDS.set(creds or {})
    try:
        yield
    finally:
        _CURRENT_CREDS.reset(token)


def get_setting(name: str, default: str = "") -> str:
    """Resolve a setting from session override -> environment -> default."""
    session = _CURRENT_CREDS.get()
    if session and name in session and session[name]:
        return session[name]
    env_val = os.getenv(name, "").strip()
    if env_val:
        return env_val
    return default


def resolve_active_provider() -> dict[str, str]:
    """Select the active LLM provider based on preference and available keys."""
    preferred = get_setting("PREFERRED_PROVIDER", "auto").lower()

    candidates = {
        "openrouter": {
            "provider": "openrouter",
            "label": "OpenRouter",
            "key": get_setting("OPENROUTER_API_KEY"),
            "model": get_setting("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL),
        },
        "gemini": {
            "provider": "gemini",
            "label": "Google Gemini",
            "key": get_setting("GOOGLE_API_KEY") or get_setting("GEMINI_API_KEY"),
            "model": get_setting("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        },
        "groq": {
            "provider": "groq",
            "label": "Groq",
            "key": get_setting("GROQ_API_KEY"),
            "model": get_setting("GROQ_MODEL", DEFAULT_GROQ_MODEL),
        },
        "openai": {
            "provider": "openai",
            "label": "OpenAI",
            "key": get_setting("OPENAI_API_KEY"),
            "model": get_setting("OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
        },
    }

    if preferred in candidates and candidates[preferred]["key"]:
        return candidates[preferred]

    for name in ("openrouter", "gemini", "groq", "openai"):
        if candidates[name]["key"]:
            return candidates[name]

    return {
        "provider": "fallback",
        "label": "Live Data Planner (Local)",
        "key": "",
        "model": "live-tools-v1",
    }


def _key_source(*names: str) -> str:
    session = _CURRENT_CREDS.get() or {}
    for name in names:
        if session.get(name):
            return "session"
    for name in names:
        if os.getenv(name, "").strip():
            return "env"
    return "none"


def credential_status() -> dict:
    """Return safe metadata about configured providers and tools (no secrets)."""
    active = resolve_active_provider()
    return {
        "ready": True,  # Always ready thanks to Open-Meteo + OSM + Wikipedia/Commons
        "mode": "ai" if active["provider"] != "fallback" else "local",
        "active_provider": active["provider"],
        "active_provider_label": active["label"],
        "active_model": active["model"],
        "preferred_provider": get_setting("PREFERRED_PROVIDER", "auto"),
        "openrouter_web_search": get_setting("OPENROUTER_WEB_SEARCH", "false").lower() in ("true", "1", "yes"),
        "keys": {
            "OPENROUTER_API_KEY": {
                "configured": bool(get_setting("OPENROUTER_API_KEY")),
                "source": _key_source("OPENROUTER_API_KEY"),
                "model": get_setting("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL),
            },
            "GOOGLE_API_KEY": {
                "configured": bool(get_setting("GOOGLE_API_KEY") or get_setting("GEMINI_API_KEY")),
                "source": _key_source("GOOGLE_API_KEY", "GEMINI_API_KEY"),
                "model": get_setting("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
            },
            "GROQ_API_KEY": {
                "configured": bool(get_setting("GROQ_API_KEY")),
                "source": _key_source("GROQ_API_KEY"),
                "model": get_setting("GROQ_MODEL", DEFAULT_GROQ_MODEL),
            },
            "OPENAI_API_KEY": {
                "configured": bool(get_setting("OPENAI_API_KEY")),
                "source": _key_source("OPENAI_API_KEY"),
                "model": get_setting("OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
            },
            "TAVILY_API_KEY": {
                "configured": bool(get_setting("TAVILY_API_KEY")),
                "source": _key_source("TAVILY_API_KEY"),
            },
            "AVIATIONSTACK_API_KEY": {
                "configured": bool(get_setting("AVIATIONSTACK_API_KEY")),
                "source": _key_source("AVIATIONSTACK_API_KEY"),
            },
            "OPENWEATHER_API_KEY": {
                "configured": bool(get_setting("OPENWEATHER_API_KEY")),
                "source": _key_source("OPENWEATHER_API_KEY"),
            },
        },
        "live_weather": "openweather" if get_setting("OPENWEATHER_API_KEY") else "open-meteo",
        "live_places": "tavily+osm+wiki" if get_setting("TAVILY_API_KEY") else "osm+wiki",
        "database": "sqlite",
    }
