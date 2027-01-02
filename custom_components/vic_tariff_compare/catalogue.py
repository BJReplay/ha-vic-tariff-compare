"""Public plan catalogue and persistent snapshot builders."""

import asyncio
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

import aiohttp  # pyright: ignore[reportMissingImports]

from .eligibility import assess, location_match

REGISTER = "https://api.cdr.gov.au/cdr-register/v1/energy/data-holders/brands/summary"
HOST = "cdr.energymadeeasy.gov.au"
AER = f"https://{HOST}"
PLANS = "/cds-au/v1/energy/plans"
SEED = [
    "1st-energy",
    "agl",
    "alinta",
    "amber",
    "ampol",
    "blue-nrg",
    "covau",
    "diamond",
    "dodo",
    "energy-locals",
    "energy-locals-urban",
    "energyaustralia",
    "engie",
    "flipped",
    "flow-power",
    "globird",
    "kogan",
    "lumo",
    "momentum",
    "nectr",
    "next-business",
    "origin",
    "ovo-energy",
    "powershop",
    "radian",
    "real-utilities",
    "red-energy",
    "sumo-power",
    "tango",
]
DETAIL_TTL = 7 * 86400


class FeedError(Exception):
    """Upstream feed could not be read completely."""


def _base(url):
    p = urlsplit(url)
    slug = p.path.strip("/")
    if p.scheme != "https" or p.netloc != HOST or p.query or p.fragment or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise FeedError("Unsupported product base URI")
    return f"{AER}/{slug}"


