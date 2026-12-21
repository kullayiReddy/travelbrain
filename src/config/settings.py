"""Application settings loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

_raw_db_path = os.getenv("SQLITE_DB_PATH", "data/travelbrain.db")
SQLITE_DB_PATH = str(
    Path(_raw_db_path) if Path(_raw_db_path).is_absolute() else (BASE_DIR / _raw_db_path)
)

DEFAULT_OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
DEFAULT_OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "25"))
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "45"))
CACHE_TTL_WEATHER = int(os.getenv("CACHE_TTL_WEATHER", "1800"))       # 30 min
CACHE_TTL_GEO = int(os.getenv("CACHE_TTL_GEO", "86400"))              # 24 hrs
CACHE_TTL_PLACES = int(os.getenv("CACHE_TTL_PLACES", "21600"))        # 6 hrs
CACHE_TTL_IMAGES = int(os.getenv("CACHE_TTL_IMAGES", "86400"))        # 24 hrs
CACHE_TTL_SEARCH = int(os.getenv("CACHE_TTL_SEARCH", "21600"))        # 6 hrs
CACHE_TTL_AVIATION = int(os.getenv("CACHE_TTL_AVIATION", "43200"))    # 12 hrs

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
RELOAD = os.getenv("RELOAD", "false").lower() in ("true", "1", "yes")
