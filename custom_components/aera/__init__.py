"""The Aera integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client

from .api import AeraApiClient
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_APP_ID,
    CONF_APP_SECRET,
    CONF_REFRESH_TOKEN,
    CONF_REGION,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_AYLA_APP_ID,
    DEFAULT_AYLA_APP_SECRET,
    DEFAULT_SCAN_INTERVAL,
    REGION_US,
)
from .coordinator import AeraConfigEntry, AeraCoordinator

PLATFORMS: list[Platform] = [
    Platform.FAN,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: AeraConfigEntry) -> bool:
    """Set up Aera from a config entry."""
    session = aiohttp_client.async_get_clientsession(hass)
    client = AeraApiClient(
        session=session,
        region=str(entry.data.get(CONF_REGION, REGION_US)),
        email=entry.data.get(CONF_EMAIL),
        password=entry.data.get(CONF_PASSWORD),
        app_id=entry.data.get(CONF_APP_ID) or DEFAULT_AYLA_APP_ID,
        app_secret=entry.data.get(CONF_APP_SECRET) or DEFAULT_AYLA_APP_SECRET,
        access_token=entry.data.get(CONF_ACCESS_TOKEN),
        refresh_token=entry.data.get(CONF_REFRESH_TOKEN),
        expires_at=float(entry.data.get(CONF_TOKEN_EXPIRES_AT, 0.0) or 0.0),
    )
    coordinator = AeraCoordinator(hass, entry, client)
    client.set_token_update_callback(coordinator.async_persist_tokens)

    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(coordinator.async_cancel_pending_refresh)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: AeraConfigEntry) -> None:
    """Reload entry only when options (not persisted tokens) change."""
    new_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    if new_interval == entry.runtime_data.scan_interval:
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AeraConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
