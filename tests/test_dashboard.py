"""Validate the bundled YAML and render its templates without Home Assistant."""

import unittest
from datetime import datetime
from pathlib import Path

import yaml  # pyright: ignore[reportMissingModuleSource]
from jinja2 import StrictUndefined  # pyright: ignore[reportMissingImports]
from jinja2.nativetypes import NativeEnvironment  # pyright: ignore[reportMissingImports]

ASSETS = Path(__file__).resolve().parents[1] / "custom_components" / "vic_tariff_compare" / "dashboard"
SENSOR = "sensor.vic_tariff_compare_ranking"
BUTTON = "input_button.vic_tariff_compare_refresh_ranking"


class DashboardTests(unittest.TestCase):
    def setUp(self):
        package = yaml.safe_load((ASSETS / "ranking_package.yaml").read_text(encoding="utf-8"))
        dashboard = yaml.safe_load((ASSETS / "ranking_dashboard.yaml").read_text(encoding="utf-8"))
        self.flow = package["template"][0]
        self.sensor = self.flow["sensor"][0]
        self.cards = dashboard["views"][0]["cards"]
        self.helpers = package["input_button"]
        self.env = NativeEnvironment(undefined=StrictUndefined)

    def snapshot(self, response):
        def render(source):
            return self.env.from_string(source).render(ranking_response=response)

        return render(self.sensor["state"]), {key: render(value) for key, value in self.sensor["attributes"].items()}

    def card(self, index, status, attrs):
        return self.env.from_string(self.cards[index]["content"]).render(
            states=lambda entity: status if entity == SENSOR else "unknown",
            state_attr=lambda entity, key: attrs.get(key) if entity == SENSOR else None,
            as_local=lambda value: value,
            as_datetime=datetime.fromisoformat,
        )

    def test_action_and_entity_ids_match_between_yaml_files(self):
        self.assertEqual(self.sensor["default_entity_id"], SENSOR)
        self.assertIn(BUTTON.split(".")[1], self.helpers)
        trigger = self.flow["triggers"][0]
        self.assertEqual(trigger["entity_id"], BUTTON)
        btn = self.cards[0]["tap_action"]
        self.assertEqual((btn["action"], btn["perform_action"]), ("perform-action", "input_button.press"))
        self.assertEqual(btn["target"]["entity_id"], BUTTON)
        for card in self.cards[1:]:
            self.assertEqual(card["entity_id"], SENSOR)
        reset, action = self.flow["actions"]
        self.assertEqual(reset["variables"], {"ranking_response": {}})
        self.assertEqual(action["action"], "vic_tariff_compare.rank_net_costs")
        self.assertEqual(action["response_variable"], "ranking_response")
        self.assertTrue(action["continue_on_error"])

    def test_empty_and_failed_views_do_not_show_an_old_ranking(self):
        status, attrs = self.snapshot({})
        self.assertEqual(status, "refresh_failed")
        self.assertEqual(attrs["ranked"], [])
        self.assertEqual(attrs["review"], [])
        self.assertEqual(attrs["skipped"], [])
        self.assertIn("No comparison yet", self.card(1, "unknown", {}))
        self.assertIn("Comparison failed", self.card(1, status, attrs))
        self.assertIn("No offers ranked", self.card(2, status, attrs))

    def test_success_limits_rows_preserves_counts_and_escapes_offer_names(self):
        row = {
            "planId": "p",
            "brand": "r",
            "brandName": "Example & Co",
            "displayName": "<script>example</script>",
            "import_cost_aud": "45.00",
            "supply_cost_aud": "20.00",
            "feed_in_credit_aud": "10.00",
            "net_cost_aud": "55.00",
            "reason": "Rate < 1",
            "eligibility": {"status": "needs_review"},
        }
        status, attrs = self.snapshot(
            {
                "computed_at": "2026-01-10T08:00:00+00:00",
                "postcode": "3000",
                "distributor": "CITIPOWER",
                "catalogue_partial": True,
                "catalogue_stale": False,
                "ranked": [{**row, "rank": n} for n in range(1, 13)],
                "eligibility_review": [row] * 6,
                "not_scored": [row] * 7,
                "history": {
                    "first_day": "2026-01-01",
                    "last_day": "2026-01-03",
                    "days_priced": 2,
                    "days_omitted": 1,
                    "import_kwh": "100",
                    "export_kwh": "30",
                },
            }
        )
        self.assertEqual(attrs["counts"], {"ranked": 12, "review": 6, "skipped": 7})
        self.assertEqual([len(attrs[key]) for key in ("ranked", "review", "skipped")], [10, 5, 5])
        self.assertNotIn("eligibility", attrs["ranked"][0])
        table = self.card(2, status, attrs)
        self.assertIn("Top 10 of 12", table)
        self.assertIn("Example &amp; Co", table)
        self.assertIn("&lt;script&gt;", table)
        self.assertNotIn("<script>", table)
        self.assertIn("<strong>55.00</strong>", table)
        coverage = self.card(1, status, attrs)
        self.assertIn("1 days omitted", coverage)
        self.assertIn("Some tariff feeds or plan details could not be retrieved", coverage)
        self.assertIn("Rate &lt; 1", self.card(3, status, attrs))
