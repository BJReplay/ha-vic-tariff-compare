"""Offline tests for net cost and complete billing day selection."""

import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal as D
from importlib import import_module
from pathlib import Path
from types import ModuleType

NAME = "_test_vic_tariff_net"
package = ModuleType(NAME)
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/vic_tariff_compare")]
sys.modules[NAME] = package
net = import_module(f"{NAME}.net_pricing")


def fit(rate):
    return {"scheme": "CURRENT", "payerType": "RETAILER", "tariffUType": "singleTariff", "singleTariff": {"rates": [{"unitPrice": rate}]}}


def offer(key, usage="0.25", supply="1.00", credit="0.05"):
    return {
        "summary": {"planId": key},
        "geography": "match",
        "stale": False,
        "eligibility": {"status": "known_checks_met"},
        "detail": {
            "electricityContract": {
                "pricingModel": "SINGLE_RATE",
                "tariffPeriod": [
                    {
                        "startDate": "01-01",
                        "endDate": "12-31",
                        "rateBlockUType": "singleRate",
                        "dailySupplyCharge": supply,
                        "singleRate": {"rates": [{"unitPrice": usage}]},
                    }
                ],
                "solarFeedInTariff": [fit(credit)],
            }
        },
    }


class NetPricingTests(unittest.TestCase):
    day = date(2026, 1, 2)

    def test_dst_days_require_23_or_25_hours(self):
        for day, count in ((date(2026, 4, 5), 25), (date(2026, 10, 4), 23)):
            first, end = net.billing_midnight(day), net.billing_midnight(day + timedelta(days=1))
            rows = [(h, D(0)) for h in range(first, end, 3600)]
            groups, candidates = net.complete_days(rows, rows, first, end)
            self.assertEqual(candidates, 1)
            self.assertEqual(len(groups[0][1]), count)
            self.assertEqual(net.complete_days(rows, rows[:-1], first, end), ([], 1))
            self.assertEqual(net.complete_days(rows, [], first, end), ([], 1))
            self.assertEqual(net.complete_days(rows, None, first, end)[1], 1)

    def test_partial_edges_and_internal_missing_day(self):
        first = net.billing_midnight(self.day)
        end = first + 4 * 86400
        rows = [(h, D(1)) for h in range(first, end, 3600) if h != first + 2 * 86400]
        groups, candidates = net.complete_days(rows, None, first + 3600, end - 3600)
        self.assertEqual(candidates, 2)
        self.assertEqual([day for day, _ in groups], [self.day + timedelta(days=1)])

    def test_feed_in_and_supply_can_change_winner(self):
        stamp = net.billing_midnight(self.day)
        rows = [(self.day, [(stamp, D(4), D(10))])]
        ranked = net.rank_net([offer("cheap-usage", "0.10", "2.00", "0.05"), offer("cheap-net")], rows, self.day)["ranked"]
        self.assertEqual([row["planId"] for row in ranked], ["cheap-net", "cheap-usage"])
        self.assertEqual(
            [ranked[0][key] for key in ("import_cost_aud", "supply_cost_aud", "feed_in_credit_aud", "net_cost_aud")],
            ["1.10", "1.10", "0.50", "1.70"],
        )

    def test_missing_fit_is_not_assumed_zero_when_exported(self):
        row = offer("missing")
        row["detail"]["electricityContract"].pop("solarFeedInTariff")
        stamp = net.billing_midnight(self.day)
        self.assertEqual(net.rank_net([row], [(self.day, [(stamp, D(1), D(0))])], self.day)["ranked"][0]["feed_in_credit_aud"], "0.00")
        self.assertIn("No published", net.rank_net([row], [(self.day, [(stamp, D(1), D(1))])], self.day)["not_scored"][0]["reason"])

    def test_banded_supply_and_ambiguous_fit_not_scored(self):
        banded, ambiguous = offer("band"), offer("multi")
        banded["detail"]["electricityContract"]["tariffPeriod"][0]["dailySupplyChargeType"] = "BAND"
        ambiguous["detail"]["electricityContract"]["solarFeedInTariff"].append(fit("0.10"))
        stamp = net.billing_midnight(self.day)
        result = net.rank_net([banded, ambiguous], [(self.day, [(stamp, D(1), D(1))])], self.day)
        self.assertFalse(result["ranked"])
        self.assertEqual(len(result["not_scored"]), 2)

    def test_current_fit_selected_then_replayed(self):
        item = offer("dated")["detail"]
        item["electricityContract"]["solarFeedInTariff"][0]["startDate"] = "2026-01-01"
        old = {**fit("0.20"), "endDate": "2025-12-31"}
        item["electricityContract"]["solarFeedInTariff"].append(old)
        self.assertEqual(net.feed_in_credit(item, [(net.billing_midnight(date(2025, 12, 30)), D(2))], self.day), D("0.10"))

    def test_tou_fit_defaults_to_full_day_and_no_gst(self):
        item = offer("tou")["detail"]
        contract = item["electricityContract"]
        contract["timeZone"] = "LOCAL"
        tariff = fit("0.1")
        tariff.pop("singleTariff")
        tariff.update(
            tariffUType="timeVaryingTariffs",
            timeVaryingTariffs=[
                {
                    "rates": [{"unitPrice": "0.10"}],
                    "timeVariations": [{"days": ["FRI"]}],
                }
            ],
        )
        contract["solarFeedInTariff"] = [tariff]
        self.assertEqual(net.feed_in_credit(item, [(net.billing_midnight(self.day), D(4))], self.day), D("0.40"))
        tariff["timeVaryingTariffs"][0]["timeVariations"][0]["startTime"] = "00:30"
        with self.assertRaisesRegex(net.Unsupported, "align"):
            net.feed_in_credit(item, [(net.billing_midnight(self.day), D(4))], self.day)
