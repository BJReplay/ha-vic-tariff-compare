"""Native setup and reconfiguration for Victorian Tariff Compare."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import re
from zoneinfo import ZoneInfo

import voluptuous as vol
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period
from homeassistant.config_entries import ConfigFlow
from homeassistant.helpers import entity_registry as er, selector as sel
from homeassistant.util import dt as dt_util

from .coverage import joint_coverage, usable_hours, window
from .location import suggest_location

from .const import DOMAIN
_LOGGER = logging.getLogger(__name__)
NETWORKS = {
    "AUSNET": "AusNet Services", "CITIPOWER": "CitiPower",
    "JEMENA": "Jemena", "POWERCOR": "Powercor", "UNITED ENERGY": "United Energy",
}
UNITS = {"energy": {"Wh", "kWh"}, "power": {"W", "kW"}}
STATES = {"energy": {"total", "total_increasing"}, "power": {"measurement"}}
DEVICE_FIELDS = {
    "battery_charge_energy": "energy", "battery_discharge_energy": "energy",
    "battery_power": "power", "ev_charger_energy": "energy", "ev_charger_power": "power",
}
GRID_FIELDS = {"grid_import": "energy", "grid_export": "energy"}
SENSOR_FIELDS = GRID_FIELDS | DEVICE_FIELDS
LOCAL_TZ = ZoneInfo("Australia/Melbourne")


def _choices(values):
    return sel.SelectSelector(sel.SelectSelectorConfig(options=[
        {"value": key, "label": label} for key, label in values.items()
    ]))


def _pick(kind):
    return sel.EntitySelector(sel.EntitySelectorConfig(filter=[
        sel.EntityFilterSelectorConfig(domain="sensor", device_class=kind),
    ]))


class VicTariffCompareConfigFlow(ConfigFlow, domain=DOMAIN):
    """Collect one household's supply location and Recorder sources."""

    VERSION = 1

    def __init__(self):
        self._draft = {}
        self._entry = None
        self._location_loaded = False
        self._review = None

    def _form(self, step, fields, errors=None, values=None, **kwargs):
        schema = vol.Schema(fields)
        suggested = {k: v for k, v in (values or {}).items() if v is not None}
        return self.async_show_form(
            step_id=step, data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors or {}, last_step=step == "review", **kwargs,
        )

    def _selected_id(self, data, key):
        refs = data.get("sensor_registry_ids", {})
        registry_id = refs.get(key)
        if registry_id:
            for item in er.async_get(self.hass).entities.values():
                if item.id == registry_id:
                    return item.entity_id
            return None
        return data.get(key)

    async def async_step_reconfigure(self, user_input=None):
        self._entry = self._get_reconfigure_entry()
        self._draft = dict(self._entry.data)
        for key in SENSOR_FIELDS:
            self._draft[key] = self._selected_id(self._entry.data, key)
        self._location_loaded = True
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input=None):
        if self._entry is None:
            await self.async_set_unique_id("home")
            self._abort_if_unique_id_configured()
        if not self._location_loaded:
            self._location_loaded = True
            postcode, distributor = await self.hass.async_add_executor_job(
                suggest_location, self.hass.config.latitude, self.hass.config.longitude,
            )
            if postcode:
                self._draft["postcode"] = postcode
            if distributor in NETWORKS:
                self._draft["distributor"] = distributor
        errors = {}
        if user_input is not None:
            postcode = user_input["postcode"].strip()
            if not re.fullmatch(r"[0-9]{4}", postcode):
                errors["postcode"] = "invalid_postcode"
            else:
                self._draft.update(postcode=postcode, distributor=user_input["distributor"])
                return await self.async_step_sensors()
        return self._form("user", {
            vol.Required("postcode"): sel.TextSelector(),
            vol.Required("distributor"): _choices(NETWORKS),
        }, errors, self._draft | (user_input or {}))

    async def async_step_sensors(self, user_input=None):
        errors = {}
        if user_input is not None:
            errors = await self._validate({"grid_import": user_input["grid_import"]})
            if not errors:
                self._draft.update(user_input)
                if user_input["export_mode"] == "none":
                    self._draft["grid_export"] = None
                    return await self.async_step_equipment()
                return await self.async_step_export()
        return self._form("sensors", {
            vol.Required("grid_import"): _pick("energy"),
            vol.Required("export_mode"): _choices({"sensor": "Use an export sensor", "none": "This property does not export"}),
        }, errors, self._draft | (user_input or {}))

    async def async_step_export(self, user_input=None):
        errors = {}
        if user_input is not None:
            export = user_input["grid_export"]
            errors = await self._validate({"grid_export": export})
            if export == self._draft["grid_import"]:
                errors["grid_export"] = "duplicate_sensor"
            if not errors:
                self._draft.update(user_input)
                return await self.async_step_equipment()
        return self._form("export", {vol.Required("grid_export"): _pick("energy")},
                          errors, self._draft | (user_input or {}))

    async def async_step_equipment(self, user_input=None):
        fields = {
            vol.Required("has_battery", default="unknown"): _choices(PRESENCE),
            vol.Required("has_ev", default="unknown"): _choices(PRESENCE),
        }
        if user_input is not None:
            self._draft.update(user_input)
            for key in DEVICE_FIELDS:
                flag = "has_battery" if key.startswith("battery_") else "has_ev"
                if self._draft[flag] != "yes":
                    self._draft[key] = None
            if "yes" in (self._draft["has_battery"], self._draft["has_ev"]):
                return await self.async_step_equipment_sensors()
            return await self.async_step_review()
        return self._form("equipment", fields, values=self._draft)

    async def async_step_equipment_sensors(self, user_input=None):
        fields = {key: kind for key, kind in DEVICE_FIELDS.items() if self._draft[
            "has_battery" if key.startswith("battery_") else "has_ev"
        ] == "yes"}
        errors = {}
        if user_input is not None:
            chosen = {key: user_input.get(key) for key in fields}
            errors = await self._validate(chosen)
            seen = {self._draft.get("grid_import"), self._draft.get("grid_export")}
            for key, entity in chosen.items():
                if entity and entity in seen:
                    errors[key] = "duplicate_sensor"
                seen.add(entity)
            if not errors:
                self._draft.update(chosen)
                return await self.async_step_review()
        return self._form("equipment_sensors", {vol.Optional(k): _pick(v) for k, v in fields.items()},
                          errors, self._draft | (user_input or {}))

    async def _validate(self, choices):
        selected = {key: value for key, value in choices.items() if value}
        if not selected:
            return {}
        try:
            metadata = await get_instance(self.hass).async_add_executor_job(
                lambda: get_metadata(self.hass, statistic_ids=set(selected.values())),
            )
        except Exception:
            _LOGGER.exception("Unable to read Recorder statistics metadata")
            return {"base": "recorder_unavailable"}
        errors = {}
        registry = er.async_get(self.hass)
        for key, entity in selected.items():
            kind = SENSOR_FIELDS[key]
            state = self.hass.states.get(entity)
            attrs = state.attributes if state else {}
            meta = metadata.get(entity, (None, {}))[1]
            unit = attrs.get("unit_of_measurement")
            state_class = attrs.get("state_class")
            if not entity.startswith("sensor.") or not (state or registry.async_get(entity)):
                errors[key] = "invalid_sensor"
            elif ((unit is not None and unit not in UNITS[kind]) or
                    (state_class is not None and state_class not in STATES[kind])):
                errors[key] = f"invalid_{kind}"
            elif meta:
                recording = meta.get("has_sum") if kind == "energy" else (
                    meta.get("mean_type") == 1 if "mean_type" in meta else meta.get("has_mean")
                )
                if not recording or meta.get("unit_of_measurement") not in UNITS[kind]:
                    errors[key] = f"invalid_{kind}"
            elif unit not in UNITS[kind] or state_class not in STATES[kind]:
                errors[key] = f"invalid_{kind}"
        return errors

    async def _history(self):
        selected = {k: self._draft[k] for k in SENSOR_FIELDS if self._draft.get(k)}
        start, end = window(dt_util.utcnow())
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, start - timedelta(hours=1), end,
            set(selected.values()), "hour", None, {"sum", "mean"},
        )
        hours = {key: usable_hours(rows.get(entity, []), SENSOR_FIELDS[key],
                                   start.timestamp(), end.timestamp())
                 for key, entity in selected.items()}
        grid = joint_coverage([hours[key] for key in GRID_FIELDS if key in hours])
        return grid, [self._draft[k] for k in DEVICE_FIELDS if k in hours and not hours[k]]

    async def async_step_review(self, user_input=None):
        if user_input and user_input["review_action"] == "edit":
            self._review = None
            return await self.async_step_sensors()
        if user_input and self._review is not None:
            config = {**self._draft, **{k: self._draft.get(k) for k in SENSOR_FIELDS}}
            registry = er.async_get(self.hass)
            config["sensor_registry_ids"] = {key: entry.id for key in SENSOR_FIELDS
                if config[key] and (entry := registry.async_get(config[key]))}
            if self._entry is not None:
                return self.async_update_reload_and_abort(self._entry, data=config)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title="Victorian Tariff Compare", data=config)

        errors = {}
        self._review = None
        try:
            grid, waiting = await self._history()
        except Exception:
            _LOGGER.exception("Unable to read Recorder coverage")
            errors["base"] = "recorder_unavailable"
            grid, waiting = None, []
            self._review = None
        else:
            self._review = True
        if grid:
            start, end, gaps = grid
            period = f"{_local(start)} to {_local(end)} (end exclusive); {gaps} missing hour(s)."
        else:
            period = "Unavailable" if errors else "Not enough usable grid history yet. You can save and wait."
        selected = ", ".join(self._draft[k] for k in DEVICE_FIELDS if self._draft.get(k)) or "None selected"
        return self._form("review", {vol.Required("review_action", default="save"): _choices({
            "save": "Save configuration", "edit": "Change sensors and equipment",
        })}, errors, description_placeholders={
            "postcode": self._draft["postcode"], "distributor": NETWORKS[self._draft["distributor"]],
            "grid_import": self._draft["grid_import"], "grid_export": self._draft.get("grid_export") or "No export",
            "battery": PRESENCE[self._draft["has_battery"]], "ev": PRESENCE[self._draft["has_ev"]],
            "equipment_sensors": selected, "waiting": ", ".join(waiting) or "None",
            "history": period,
        })


PRESENCE = {"yes": "Yes", "no": "No", "unknown": "Not specified"}


def _local(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).astimezone(LOCAL_TZ).isoformat(timespec="minutes")
