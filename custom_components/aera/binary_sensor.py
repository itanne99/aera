"""Binary sensor platform for the Aera integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import AeraDeviceState
from .coordinator import AeraConfigEntry, AeraCoordinator
from .entity import AeraDeviceEntity


@dataclass(frozen=True, kw_only=True)
class AeraBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe an Aera binary sensor entity."""

    is_on_fn: Callable[[AeraDeviceState], bool | None]
    supported_fn: Callable[[AeraDeviceState], bool] = lambda _dev: True


BINARY_SENSOR_DESCRIPTIONS: tuple[AeraBinarySensorEntityDescription, ...] = (
    AeraBinarySensorEntityDescription(
        key="cartridge_present",
        translation_key="cartridge_present",
        is_on_fn=lambda dev: dev.cartridge_present,
    ),
    AeraBinarySensorEntityDescription(
        key="session_active",
        translation_key="session_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=lambda dev: dev.session_active,
        supported_fn=lambda dev: dev.has_session_feature,
    ),
    AeraBinarySensorEntityDescription(
        key="schedule_interrupted",
        translation_key="schedule_interrupted",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda dev: dev.interrupt_schedule,
        supported_fn=lambda dev: dev.interrupt_schedule is not None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AeraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Aera binary sensor entities."""
    coordinator = entry.runtime_data
    known_keys: set[tuple[str, str]] = set()

    @callback
    def _async_add_new_entities() -> None:
        new_entities: list[AeraBinarySensorEntity] = []
        for dsn, dev in coordinator.data.devices.items():
            for description in BINARY_SENSOR_DESCRIPTIONS:
                key = (dsn, description.key)
                if key not in known_keys and description.supported_fn(dev):
                    known_keys.add(key)
                    new_entities.append(
                        AeraBinarySensorEntity(coordinator, dsn, description)
                    )
        if new_entities:
            async_add_entities(new_entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class AeraBinarySensorEntity(AeraDeviceEntity, BinarySensorEntity):
    """Binary sensor entity backed by an Aera device state."""

    entity_description: AeraBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: AeraCoordinator,
        dsn: str,
        description: AeraBinarySensorEntityDescription,
    ) -> None:
        """Initialize the Aera binary sensor entity."""
        super().__init__(coordinator, dsn)
        self.entity_description = description
        self._attr_unique_id = f"{dsn}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor is active."""
        dev = self.device
        return self.entity_description.is_on_fn(dev) if dev is not None else None
