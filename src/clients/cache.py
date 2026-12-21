"""Lightweight thread-safe in-memory TTL cache for API calls."""

from __future__ import annotations

import hashlib
import threading
import time
from typing import Any


class TTLCache:
    def __init__(self, max_entries: int = 512) -> None:
        self._store: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._max_entries = max_entries
        self.hits = 0
        self.misses = 0

    def _make_key(self, namespace: str, raw: str) -> str:
        digest = hashlib.sha256(raw.strip().lower().encode("utf-8")).hexdigest()[:24]
        return f"{namespace}:{digest}"

    def get(self, namespace: str, raw: str) -> Any | None:
        key = self._make_key(namespace, raw)
        with self._lock:
            item = self._store.get(key)
            if not item:
                self.misses += 1
                return None
            expires_at, value = item
            if time.time() > expires_at:
                self._store.pop(key, None)
                self.misses += 1
                return None
            self.hits += 1
            return value

    def set(self, namespace: str, raw: str, value: Any, ttl_seconds: int) -> None:
        key = self._make_key(namespace, raw)
        with self._lock:
            if len(self._store) >= self._max_entries:
                now = time.time()
                expired = [k for k, (exp, _) in self._store.items() if exp <= now]
                for k in expired:
                    self._store.pop(k, None)
                if len(self._store) >= self._max_entries:
                    oldest_key = min(self._store, key=lambda k: self._store[k][0])
                    self._store.pop(oldest_key, None)
            self._store[key] = (time.time() + ttl_seconds, value)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": True,
                "backend": "memory",
                "entries": len(self._store),
                "hits": self.hits,
                "misses": self.misses,
            }


cache = TTLCache()
