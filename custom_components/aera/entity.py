"""Base entity for Aera diffusers."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import AeraDeviceState
from .const import DOMAIN, MANUFACTURER
from .coordinator import AeraCoordinator


class AeraDeviceEntity(CoordinatorEntity[AeraCoordinator]):
    """Base entity representing an Aera fragrance diffuser."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AeraCoordinator, dsn: str) -> None:
        """Initialize the Aera device entity."""
        super().__init__(coordinator)
        self._dsn = dsn
        dev = coordinator.data.devices.get(dsn)
        connections = (
            {(CONNECTION_NETWORK_MAC, dev.mac)} if dev and dev.mac else set()
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, dsn)},
            connections=connections,
            manufacturer=MANUFACTURER,
            model=dev.model_display if dev else "Aera Diffuser",
            model_id=dev.oem_model or None if dev else None,
            serial_number=dsn,
            name=dev.name if dev else f"Aera {dsn}",
            sw_version=dev.sw_version if dev else None,
            suggested_area=dev.room_name if dev else None,
        )

    @property
    def device(self) -> AeraDeviceState | None:
        """Return the current normalized device state."""
        return self.coordinator.data.devices.get(self._dsn)

    @property
    def available(self) -> bool:
        """Return True when the coordinator has data and the device is online."""
        dev = self.device
        return super().available and dev is not None and dev.online
