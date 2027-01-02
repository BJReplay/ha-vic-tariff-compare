"""Home Assistant action to compare cached offers against Recorder grid imports."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from homeassistant.components.recorder import get_instance  # pyright: ignore[reportMissingImports]
from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period  # pyright: ignore[reportMissingImports]
from homeassistant.core import SupportsResponse, callback  # pyright: ignore[reportMissingImports]
from homeassistant.exceptions import HomeAssistantError, Unauthorized  # pyright: ignore[reportMissingImports]
from homeassistant.util import dt as dt_util  # pyright: ignore[reportMissingImports]

from .catalogue import public_offer
from .const import DOMAIN
from .coverage import window
from .eligibility import location_match
from .energy_sources import aggregate_hourly_energy, statistics_result_unit
from .import_pricing import HOUR, Unsupported, rank_import
from .net_actions import _statistics, async_setup_net_actions

_LOGGER = logging.getLogger(__name__)


def _read(hass, statistics, start, end):
    """Read hourly cumulative statistics for each configured meter."""
    statistic_ids = set(statistics)
    metadata = get_metadata(hass, statistic_ids=statistic_ids)
    rows = statistics_during_period(hass, start - timedelta(hours=1), end, statistic_ids, "hour", None, {"sum"})
    readings = []
    for statistic_id in statistics:
        state = hass.states.get(statistic_id)
        readings.append(
            (
                statistics_result_unit(
                    metadata.get(statistic_id, (None, {}))[1].get("unit_of_measurement"),
                    state.attributes.get("unit_of_measurement") if state else None,
                ),
                rows.get(statistic_id, []),
            )
        )
    return readings


def _iso(stamp):
    return datetime.fromtimestamp(stamp, UTC).isoformat()


def _compare(snapshot, config, intervals, now, runtime_problem):
    location = [config["postcode"], config["distributor"]]
    last_attempt = datetime.fromisoformat(snapshot["last_attempt"])
    aged = now - last_attempt > timedelta(hours=25)
    issues = list(snapshot.get("issues", []))
    if runtime_problem:
        issues.append(runtime_problem)
    if aged:
        issues.append("Catalogue is older than 25 hours; refresh it before ranking.")
    offers = []
    for row in snapshot["offers"]:
        summary = row["summary"]
        detail = snapshot["details"].get(summary["planId"], {}).get("detail")
        checked = location_match(
            {**summary, **(detail or {})},
            *location,
            now=now,
            customer_type=config.get("customer_type", "RESIDENTIAL"),
        )
        if checked == "excluded":
            continue
        flags = {
            **row,
            "stale": row["stale"] or aged or bool(runtime_problem),
            "geography": "match" if row["geography"] == checked == "match" else "review",
        }
        offers.append(public_offer(snapshot, flags, config, include_detail=True))
    return {
        **rank_import(offers, intervals),
        "catalogue_last_attempt": last_attempt.isoformat(),
        "catalogue_partial": bool(issues),
        "catalogue_issues": issues,
    }


@callback
def async_setup_import_actions(hass, runtime):
    async_setup_net_actions(hass, runtime, _read)
    lock = asyncio.Lock()

    async def handle(call):
        if call.context.user_id is not None:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(user_id=call.context.user_id)
        if call.data:
            raise HomeAssistantError("This action does not accept parameters.")
        if lock.locked():
            raise HomeAssistantError("An import comparison is already running.")
        async with lock:
            active = runtime()
            snapshot = active.snapshot
            sensors = _statistics(hass, active.config, "grid_import")
            if not snapshot:
                raise HomeAssistantError("No cached offers yet. Wait for or refresh the catalogue.")
            if not sensors or len(set(sensors)) != len(sensors):
                raise HomeAssistantError("The configured grid import statistics are missing or duplicated. Reconfigure the integration.")
            now = dt_util.utcnow()
            start, end = window(now)
            try:
                readings = await get_instance(hass).async_add_executor_job(_read, hass, sensors, start, end)
            except (KeyError, RuntimeError) as err:
                _LOGGER.warning("Cannot read grid import Recorder statistics: %s", err)
                raise HomeAssistantError("Cannot read grid import Recorder statistics.") from err
            try:

                def replay():
                    intervals = aggregate_hourly_energy(readings, int(start.timestamp()), int(end.timestamp()))
                    if not intervals:
                        raise Unsupported("No hourly cumulative grid import statistics are available yet.")
                    first, last = intervals[0][0], intervals[-1][0]
                    return {
                        **_compare(snapshot, active.config, intervals, now, active.problem),
                        "scope": "grid_import_usage_only_gst_inclusive",
                        "statistic_ids": list(sensors),
                        **({"statistic_id": sensors[0]} if len(sensors) == 1 else {}),
                        "history": {
                            "requested_start": start.isoformat(),
                            "requested_end_exclusive": end.isoformat(),
                            "first_hour": _iso(first),
                            "end_exclusive": _iso(last + HOUR),
                            "hours_priced": len(intervals),
                            "missing_hours_between": (last - first) // HOUR + 1 - len(intervals),
                            "import_kwh": str(sum((kwh for _, kwh in intervals), Decimal(0))),
                        },
                    }

                result = await hass.async_add_executor_job(replay)
            except Unsupported as err:
                raise HomeAssistantError(str(err)) from err
            if runtime() is not active or _statistics(hass, active.config, "grid_import") != sensors:
                raise HomeAssistantError("Supply configuration changed during comparison. Run it again.")
            return result

    hass.services.async_register(DOMAIN, "rank_import_costs", handle, supports_response=SupportsResponse.ONLY)
