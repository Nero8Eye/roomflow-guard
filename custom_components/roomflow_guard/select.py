"""Select: mode of the house."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowGuardConfigEntry
from .entity import GuardEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowGuardConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the mode select."""
    async_add_entities([ModeSelect(entry.runtime_data, entry.entry_id, "mode")])


class ModeSelect(GuardEntity, SelectEntity):
    """Switches the house mode. Lowering the protection fails without a code."""

    _attr_translation_key = "mode"

    @property
    def options(self) -> list[str]:
        return [m["name"] for m in self._manager.config["modes"]]

    @property
    def current_option(self) -> str:
        engine = self._manager.engine
        return engine.modes[engine.state["mode"]]["name"]

    async def async_select_option(self, option: str) -> None:
        trusted = self._context is not None and self._context.user_id is None
        await self._manager.async_set_mode(option, trusted=trusted)