def retry_after(value):
    try:
        return min(120, max(1, int(value)))
    except (TypeError, ValueError):
        try:
            return min(120, max(1, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return 5


class Client:
    def __init__(self, session):
        self.session = session
        self.gate = asyncio.Semaphore(4)
        self.paused = {}

    async def _get(self, url, version):
        host = urlsplit(url).hostname
        for attempt in range(2):
            async with self.gate:
                loop = asyncio.get_running_loop()
                while (wait := self.paused.get(host, 0) - loop.time()) > 0:
                    await asyncio.sleep(wait)
                delay = 0
                try:
                    async with self.session.get(
                        url,
                        headers={"Accept": "application/json", "x-v": str(version)},
                        timeout=aiohttp.ClientTimeout(total=25),
                        allow_redirects=False,
                    ) as response:
                        if response.status == 200:
                            data = await response.json()
                            if isinstance(data, dict):
                                return data
                            raise FeedError("Invalid JSON response")
                        if response.status == 429:
                            delay = retry_after(response.headers.get("Retry-After"))
                            self.paused[host] = max(self.paused.get(host, 0), loop.time() + delay)
                        elif 500 <= response.status <= 599:
                            delay = 2
                        if not delay or attempt:
                            raise FeedError(f"HTTP {response.status}")
                except (TimeoutError, aiohttp.ClientConnectionError) as exc:
                    if attempt:
                        raise FeedError("Connection failure") from exc
                    delay = 2
                except (aiohttp.ClientError, ValueError) as exc:
                    raise FeedError("Invalid CDR response") from exc
            await asyncio.sleep(delay)
        raise FeedError("Request failed")

    async def discover(self):
        """Discover product routes and note Register brands without usable URIs."""
        bases = {f"{AER}/{slug}" for slug in SEED}
        warnings = []
        try:
            rows = (await self._get(REGISTER, 2)).get("data")
            if not isinstance(rows, list) or not rows:
                raise FeedError("No Register data")
        except FeedError as exc:
            return bases, [f"Register unavailable; using starter and cached routes: {exc}"]
        for row in rows:
            try:
                if not isinstance(row, dict) or not isinstance(row.get("productBaseUri"), str):
                    raise FeedError("No product URI")
                bases.add(_base(row["productBaseUri"]))
            except (FeedError, ValueError) as exc:
                name = row.get("brandName") if isinstance(row, dict) else None
                warnings.append(f"{name or 'Unnamed Register brand'}: {exc}")
        return bases, warnings

    async def list_plans(self, base):
        """Fetch all current plan summaries from one product feed."""
        endpoint = _base(base) + PLANS
        query = {"fuelType": "ALL", "effective": "CURRENT", "page-size": "1000"}
        url = endpoint + "?" + urlencode(query)
        path = urlsplit(endpoint).path
        seen = set()
        plans = {}
        for number in range(1, 101):
            p = urlsplit(url)
            if (p.scheme, p.netloc, p.path, p.fragment) != ("https", HOST, path, "") or url in seen:
                raise FeedError("Invalid or repetitive pagination link")
            seen.add(url)
            payload = await self._get(url, 1)
            data = payload.get("data")
            rows = data.get("plans") if isinstance(data, dict) else None
            if not isinstance(rows, list) or any(
                not isinstance(r, dict) or not isinstance(r.get("planId"), str) or not r["planId"] for r in rows
            ):
                raise FeedError("Malformed or missing plan list")
            plans.update({r["planId"]: r for r in rows})
            links, meta = payload.get("links"), payload.get("meta")
            nxt = links.get("next") if isinstance(links, dict) else None
            total = meta.get("totalPages") if isinstance(meta, dict) else None
            if nxt is None or nxt == "":
                if isinstance(total, int) and number < total:
                    raise FeedError("Missing next-page link")
                return list(plans.values())
            if not isinstance(nxt, str) or any(ord(ch) < 32 for ch in nxt):
                raise FeedError("Invalid next-page link")
            try:
                dest = urlsplit(urljoin(url, nxt))
            except ValueError as exc:
                raise FeedError("Invalid next-page link") from exc
            # AER sometimes links using just the page number. Retain the query.
            merged = {**query, **{k: v[-1] for k, v in parse_qs(dest.query).items()}}
            url = dest._replace(query=urlencode(merged)).geturl()
        raise FeedError("Too many catalogue pages")

    async def detail(self, base, plan_id):
        """Fetch and validate the Generic Plan Detail for a plan ID."""
        if plan_id in (".", "..") or any(ch in plan_id for ch in ("/", "\\")):
            raise FeedError("Invalid plan ID")
        url = _base(base) + PLANS + "/" + quote(plan_id, safe="")
        result = (await self._get(url, 3)).get("data")
        if not isinstance(result, dict) or result.get("planId") != plan_id:
            raise FeedError("Detail missing or plan ID mismatch")
        return result


async def refresh(client, config, old=None):
    location = [config["postcode"], config["distributor"], config.get("customer_type", "RESIDENTIAL")]
    old = old if old and old.get("location") == location else {}
    feeds, details, offers = {}, {}, []
    now = datetime.now(UTC)
    stamp = now.timestamp()
    previous = old.get("feeds", {})
    bases, warnings = await client.discover()
    issues = []
    if warnings:
        bases |= set(previous)

    async def listing(base):
        try:
            rows = await client.list_plans(base)
            return base, {"rows": rows, "at": stamp}, False
        except FeedError as exc:
            issues.append(f"{base}: {exc}")
            return base, previous.get(base), True

    candidates = {}
    for base, feed, stale in await asyncio.gather(*(listing(b) for b in sorted(bases))):
        if feed is None:
            continue
        feeds[base] = feed
        for row in feed["rows"]:
            geo = location_match(row, *location[:2], now=now, customer_type=location[2])
            if not stale and geo == "excluded":
                continue
            if geo == "excluded":
                continue
            key = row["planId"]
            rank = (not stale, str(row.get("lastUpdated") or ""))
            if key not in candidates or rank > candidates[key][0]:
                candidates[key] = rank, base, row, geo, stale

    async def load(key, candidate):
        _, base, summary, geo, stale = candidate
        prior = old.get("details", {}).get(key, {})
        version = summary.get("lastUpdated")
        same = bool(version and version == prior.get("version") and base == prior.get("base"))
        if same and prior.get("detail") is not None and stamp - prior.get("at", 0) < DETAIL_TTL and not prior.get("error"):
            item = prior
        elif stale:
            item = prior if same else {"detail": None}
        else:
            try:
                item = {"detail": await client.detail(base, key), "at": stamp, "base": base, "version": version}
            except FeedError as exc:
                item = {**(prior if same else {"detail": None}), "error": str(exc)}
                stale = True
                issues.append(f"Plan {key}: {exc}")
        if item.get("detail"):
            checked = location_match(
                {**summary, **item["detail"]},
                *location[:2],
                now=now,
                customer_type=location[2],
            ) # pyright: ignore[reportGeneralTypeIssues]
            geo = "excluded" if checked == "excluded" else "review" if "review" in (checked, geo) else "match"
        return key, item, {"summary": summary, "geography": geo, "stale": stale}

    keys = list(candidates)
    for start in range(0, len(keys), 16):
        for key, item, offer in await asyncio.gather(*(load(key, candidates[key]) for key in keys[start : start + 16])):
            details[key] = item
            if offer["geography"] != "excluded":
                offers.append(offer)
    offers.sort(key=lambda x: tuple(str(x["summary"].get(k) or "").casefold() for k in ("brandName", "displayName", "planId")))
    return {
        "location": location,
        "last_attempt": now.isoformat(),
        "feeds": feeds,
        "details": details,
        "offers": offers,
        "issues": sorted(set(issues)),
        "warnings": sorted(set(warnings)),
    }


def public_offer(snapshot, row, profile, include_detail=False):
    summary = row["summary"]
    detail = snapshot["details"].get(summary["planId"], {}).get("detail")
    result = {**row, "eligibility": assess(summary, detail, profile, row["geography"], row["stale"])}
    if include_detail:
        result["detail"] = detail
    return result
