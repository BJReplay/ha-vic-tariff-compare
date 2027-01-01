"""Persist and reuse fully computed net rankings."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from .history_cache import CACHE_TTL, AsyncStore


class RankingResultCache:
    """Cache completed net rankings until their inputs or freshness change."""

    def __init__(self, store: AsyncStore) -> None:
        self.store = store
        self.loaded = False
        self.entry: Any = None
        self.lock = asyncio.Lock()

    async def async_get_or_create(
        self,
        key: str,
        now: float,
        create: Callable[[], Awaitable[dict[str, Any]]],
        force: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        """Return a fresh matching ranking or calculate and persist one."""
        async with self.lock:
            if not self.loaded:
                self.entry = await self.store.async_load()
                self.loaded = True
            cached = self._cached(key, now)
            if cached is not None and not force:
                return cached, True

            result = await create()
            if not isinstance(result, dict):
                raise ValueError("Net ranking did not return a result object.")
            entry = {"key": key, "cached_at": now, "result": result}
            await self.store.async_save(entry)
            self.entry = entry
            return result, False

    def _cached(self, key: str, now: float) -> dict[str, Any] | None:
        entry = self.entry
        if not isinstance(entry, dict):
            return None
        cached_at = entry.get("cached_at")
        result = entry.get("result")
        if not isinstance(cached_at, (int, float)) or isinstance(cached_at, bool):
            return None
        if (
            entry.get("key") != key
            or not 0 <= now - cached_at <= CACHE_TTL
            or not isinstance(result, dict)
        ):
            return None
        return result
