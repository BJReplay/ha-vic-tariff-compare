"""Read Recorder and expose the net tariff ranking on demand."""

import asyncio
from datetime import datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .catalogue import public_offer
from .const import DOMAIN
from .coverage import window
from .eligibility import location_match
from .energy_sources import aggregate_hourly_energy, configured_statistics
from .import_pricing import LOCAL, Unsupported
from .net_pricing import ZERO, complete_days, rank_net


def _statistics(hass, config, key):
    entities = {row.id: row.entity_id for row in er.async_get(hass).entities.values()}
    return configured_statistics(config, key, entities)


def _replay(snapshot, problem, config, history, start, end, now):
    readings = [aggregate_hourly_energy(sources, start, end) for sources in history]
    groups, candidates = complete_days(readings[0], readings[1] if len(readings) == 2 else None, start, end)
    if not groups:
        raise Unsupported("No complete Victorian billing days with the required Recorder history")
    issues = list(snapshot.get("issues", []))
    if problem:
        issues.append(problem)
    aged = now - datetime.fromisoformat(snapshot["last_attempt"]) > timedelta(hours=25)
    if aged:
        issues.append("Catalogue is older than 25 hours. Refresh it before ranking.")
    offers = []
    for row in snapshot["offers"]:
        summary = row["summary"]
        detail = snapshot["details"].get(summary["planId"], {}).get("detail")
        checked = location_match({**summary, **(detail or {})}, config["postcode"], config["distributor"], now=now)
        if checked == "excluded":
            continue
        flags = {
            **row,
            "stale": row["stale"] or aged or bool(problem),
            "geography": "match" if row["geography"] == checked == "match" else "review",
        }
        offers.append(public_offer(snapshot, flags, config, include_detail=True))
    totals = rank_net(offers, groups, now.astimezone(LOCAL).date())
    return {
        **totals,
        "computed_at": now.isoformat(),
        "scope": "import_plus_supply_minus_feed_in",
        "postcode": config["postcode"],
        "distributor": config["distributor"],
        "catalogue_last_attempt": snapshot["last_attempt"],
        "catalogue_partial": bool(issues),
        "catalogue_issues": issues,
        "history": {
            "first_day": groups[0][0].isoformat(),
            "last_day": groups[-1][0].isoformat(),
            "days_priced": len(groups),
            "days_omitted": candidates - len(groups),
            "hours_priced": sum(len(hourly) for _, hourly in groups),
            "import_kwh": str(sum((imp for _, rows in groups for _, imp, _ in rows), ZERO)),
            "export_kwh": str(sum((exp for _, rows in groups for _, _, exp in rows), ZERO)),
            "export_mode": config["export_mode"],
        },
    }


@callback
def async_setup_net_actions(hass, runtime, read):
    """Register the admin-only, response-returning net cost action."""
    lock = asyncio.Lock()

    async def handle(call):
        if call.context.user_id is not None:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(user_id=call.context.user_id)
        if call.data:
            raise HomeAssistantError("This action does not accept parameters.")
        if lock.locked():
            raise HomeAssistantError("A net comparison is already running.")
        async with lock:
            active = runtime()
            snapshot, problem = active.snapshot, active.problem
            if not snapshot:
                raise HomeAssistantError("No cached offers yet. Wait for or refresh the catalogue.")
            config = dict(active.config)
            mode = config.get("export_mode")
            if mode not in ("none", "sensor"):
                raise HomeAssistantError("Confirm the export configuration via Reconfigure.")
            keys = ("grid_import", "grid_export") if mode == "sensor" else ("grid_import",)
            sensors = tuple(_statistics(hass, config, key) for key in keys)
            flattened = [statistic_id for group in sensors for statistic_id in group]
            if not all(sensors) or len(set(flattened)) != len(flattened):
                raise HomeAssistantError("Grid import/export statistics are missing or duplicated. Reconfigure the integration.")
            now = dt_util.utcnow()
            start, end = window(now)

            def read_history():
                return [read(hass, group, start, end) for group in sensors]

            try:
                history = await get_instance(hass).async_add_executor_job(read_history)
                result = await hass.async_add_executor_job(
                    _replay,
                    snapshot,
                    problem,
                    config,
                    history,
                    int(start.timestamp()),
                    int(end.timestamp()),
                    now,
                )
            except (Unsupported, KeyError, RuntimeError) as err:
                raise HomeAssistantError(f"Cannot compare net tariffs: {err}") from err
            if runtime() is not active or tuple(_statistics(hass, config, key) for key in keys) != sensors:
                raise HomeAssistantError("Supply configuration changed during comparison. Run it again.")
            return result

    hass.services.async_register(DOMAIN, "rank_net_costs", handle, supports_response=SupportsResponse.ONLY)
