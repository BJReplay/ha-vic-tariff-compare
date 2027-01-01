"""Download and validate the statewide electricity distributor boundary layer."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from aiohttp import ClientTimeout  # pyright: ignore[reportMissingImports]

SOURCE = "https://spatial.planning.vic.gov.au/gis/rest/services/electricity_infrastructure/MapServer/9/query"
FIELD = "ENERGY_DISTRIBUTOR"
NETWORKS = {"AUSNET", "CITIPOWER", "JEMENA", "POWERCOR", "UNITED ENERGY"}
MAX_BYTES = 32 * 1024 * 1024
MAX_FEATURES = 2000


def _valid_ring(ring):
    return (
        isinstance(ring, list)
        and len(ring) >= 4
        and ring[0] == ring[-1]
        and all(
            isinstance(point, list)
            and len(point) == 2
            and all(type(value) in (int, float) for value in point)
            and -180 <= point[0] <= 180
            and -90 <= point[1] <= 90
            and all(math.isfinite(value) for value in point)
            for point in ring
        )
    )


def validate(raw, expected_count):
    """Reject incomplete, malformed or unexpected responses before writing."""
    document = json.loads(raw)
    if (
        not isinstance(document, dict)
        or document.get("type") != "FeatureCollection"
        or (
            document.get("crs") is not None
            or document.get("error")
            or document.get("exceededTransferLimit")
            or (isinstance(document.get("properties"), dict) and document["properties"].get("exceededTransferLimit"))
        )
    ):
        raise ValueError("Expected a complete WGS84 GeoJSON FeatureCollection")
    features = document.get("features")
    if not isinstance(features, list) or len(features) != expected_count:
        raise ValueError("Distributor feature count does not match the source")
    names = set()
    for item in features:
        if not isinstance(item, dict) or item.get("type") != "Feature":
            raise ValueError("Invalid distributor feature")
        properties, geometry = item.get("properties"), item.get("geometry")
        if not isinstance(properties, dict) or not isinstance(geometry, dict):
            raise TypeError("Missing distributor name or geometry")
        name = properties.get(FIELD)
        if not isinstance(name, str) or name not in NETWORKS:
            raise ValueError("Unexpected distributor name")
        names.add(name)
        coordinates = geometry.get("coordinates")
        if geometry.get("type") == "Polygon":
            polygons = [coordinates]
        elif geometry.get("type") == "MultiPolygon":
            polygons = coordinates
        else:
            raise ValueError("Expected distributor polygon geometry")
        if (
            not isinstance(polygons, list)
            or not polygons
            or not all(isinstance(polygon, list) and polygon and all(_valid_ring(ring) for ring in polygon) for polygon in polygons)
        ):
            raise ValueError("Invalid distributor polygon coordinates")
    if names != NETWORKS:
        raise ValueError("Distributor layer is missing one or more Victorian networks")
    return len(features)


async def _download(session, params, limit):
    async with session.get(
        SOURCE,
        params={"where": "1=1", **params},
        timeout=ClientTimeout(total=45),
        allow_redirects=False,
    ) as response:
        response.raise_for_status()
        if response.status != 200:
            raise ValueError("Unexpected distributor download HTTP status")
        if response.content_length is not None and response.content_length > limit:
            raise ValueError("Distributor download exceeds the size limit")
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            if len(data) + len(chunk) > limit:
                raise ValueError("Distributor download exceeds the size limit")
            data.extend(chunk)
        return data


async def async_download(session):
    """Fetch a statewide count and GeoJSON without sending home coordinates."""
    result = json.loads(await _download(session, {"f": "json", "returnCountOnly": "true"}, 65536))
    count = result.get("count") if isinstance(result, dict) and not result.get("error") else None
    if type(count) is not int or not len(NETWORKS) <= count <= MAX_FEATURES:
        raise ValueError("Unexpected distributor feature count")
    raw = await _download(
        session,
        {
            "f": "geojson",
            "outFields": FIELD,
            "returnGeometry": "true",
            "outSR": "4326",
        },
        MAX_BYTES,
    )
    return raw, count


def install(raw, count, path: Path):
    """Validate and atomically replace the file, preserving it on failure."""
    size = validate(raw, count)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".distributors-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return size
