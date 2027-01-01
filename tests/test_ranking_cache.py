"""Tests for persisted net-ranking result caching."""

import sys
import unittest
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import ModuleType

NAME = "_test_vic_tariff_ranking_cache"
package = ModuleType(NAME)
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/vic_tariff_compare")]
sys.modules[NAME] = package
ranking_cache = import_module(f"{NAME}.ranking_cache")


class MemoryStore:
    def __init__(self):
        self.value = None
        self.saves = 0

    async def async_load(self):
        return self.value

    async def async_save(self, value):
        self.value = value
        self.saves += 1


def epoch(hours=0):
    return (datetime(2027, 1, 1, tzinfo=UTC) + timedelta(hours=hours)).timestamp()


class RankingResultCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_persists_and_reuses_result_across_cache_instances(self):
        store = MemoryStore()
        cache = ranking_cache.RankingResultCache(store)
        calls = 0

        async def create():
            nonlocal calls
            calls += 1
            return {"ranked": [{"planId": "plan-1"}]}

        result, from_cache = await cache.async_get_or_create("inputs", epoch(), create)
        self.assertFalse(from_cache)
        self.assertEqual(result["ranked"][0]["planId"], "plan-1")

        restarted = ranking_cache.RankingResultCache(store)

        async def fail_if_called():
            self.fail("A valid persisted ranking should be reused.")

        reused, from_cache = await restarted.async_get_or_create(
            "inputs", epoch(hours=2), fail_if_called
        )
        self.assertTrue(from_cache)
        self.assertEqual(reused, result)
        self.assertEqual(calls, 1)
        self.assertEqual(store.saves, 1)

    async def test_input_changes_expiry_and_force_recalculate(self):
        store = MemoryStore()
        cache = ranking_cache.RankingResultCache(store)
        calls = 0

        async def create():
            nonlocal calls
            calls += 1
            return {"calculation": calls}

        await cache.async_get_or_create("inputs-a", epoch(), create)
        await cache.async_get_or_create("inputs-b", epoch(hours=1), create)
        await cache.async_get_or_create("inputs-b", epoch(hours=26), create)
        await cache.async_get_or_create("inputs-b", epoch(hours=27), create, force=True)

        self.assertEqual(calls, 4)
        self.assertEqual(store.saves, 4)


if __name__ == "__main__":
    unittest.main()
