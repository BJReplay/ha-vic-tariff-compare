"""Replay import, daily supply and residential feed-in credits."""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import re

from .import_pricing import HOUR, LOCAL, Unsupported, _hour_price, _in_season, _month_day, _rate, _windows, import_cost

ZERO = Decimal(0)
GST = Decimal('1.10')


def billing_midnight(day):
    return int(datetime.combine(day, time.min, LOCAL).timestamp())


def complete_days(imported, exported, start, end):
    """Return common full Melbourne days, including 23/25-hour DST days.

    Only an explicit no-export configuration passes exported=None.
    """
    imports = dict(imported)
    exports = None if exported is None else dict(exported)
    day = datetime.fromtimestamp(start, LOCAL).date()
    groups = []
    candidates = 0
    while True:
        following = day + timedelta(days=1)
        first, stop = billing_midnight(day), billing_midnight(following)
        if stop > end:
            break
        if first >= start:
            candidates += 1
            hours = range(first, stop, HOUR)
            if all(h in imports and (exports is None or h in exports) for h in hours):
                groups.append((day, [(h, imports[h], ZERO if exports is None else exports[h]) for h in hours]))
        day = following
    return groups, candidates


def supply_cost(detail, days):
    rates = []
    for row in detail['electricityContract']['tariffPeriod']:
        if row.get('dailySupplyChargeType', 'SINGLE') != 'SINGLE' or row.get('bandedDailySupplyCharges'):
            raise Unsupported('Banded or unsupported supply charge')
        value = row.get('dailySupplyCharge')
        if not isinstance(value, str) or not re.fullmatch(r'\d{1,10}(?:\.\d{1,12})?', value):
            raise Unsupported('Missing or invalid daily supply charge')
        rates.append((_month_day(row.get('startDate')), _month_day(row.get('endDate')), Decimal(value) * GST))
    total = ZERO
    for day in days:
        matches = [value for first, last, value in rates if _in_season((day.month, day.day), first, last)]
        if len(matches) != 1:
            raise Unsupported('Supply tariff dates overlap or do not cover a billing day')
        total += matches[0]
    return total


def _date(value, fallback):
    if value is None:
        return fallback
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise Unsupported('Invalid feed-in tariff date')
    try:
        return date.fromisoformat(value)
    except ValueError as err:
        raise Unsupported('Invalid feed-in tariff date') from err


def feed_in_credit(detail, exported, as_of):
    if not any(kwh for _, kwh in exported):
        return ZERO
    contract = detail['electricityContract']
    tariffs = contract.get('solarFeedInTariff')
    if not isinstance(tariffs, list) or not tariffs:
        raise Unsupported('No published feed-in rate for recorded export')
    active = []
    for item in tariffs:
        if not isinstance(item, dict):
            raise Unsupported('Malformed feed-in tariff')
        first = _date(item.get('startDate'), date.min)
        last = _date(item.get('endDate'), date.max)
        if last < first:
            raise Unsupported('Invalid feed-in tariff date range')
        if first <= as_of <= last:
            active.append(item)
    if len(active) != 1 or active[0].get('payerType') != 'RETAILER' or active[0].get('scheme') != 'CURRENT':
        raise Unsupported('No unique current standard retailer feed-in tariff')
    item = active[0]
    kind = item.get('tariffUType')
    if kind == 'singleTariff' and not item.get('timeVaryingTariffs'):
        return sum((kwh for _, kwh in exported), ZERO) * (_rate(item.get('singleTariff')) / GST)
    blocks = item.get('timeVaryingTariffs')
    if kind != 'timeVaryingTariffs' or item.get('singleTariff') or not isinstance(blocks, list) or not blocks:
        raise Unsupported('Unsupported feed-in rate structure')
    converted = []
    for block in blocks:
        windows = block.get('timeVariations') if isinstance(block, dict) else None
        if not isinstance(windows, list) or not windows or not all(isinstance(w, dict) for w in windows):
            raise Unsupported('Malformed feed-in time windows')
        schedule = [
            {'startTime': '00:00', 'endTime': '24:00', **window}
            for window in windows
        ]
        converted.append({'rates': block.get('rates'), 'timeOfUse': schedule})
    prices = _windows({'timeOfUseRates': converted}, contract.get('timeZone'))
    return sum((kwh * (_hour_price(prices, datetime.fromtimestamp(h, timezone.utc)) / GST)
                for h, kwh in exported if kwh), ZERO)


def _money(amount):
    return str(amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def rank_net(offers, groups, as_of):
    days = [day for day, _ in groups]
    imports = [(h, imp) for _, hours in groups for h, imp, _ in hours]
    exports = [(h, exp) for _, hours in groups for h, _, exp in hours]
    if not days:
        raise Unsupported('No complete Melbourne billing days with the required Recorder history')
    ranked, review, skipped = [], [], []
    for offer in offers:
        summary = offer['summary']
        row = {field: summary.get(field) for field in ('planId', 'displayName', 'brand', 'brandName')}
        row['eligibility'] = offer['eligibility']
        status = row['eligibility']['status']
        try:
            if offer['stale']:
                raise Unsupported('Cached offer is stale')
            if offer['geography'] != 'match':
                raise Unsupported('Supply location match is not confirmed')
            if status == 'not_eligible':
                raise Unsupported('Known eligibility requirement not met')
            detail = offer.get('detail')
            if not isinstance(detail, dict):
                raise Unsupported('No current plan detail')
            # Exclude unknown structured zone values before existing TOU resolver sees them.
            contract = detail.get('electricityContract')
            if isinstance(contract, dict):
                periods = contract.get('tariffPeriod')
                for part in [contract, *(periods if isinstance(periods, list) else [])]:
                    if isinstance(part, dict) and part.get('timeZone') not in (None, 'LOCAL', 'AEST'):
                        raise Unsupported('Unsupported tariff timezone')
            usage = import_cost(detail, imports)
            supply = supply_cost(detail, days)
            credit = feed_in_credit(detail, exports, as_of)
            net = usage + supply - credit
        except Unsupported as err:
            skipped.append({**row, 'reason': str(err)})
            continue
        row.update(import_cost_aud=_money(usage), supply_cost_aud=_money(supply),
                   feed_in_credit_aud=_money(credit), net_cost_aud=_money(net))
        (ranked if status in ('known_checks_met', 'no_restrictions_reported') else review).append((net, row))

    def ordered(items, assign_rank):
        items.sort(key=lambda item: (item[0], str(item[1]['planId'])))
        return [{**row, **({'rank': rank} if assign_rank else {})}
                for rank, (_, row) in enumerate(items, 1)]

    return {'ranked': ordered(ranked, True), 'eligibility_review': ordered(review, False), 'not_scored': skipped}
