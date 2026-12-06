"""Select platform for Aera timed sessions."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    PROP_SESSION_STATE,
    PROP_SESSION_TIME_LEFT,
    SESSION_OPTION_2_HOURS,
    SESSION_OPTION_4_HOURS,
    SESSION_OPTION_8_HOURS,
    SESSION_OPTION_OFF,
    SESSION_OPTIONS,
)
from .coordinator import AeraConfigEntry, AeraCoordinator
from .entity import AeraDeviceEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AeraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up timed session selectors for session-capable Aera models."""
    coordinator = entry.runtime_data
    known_dsns: set[str] = set()

    @callback
    def _async_add_new_entities() -> None:
        new_dsns = [
            dsn
            for dsn, dev in coordinator.data.devices.items()
            if dev.has_session_feature and dsn not in known_dsns
        ]
        if not new_dsns:
            return
        known_dsns.update(new_dsns)
        async_add_entities(AeraSessionSelect(coordinator, dsn) for dsn in new_dsns)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class AeraSessionSelect(AeraDeviceEntity, SelectEntity):
    """Select entity to start or cancel a timed diffusion session."""

    _attr_translation_key = "timed_session"
    _attr_options = [
        SESSION_OPTION_OFF,
        SESSION_OPTION_2_HOURS,
        SESSION_OPTION_4_HOURS,
        SESSION_OPTION_8_HOURS,
    ]

    def __init__(self, coordinator: AeraCoordinator, dsn: str) -> None:
        """Initialize the timed session select entity."""
        super().__init__(coordinator, dsn)
        self._attr_unique_id = f"{dsn}_timed_session"

    @property
    def current_option(self) -> str | None:
        """Return the current timed session option."""
        dev = self.device
        if dev is None:
            return None
        if not dev.session_active:
            return SESSION_OPTION_OFF

        minutes_left = dev.session_time_left
        if minutes_left is None or minutes_left <= 0:
            return SESSION_OPTION_OFF
        if minutes_left <= 120:
            return SESSION_OPTION_2_HOURS
        if minutes_left <= 240:
            return SESSION_OPTION_4_HOURS
        return SESSION_OPTION_8_HOURS

    async def async_select_option(self, option: str) -> None:
        """Set timed session duration."""
        if option not in SESSION_OPTIONS:
            raise ValueError(f"Unsupported session option: {option}")
        minutes = SESSION_OPTIONS[option]
        await self.coordinator.client.async_set_session_length(self._dsn, minutes)
        if self.device is not None:
            self.device.properties[PROP_SESSION_STATE] = 1 if minutes > 0 else 0
            self.device.properties[PROP_SESSION_TIME_LEFT] = minutes
        self.async_write_ha_state()
        self.coordinator.async_schedule_refresh()
