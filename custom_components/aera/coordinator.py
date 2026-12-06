"""DataUpdateCoordinator for the Aera integration."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    AeraApiClient,
    AeraApiError,
    AeraAuthError,
    AeraConnectionError,
    AeraState,
    AeraTokens,
)
from .const import (
    COMMAND_REFRESH_DELAY,
    CONF_ACCESS_TOKEN,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

type AeraConfigEntry = ConfigEntry[AeraCoordinator]


class AeraCoordinator(DataUpdateCoordinator[AeraState]):
    """Coordinator polling Aera cloud device state."""

    config_entry: AeraConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: AeraConfigEntry,
        client: AeraApiClient,
    ) -> None:
        """Initialize the Aera coordinator."""
        scan_interval = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_coordinator",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.scan_interval = scan_interval
        self.client = client
        self._pending_refresh_unsub: CALLBACK_TYPE | None = None

    @callback
    def async_cancel_pending_refresh(self) -> None:
        """Cancel any pending post-command refresh timer."""
        if self._pending_refresh_unsub is not None:
            self._pending_refresh_unsub()
            self._pending_refresh_unsub = None

    @callback
    def async_schedule_refresh(self, delay: float = COMMAND_REFRESH_DELAY) -> None:
        """Schedule a debounced refresh after sending a device command."""
        self.async_cancel_pending_refresh()

        @callback
        def _do_refresh(_now: datetime) -> None:
            self._pending_refresh_unsub = None
            self.hass.async_create_task(self.async_request_refresh())

        self._pending_refresh_unsub = async_call_later(self.hass, delay, _do_refresh)

    async def async_persist_tokens(self, tokens: AeraTokens) -> None:
        """Persist rotated access/refresh tokens to the config entry."""
        data = self.config_entry.data
        if (
            data.get(CONF_ACCESS_TOKEN) == tokens.access_token
            and data.get(CONF_REFRESH_TOKEN) == tokens.refresh_token
            and data.get(CONF_TOKEN_EXPIRES_AT) == tokens.expires_at
        ):
            return

        updated_data = {
            **data,
            CONF_ACCESS_TOKEN: tokens.access_token,
            CONF_REFRESH_TOKEN: tokens.refresh_token,
            CONF_TOKEN_EXPIRES_AT: tokens.expires_at,
        }
        self.hass.config_entries.async_update_entry(
            self.config_entry, data=updated_data
        )

    async def _async_update_data(self) -> AeraState:
        """Fetch latest device state from the Ayla cloud API."""
        try:
            return await self.client.async_fetch_state()
        except AeraAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (AeraConnectionError, AeraApiError) as err:
            raise UpdateFailed(f"Error communicating with Aera: {err}") from err
