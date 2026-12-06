"""Sensor platform for the Aera integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import AeraDeviceState
from .coordinator import AeraConfigEntry, AeraCoordinator
from .entity import AeraDeviceEntity


@dataclass(frozen=True, kw_only=True)
class AeraSensorEntityDescription(SensorEntityDescription):
    """Describe an Aera sensor entity."""

    value_fn: Callable[[AeraDeviceState], Any]
    attrs_fn: Callable[[AeraDeviceState], dict[str, Any] | None] | None = None
    supported_fn: Callable[[AeraDeviceState], bool] = lambda _dev: True


SENSOR_DESCRIPTIONS: tuple[AeraSensorEntityDescription, ...] = (
    AeraSensorEntityDescription(
        key="fragrance",
        translation_key="fragrance",
        value_fn=lambda dev: dev.fragrance_name,
    ),
    AeraSensorEntityDescription(
        key="fragrance_remaining",
        translation_key="fragrance_remaining",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda dev: dev.fragrance_remaining,
        attrs_fn=lambda dev: (
            {"cartridge_usage": dev.cartridge_usage}
            if dev.cartridge_usage is not None
            else None
        ),
    ),
    AeraSensorEntityDescription(
        key="session_time_left",
        translation_key="session_time_left",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda dev: dev.session_time_left,
        supported_fn=lambda dev: dev.has_session_feature,
    ),
    AeraSensorEntityDescription(
        key="error_condition",
        translation_key="error_condition",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: dev.error_condition,
        supported_fn=lambda dev: dev.error_condition is not None,
    ),
    AeraSensorEntityDescription(
        key="pump_life_time",
        translation_key="pump_life_time",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: dev.pump_life_time,
        supported_fn=lambda dev: dev.pump_life_time is not None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AeraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Aera sensor entities."""
    coordinator = entry.runtime_data
    known_keys: set[tuple[str, str]] = set()

    @callback
    def _async_add_new_entities() -> None:
        new_entities: list[AeraSensorEntity] = []
        for dsn, dev in coordinator.data.devices.items():
            for description in SENSOR_DESCRIPTIONS:
                key = (dsn, description.key)
                if key not in known_keys and description.supported_fn(dev):
                    known_keys.add(key)
                    new_entities.append(AeraSensorEntity(coordinator, dsn, description))
        if new_entities:
            async_add_entities(new_entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class AeraSensorEntity(AeraDeviceEntity, SensorEntity):
    """Sensor entity backed by an Aera device state."""

    entity_description: AeraSensorEntityDescription

    def __init__(
        self,
        coordinator: AeraCoordinator,
        dsn: str,
        description: AeraSensorEntityDescription,
    ) -> None:
        """Initialize the Aera sensor entity."""
        super().__init__(coordinator, dsn)
        self.entity_description = description
        self._attr_unique_id = f"{dsn}_{description.key}"

    @property
    def native_value(self) -> Any:
        """Return the current sensor value."""
        dev = self.device
        return self.entity_description.value_fn(dev) if dev is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes."""
        dev = self.device
        if dev is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(dev)
