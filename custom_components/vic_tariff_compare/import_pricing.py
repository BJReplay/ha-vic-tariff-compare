"""Replay advertised electricity usage rates against Recorder hourly imports."""

import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

HOUR = 3600
LOCAL = ZoneInfo("Australia/Melbourne")
ZONES = {"LOCAL": LOCAL, "AEST": timezone(timedelta(hours=10))}
DAYS = dict(zip(("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"), range(7)))
CLOCK = re.compile(r"(\d\d):(\d\d)(?::(\d\d))?(Z|[+-]\d\d:\d\d)?")


class Unsupported(ValueError):
    """The available data cannot establish a defensible usage charge."""


def hourly_import(rows, unit, start, end):
    """Associate each delta with the UTC start of its ending Recorder row."""
    divisor = {"Wh": Decimal(1000), "kWh": Decimal(1)}.get(unit)
    if divisor is None:
        raise Unsupported("Recorder energy unit must be Wh or kWh")
    sums = {}
    duplicates = set()
    for row in rows:
        stamp, value = row.get("start"), row.get("sum")
        if type(stamp) not in (int, float) or not start - HOUR <= stamp < end or stamp % HOUR:
            continue
        stamp = int(stamp)
        if stamp in sums:
            duplicates.add(stamp)
        if type(value) in (int, float):
            amount = Decimal(str(value))
            sums[stamp] = amount if amount.is_finite() else None
        else:
            sums[stamp] = None
    for stamp in duplicates:
        sums[stamp] = None
    result = []
    for stamp, value in sorted(sums.items()):
        previous = sums.get(stamp - HOUR)
        if stamp >= start and value is not None and previous is not None and value >= previous:
            result.append((stamp, (value - previous) / divisor))
    return result


def _month_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d\d-\d\d", value):
        raise Unsupported("Invalid seasonal tariff date")
    try:
        month, day = map(int, value.split("-"))
        date(2000, month, day)
        return month, day
    except ValueError as err:
        raise Unsupported("Invalid seasonal tariff date") from err


def _rate(block):
    if not isinstance(block, dict):
        raise Unsupported("Missing usage rate block")
    rates = block.get("rates")
    if not isinstance(rates, list) or len(rates) != 1 or not isinstance(rates[0], dict):
        raise Unsupported("Stepped or missing usage rates")
    item = rates[0]
    if item.get("measureUnit", "KWH") != "KWH" or item.get("volume") is not None:
        raise Unsupported("Usage rate must be a single uncapped AUD/kWh price")
    price = item.get("unitPrice")
    if not isinstance(price, str) or not re.fullmatch(r"-?\d{1,10}(?:\.\d{1,12})?", price):
        raise Unsupported("Invalid CDR usage price")
    return Decimal(price) * Decimal("1.10")


def _clock(value, end=False):
    match = CLOCK.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise Unsupported("Unsupported time-of-use clock format")
    h, m, s, offset = match.groups()
    if end and (h, m, s) in (("24", "00", None), ("24", "00", "00"), ("23", "59", "59")):
        hour = 24
    elif int(h) < 24 and m == "00" and s in (None, "00"):
        hour = int(h)
    else:
        raise Unsupported("Time-of-use boundary does not align with hourly history")
    try:
        if offset and offset != "Z" and offset[-2:] != "00":
            raise Unsupported("Time-of-use UTC offset does not align with hourly history")
        tz = time.fromisoformat("00:00:00" + offset).tzinfo if offset else None
    except ValueError as err:
        raise Unsupported("Invalid time-of-use UTC offset") from err
    return hour, tz


def _windows(period, contract_zone):
    blocks = period.get("timeOfUseRates")
    if not isinstance(blocks, list) or not blocks:
        raise Unsupported("No time-of-use rates")
    result = []
    for block in blocks:
        price = _rate(block)
        windows = block.get("timeOfUse")
        if not isinstance(windows, list) or not windows:
            raise Unsupported("Missing time-of-use windows")
        for window in windows:
            if not isinstance(window, dict):
                raise Unsupported("Malformed time-of-use window")
            days = window.get("days")
            if not isinstance(days, list) or not days or any(not isinstance(x, str) or x not in DAYS for x in days):
                raise Unsupported("Unsupported day or public-holiday rule")
            start, start_tz = _clock(window.get("startTime"))
            end, end_tz = _clock(window.get("endTime"), end=True)
            if start_tz != end_tz or start == end:
                raise Unsupported("Ambiguous time-of-use window")
            zone = start_tz or ZONES.get(period.get("timeZone", contract_zone))
            if zone is None:
                raise Unsupported("Time-of-use timezone is unspecified or unsupported")
            result.append(({DAYS[d] for d in days}, start, end, zone, price))
    return result


