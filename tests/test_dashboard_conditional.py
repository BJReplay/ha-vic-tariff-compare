"""Regression checks for conditional offers in the dashboard."""

import unittest

import test_dashboard


class ConditionalDashboardTests(unittest.TestCase):
    def setUp(self):
        self.dashboard = test_dashboard.DashboardTests()
        self.dashboard.setUp()
        self.response = {"computed_at": "2026-01-10T08:00:00+00:00"}
        self.offer = {
            "planId": "example",
            "brand": "example",
            "brandName": "Example",
            "displayName": "Conditional <offer>",
            "import_cost_aud": "2.98",
            "supply_cost_aud": "61.73",
            "feed_in_credit_aud": "2.57",
            "net_cost_aud": "62.14",
        }

    def test_review_only_response_shows_priced_table(self):
        status, attrs = self.dashboard.snapshot(
            {
                **self.response,
                "ranked": [],
                "eligibility_review": [self.offer] * 6,
            }
        )
        self.assertEqual(len(attrs["review"]), 5)
        self.assertEqual(attrs["review"][0], self.offer)
        table = self.dashboard.card(2, status, attrs)
        self.assertIn("Eligibility not confirmed", table)
        self.assertIn("Top 5 of 6", table)
        self.assertIn("Conditional &lt;offer&gt;", table)
        self.assertIn("<td>2.98</td><td>61.73</td><td>2.57</td>", table)
        self.assertIn("<strong>62.14</strong>", table)
        self.assertNotIn("No offers ranked", table)
        summary = self.dashboard.card(3, status, attrs)
        self.assertIn("**Priced, eligibility needs review:** 6", summary)
        self.assertIn("**Not scored:** 0", summary)

    def test_mixed_results_stay_in_separate_tables(self):
        status, attrs = self.dashboard.snapshot(
            {
                **self.response,
                "ranked": [{**self.offer, "displayName": "Known terms", "rank": 1}],
                "eligibility_review": [self.offer],
            }
        )
        table = self.dashboard.card(2, status, attrs)
        known, review = table.split("**Eligibility not confirmed**")
        self.assertIn("Known terms", known)
        self.assertNotIn("Conditional &lt;offer&gt;", known)
        self.assertIn("Conditional &lt;offer&gt;", review)
        self.assertNotIn("Known terms", review)
        self.assertNotIn("Conditional", self.dashboard.card(2, "refresh_failed", attrs))

    def test_legacy_review_snapshot_preserves_net_without_inventing_breakdown(self):
        legacy = {
            key: value for key, value in self.offer.items() if key not in {"import_cost_aud", "supply_cost_aud", "feed_in_credit_aud"}
        }
        table = self.dashboard.card(
            2,
            self.response["computed_at"],
            {
                "ranked": [],
                "review": [legacy],
                "counts": {"review": 1},
            },
        )
        self.assertIn("Eligibility not confirmed", table)
        self.assertIn("<td>n/a</td><td>n/a</td><td>n/a</td><td><strong>62.14</strong></td>", table)
