"""Fan platform for the Aera integration."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from .const import INTENSITY_MAX_FULL, PROP_INTENSITY_STATE, PROP_POWER_STATE
from .coordinator import AeraConfigEntry, AeraCoordinator
from .entity import AeraDeviceEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AeraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Aera fan entities."""
    coordinator = entry.runtime_data
    known_dsns: set[str] = set()

    @callback
    def _async_add_new_entities() -> None:
        new_dsns = [dsn for dsn in coordinator.data.devices if dsn not in known_dsns]
        if not new_dsns:
            return
        known_dsns.update(new_dsns)
        async_add_entities(AeraDiffuserFan(coordinator, dsn) for dsn in new_dsns)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class AeraDiffuserFan(AeraDeviceEntity, FanEntity):
    """Combined On/Off + intensity slider entity for an Aera diffuser."""

    _attr_name = None
    _attr_translation_key = "diffuser"
    _attr_supported_features = (
        FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
        | FanEntityFeature.SET_SPEED
    )

    def __init__(self, coordinator: AeraCoordinator, dsn: str) -> None:
        """Initialize the diffuser fan entity."""
        super().__init__(coordinator, dsn)
        self._attr_unique_id = f"{dsn}_diffuser"

    @property
    def speed_count(self) -> int:
        """Return the number of intensity steps supported by this model."""
        dev = self.device
        return dev.max_intensity if dev else INTENSITY_MAX_FULL

    @property
    def is_on(self) -> bool | None:
        """Return True if the diffuser is currently on."""
        dev = self.device
        return dev.is_on if dev else None

    @property
    def percentage(self) -> int | None:
        """Return the current scent intensity percentage."""
        dev = self.device
        if dev is None:
            return None
        if not dev.is_on:
            return 0
        level = max(1, dev.intensity)
        return ranged_value_to_percentage((1, self.speed_count), level)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return model and raw intensity attributes."""
        dev = self.device
        if dev is None:
            return {}
        return {
            "intensity_level": dev.intensity if dev.is_on else 0,
            "max_intensity": dev.max_intensity,
            "oem_model": dev.oem_model,
            "fragrance_name": dev.fragrance_name,
        }

    def _percentage_to_level(self, percentage: int) -> int:
        level = math.ceil(percentage_to_ranged_value((1, self.speed_count), percentage))
        return max(1, min(self.speed_count, level))

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn the diffuser on and optionally set scent intensity."""
        if percentage is not None and percentage <= 0:
            await self.async_turn_off()
            return

        await self.coordinator.client.async_set_power(self._dsn, True)
        dev = self.device
        if dev is not None:
            dev.properties[PROP_POWER_STATE] = 1

        if percentage is not None:
            level = self._percentage_to_level(percentage)
            await self.coordinator.client.async_set_intensity(
                self._dsn, level, self.speed_count
            )
            if dev is not None:
                dev.properties[PROP_INTENSITY_STATE] = level

        self.async_write_ha_state()
        self.coordinator.async_schedule_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the diffuser off."""
        await self.coordinator.client.async_set_power(self._dsn, False)
        if self.device is not None:
            self.device.properties[PROP_POWER_STATE] = 0
        self.async_write_ha_state()
        self.coordinator.async_schedule_refresh()

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the scent intensity percentage (0 turns the diffuser off)."""
        if percentage <= 0:
            await self.async_turn_off()
            return

        dev = self.device
        if dev is not None and not dev.is_on:
            await self.coordinator.client.async_set_power(self._dsn, True)
            dev.properties[PROP_POWER_STATE] = 1

        level = self._percentage_to_level(percentage)
        await self.coordinator.client.async_set_intensity(
            self._dsn, level, self.speed_count
        )
        if dev is not None:
            dev.properties[PROP_INTENSITY_STATE] = level

        self.async_write_ha_state()
        self.coordinator.async_schedule_refresh()
