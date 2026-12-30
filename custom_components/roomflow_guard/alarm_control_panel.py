"""Alarm control panels: one for the house and one per group."""

from __future__ import annotations

from typing import Any

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RoomFlowGuardConfigEntry
from .const import HOUSE
from .entity import GuardEntity
from .manager import RoomFlowGuardManager

_FEATURES = {
    "armed_home": AlarmControlPanelEntityFeature.ARM_HOME,
    "armed_away": AlarmControlPanelEntityFeature.ARM_AWAY,
    "armed_night": AlarmControlPanelEntityFeature.ARM_NIGHT,
    "armed_vacation": AlarmControlPanelEntityFeature.ARM_VACATION,
    "armed_custom_bypass": AlarmControlPanelEntityFeature.ARM_CUSTOM_BYPASS,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomFlowGuardConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the panels and follow changes of the groups."""
    manager = entry.runtime_data
    async_add_entities([GuardPanel(manager, entry.entry_id, HOUSE)])
    known: dict[str, GuardPanel] = {}

    @callback
    def sync() -> None:
        registry = er.async_get(hass)
        for group_id in [g for g in known if g not in manager.engine.groups]:
            entity = known.pop(group_id)
            if entity.entity_id:
                registry.async_remove(entity.entity_id)
        new = [GuardPanel(manager, entry.entry_id, f"group:{g}") for g in manager.engine.groups if g not in known]
        for entity in new:
            known[entity.scope.removeprefix("group:")] = entity
        if new:
            async_add_entities(new)

    sync()
    entry.async_on_unload(manager.add_config_listener(sync))


class GuardPanel(GuardEntity, AlarmControlPanelEntity):
    """Arms and disarms the house or a group."""

    def __init__(self, manager: RoomFlowGuardManager, entry_id: str, scope: str) -> None:
        super().__init__(manager, entry_id, f"panel_{scope.replace(':', '_')}")
        self.scope = scope
        if scope == HOUSE:
            self._attr_translation_key = "house"
        else:
            self._attr_name = manager.scope_name(scope)

    @callback
    def _handle_update(self) -> None:
        if not self._manager.engine.scope_exists(self.scope):
            return
        if self.scope != HOUSE:
            self._attr_name = self._manager.scope_name(self.scope)
        super()._handle_update()

    @property
    def alarm_state(self) -> AlarmControlPanelState:
        return AlarmControlPanelState(self._manager.engine.panel_state(self.scope))

    @property
    def supported_features(self) -> AlarmControlPanelEntityFeature:
        features = AlarmControlPanelEntityFeature(0)
        for mode in self._manager.config["modes"]:
            features |= _FEATURES.get(mode["ha_state"], AlarmControlPanelEntityFeature(0))
        return features

    @property
    def code_format(self) -> CodeFormat | None:
        return CodeFormat.NUMBER if self._manager.codes_active() else None

    @property
    def code_arm_required(self) -> bool:
        return self._manager.codes_active() and self._manager.config["settings"]["arm_code_required"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        manager = self._manager
        engine = manager.engine
        rooms = engine.scope_rooms(self.scope)
        return {
            "mode": engine.modes[engine.state["overrides"].get(self.scope, engine.state["mode"])]["name"],
            "partially_armed": engine.partially_armed() if self.scope == HOUSE else None,
            "open_sensors": [s for s in manager.open_now() if engine.sensor_room[s] in rooms],
            "bypassed_sensors": [s for s in engine.state["bypassed"] if engine.sensor_room.get(s) in rooms],
            "trial": manager.config["settings"]["trial"],
        }

    def _trusted(self) -> bool:
        return self._context is not None and self._context.user_id is None

    async def _arm(self, ha_state: str, code: str | None) -> None:
        mode = next(m["id"] for m in self._manager.config["modes"] if m["ha_state"] == ha_state)
        await self._manager.async_set_mode(mode, self.scope, code=code or None, trusted=self._trusted())

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self._manager.async_disarm(self.scope, code=code or None, trusted=self._trusted())

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        await self._arm("armed_home", code)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self._arm("armed_away", code)

    async def async_alarm_arm_night(self, code: str | None = None) -> None:
        await self._arm("armed_night", code)

    async def async_alarm_arm_vacation(self, code: str | None = None) -> None:
        await self._arm("armed_vacation", code)

    async def async_alarm_arm_custom_bypass(self, code: str | None = None) -> None:
        await self._arm("armed_custom_bypass", code)
