from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .binary_sensor_list import (
    BINARY_SENSORS,
    SonnenbatterieBinarySensorEntityDescription,
    generate_powermeter_binary_sensors,
)
from .const import LOGGER
from .coordinator import SonnenbatterieConfigEntry, SonnenbatterieCoordinator
from .entities import SonnenBaseEntity


async def async_setup_entry(hass: HomeAssistant, config_entry: SonnenbatterieConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    """Set up the binary_sensor platform."""
    coordinator = config_entry.runtime_data.coordinator
    LOGGER.debug(f"BINARY_SENSOR async_setup_entry - {coordinator.safe_config}")

    async_add_entities(
        SonnenbatterieBinarySensor(coordinator=coordinator, entity_description=description)
        for description in BINARY_SENSORS
        if description.value_fn(coordinator) is not None
    )

    # a cascade's slave has no (connected) meters
    if not coordinator.is_slave:
        async_add_entities(
            SonnenbatterieBinarySensor(coordinator=coordinator, entity_description=description)
            for description in generate_powermeter_binary_sensors(coordinator)
        )

    return True


class SonnenbatterieBinarySensor(SonnenBaseEntity, BinarySensorEntity):
    """Represent a SonnenBatterie binary sensor."""

    # change with every update: not worth a database row each time
    _unrecorded_attributes = frozenset({"discharge_current_limit", "minimum_cell_voltage", "modules"})

    def __init__(
        self,
        coordinator: SonnenbatterieCoordinator,
        entity_description: SonnenbatterieBinarySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator=coordinator, description=entity_description)

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return f"binary_sensor.sonnenbatterie_{self.coordinator.serial}_{self.entity_description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return true if the fault/condition is present."""
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator)
