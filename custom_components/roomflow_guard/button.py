"""Buttons: panic alarm and "I'm on it"."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowGuardConfigEntry
from .entity import GuardEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowGuardConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the buttons."""
    manager = entry.runtime_data
    async_add_entities([PanicButton(manager, entry.entry_id, "panic"), AckButton(manager, entry.entry_id, "ack")])


class PanicButton(GuardEntity, ButtonEntity):
    """Raises a panic alarm."""

    _attr_translation_key = "panic"

    async def async_press(self) -> None:
        await self._manager.async_panic()


class AckButton(GuardEntity, ButtonEntity):
    """Silences smoke and water alarms, and stops other alarms as long as no codes are set."""

    _attr_translation_key = "acknowledge"

    async def async_press(self) -> None:
        await self._manager.async_acknowledge("", trusted=self._context is not None and self._context.user_id is None)
