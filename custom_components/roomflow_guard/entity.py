"""Base class of all entities."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, VERSION
from .manager import RoomFlowGuardManager


class GuardEntity(Entity):
    """An entity that follows the state of the manager."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: RoomFlowGuardManager, entry_id: str, key: str) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)}, name="RoomFlow Guard", sw_version=VERSION)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.add_listener(self._handle_update))
        self.async_on_remove(self._manager.add_config_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
