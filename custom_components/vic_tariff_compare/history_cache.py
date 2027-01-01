"""Persistent cache for aggregated Recorder history."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

CACHE_TTL = 24 * 60 * 60
HourlyGroups = list[list[tuple[int, Decimal]]]


class AsyncStore(Protocol):
    async def async_load(self) -> Any:
        """Load the persisted history-cache value."""

    async def async_save(self, data: dict[str, Any]) -> None:
        """Persist the supplied history-cache value."""


class HourlyHistoryCache:
    """Load and persist aggregated hourly kWh data asynchronously."""

    def __init__(self, store: AsyncStore) -> None:
        self.store = store
        self.loaded = False
        self.entry: Any = None
        self.lock = asyncio.Lock()

    async def async_get(
        self,
        key: str,
        group_count: int,
        start: int,
        end: int,
        fetch: Callable[[], Awaitable[HourlyGroups]],
        now: float,
    ) -> HourlyGroups:
        """Return fresh matching history or fetch and persist an updated cache."""
        async with self.lock:
            if not self.loaded:
                self.entry = await self.store.async_load()
                self.loaded = True
            cached = self._cached(key, group_count, start, end, now)
            if cached is not None:
                return cached

            groups = self._window(await fetch(), start, end)
            if len(groups) != group_count:
                raise ValueError("Recorder history group count changed during comparison.")
            entry = {
                "key": key,
                "cached_at": now,
                "start": start,
                "end": end,
                "groups": [[[stamp, str(amount)] for stamp, amount in group] for group in groups],
            }
            await self.store.async_save(entry)
            self.entry = entry
            return groups

    def _cached(self, key: str, group_count: int, start: int, end: int, now: float) -> HourlyGroups | None:
        entry = self.entry
        if not isinstance(entry, dict):
            return None
        cached_at = entry.get("cached_at")
        cached_start = entry.get("start")
        cached_end = entry.get("end")
        groups = entry.get("groups")
        if (
            entry.get("key") != key
            or type(cached_at) not in (int, float)
            or not 0 <= now - cached_at <= CACHE_TTL # pyright: ignore[reportOperatorIssue]
            or type(cached_start) is not int
            or type(cached_end) is not int
            or cached_start >= cached_end
            or cached_start > start
            or cached_end <= start
            or not isinstance(groups, list)
            or len(groups) != group_count
        ):
            return None
        try:
            decoded = []
            for group in groups:
                if not isinstance(group, list):
                    return None
                intervals = []
                for item in group:
                    if not isinstance(item, list) or len(item) != 2 or type(item[0]) is not int:
                        return None
                    amount = Decimal(item[1])
                    if not amount.is_finite():
                        return None
                    intervals.append((item[0], amount))
                decoded.append(intervals)
        except (InvalidOperation, TypeError, ValueError):
            return None
        return self._window(decoded, start, end)

    @staticmethod
    def _window(groups: HourlyGroups, start: int, end: int) -> HourlyGroups:
        return [[(stamp, amount) for stamp, amount in group if start <= stamp < end] for group in groups]
