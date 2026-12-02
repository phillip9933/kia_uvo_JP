"""Number for Hyundai / Kia Connect integration."""

from __future__ import annotations

from typing import Final, cast

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from hyundai_kia_connect_api import Vehicle

from .const import DOMAIN, DYNAMIC_UNIT
from .coordinator import HyundaiKiaConnectDataUpdateCoordinator
from .entity import HyundaiKiaConnectEntity

AC_CHARGING_LIMIT_KEY = "ev_charge_limits_ac"
DC_CHARGING_LIMIT_KEY = "ev_charge_limits_dc"
V2L_LIMIT_KEY = "ev_v2l_discharge_limit"

NUMBER_DESCRIPTIONS: Final[tuple[NumberEntityDescription, ...]] = (
    NumberEntityDescription(
        key=AC_CHARGING_LIMIT_KEY,
        translation_key="ev_charge_limits_ac",
        icon="mdi:ev-plug-type2",
        native_min_value=50,
        native_max_value=100,
        native_step=10,
        native_unit_of_measurement=PERCENTAGE,
    ),
    NumberEntityDescription(
        key=DC_CHARGING_LIMIT_KEY,
        translation_key="ev_charge_limits_dc",
        icon="mdi:ev-plug-ccs2",
        native_min_value=50,
        native_max_value=100,
        native_step=10,
        native_unit_of_measurement=PERCENTAGE,
    ),
    NumberEntityDescription(
        key=V2L_LIMIT_KEY,
        translation_key="ev_v2l_discharge_limit",
        icon="mdi:fuel-cell",
        native_min_value=20,
        native_max_value=80,
        native_step=10,
        native_unit_of_measurement=PERCENTAGE,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][config_entry.unique_id]
    entities = []
    for vehicle_id in coordinator.vehicle_manager.vehicles:
        vehicle: Vehicle = coordinator.vehicle_manager.vehicles[vehicle_id]
        for description in NUMBER_DESCRIPTIONS:
            if getattr(vehicle, description.key, None) is not None:
                entities.append(
                    HyundaiKiaConnectNumber(coordinator, description, vehicle)
                )

    async_add_entities(entities)


PARALLEL_UPDATES = 1


class HyundaiKiaConnectNumber(NumberEntity, HyundaiKiaConnectEntity):
    def __init__(
        self,
        coordinator: HyundaiKiaConnectDataUpdateCoordinator,
        description: NumberEntityDescription,
        vehicle: Vehicle,
    ) -> None:
        super().__init__(coordinator, vehicle)
        self.entity_description = description
        self._key = description.key
        self._attr_unique_id = f"{DOMAIN}_{vehicle.id}_{self._key}"
        self._attr_icon = description.icon
        self._attr_mode = NumberMode.SLIDER
        self._attr_device_class = description.device_class

    @property
    def native_value(self) -> float | None:
        """Return the entity value to represent the entity state."""
        return cast(float | None, getattr(self.vehicle, self._key))

    @staticmethod
    def _is_valid_charge_limit(val: float | None) -> bool:
        """Check if a charge limit value is a valid integer 50-100 in steps of 10."""
        return val is not None and val in (50, 60, 70, 80, 90, 100)

    async def async_set_native_value(self, value: float) -> None:
        """Set new charging limit."""
        if self.entity_description.key == V2L_LIMIT_KEY:
            await self.coordinator.async_set_v2l_limit(self.vehicle.id, int(value))
            self.async_write_ha_state()
            return

        if not self._is_valid_charge_limit(value):
            raise HomeAssistantError("Charge limits must be 50–100% in steps of 10%.")
        setting_ac = self.entity_description.key == AC_CHARGING_LIMIT_KEY
        ac, dc = self.vehicle.ev_charge_limits_ac, self.vehicle.ev_charge_limits_dc
        current, other = (ac, dc) if setting_ac else (dc, ac)
        if current == value:
            return
        if other is None or not self._is_valid_charge_limit(other):
            other_kind = "DC" if setting_ac else "AC"
            raise HomeAssistantError(
                f"The {other_kind} charging limit is unavailable. Refresh the vehicle first."
            )
        ac_limit, dc_limit = (int(value), other) if setting_ac else (other, int(value))
        await self.coordinator.async_set_charge_limits(
            self.vehicle.id, ac_limit, dc_limit
        )
        self.async_write_ha_state()

    @property
    def native_min_value(self) -> float:
        """Return native_min_value as reported in by the sensor"""
        return cast(float, self.entity_description.native_min_value)

    @property
    def native_max_value(self) -> float:
        """Returnnative_max_value as reported in by the sensor"""
        return cast(float, self.entity_description.native_max_value)

    @property
    def native_step(self) -> float | None:
        """Return step value as reported in by the sensor"""
        return self.entity_description.native_step

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit the value was reported in by the sensor"""
        if self.entity_description.native_unit_of_measurement == DYNAMIC_UNIT:
            return cast(str | None, getattr(self.vehicle, self._key + "_unit"))
        else:
            return self.entity_description.native_unit_of_measurement
