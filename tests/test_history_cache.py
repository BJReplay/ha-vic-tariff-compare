"""Tests for persisted, normalized hourly Recorder history."""

import sys
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from types import ModuleType

NAME = "_test_vic_tariff_history_cache"
package = ModuleType(NAME)
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/vic_tariff_compare")]
sys.modules[NAME] = package
history_cache = import_module(f"{NAME}.history_cache")


class MemoryStore:
    def __init__(self):
        self.value = None
        self.loads = 0
        self.saves = 0

    async def async_load(self):
        self.loads += 1
        return self.value

    async def async_save(self, value):
        self.saves += 1
        self.value = value


def epoch(day=1, hour=0):
    return datetime(2026, 1, day, hour, tzinfo=UTC).timestamp()


class HourlyHistoryCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_persists_and_reuses_history_across_cache_instances(self):
        store = MemoryStore()
        groups = [
            [
                (90, Decimal("0.5")),
                (100, Decimal("1.0")),
                (200, Decimal("2.0")),
                (400, Decimal("4.0")),
            ]
        ]
        first = history_cache.HourlyHistoryCache(store)
        first_fetches = 0

        async def fetch_first():
            nonlocal first_fetches
            first_fetches += 1
            return groups

        result = await first.async_get("sources", 1, 100, 400, fetch_first, epoch())
        self.assertEqual(result, [[(100, Decimal("1.0")), (200, Decimal("2.0"))]])
        self.assertEqual(first_fetches, 1)
        self.assertEqual(store.saves, 1)

        restarted = history_cache.HourlyHistoryCache(store)
        second_fetches = 0

        async def fetch_second():
            nonlocal second_fetches
            second_fetches += 1
            return []

        reused = await restarted.async_get("sources", 1, 150, 500, fetch_second, epoch(hour=4))
        self.assertEqual(reused, [[(200, Decimal("2.0"))]])
        self.assertEqual(second_fetches, 0)
        self.assertEqual(store.loads, 2)
        self.assertEqual(store.saves, 1)

    async def test_source_changes_invalidate_but_fresh_cache_survives_date_rollover(self):
        store = MemoryStore()
        cache = history_cache.HourlyHistoryCache(store)
        fetches = 0

        async def fetch():
            nonlocal fetches
            fetches += 1
            return [[(100, Decimal(fetches))]]

        await cache.async_get("sources-a", 1, 0, 200, fetch, epoch())
        await cache.async_get("sources-b", 1, 0, 200, fetch, epoch(hour=1))
        await cache.async_get("sources-b", 1, 0, 200, fetch, epoch(day=2))
        await cache.async_get("sources-b", 1, 0, 200, fetch, epoch(day=2, hour=2))

        self.assertEqual(fetches, 3)
        self.assertEqual(store.saves, 3)

    async def test_persists_missing_history_without_turning_it_into_zero(self):
        store = MemoryStore()
        cache = history_cache.HourlyHistoryCache(store)
        fetches = 0

        async def fetch():
            nonlocal fetches
            fetches += 1
            return [[]]

        first = await cache.async_get("sources", 1, 0, 200, fetch, epoch())
        second = await cache.async_get("sources", 1, 0, 200, fetch, epoch(hour=1))
        self.assertEqual(first, [[]])
        self.assertEqual(second, [[]])
        self.assertEqual(fetches, 1)
        self.assertEqual(store.saves, 1)

    async def test_cached_no_export_shape_is_not_used_for_export_comparison(self):
        store = MemoryStore()
        store.value = {
            "key": "sources",
            "cached_at": epoch(),
            "start": 0,
            "end": 200,
            "groups": [[[100, "1.0"]]],
        }
        cache = history_cache.HourlyHistoryCache(store)
        fetches = 0

        async def fetch():
            nonlocal fetches
            fetches += 1
            return [[(100, Decimal("1.0"))], [(100, Decimal("0.5"))]]

        result = await cache.async_get("sources", 2, 0, 200, fetch, epoch(hour=1))
        self.assertEqual(len(result), 2)
        self.assertEqual(fetches, 1)


if __name__ == "__main__":
    unittest.main()
