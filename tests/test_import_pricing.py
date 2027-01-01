"""Offline tests for import tariff replay and ranking."""
import importlib.util
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

spec = importlib.util.spec_from_file_location('import_pricing', Path(__file__).resolve().parents[1] / 'custom_components/vic_tariff_compare/import_pricing.py')
pricing = importlib.util.module_from_spec(spec) # pyright: ignore[reportArgumentType]
spec.loader.exec_module(pricing) # pyright: ignore[reportOptionalMemberAccess]


def stamp(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def flat(price='0.25'):
    return {'electricityContract': {'pricingModel': 'SINGLE_RATE', 'tariffPeriod': [
        {'startDate': '01-01', 'endDate': '12-31', 'rateBlockUType': 'singleRate',
         'singleRate': {'rates': [{'unitPrice': price}]}},
    ]}}


def tou(zone='LOCAL', middle='11:00'):
    days = list(pricing.DAYS)
    def block(price, start, stop):
        return {'rates': [{'unitPrice': price}], 'timeOfUse': [{'days': days, 'startTime': start, 'endTime': stop}]}
    return {'electricityContract': {'pricingModel': 'TIME_OF_USE', 'timeZone': zone, 'tariffPeriod': [
        {'startDate': '01-01', 'endDate': '12-31', 'rateBlockUType': 'timeOfUseRates',
         'timeOfUseRates': [block('0.30', '00:00', middle), block('0', middle, '14:00'), block('0.30', '14:00', '23:59:59')]},
    ]}}


def offer(key, detail, status='no_restrictions_reported', stale=False, geography='match'):
    return {'summary': {'planId': key}, 'detail': detail, 'eligibility': {'status': status}, 'stale': stale, 'geography': geography}


class ImportPricingTests(unittest.TestCase):
    def test_recorder_wh_gap_and_decrease(self):
        rows = [{'start': h * 3600, 'sum': kwh} for h, kwh in [(0, 100), (1, 1100), (3, 5000), (4, 4900), (5, 5400)]]
        self.assertEqual(pricing.hourly_import(rows, 'Wh', 3600, 21600), [(3600, Decimal(1)), (18000, Decimal('0.5'))])

    def test_duplicate_and_nonfinite_samples_are_not_bridged(self):
        rows = [{'start': h * 3600, 'sum': value} for h, value in [(0, 1), (1, 2), (1, 2), (2, 3), (3, float('nan')), (4, 10), (5, 11)]]
        self.assertEqual(pricing.hourly_import(rows, 'kWh', 3600, 21600), [(18000, Decimal(1))])

    def test_flat_ignores_supply_and_adds_gst(self):
        detail = flat()
        detail['electricityContract']['tariffPeriod'][0]['dailySupplyCharge'] = '10.00'
        self.assertEqual(pricing.import_cost(detail, [(0, Decimal(4))]), Decimal('1.10'))

    def test_free_window_local_vs_aest(self):
        intervals = [(stamp('2026-01-05T00:00:00'), Decimal(2))]
        self.assertEqual(pricing.import_cost(tou(), intervals), Decimal(0))
        self.assertEqual(pricing.import_cost(tou('AEST'), intervals), Decimal('0.66'))

    def test_repeated_dst_hour_is_priced_twice(self):
        intervals = [(stamp(t), Decimal(1)) for t in ('2026-04-04T15:00', '2026-04-04T16:00')]
        self.assertEqual(pricing.import_cost(tou(), intervals), Decimal('0.66'))

    def test_subhour_boundary_is_not_prorated(self):
        with self.assertRaisesRegex(pricing.Unsupported, 'align'):
            pricing.import_cost(tou(middle='11:30'), [(0, Decimal(1))])

    def test_overnight_uses_start_day_and_explicit_offset(self):
        detail = tou()
        detail['electricityContract']['tariffPeriod'][0]['timeOfUseRates'] = [
            {'rates': [{'unitPrice': '0.10'}], 'timeOfUse': [
                {'days': ['FRI'], 'startTime': '22:00+10:00', 'endTime': '02:00+10:00'},
            ]},
        ]
        self.assertEqual(pricing.import_cost(detail, [(stamp('2026-01-09T15:00'), Decimal(1))]), Decimal('0.11'))
        with self.assertRaisesRegex(pricing.Unsupported, 'uncovered'):
            pricing.import_cost(detail, [(stamp('2026-01-10T15:00'), Decimal(1))])

    def test_wrapping_seasons_and_conflicting_periods(self):
        detail = flat()
        hot = detail['electricityContract']['tariffPeriod'][0]
        hot.update(startDate='11-01', endDate='03-31')
        cold = {**hot, 'startDate': '04-01', 'endDate': '10-31', 'singleRate': {'rates': [{'unitPrice': '0.10'}]}}
        detail['electricityContract']['tariffPeriod'].append(cold)
        self.assertEqual(pricing.import_cost(detail, [(stamp('2026-01-01'), Decimal(1)), (stamp('2026-06-01'), Decimal(1))]), Decimal('0.385'))
        cold['startDate'] = '03-31'
        with self.assertRaisesRegex(pricing.Unsupported, 'overlap'):
            pricing.import_cost(detail, [(stamp('2026-03-31'), Decimal(1))])

    def test_price_ranking_and_exclusions(self):
        offers = [offer('a', flat('0.224')), offer('b', flat('0.223')), offer('c', flat('0.10'), 'needs_review'),
                  offer('d', flat(), stale=True), offer('e', flat(), 'not_eligible'), offer('f', None),
                  offer('g', flat(), geography='review')]
        result = pricing.rank_import(offers, [(0, Decimal(1))])
        self.assertEqual([x['planId'] for x in result['ranked']], ['b', 'a'])
        self.assertEqual([x['import_cost_aud'] for x in result['ranked']], ['0.25', '0.25'])
        self.assertEqual(result['eligibility_review'][0]['planId'], 'c')
        self.assertEqual({x['planId'] for x in result['not_scored']}, {'d', 'e', 'f', 'g'})

    def test_extra_demand_is_not_silently_dropped(self):
        detail = flat()
        detail['electricityContract']['tariffPeriod'][0]['demandCharges'] = [{'amount': '10'}]
        with self.assertRaisesRegex(pricing.Unsupported, 'Demand'):
            pricing.import_cost(detail, [(0, Decimal(1))])
