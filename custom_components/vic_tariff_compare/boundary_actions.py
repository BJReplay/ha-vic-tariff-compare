"""Home Assistant action for refreshing the offline distributor map."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiohttp import ClientError  # pyright: ignore[reportMissingImports]
from homeassistant.core import SupportsResponse, callback  # pyright: ignore[reportMissingImports]
from homeassistant.exceptions import HomeAssistantError, Unauthorized  # pyright: ignore[reportMissingImports]
from homeassistant.helpers.aiohttp_client import async_get_clientsession  # pyright: ignore[reportMissingImports]

from .const import DOMAIN
from .distributor_data import async_download, install
from .location import _features, suggest_location

_LOGGER = logging.getLogger(__name__)


@callback
def async_setup_boundary_actions(hass):
    """Register the installation-wide download action."""
    lock = asyncio.Lock()
    destination = Path(__file__).with_name("data") / "distributors.geojson"

    def save_and_lookup(raw, count, latitude, longitude):
        size = install(raw, count, destination)
        _features.cache_clear()
        return size, suggest_location(latitude, longitude)[1]

    async def handle_download(call):
        if call.context.user_id is not None:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(user_id=call.context.user_id)
        if call.data:
            raise HomeAssistantError("This action does not accept parameters.")
        if lock.locked():
            raise HomeAssistantError("A distributor boundary download is already running.")
        async with lock:
            try:
                raw, count = await async_download(async_get_clientsession(hass))
                size, distributor = await hass.async_add_executor_job(
                    save_and_lookup,
                    raw,
                    count,
                    hass.config.latitude,
                    hass.config.longitude,
                )
            except (ClientError, TimeoutError, OSError, ValueError) as err:
                _LOGGER.warning("Distributor boundary refresh failed: %s", err)
                raise HomeAssistantError("Could not download or install distributor boundaries. Check Home Assistant logs.") from err
        return {"feature_count": size, "suggested_distributor": distributor}

    hass.services.async_register(
        DOMAIN,
        "download_distributor_boundaries",
        handle_download,
        supports_response=SupportsResponse.OPTIONAL,
    )
