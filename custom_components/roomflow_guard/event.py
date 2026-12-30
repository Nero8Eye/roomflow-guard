"""Event entity that automations use as a trigger for everything the alarm system does."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowGuardConfigEntry
from .const import EVENT_TYPES
from .entity import GuardEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowGuardConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the event entity."""
    async_add_entities([GuardEvent(entry.runtime_data, entry.entry_id, "event")])


class GuardEvent(GuardEntity, EventEntity):
    """Reports alarms, notices, arming, doors and free events of alarm chains."""

    _attr_translation_key = "guard_event"
    _attr_event_types = list(EVENT_TYPES)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.add_event_listener(self._handle_event))

    @callback
    def _handle_event(self, event_type: str, data: dict[str, Any]) -> None:
        self._trigger_event(event_type, data)
        self.async_write_ha_state()
