"""Run from the extracted ZIP root: python -m unittest discover -s tests -v."""
import importlib
from pathlib import Path
import sys
import types
import unittest
from collections import Counter
from urllib.parse import urlsplit

root = Path(__file__).resolve().parents[1] / "custom_components" / "vic_tariff_compare"
package = types.ModuleType("catalogue_test_package")
package.__path__ = [str(root)]
sys.modules[package.__name__] = package
if "aiohttp" not in sys.modules:
    try:
        import aiohttp
    except ImportError:
        # Network transport is replaced in these tests; no dependency needed.
        sys.modules["aiohttp"] = types.ModuleType("aiohttp")
c = importlib.import_module(f"{package.__name__}.catalogue")
e = importlib.import_module(f"{package.__name__}.eligibility")
CONFIG = {"postcode": "3000", "distributor": "CITIPOWER", "has_ev": "no", "has_battery": "yes"}
PLAN = {"planId": "example@VEC", "brand": "example", "lastUpdated": "2026-01-01T00:00:00Z",
        "fuelType": "ELECTRICITY", "customerType": "RESIDENTIAL",
        "geography": {"includedPostcodes": ["3000-3011"], "distributors": ["CitiPower Pty Ltd"]}}
BASE = c.AER + "/agl"


def detail(kind, text):
    return {**PLAN, "electricityContract": {"eligibility": [{"type": kind, "information": text}]}}


class EligibilityTests(unittest.TestCase):
    def test_postcode_and_distributor_match(self):
        self.assertEqual(e.location_match(PLAN, "3000", "CITIPOWER"), "match")
        self.assertEqual(e.location_match(PLAN, "3000", "POWERCOR"), "excluded")

    def test_exclusion_overrides_inclusion(self):
        p = {**PLAN, "geography": {**PLAN["geography"], "excludedPostcodes": ["2999-3001"]}}
        self.assertEqual(e.location_match(p, "3000", "CITIPOWER"), "excluded")

    def test_invalid_geography_is_review(self):
        self.assertEqual(e.location_match({**PLAN, "geography": None}, "3000", "CITIPOWER"), "review")

    def test_customer_type_default_and_expiry(self):
        p = {"fuelType": "ELECTRICITY"}
        self.assertEqual(e.location_match(p, "3000", "CITIPOWER"), "match")
        self.assertEqual(e.location_match({**p, "effectiveTo": "2000-01-01T00:00Z"}, "3000", "CITIPOWER"), "excluded")

    def test_declared_battery_without_sensors(self):
        self.assertEqual(e.assess(PLAN, detail("EXISTING_BATTERY", "Home battery required"), CONFIG)["status"], "known_checks_met")

    def test_explicit_ev_conflict_and_unspecified(self):
        d = detail("OTHER", "Must own an electric vehicle.")
        self.assertEqual(e.assess(PLAN, d, CONFIG)["status"], "not_eligible")
        self.assertEqual(e.assess(PLAN, d, {**CONFIG, "has_ev": "unknown"})["status"], "needs_review")

    def test_complex_alternatives_and_membership_need_review(self):
        for code, text in [("EXISTING_BATTERY", "Require a battery or EV"), ("ORG_MEMBER", "Must be a club member"), ("OTHER", "Must own an EV and join our VPP")]:
            self.assertEqual(e.assess(PLAN, detail(code, text), CONFIG)["status"], "needs_review")

    def test_incomplete_detail_and_dual_fuel(self):
        self.assertEqual(e.assess(PLAN, None, CONFIG)["status"], "needs_review")
        self.assertEqual(e.assess(PLAN, {**PLAN, "fuelType": "DUAL", "electricityContract": {}}, CONFIG)["status"], "needs_review")

    def test_no_conditions_is_not_retailer_approval(self):
        self.assertEqual(e.assess(PLAN, {**PLAN, "electricityContract": {}}, CONFIG)["status"], "no_restrictions_reported")


