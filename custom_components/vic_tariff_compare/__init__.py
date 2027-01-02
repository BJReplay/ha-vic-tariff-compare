"""Run the Victorian Tariff Compare catalogue outside the config flow."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import voluptuous as vol  # pyright: ignore[reportMissingImports]
from homeassistant.core import SupportsResponse  # pyright: ignore[reportMissingImports]
from homeassistant.exceptions import HomeAssistantError  # pyright: ignore[reportMissingImports]
from homeassistant.helpers.aiohttp_client import async_get_clientsession  # pyright: ignore[reportMissingImports]
from homeassistant.helpers.event import async_track_time_interval  # pyright: ignore[reportMissingImports]
from homeassistant.helpers.storage import Store  # pyright: ignore[reportMissingImports]

from .boundary_actions import async_setup_boundary_actions
from .catalogue import Client, public_offer, refresh
from .const import DOMAIN
from .dashboard_strategy import async_register_dashboard, async_remove_dashboard_resource
from .eligibility import PROFILE_DEFAULTS, location_match
from .history_cache import HourlyHistoryCache
from .import_actions import async_setup_import_actions
from .ranking_cache import RankingResultCache

_LOGGER = logging.getLogger(__name__)


class CatalogueRuntime:
    def __init__(self, hass, entry):
        self.hass = hass
        self.config = {**PROFILE_DEFAULTS, **entry.data, **entry.options}
        self.location = [self.config["postcode"], self.config["distributor"]]
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.history_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.history")
        self.history_cache = HourlyHistoryCache(self.history_store)
        self.ranking_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.ranking")
        self.ranking_cache = RankingResultCache(self.ranking_store)
        self.client = Client(async_get_clientsession(hass))
        self.snapshot = None
        self.problem = None
        self.task = None
        self.last_started = None

    def start(self):
        """Start a rate-limited background catalogue refresh."""
        if self.task and not self.task.done():
            return False
        now = asyncio.get_running_loop().time()
        if self.last_started is not None and now - self.last_started < 60:
            return False
        self.last_started = now
        self.task = self.hass.async_create_background_task(self._run(), f"{DOMAIN} catalogue refresh")
        return True

    async def _run(self):
        self.problem = None
        try:
            if self.snapshot is None:
                stored = await self.store.async_load()
                if isinstance(stored, dict) and stored.get("location") == self.location:
                    self.snapshot = stored
            self.snapshot = await refresh(self.client, self.config, self.snapshot) # pyright: ignore[reportGeneralTypeIssues]
            await self.store.async_save(self.snapshot)
        except Exception:
            self.problem = "Catalogue refresh or local cache failed; check Home Assistant logs."
            _LOGGER.exception("Unable to update tariff catalogue")

    def result(self, data):
        """Return the requested filtered and paginated catalogue view."""
        snapshot = self.snapshot or {}
        busy = self.task is not None and not self.task.done()
        issues = list(snapshot.get("issues", []))
        if self.problem:
            issues.append(self.problem)
        now = datetime.now(UTC)
        old = now - datetime.fromisoformat(snapshot["last_attempt"]) > timedelta(hours=25) if snapshot.get("last_attempt") else False
        if old:
            issues.append("Last catalogue attempt is more than 25 hours old.")
        offers = []
        matching_brands = set()
        for item in snapshot.get("offers", []):
            summary = item["summary"]
            detail = snapshot["details"].get(summary["planId"], {}).get("detail") or {}
            if (
                location_match(
                    {**summary, **detail},
                    *self.location,
                    now=now,
                    customer_type=self.config["customer_type"],
                )
                == "excluded"
            ):
                continue
            row = {**item, "stale": item["stale"] or old or bool(self.problem)}
            if row["geography"] == "match" and not row["stale"] and (brand := summary.get("brandName") or summary.get("brand")):
                matching_brands.add(brand)
            if data.get("brand") and data["brand"] != summary.get("brand"):
                continue
            if data.get("plan_id") and data["plan_id"] != summary.get("planId"):
                continue
            offer = public_offer(snapshot, row, self.config, data.get("include_detail", False))
            if data.get("eligibility") and data["eligibility"] != offer["eligibility"]["status"]:
                continue
            offers.append(offer)
        offset, limit = data.get("offset", 0), data.get("limit", 25)
        state = (
            "refreshing"
            if busy
            else "failed"
            if self.problem and not snapshot
            else "partial"
            if issues
            else "ready"
            if snapshot
            else "not_started"
        )
        return {
            "status": state,
            "last_attempt": snapshot.get("last_attempt"),
            "issues": issues,
            "matching_brands": sorted(matching_brands),
            "count": len(offers),
            "offers": offers[offset : offset + limit],
            "next_offset": offset + limit if offset + limit < len(offers) else None,
        }


async def async_setup(hass, config):
    async_setup_boundary_actions(hass)

    def runtime():
        for entry in hass.config_entries.async_entries(DOMAIN):
            current = getattr(entry, "runtime_data", None)
            if isinstance(current, CatalogueRuntime):
                return current
        raise HomeAssistantError("Configure Victorian Tariff Compare first.")

    async_setup_import_actions(hass, runtime)

    async def handle_refresh(call):
        active = runtime()
        return {"started": active.start()}

    async def handle_get(call):
        return runtime().result(call.data)

    hass.services.async_register(
        DOMAIN, "refresh_catalogue", handle_refresh, schema=vol.Schema({}), supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN,
        "get_catalogue",
        handle_get,
        supports_response=SupportsResponse.ONLY,
        schema=vol.Schema(
            {
                vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
                vol.Optional("limit", default=25): vol.All(int, vol.Range(min=1, max=100)),
                vol.Optional("brand"): str,
                vol.Optional("plan_id"): str,
                vol.Optional("eligibility"): vol.In(["no_restrictions_reported", "known_checks_met", "needs_review", "not_eligible"]),
                vol.Optional("include_detail", default=False): bool,
            }
        ),
    )
    return True


async def async_setup_entry(hass, entry):
    runtime = entry.runtime_data = CatalogueRuntime(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    async def daily(_now):
        runtime.start()

    entry.async_on_unload(async_track_time_interval(hass, daily, timedelta(days=1)))
    runtime.start()
    await async_register_dashboard(hass)
    return True


async def _async_reload_entry(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    runtime = entry.runtime_data
    if runtime.task and not runtime.task.done():
        runtime.task.cancel()
        await asyncio.gather(runtime.task, return_exceptions=True)
    entry.runtime_data = None
    return True


async def async_remove_entry(hass, entry):
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.history").async_remove()
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.ranking").async_remove()
    if not any(other.entry_id != entry.entry_id for other in hass.config_entries.async_entries(DOMAIN)):
        await async_remove_dashboard_resource(hass)
