"""Binary sensors: alarm active, doors and windows open, and unreachable sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowGuardConfigEntry
from .entity import GuardEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowGuardConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the binary sensors."""
    manager = entry.runtime_data
    async_add_entities([cls(manager, entry.entry_id, cls.key) for cls in (AlarmActive, OpeningsOpen, SensorProblem)])


class AlarmActive(GuardEntity, BinarySensorEntity):
    """On during an alarm; other light automations can pause on it."""

    key = "alarm_active"
    _attr_translation_key = key
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    @property
    def is_on(self) -> bool:
        return any(i["phase"] == "alarm" for i in self._manager.engine.state["incidents"].values())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "kinds": [k for k, i in self._manager.engine.state["incidents"].items() if i["phase"] == "alarm"],
            "trial": self._manager.config["settings"]["trial"],
        }


class OpeningsOpen(GuardEntity, BinarySensorEntity):
    """On while an assigned door or window is open."""

    key = "openings"
    _attr_translation_key = key
    _attr_device_class = BinarySensorDeviceClass.OPENING

    @property
    def is_on(self) -> bool:
        return bool(self._manager.open_now())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"sensors": self._manager.open_now()}


class SensorProblem(GuardEntity, BinarySensorEntity):
    """On while an assigned sensor is unreachable."""

    key = "sensor_problem"
    _attr_translation_key = key
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return bool(self._manager.problems())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"sensors": self._manager.problems()}