class FeedTests(unittest.IsolatedAsyncioTestCase):
    async def test_pagination_and_headers(self):
        class Pages(c.Client):
            calls = []
            async def _get(self, url, version):
                self.calls.append((url, version))
                if len(self.calls) == 1:
                    return {"data": {"plans": [PLAN]}, "links": {"next": "?page=2"}, "meta": {"totalPages": 2}}
                if version == 3:
                    return {"data": PLAN}
                return {"data": {"plans": [{**PLAN, "planId": "second"}]}}
        client = Pages(None)
        self.assertEqual(len(await client.list_plans(BASE)), 2)
        await client.detail(BASE, PLAN["planId"])
        self.assertEqual([x[1] for x in client.calls], [1, 1, 3])
        self.assertIn("example%40VEC", client.calls[2][0])

    async def test_external_pagination_blocked(self):
        class Pages(c.Client):
            async def _get(self, url, version):
                return {"data": {"plans": [PLAN]}, "links": {"next": "https://example.com/private"}}
        with self.assertRaises(c.FeedError):
            await Pages(None).list_plans(BASE)

    async def test_missing_page_marks_feed_error(self):
        class Pages(c.Client):
            async def _get(self, url, version):
                return {"data": {"plans": [PLAN]}, "meta": {"totalPages": 2}}
        with self.assertRaises(c.FeedError):
            await Pages(None).list_plans(BASE)

    async def test_register_uses_product_uri_only(self):
        class Register(c.Client):
            async def _get(self, url, version):
                self.call = url, version
                return {"data": [{"productBaseUri": c.AER + "/new-brand", "publicBaseUri": c.AER + "/wrong"}]}
        client = Register(None)
        bases, issues = await client.discover()
        self.assertEqual(client.call, (c.REGISTER, 2))
        self.assertIn(c.AER + "/new-brand", bases)
        self.assertNotIn(c.AER + "/wrong", bases)
        self.assertFalse(issues)

    async def test_fetch_only_candidates_and_reuse_cache(self):
        class Fake:
            ids = []
            async def discover(self): return {BASE}, []
            async def list_plans(self, base):
                return [PLAN, {**PLAN, "planId": "business", "customerType": "BUSINESS"}]
            async def detail(self, base, key):
                self.ids.append(key)
                return detail("EXISTING_BATTERY", "Battery required")
        client = Fake()
        first = await c.refresh(client, CONFIG)
        second = await c.refresh(client, CONFIG, first)
        self.assertEqual(client.ids, [PLAN["planId"]])
        self.assertEqual(c.public_offer(second, second["offers"][0], CONFIG)["eligibility"]["status"], "known_checks_met")

    async def test_feed_failure_preserves_and_marks_stale(self):
        class Fake:
            fail = False
            async def discover(self): return {BASE}, []
            async def list_plans(self, base):
                if self.fail: raise c.FeedError("HTTP 503")
                return [PLAN]
            async def detail(self, base, key): return {**PLAN, "electricityContract": {}}
        f = Fake()
        first = await c.refresh(f, CONFIG)
        f.fail = True
        second = await c.refresh(f, CONFIG, first)
        self.assertTrue(second["offers"][0]["stale"])
        self.assertTrue(second["issues"])
        changed = await c.refresh(f, {**CONFIG, "postcode": "3100"}, second)
        self.assertFalse(changed["offers"])

    async def test_changed_revision_does_not_use_old_terms(self):
        class Fake:
            changed = False
            async def discover(self): return {BASE}, []
            async def list_plans(self, base):
                return [{**PLAN, "lastUpdated": "new"}] if self.changed else [PLAN]
            async def detail(self, base, key):
                if self.changed: raise c.FeedError("HTTP 404")
                return detail("EXISTING_BATTERY", "Battery required")
        f = Fake()
        first = await c.refresh(f, CONFIG)
        f.changed = True
        second = await c.refresh(f, CONFIG, first)
        offer = c.public_offer(second, second["offers"][0], CONFIG, True)
        self.assertIsNone(offer["detail"])
        self.assertEqual(offer["eligibility"]["status"], "needs_review")
