"""Live exchange rates via ExchangeRate-API (open.er-api.com — free, no key required)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from src.clients.cache import cache
from src.config.settings import HTTP_TIMEOUT_SECONDS

logger = logging.getLogger("travelbrain.tools.currency")

FX_API_URL = "https://open.er-api.com/v6/latest/USD"
CACHE_TTL_FX = 21600  # 6 hours

SUPPORTED_CURRENCIES: list[dict[str, str]] = [
    {"code": "USD", "symbol": "$", "name": "US Dollar", "locale": "en-US"},
    {"code": "INR", "symbol": "₹", "name": "Indian Rupee", "locale": "en-IN"},
    {"code": "EUR", "symbol": "€", "name": "Euro", "locale": "en-IE"},
    {"code": "GBP", "symbol": "£", "name": "British Pound", "locale": "en-GB"},
    {"code": "JPY", "symbol": "¥", "name": "Japanese Yen", "locale": "ja-JP"},
    {"code": "AED", "symbol": "AED ", "name": "UAE Dirham", "locale": "en-US"},
    {"code": "SGD", "symbol": "S$", "name": "Singapore Dollar", "locale": "en-SG"},
    {"code": "AUD", "symbol": "A$", "name": "Australian Dollar", "locale": "en-AU"},
    {"code": "CAD", "symbol": "C$", "name": "Canadian Dollar", "locale": "en-CA"},
    {"code": "CHF", "symbol": "CHF ", "name": "Swiss Franc", "locale": "de-CH"},
    {"code": "THB", "symbol": "฿", "name": "Thai Baht", "locale": "en-US"},
    {"code": "KRW", "symbol": "₩", "name": "South Korean Won", "locale": "ko-KR"},
    {"code": "MYR", "symbol": "RM ", "name": "Malaysian Ringgit", "locale": "en-MY"},
    {"code": "IDR", "symbol": "Rp ", "name": "Indonesian Rupiah", "locale": "id-ID"},
    {"code": "SAR", "symbol": "SAR ", "name": "Saudi Riyal", "locale": "en-US"},
    {"code": "QAR", "symbol": "QAR ", "name": "Qatari Riyal", "locale": "en-US"},
    {"code": "NZD", "symbol": "NZ$", "name": "New Zealand Dollar", "locale": "en-NZ"},
    {"code": "BRL", "symbol": "R$", "name": "Brazilian Real", "locale": "pt-BR"},
    {"code": "MXN", "symbol": "MX$", "name": "Mexican Peso", "locale": "es-MX"},
    {"code": "ZAR", "symbol": "R ", "name": "South African Rand", "locale": "en-ZA"},
]

COUNTRY_TO_CURRENCY: dict[str, str] = {
    "US": "USD", "IN": "INR", "GB": "GBP", "JP": "JPY", "AE": "AED",
    "SG": "SGD", "AU": "AUD", "CA": "CAD", "CH": "CHF", "TH": "THB",
    "KR": "KRW", "MY": "MYR", "ID": "IDR", "SA": "SAR", "QA": "QAR",
    "NZ": "NZD", "BR": "BRL", "MX": "MXN", "ZA": "ZAR",
    # Eurozone countries
    "AT": "EUR", "BE": "EUR", "CY": "EUR", "DE": "EUR", "EE": "EUR",
    "ES": "EUR", "FI": "EUR", "FR": "EUR", "GR": "EUR", "HR": "EUR",
    "IE": "EUR", "IT": "EUR", "LT": "EUR", "LU": "EUR", "LV": "EUR",
    "MT": "EUR", "NL": "EUR", "PT": "EUR", "SI": "EUR", "SK": "EUR",
}

_FALLBACK_RATES: dict[str, float] = {
    "USD": 1.0, "INR": 84.5, "EUR": 0.92, "GBP": 0.79, "JPY": 152.0,
    "AED": 3.67, "SGD": 1.34, "AUD": 1.52, "CAD": 1.38, "CHF": 0.88,
    "THB": 34.5, "KRW": 1380.0, "MYR": 4.42, "IDR": 15700.0, "SAR": 3.75,
    "QAR": 3.64, "NZD": 1.66, "BRL": 5.7, "MXN": 19.9, "ZAR": 17.8,
}


def get_exchange_rates() -> dict[str, Any]:
    """Return live USD-based exchange rates (cached 6h) with supported metadata."""
    cached = cache.get("fx", "usd_latest")
    if cached is not None:
        return cached

    supported_codes = {c["code"] for c in SUPPORTED_CURRENCIES}
    rates: dict[str, float] = dict(_FALLBACK_RATES)
    source = "Fallback Estimates"
    updated_at = ""

    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            resp = client.get(FX_API_URL)
        resp.raise_for_status()
        data = resp.json()
        raw_rates = data.get("rates") or {}
        if raw_rates:
            for code in supported_codes:
                if code in raw_rates:
                    rates[code] = round(float(raw_rates[code]), 4)
            rates["USD"] = 1.0
            source = "ExchangeRate-API (Live)"
            updated_at = data.get("time_last_update_utc") or ""
    except Exception as exc:
        logger.warning("Live FX rate fetch failed: %s", exc)

    payload = {
        "base": "USD",
        "rates": rates,
        "supported": SUPPORTED_CURRENCIES,
        "country_map": COUNTRY_TO_CURRENCY,
        "source": source,
        "updated_at": updated_at or time.strftime("%Y-%m-%d UTC", time.gmtime()),
    }
    cache.set("fx", "usd_latest", payload, CACHE_TTL_FX if "Live" in source else 600)
    return payload
