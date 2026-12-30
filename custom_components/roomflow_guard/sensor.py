"""Sensor: time and cause of the last alarm."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import RoomFlowGuardConfigEntry
from .entity import GuardEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowGuardConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensor."""
    async_add_entities([LastAlarm(entry.runtime_data, entry.entry_id, "last_alarm")])


class LastAlarm(GuardEntity, SensorEntity):
    """When the last alarm was raised."""

    _attr_translation_key = "last_alarm"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        last = self._manager.engine.state["last_alarm"]
        return dt_util.utc_from_timestamp(last["at"]) if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        last = self._manager.engine.state["last_alarm"] or {}
        return {key: last.get(key) for key in ("kind", "rooms", "sensors", "mode")}
