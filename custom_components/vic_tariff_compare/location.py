"""Offline lookup against optional WGS84 GeoJSON data files."""
import json
from functools import lru_cache
from pathlib import Path

@lru_cache(maxsize=2)
def _features(name):
    path = Path(__file__).with_name("data") / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))["features"]
    except (OSError, ValueError, KeyError, TypeError):
        return []

def _ring(point, ring):
    """Return 0 outside, 1 inside, 2 on a boundary."""
    x, y = point
    inside = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        ax, ay = a[:2]
        bx, by = b[:2]
        cross = (x - ax) * (by - ay) - (y - ay) * (bx - ax)
        if (abs(cross) <= 1e-12 and min(ax, bx) <= x <= max(ax, bx)
                and min(ay, by) <= y <= max(ay, by)):
            return 2
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return int(inside)

def _lookup(name, field, point):
    matches = set()
    for item in _features(name):
        try:
            geometry = item["geometry"]
            kind = geometry["type"]
            if kind not in {"Polygon", "MultiPolygon"}:
                continue
            coords = geometry["coordinates"]
            for shell, *holes in [coords] if kind == "Polygon" else coords:
                outside = _ring(point, shell)
                if outside == 0:
                    continue
                hole_states = [_ring(point, hole) for hole in holes]
                if outside == 2 or 2 in hole_states:
                    return None
                if 1 not in hole_states:
                    value = item["properties"].get(field)
                    if value is not None:
                        matches.add(str(value).strip())
        except (TypeError, ValueError, KeyError, IndexError):
            continue
    return next(iter(matches)) if len(matches) == 1 else None

def suggest_location(latitude, longitude):
    point = (longitude, latitude)
    return (
        _lookup("postcodes.geojson", "POSTCODE", point),
        _lookup("distributors.geojson", "ENERGY_DISTRIBUTOR", point),
    )