def _periods(detail):
    contract = detail.get("electricityContract")
    if not isinstance(contract, dict):
        raise Unsupported("Missing electricity contract")
    model = contract.get("pricingModel")
    if model not in ("SINGLE_RATE", "TIME_OF_USE") or contract.get("controlledLoad"):
        raise Unsupported("Unsupported pricing model (for example dynamic, quota or controlled load)")
    periods = contract.get("tariffPeriod")
    if not isinstance(periods, list) or not periods:
        raise Unsupported("Missing tariff periods")
    result = []
    for row in periods:
        if not isinstance(row, dict):
            raise Unsupported("Malformed tariff period")
        if row.get("demandCharges") or row.get("rateBlockUType") == "demandCharges":
            raise Unsupported("Demand charges are not supported")
        start, end = _month_day(row.get("startDate")), _month_day(row.get("endDate"))
        kind = row.get("rateBlockUType")
        if kind == "singleRate" and not row.get("timeOfUseRates"):
            price = _rate(row.get("singleRate"))
        elif kind == "timeOfUseRates" and model == "TIME_OF_USE" and not row.get("singleRate"):
            price = _windows(row, contract.get("timeZone"))
        else:
            raise Unsupported("Inconsistent or unsupported tariff rate block")
        result.append((start, end, price))
    return result


def _in_season(day, start, end):
    return start <= day <= end if start <= end else day >= start or day <= end


def _hour_price(windows, instant):
    prices = set()
    for days, start, end, zone, price in windows:
        local = instant.astimezone(zone)
        day, hour = local.weekday(), local.hour
        if start < end:
            matches = day in days and start <= hour < end
        else:
            matches = (day in days and hour >= start) or ((day - 1) % 7 in days and hour < end)
        if matches:
            prices.add(price)
    if len(prices) != 1:
        raise Unsupported("Time-of-use schedule has an uncovered hour or conflicting rates")
    return next(iter(prices))


def import_cost(detail, intervals):
    """Return an unrounded GST-inclusive Decimal usage charge in AUD."""
    periods = _periods(detail)
    total = Decimal(0)
    for stamp, energy in intervals:
        instant = datetime.fromtimestamp(stamp, UTC)
        local = instant.astimezone(LOCAL)
        day = (local.month, local.day)
        prices = [price for start, end, price in periods if _in_season(day, start, end)]
        if len(prices) != 1:
            raise Unsupported("Tariff periods overlap or do not cover recorded usage")
        price = prices[0]
        total += energy * (price if isinstance(price, Decimal) else _hour_price(price, instant))
    return total


def rank_import(offers, intervals):
    """Rank known-eligible, current local offers; show conditional costs separately."""
    ranked, conditional, skipped = [], [], []
    for offer in offers:
        summary = offer["summary"]
        row = {field: summary.get(field) for field in ("planId", "displayName", "brand", "brandName")}
        status = offer["eligibility"]["status"]
        row["eligibility"] = offer["eligibility"]
        try:
            if offer["stale"]:
                raise Unsupported("Cached offer is stale")
            if offer["geography"] != "match":
                raise Unsupported("Supply location match is not confirmed")
            if status == "not_eligible":
                raise Unsupported("Known eligibility requirement not met")
            if not isinstance(offer.get("detail"), dict):
                raise Unsupported("No current plan detail")
            total = import_cost(offer["detail"], intervals)
            bucket = ranked if status in ("known_checks_met", "no_restrictions_reported") else conditional
            bucket.append((total, row))
        except (Unsupported, InvalidOperation) as err:
            skipped.append({**row, "reason": str(err) or "Invalid usage price"})

    def results(bucket, assign_rank):
        bucket.sort(key=lambda item: (item[0], str(item[1]["planId"])))
        return [
            {
                **row,
                "import_cost_aud": str(cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                **({"rank": index} if assign_rank else {}),
            }
            for index, (cost, row) in enumerate(bucket, 1)
        ]

    return {"ranked": results(ranked, True), "eligibility_review": results(conditional, False), "not_scored": skipped}
