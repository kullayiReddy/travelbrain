"""Unified multi-provider LLM client (Gemini, Groq, OpenAI) using httpx."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from typing import Any

import httpx

from src.config.session import get_setting, resolve_active_provider
from src.config.settings import LLM_TIMEOUT_SECONDS

logger = logging.getLogger("travelbrain.llm")

# Short-lived circuit breaker keyed by sha256(provider:key) -> (expires_at, reason)
# Prevents all 7 agents from redundantly waiting on an invalid/403 key.
_AUTH_BREAKER: dict[str, tuple[float, str]] = {}

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_FALLBACK_MODELS = [
    "openai/gpt-4o-mini",
    "google/gemini-2.0-flash-001",
    "meta-llama/llama-3.3-70b-instruct",
]


def _key_fingerprint(provider: str, key: str) -> str:
    return hashlib.sha256(f"{provider}:{key}".encode("utf-8")).hexdigest()[:16]


def _breaker_get(provider: str, key: str) -> str | None:
    fp = _key_fingerprint(provider, key)
    item = _AUTH_BREAKER.get(fp)
    if not item:
        return None
    expires_at, reason = item
    if time.time() > expires_at:
        _AUTH_BREAKER.pop(fp, None)
        return None
    return reason


def _breaker_trip(provider: str, key: str, reason: str, ttl_seconds: int = 300) -> None:
    _AUTH_BREAKER[_key_fingerprint(provider, key)] = (time.time() + ttl_seconds, reason)

GEMINI_FALLBACK_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-1.5-flash",
]


def _extract_json_block(text: str) -> dict[str, Any] | None:
    """Safely parse JSON from raw text, stripping markdown code fences if present."""
    if not text:
        return None
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {"items": parsed}
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(cleaned[start : end + 1])
                return parsed if isinstance(parsed, dict) else {"items": parsed}
            except json.JSONDecodeError:
                return None
        return None


def _call_gemini(
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    temperature: float = 0.4,
) -> tuple[str | None, str | None, str | None]:
    """Call Google Gemini generateContent REST API using header auth (no key in URLs/logs)."""
    models_to_try = [model] + [m for m in GEMINI_FALLBACK_MODELS if m != model]
    last_error = None

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }

    for candidate in models_to_try:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{candidate}:generateContent"
        )
        gen_cfg: dict[str, Any] = {"temperature": temperature}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        try:
            with httpx.Client(timeout=LLM_TIMEOUT_SECONDS) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 404:
                last_error = f"Model {candidate} not found"
                continue
            if resp.status_code in (401, 403):
                last_error = f"Gemini authentication/access error (HTTP {resp.status_code})"
                logger.warning("Gemini call failed (%s): HTTP %s", candidate, resp.status_code)
                return None, None, last_error
            if resp.status_code == 429:
                last_error = "Gemini rate limit reached (429)"
                return None, None, last_error
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                last_error = "Empty response from Gemini"
                continue
            parts = (candidates[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            if text:
                return text, candidate, None
            last_error = "No text content in Gemini response"
        except Exception as exc:
            last_error = f"Gemini request error ({type(exc).__name__})"
            logger.warning("Gemini call failed (%s): %s", candidate, last_error)
            break

    return None, None, last_error


def _call_openai_compat(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    temperature: float = 0.4,
    extra_headers: dict[str, str] | None = None,
    extra_payload: dict[str, Any] | None = None,
) -> tuple[str | None, str | None, str | None]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if extra_payload:
        payload.update(extra_payload)

    try:
        with httpx.Client(timeout=LLM_TIMEOUT_SECONDS) as client:
            resp = client.post(base_url, headers=headers, json=payload)
        if resp.status_code in (401, 402, 403):
            return None, None, f"Provider auth/credits error (HTTP {resp.status_code})"
        if resp.status_code == 429:
            return None, None, "Provider rate limit reached (429)"
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"].strip()
        used_model = data.get("model") or model
        return text, used_model, None
    except Exception as exc:
        logger.warning("OpenAI-compat call failed (%s): %s", base_url, exc)
        return None, None, str(exc)


def _call_openrouter(
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    temperature: float = 0.4,
    enable_web_search: bool = False,
) -> tuple[str | None, str | None, str | None]:
    """Call OpenRouter Chat Completions API with recommended app headers & model fallbacks."""
    extra_headers = {
        "HTTP-Referer": "http://127.0.0.1:8000",
        "X-Title": "TravelBrain AI",
    }
    models_to_try = [model] + [m for m in OPENROUTER_FALLBACK_MODELS if m != model]
    last_error = None

    for candidate in models_to_try:
        extra_payload: dict[str, Any] = {}
        if enable_web_search:
            extra_payload["plugins"] = [{"id": "web", "max_results": 5}]

        text, used_model, err = _call_openai_compat(
            OPENROUTER_BASE_URL,
            api_key,
            candidate,
            system_prompt,
            user_prompt,
            json_mode=json_mode,
            temperature=temperature,
            extra_headers=extra_headers,
            extra_payload=extra_payload or None,
        )
        if text:
            return text, used_model, None
        last_error = err
        if err and any(code in err for code in ("401", "402", "403", "429")):
            break
    return None, None, last_error


def call_llm_text(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.4,
) -> dict[str, Any]:
    """Call the active LLM provider and return structured outcome metadata."""
    info = resolve_active_provider()
    provider = info["provider"]
    key = info["key"]
    model = info["model"]

    if provider == "fallback" or not key:
        return {
            "ok": False,
            "text": None,
            "provider": "fallback",
            "model": "live-tools-v1",
            "error": "No LLM API key configured",
        }

    tripped = _breaker_get(provider, key)
    if tripped:
        return {
            "ok": False,
            "text": None,
            "provider": "fallback",
            "model": "live-tools-v1",
            "error": tripped,
        }

    web_search = get_setting("OPENROUTER_WEB_SEARCH", "false").lower() in ("true", "1", "yes")
    if provider == "openrouter":
        text, used_model, err = _call_openrouter(
            key, model, system_prompt, user_prompt, json_mode=False,
            temperature=temperature, enable_web_search=web_search,
        )
    elif provider == "gemini":
        text, used_model, err = _call_gemini(
            key, model, system_prompt, user_prompt, json_mode=False, temperature=temperature
        )
    elif provider == "groq":
        text, used_model, err = _call_openai_compat(
            "https://api.groq.com/openai/v1/chat/completions",
            key,
            model,
            system_prompt,
            user_prompt,
            json_mode=False,
            temperature=temperature,
        )
    else:
        text, used_model, err = _call_openai_compat(
            "https://api.openai.com/v1/chat/completions",
            key,
            model,
            system_prompt,
            user_prompt,
            json_mode=False,
            temperature=temperature,
        )

    if not text and err and any(code in err for code in ("401", "402", "403")):
        _breaker_trip(provider, key, err)

    return {
        "ok": bool(text),
        "text": text,
        "provider": provider if text else "fallback",
        "model": used_model or model,
        "error": err,
    }


def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.3,
) -> dict[str, Any]:
    """Call active LLM requesting structured JSON output."""
    info = resolve_active_provider()
    provider = info["provider"]
    key = info["key"]
    model = info["model"]

    if provider == "fallback" or not key:
        return {
            "ok": False,
            "data": None,
            "provider": "fallback",
            "model": "live-tools-v1",
            "error": "No LLM API key configured",
        }

    tripped = _breaker_get(provider, key)
    if tripped:
        return {
            "ok": False,
            "data": None,
            "provider": "fallback",
            "model": "live-tools-v1",
            "error": tripped,
        }

    json_hint = user_prompt + "\n\nRespond with a valid JSON object ONLY. No markdown fences."
    web_search = get_setting("OPENROUTER_WEB_SEARCH", "false").lower() in ("true", "1", "yes")
    if provider == "openrouter":
        text, used_model, err = _call_openrouter(
            key, model, system_prompt, json_hint, json_mode=True,
            temperature=temperature, enable_web_search=web_search,
        )
    elif provider == "gemini":
        text, used_model, err = _call_gemini(
            key, model, system_prompt, json_hint, json_mode=True, temperature=temperature
        )
    elif provider == "groq":
        text, used_model, err = _call_openai_compat(
            "https://api.groq.com/openai/v1/chat/completions",
            key,
            model,
            system_prompt,
            json_hint,
            json_mode=True,
            temperature=temperature,
        )
    else:
        text, used_model, err = _call_openai_compat(
            "https://api.openai.com/v1/chat/completions",
            key,
            model,
            system_prompt,
            json_hint,
            json_mode=True,
            temperature=temperature,
        )

    if not text and err and any(code in err for code in ("401", "402", "403")):
        _breaker_trip(provider, key, err)

    parsed = _extract_json_block(text) if text else None
    return {
        "ok": parsed is not None,
        "data": parsed,
        "provider": provider if parsed is not None else "fallback",
        "model": used_model or model,
        "error": err if not parsed else None,
    }


def verify_provider_key(provider: str, api_key: str, model: str = "") -> tuple[bool, str]:
    """Lightweight connectivity check for session settings validation."""
    if not api_key.strip():
        return False, "API key is empty."
    if provider == "openrouter":
        text, used_model, err = _call_openrouter(
            api_key.strip(),
            model or "openai/gpt-4o-mini",
            "",
            "Reply with OK",
            json_mode=False,
            temperature=0.0,
            enable_web_search=False,
        )
        return (True, f"Connected ({used_model})") if text else (False, err or "Failed")
    if provider == "gemini":
        text, used_model, err = _call_gemini(
            api_key.strip(),
            model or "gemini-2.5-flash",
            "",
            "Reply with OK",
            json_mode=False,
            temperature=0.0,
        )
        return (True, f"Connected ({used_model})") if text else (False, err or "Failed")
    if provider == "groq":
        text, used_model, err = _call_openai_compat(
            "https://api.groq.com/openai/v1/chat/completions",
            api_key.strip(),
            model or "llama-3.3-70b-versatile",
            "",
            "Reply with OK",
            json_mode=False,
            temperature=0.0,
        )
        return (True, f"Connected ({used_model})") if text else (False, err or "Failed")
    if provider == "openai":
        text, used_model, err = _call_openai_compat(
            "https://api.openai.com/v1/chat/completions",
            api_key.strip(),
            model or "gpt-4o-mini",
            "",
            "Reply with OK",
            json_mode=False,
            temperature=0.0,
        )
        return (True, f"Connected ({used_model})") if text else (False, err or "Failed")
    return False, f"Unknown provider: {provider}"
