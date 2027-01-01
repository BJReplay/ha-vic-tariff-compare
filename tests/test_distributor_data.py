"""Offline regression coverage for the distributor downloader."""

import importlib.util
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

MODULE = Path(__file__).resolve().parents[1] / "custom_components/vic_tariff_compare/distributor_data.py"
SPEC = importlib.util.spec_from_file_location("tariff_distributor_data_test", MODULE)
data = importlib.util.module_from_spec(SPEC)  # pyright: ignore[reportArgumentType]
SPEC.loader.exec_module(data)  # pyright: ignore[reportOptionalMemberAccess]


def document():
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {data.FIELD: name},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[144, -38], [145, -38], [145, -37], [144, -38]]],
                },
            }
            for name in sorted(data.NETWORKS)
        ],
    }


class InstallTests(unittest.TestCase):
    def test_accepts_polygon_and_multipolygon(self):
        payload = document()
        geom = payload["features"][0]["geometry"]
        geom.update(type="MultiPolygon", coordinates=[geom["coordinates"]])
        raw = json.dumps(payload).encode()
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "data" / "distributors.geojson"
            self.assertEqual(data.install(raw, 5, destination), 5)
            self.assertEqual(destination.read_bytes(), raw)

    def test_bad_download_preserves_existing_file(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "distributors.geojson"
            destination.write_bytes(b"last good download")
            for raw, count in [(b"not JSON", 5), (b'{"error":{"code":500}}', 5), (json.dumps(document()).encode(), 6)]:
                with self.subTest(raw=raw, count=count), self.assertRaises(ValueError):
                    data.install(raw, count, destination)
                self.assertEqual(destination.read_bytes(), b"last good download")
                self.assertEqual(list(Path(directory).iterdir()), [destination])

    def test_rejects_missing_distributor_despite_matching_count(self):
        payload = document()
        payload["features"][-1]["properties"] = payload["features"][0]["properties"]
        with self.assertRaisesRegex(ValueError, "missing"):
            data.validate(json.dumps(payload), 5)

    def test_rejects_wrong_projection_geometry_and_truncation(self):
        payload = document()
        payload["features"][0]["geometry"]["coordinates"][0][0] = [2_500_000, 2_500_000]
        with self.assertRaisesRegex(ValueError, "coordinates"):
            data.validate(json.dumps(payload), 5)
        payload = document()
        payload["properties"] = {"exceededTransferLimit": True}
        with self.assertRaisesRegex(ValueError, "complete"):
            data.validate(json.dumps(payload), 5)


class Content:
    def __init__(self, chunks):
        self.chunks = chunks

    async def iter_chunked(self, _size):
        for chunk in self.chunks:
            yield chunk


class Response:
    content_length = None
    status = 200

    def __init__(self, *chunks):
        self.content = Content(chunks)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass

    def raise_for_status(self):
        pass


class Session:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []

    def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        return next(self.responses)


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_requests_statewide_geometry_without_location(self):
        raw = json.dumps(document()).encode()
        session = Session(Response(b'{"count":5}'), Response(raw[:20], raw[20:]))
        self.assertEqual(await data.async_download(session), (raw, 5))
        self.assertEqual(
            session.requests[0][1]["params"],
            {
                "where": "1=1",
                "f": "json",
                "returnCountOnly": "true",
            },
        )
        self.assertEqual(
            session.requests[1][1]["params"],
            {
                "where": "1=1",
                "f": "geojson",
                "outFields": "ENERGY_DISTRIBUTOR",
                "returnGeometry": "true",
                "outSR": "4326",
            },
        )
        self.assertTrue(all(url == data.SOURCE and not opts["allow_redirects"] for url, opts in session.requests))

    async def test_invalid_count_stops_before_geometry(self):
        session = Session(Response(b'{"count":2001}'))
        with self.assertRaisesRegex(ValueError, "count"):
            await data.async_download(session)
        self.assertEqual(len(session.requests), 1)

    async def test_enforces_streaming_size_limit(self):
        session = Session(Response(b"123", b"456"))
        with self.assertRaisesRegex(ValueError, "size limit"):
            await data._download(session, {}, 5)

    async def test_does_not_follow_redirect(self):
        response = Response(b"")
        response.status = 302
        with self.assertRaisesRegex(ValueError, "HTTP status"):
            await data._download(Session(response), {}, 5)
