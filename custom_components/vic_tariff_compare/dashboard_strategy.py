"""Expose one bundled dashboard module, without editing user YAML."""

from __future__ import annotations

import logging
from pathlib import Path

from aiohttp.web import FileResponse  # pyright: ignore[reportMissingImports]
from homeassistant.components.frontend import add_extra_js_url  # pyright: ignore[reportMissingImports]
from homeassistant.helpers.http import HomeAssistantView  # pyright: ignore[reportMissingImports]

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
SCRIPT_PATH = f"/{DOMAIN}/community-dashboard.js"
SCRIPT_URL = f"{SCRIPT_PATH}?v=1"
SCRIPT_FILE = Path(__file__).parent / "dashboard" / "community-dashboard.js"


class DashboardScript(HomeAssistantView):
    """Serve only the bundled script; no configuration or energy data is served here."""

    url = SCRIPT_PATH
    name = f"{DOMAIN}:dashboard_script"
    requires_auth = False

    async def get(self, request):
        """Serve the bundled dashboard JavaScript module."""
        return FileResponse(SCRIPT_FILE, headers={"Cache-Control": "no-cache"})


def _storage_resources(hass):
    data = hass.data.get("lovelace")
    resources = data.get("resources") if isinstance(data, dict) else getattr(data, "resources", None)
    methods = ("async_get_info", "async_items", "async_create_item", "async_delete_item")
    return resources if all(callable(getattr(resources, name, None)) for name in methods) else None


def _owned(resources):
    return [item for item in resources.async_items() or () if item.get("url", "").split("?", 1)[0] == SCRIPT_PATH]


async def async_register_dashboard(hass):
    """Register the module once; optionally persist a resource for open browser sessions."""
    if not getattr(hass, "http", None) or "frontend_extra_module_url" not in hass.data:
        return
    marker = f"{DOMAIN}.dashboard_route"
    try:
        if not hass.data.get(marker):
            hass.http.register_view(DashboardScript())
            hass.data[marker] = True
        add_extra_js_url(hass, SCRIPT_URL)
        resources = _storage_resources(hass)
        if resources is None:
            return
        await resources.async_get_info()
        owned = _owned(resources)
        current = next(
            (item for item in owned if item.get("url") == SCRIPT_URL and item.get("type", item.get("res_type")) == "module"), None
        )
        if current is None:
            await resources.async_create_item({"res_type": "module", "url": SCRIPT_URL})
        for item in owned:
            if item is not current:
                await resources.async_delete_item(item["id"])
    except Exception:  # A dashboard registration failure must not break tariff comparisons.
        _LOGGER.exception("Could not register the Victorian Tariff Compare dashboard")


async def async_remove_dashboard_resource(hass):
    """Remove only this integration's stored module on removal of its last entry."""
    resources = _storage_resources(hass)
    if resources is None:
        return
    try:
        await resources.async_get_info()
        for item in _owned(resources):
            await resources.async_delete_item(item["id"])
    except Exception:
        _LOGGER.exception("Could not remove the Victorian Tariff Compare dashboard resource")
