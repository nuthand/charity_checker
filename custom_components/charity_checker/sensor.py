"""Sensor platform for the Charity Checker integration."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_POSTAL_CODE,
    DOMAIN,
    device_name,
    normalize_postal_code,
    sensor_unique_id,
)
from .coordinator import CharityCheckerConfigEntry, CharityCoordinator

# The coordinators fetch the data; the entities do not
PARALLEL_UPDATES = 0

# Home Assistant does not accept states longer than 255 characters.
MAX_STATE_LENGTH = 255

WERVING = SensorEntityDescription(
    key="werving", name="Werving", icon="mdi:currency-eur-off"
)
COLLECTE = SensorEntityDescription(key="collecte", name="Collecte", icon="mdi:charity")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CharityCheckerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    data = entry.runtime_data
    async_add_entities(
        [
            CharityCheckerSensor(data.werving, WERVING),
            CharityCheckerSensor(data.collecte, COLLECTE),
        ]
    )


class CharityCheckerSensor(CoordinatorEntity[CharityCoordinator], SensorEntity):
    """The charity of one roster; both sensors are on one device per postal code.

    The entity id is built from the device name and the entity name, e.g.
    sensor.charity_checker_1234ab_werving and sensor.charity_checker_1234ab_collecte.
    """

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: CharityCoordinator, description: SensorEntityDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        # The unique id is unchanged, so existing entities keep their entity id
        self._attr_unique_id = sensor_unique_id(description.key, entry.entry_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name(normalize_postal_code(entry.data[CONF_POSTAL_CODE])),
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> str | None:
        """Return the charities, or "-" if there are none (shortened if too long)."""
        if (data := self.coordinator.data) is None:
            return None
        if len(data.text) > MAX_STATE_LENGTH:
            return data.text[: MAX_STATE_LENGTH - 1] + "…"
        return data.text

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the status and the full list of charities."""
        if (data := self.coordinator.data) is None:
            return None
        attributes: dict[str, Any] = {"status": data.status.value, "items": data.items}
        if len(data.text) > MAX_STATE_LENGTH:
            attributes["full_text"] = data.text
        return attributes
