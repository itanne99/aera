"""DataUpdateCoordinator for the Aera integration."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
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
        self.client = client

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
