"""Native setup and reconfiguration for Victorian Tariff Compare."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import voluptuous as vol  # pyright: ignore[reportMissingImports]
from homeassistant.components.energy import async_get_manager  # pyright: ignore[reportMissingImports]
from homeassistant.components.recorder import get_instance  # pyright: ignore[reportMissingImports]
from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period  # pyright: ignore[reportMissingImports]
from homeassistant.config_entries import ConfigFlow, OptionsFlow  # pyright: ignore[reportMissingImports]
from homeassistant.helpers import entity_registry as er  # pyright: ignore[reportMissingImports]
from homeassistant.helpers import selector as sel  # pyright: ignore[reportMissingImports]
from homeassistant.util import dt as dt_util  # pyright: ignore[reportMissingImports]

from .const import DOMAIN
from .coverage import joint_coverage, usable_hours, window
from .energy_sources import (
    aggregate_hourly_energy,
    configured_grid_connections,
    selected_grid_connection_ids,
    statistics_for_connections,
    statistics_result_unit,
)
from .eligibility import PROFILE_DEFAULTS
from .location import suggest_location

_LOGGER = logging.getLogger(__name__)
NETWORKS = {
    "AUSNET": "AusNet Services",
    "CITIPOWER": "CitiPower",
    "JEMENA": "Jemena",
    "POWERCOR": "Powercor",
    "UNITED ENERGY": "United Energy",
}
UNITS = {"energy": {"Wh", "kWh"}, "power": {"W", "kW"}}
STATES = {"energy": {"total", "total_increasing"}, "power": {"measurement"}}
DEVICE_FIELDS = {
    "battery_charge_energy": "energy",
    "battery_discharge_energy": "energy",
    "battery_power": "power",
    "ev_charger_energy": "energy",
    "ev_charger_power": "power",
}
GRID_FIELDS = {"grid_import": "energy", "grid_export": "energy"}
SENSOR_FIELDS = GRID_FIELDS | DEVICE_FIELDS
LOCAL_TZ = ZoneInfo("Australia/Melbourne")
PRESENCE = {"yes": "Yes", "no": "No", "unknown": "Not specified"}
SOURCE_MODES = {"dashboard": "Use Energy Dashboard meters", "manual": "Select sensors manually"}
CUSTOMER_TYPES = {"RESIDENTIAL": "Residential", "BUSINESS": "Commercial"}
ACCEPTANCE_FIELDS = {
    "accept_direct_debit": "Direct debit",
    "accept_digital_communications": "Digital communications",
    "accept_concession_restrictions": "Concession or Centrelink restrictions",
    "accept_payment_assistance_restrictions": "Payment-plan or assistance restrictions",
    "accept_life_support_restrictions": "Life-support restrictions",
    "accept_income_restrictions": "Income restrictions",
    "accept_investor_restrictions": "Sophisticated-investor restrictions",
    "accept_solar_requirements": "Solar requirements",
    "accept_vpp_requirements": "VPP requirements",
    "accept_membership_requirements": "Membership requirements",
    "accept_bundle_requirements": "Bundled-product requirements",
    "accept_submeter_restrictions": "Sub-meter restrictions",
}


def _choices(values):
    return sel.SelectSelector(sel.SelectSelectorConfig(options=[{"value": k, "label": v} for k, v in values.items()]))


def _multiple_choices(values):
    return sel.SelectSelector(sel.SelectSelectorConfig(options=[{"value": k, "label": v} for k, v in values.items()], multiple=True))


def _pick(kind):
    return sel.EntitySelector(sel.EntitySelectorConfig(filter=[sel.EntityFilterSelectorConfig(domain="sensor", device_class=kind)]))


def _local(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).astimezone(LOCAL_TZ).isoformat(timespec="minutes")


def _as_list(value):
    if isinstance(value, list):
        return value
    return [value] if value else []


class VicTariffCompareConfigFlow(ConfigFlow, domain=DOMAIN):  # pyright: ignore[reportGeneralTypeIssues, reportCallIssue]
    """Collect household location and energy statistics sources."""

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
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors or {},
            last_step=step == "review",
            **kwargs,
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        return VicTariffCompareOptionsFlow(config_entry)

    def _selected_id(self, data, key):
        value = data.get(key)
        registry_ids = data.get("sensor_registry_ids", {}).get(key)
        if isinstance(value, list):
            ids = registry_ids if isinstance(registry_ids, list) else []
            entities = {item.id: item.entity_id for item in er.async_get(self.hass).entities.values()}
            return [
                entities.get(registry_id, statistic_id) if registry_id else statistic_id for statistic_id, registry_id in zip(value, ids)
            ] + value[len(ids) :]
        if registry_ids:
            for item in er.async_get(self.hass).entities.values():
                if item.id == registry_ids:
                    return item.entity_id
            return None
        return value

    async def async_step_reconfigure(self, user_input=None):
        """Restore saved selections and start the reconfiguration flow."""
        self._entry = self._get_reconfigure_entry()
        self._draft = {**self._entry.data, **self._entry.options}
        for key in SENSOR_FIELDS:
            self._draft[key] = self._selected_id(self._entry.data, key)
        self._location_loaded = True
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input=None):
        """Collect the Victorian supply postcode and distributor."""
        if self._entry is None:
            await self.async_set_unique_id("home")
            self._abort_if_unique_id_configured()
        if not self._location_loaded:
            self._location_loaded = True
            postcode, distributor = await self.hass.async_add_executor_job(
                suggest_location, self.hass.config.latitude, self.hass.config.longitude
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
                return await self.async_step_source()
        return self._form(
            "user",
            {vol.Required("postcode"): sel.TextSelector(), vol.Required("distributor"): _choices(NETWORKS)},
            errors,
            self._draft | (user_input or {}),
        )

    async def async_step_source(self, user_input=None):
        """Choose Energy Dashboard sources or manual sensor selection."""
        if user_input is not None:
            mode = user_input["energy_source_mode"]
            if mode != self._draft.get("energy_source_mode"):
                self._draft.pop("grid_import", None)
                self._draft.pop("grid_export", None)
                self._draft.pop("export_mode", None)
                self._draft.pop("energy_dashboard_connections", None)
            self._draft["energy_source_mode"] = mode
            return await (self.async_step_energy_dashboard() if mode == "dashboard" else self.async_step_sensors())
        return self._form(
            "source",
            {vol.Required("energy_source_mode", default=self._draft.get("energy_source_mode", "manual")): _choices(SOURCE_MODES)},
            values=self._draft,
        )

    async def _dashboard_connections(self):
        manager = await async_get_manager(self.hass)
        return configured_grid_connections(manager.data or {})

    async def async_step_energy_dashboard(self, user_input=None):
        """Select grid connections configured in the Energy Dashboard."""
        errors = {}
        if user_input is not None and "source_action" in user_input:
            if user_input["source_action"] == "manual":
                self._draft.pop("grid_import", None)
                self._draft.pop("grid_export", None)
                self._draft.pop("export_mode", None)
                self._draft.pop("energy_dashboard_connections", None)
                self._draft["energy_source_mode"] = "manual"
                return await self.async_step_sensors()
            return await self.async_step_energy_dashboard()
        try:
            connections = await self._dashboard_connections()
        except Exception:
            _LOGGER.exception("Unable to load Energy Dashboard configuration")
            connections = {}
            errors["base"] = "energy_unavailable"
        if not any(connection["grid_import"] for connection in connections.values()):
            if not errors:
                errors["base"] = "energy_not_configured"
            return self._form(
                "energy_dashboard",
                {
                    vol.Required("source_action"): _choices({"manual": "Select sensors manually", "retry": "Check Energy Dashboard again"}),
                },
                errors,
            )
        if user_input is not None:
            selected = _as_list(user_input["energy_dashboard_connections"])
            if not selected or any(connection_id not in connections for connection_id in selected):
                errors["energy_dashboard_connections"] = "invalid_energy_connection"
            if len(set(selected)) != len(selected):
                errors["energy_dashboard_connections"] = "duplicate_energy_connection"
            valid_selected = [connection_id for connection_id in selected if connection_id in connections]
            imp, exp = statistics_for_connections(connections, valid_selected)
            if not imp:
                errors["energy_dashboard_connections"] = "invalid_energy_connection"
            if len(set(imp)) != len(imp) or len(set(exp)) != len(exp):
                errors["energy_dashboard_connections"] = "duplicate_energy_connection"
            if set(exp) & set(imp):
                errors["energy_dashboard_connections"] = "duplicate_energy_connection"
            if not errors:
                errors = await self._validate({"grid_import": imp, "grid_export": exp})
            if not errors:
                self._draft.update(
                    energy_dashboard_connections=selected, grid_import=imp, grid_export=exp, export_mode="sensor" if exp else "none"
                )
                return await self.async_step_equipment()
        previous = self._draft.get("energy_dashboard_connections")
        selected = selected_grid_connection_ids(
            connections,
            _as_list(previous),
            _as_list(self._draft.get("grid_import")),
            _as_list(self._draft.get("grid_export")),
            migrate_previous=self._draft.get("energy_source_mode") == "dashboard",
        )
        fields = {
            vol.Required("energy_dashboard_connections", default=selected): _multiple_choices(
                {connection_id: connection["name"] for connection_id, connection in connections.items()}
            )
        }
        values = self._draft | (user_input or {})
        values["energy_dashboard_connections"] = [
            connection_id for connection_id in _as_list(values.get("energy_dashboard_connections")) if connection_id in connections
        ] or selected
        values.pop("grid_import", None)
        values.pop("grid_export", None)
        return self._form("energy_dashboard", fields, errors, values)

    async def async_step_sensors(self, user_input=None):
        """Collect the manual grid import sensor and export mode."""
        errors = {}
        if user_input is not None:
            errors = await self._validate({"grid_import": user_input["grid_import"]})
            if not errors:
                self._draft.update(user_input)
                if user_input["export_mode"] == "none":
                    self._draft["grid_export"] = None
                    return await self.async_step_equipment()
                return await self.async_step_export()
        return self._form(
            "sensors",
            {
                vol.Required("grid_import"): _pick("energy"),
                vol.Required("export_mode"): _choices({"sensor": "Use an export sensor", "none": "This property does not export"}),
            },
            errors,
            self._draft | (user_input or {}),
        )

    async def async_step_export(self, user_input=None):
        """Select and validate the manual grid export sensor."""
        errors = {}
        if user_input is not None:
            export = user_input["grid_export"]
            errors = await self._validate({"grid_export": export})
            if export == self._draft["grid_import"]:
                errors["grid_export"] = "duplicate_sensor"
            if not errors:
                self._draft.update(user_input)
                return await self.async_step_equipment()
        return self._form("export", {vol.Required("grid_export"): _pick("energy")}, errors, self._draft | (user_input or {}))

    async def async_step_equipment(self, user_input=None):
        """Collect battery and EV ownership declarations."""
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
            return await self.async_step_eligibility()
        return self._form("equipment", fields, values=self._draft)

    async def async_step_equipment_sensors(self, user_input=None):
        """Select optional battery and EV telemetry sensors."""
        fields = {
            k: kind for k, kind in DEVICE_FIELDS.items() if self._draft["has_battery" if k.startswith("battery_") else "has_ev"] == "yes"
        }
        errors = {}
        if user_input is not None:
            chosen = {key: user_input.get(key) for key in fields}
            errors = await self._validate(chosen)
            seen = {statistic_id for key in GRID_FIELDS for statistic_id in _as_list(self._draft.get(key))}
            for key, entity in chosen.items():
                if entity and entity in seen:
                    errors[key] = "duplicate_sensor"
                seen.add(entity)
            if not errors:
                self._draft.update(chosen)
                return await self.async_step_eligibility()
        return self._form(
            "equipment_sensors", {vol.Optional(k): _pick(v) for k, v in fields.items()}, errors, self._draft | (user_input or {})
        )

    async def async_step_eligibility(self, user_input=None):
        """Collect customer attributes and acceptable plan conditions."""
        fields = {
            vol.Required("customer_type", default=PROFILE_DEFAULTS["customer_type"]): _choices(CUSTOMER_TYPES),
            vol.Required("has_smart_meter", default=PROFILE_DEFAULTS["has_smart_meter"]): sel.BooleanSelector(),
            vol.Required("is_pensioner", default=PROFILE_DEFAULTS["is_pensioner"]): _choices(PRESENCE),
            **{
                vol.Required(key, default=PROFILE_DEFAULTS[key]): sel.BooleanSelector()
                for key in ACCEPTANCE_FIELDS
            },
        }
        if user_input is not None:
            self._draft.update(user_input)
            return await self.async_step_review()
        return self._form("eligibility", fields, values=self._draft)

    async def _validate(self, choices):
        selected = {key: value if isinstance(value, list) else [value] for key, value in choices.items() if value}
        if not selected:
            return {}
        statistic_ids = {statistic_id for values in selected.values() for statistic_id in values}
        try:
            metadata = await get_instance(self.hass).async_add_executor_job(lambda: get_metadata(self.hass, statistic_ids=statistic_ids))
        except Exception:
            _LOGGER.exception("Unable to read Recorder statistics metadata")
            return {"base": "recorder_unavailable"}
        errors = {}
        registry = er.async_get(self.hass)
        for key, statistic_ids_for_key in selected.items():
            kind = SENSOR_FIELDS[key]
            for statistic_id in statistic_ids_for_key:
                state = self.hass.states.get(statistic_id)
                entity = statistic_id.startswith("sensor.") and registry.async_get(statistic_id)
                attrs = state.attributes if state else {}
                record = metadata.get(statistic_id)
                meta = record[1] if record else {}
                unit, state_class = attrs.get("unit_of_measurement"), attrs.get("state_class")
                if not (state or entity or record):
                    errors[key] = "invalid_sensor"
                elif (unit is not None and unit not in UNITS[kind]) or (state_class is not None and state_class not in STATES[kind]):
                    errors[key] = f"invalid_{kind}"
                elif meta:
                    recording = (
                        meta.get("has_sum")
                        if kind == "energy"
                        else (meta.get("mean_type") == 1 if "mean_type" in meta else meta.get("has_mean"))
                    )
                    if not recording or meta.get("unit_of_measurement") not in UNITS[kind]:
                        errors[key] = f"invalid_{kind}"
                elif not (state or entity) or unit not in UNITS[kind] or state_class not in STATES[kind]:
                    errors[key] = f"invalid_{kind}"
        return errors

    async def _history(self):
        selected = {key: _as_list(value) for key in SENSOR_FIELDS if (value := self._draft.get(key))}
        statistic_ids = {statistic_id for values in selected.values() for statistic_id in values}
        start, end = window(dt_util.utcnow())
        metadata = await get_instance(self.hass).async_add_executor_job(lambda: get_metadata(self.hass, statistic_ids=statistic_ids))
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, start - timedelta(hours=1), end, statistic_ids, "hour", None, {"sum", "mean"}
        )
        hours = {}
        for key, ids in selected.items():
            kind = SENSOR_FIELDS[key]
            if kind == "energy":
                readings = []
                for statistic_id in ids:
                    state = self.hass.states.get(statistic_id)
                    unit = statistics_result_unit(
                        metadata.get(statistic_id, (None, {}))[1].get("unit_of_measurement"),
                        state.attributes.get("unit_of_measurement") if state else None,
                    )
                    readings.append((unit, rows.get(statistic_id, [])))
                if all(unit in UNITS["energy"] for unit, _ in readings):
                    intervals = await get_instance(self.hass).async_add_executor_job(
                        aggregate_hourly_energy,
                        readings,
                        int(start.timestamp()),
                        int(end.timestamp()),
                    )
                    hours[key] = {stamp for stamp, _ in intervals}
                else:
                    hours[key] = set()
            else:
                hours[key] = set.intersection(
                    *(usable_hours(rows.get(statistic_id, []), kind, start.timestamp(), end.timestamp()) for statistic_id in ids)
                )
        grid = joint_coverage([hours[key] for key in GRID_FIELDS if key in hours])
        return grid, [self._draft[k] for k in DEVICE_FIELDS if k in hours and not hours[k]]

    async def async_step_review(self, user_input=None):
        """Review the configured sources and confirm the integration setup."""
        if user_input and user_input["review_action"] == "edit":
            self._review = None
            return await self.async_step_source()
        if user_input and self._review is not None:
            config = {**self._draft, **{k: self._draft.get(k) for k in SENSOR_FIELDS}}
            registry = er.async_get(self.hass)
            config["sensor_registry_ids"] = {}
            for key in SENSOR_FIELDS:
                selected = config.get(key)
                if isinstance(selected, list):
                    refs = [entry.id if (entry := registry.async_get(statistic_id)) else None for statistic_id in selected]
                    if any(refs):
                        config["sensor_registry_ids"][key] = refs
                elif selected and (entry := registry.async_get(selected)):
                    config["sensor_registry_ids"][key] = entry.id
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
        else:
            self._review = True
        if grid:
            start, end, gaps = grid
            period = f"{_local(start)} to {_local(end)} (end exclusive); {gaps} missing hour(s)."
        else:
            period = "Unavailable" if errors else "Not enough usable grid history yet. You can save and wait."
        selected = ", ".join(self._draft[k] for k in DEVICE_FIELDS if self._draft.get(k)) or "None selected"
        return self._form(
            "review",
            {
                vol.Required("review_action", default="save"): _choices(
                    {"save": "Save configuration", "edit": "Change sensors and equipment"}
                )
            },
            errors,
            description_placeholders={
                "postcode": self._draft["postcode"],
                "distributor": NETWORKS[self._draft["distributor"]],
                "grid_import": ", ".join(_as_list(self._draft.get("grid_import"))),
                "grid_export": ", ".join(_as_list(self._draft.get("grid_export"))) or "No export",
                "battery": PRESENCE[self._draft["has_battery"]],
                "ev": PRESENCE[self._draft["has_ev"]],
                "customer_type": CUSTOMER_TYPES[self._draft["customer_type"]],
                "smart_meter": "Yes" if self._draft["has_smart_meter"] else "No",
                "pensioner": PRESENCE[self._draft["is_pensioner"]],
                "equipment_sensors": selected,
                "waiting": ", ".join(waiting) or "None",
                "history": period,
            },
        )


class VicTariffCompareOptionsFlow(OptionsFlow):
    """Edit eligibility-profile values without reconfiguring energy sensors."""

    def __init__(self, config_entry):
        self.config_entry = config_entry

    async def async_step_init(self, user_input=None):
        values = {**PROFILE_DEFAULTS, **self.config_entry.data, **self.config_entry.options}
        fields = {
            vol.Required("customer_type", default=values["customer_type"]): _choices(CUSTOMER_TYPES),
            vol.Required("has_smart_meter", default=values["has_smart_meter"]): sel.BooleanSelector(),
            vol.Required("is_pensioner", default=values["is_pensioner"]): _choices(PRESENCE),
            **{
                vol.Required(key, default=values[key]): sel.BooleanSelector()
                for key in ACCEPTANCE_FIELDS
            },
        }
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
