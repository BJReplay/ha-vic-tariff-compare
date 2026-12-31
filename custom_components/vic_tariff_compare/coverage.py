"""Recorder-independent coverage checks."""
from calendar import monthrange
from datetime import timedelta
from math import isfinite

HOUR = 3600

def window(now):
    """Return an exclusive UTC end and start at most 12 calendar months earlier."""
    end = now.replace(minute=0, second=0, microsecond=0)
    year = end.year - 1
    start = end.replace(year=year, day=min(end.day, monthrange(year, end.month)[1]))
    return start, end

def _values(rows, key):
    return {row["start"]: row[key] for row in rows
            if isinstance(row.get("start"), (int, float))
            and isinstance(row.get(key), (int, float)) and isfinite(row[key])}

def usable_hours(rows, kind, start, end):
    """Return valid bucket starts; never bridge a missing cumulative sample."""
    values = _values(rows, "sum" if kind == "energy" else "mean")
    return {ts for ts, val in values.items()
            if start <= ts < end and (kind == "power" or
                (ts - HOUR in values and val >= values[ts - HOUR]))}

def joint_coverage(hour_sets):
    """Return first bucket, exclusive end, and missing hourly buckets."""
    common = set.intersection(*hour_sets) if hour_sets else set()
    if not common:
        return None
    first, last = min(common), max(common)
    return first, last + HOUR, int((last - first) // HOUR) + 1 - len(common)
