"""RoomFlow Guard: room based alarm system with groups, house modes, personal codes and escalation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CARD_FILE, DOMAIN, HOUSE, PANEL_ELEMENT, PANEL_FILE, PANEL_URL_PATH, STATIC_URL, VERSION
from .manager import GuardError, RoomFlowGuardManager
from .texts import text
from .websocket_api import async_register_websocket_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = ["alarm_control_panel", "binary_sensor", "button", "event", "select", "sensor"]

type RoomFlowGuardConfigEntry = ConfigEntry[RoomFlowGuardManager]

_FRONTEND_DIR = Path(__file__).parent / "frontend"
_STATIC_REGISTERED = f"{DOMAIN}_static_registered"

_CODE = vol.All(vol.Coerce(str), cv.string)
_SCHEMA_MODE = vol.Schema(
    {
        vol.Required("mode"): cv.string,
        vol.Optional("scope", default=HOUSE): cv.string,
        vol.Optional("code"): _CODE,
        vol.Optional("force", default=False): cv.boolean,
        vol.Optional("skip_delay", default=False): cv.boolean,
    }
)
_SCHEMA_DISARM = vol.Schema({vol.Optional("scope", default=HOUSE): cv.string, vol.Optional("code"): _CODE})
_SCHEMA_CODE = vol.Schema({vol.Required("code"): _CODE})
_SCHEMA_OPTIONAL_CODE = vol.Schema({vol.Optional("code"): _CODE})
_SCHEMA_DOOR = vol.Schema({vol.Required("door"): cv.string, vol.Optional("code"): _CODE})
_SCHEMA_EMPTY = vol.Schema({})


def _require_manager(hass: HomeAssistant) -> RoomFlowGuardManager:
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        return entry.runtime_data
    raise GuardError("not_loaded", text(hass.config.language, "err.not_loaded"))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the websocket API, the static files, the dashboard card and the actions."""
    async_register_websocket_commands(hass)
    if not hass.data.get(_STATIC_REGISTERED):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(_FRONTEND_DIR), cache_headers=False)]
        )
        frontend.add_extra_js_url(hass, f"{STATIC_URL}/{CARD_FILE}?v={VERSION}")
        hass.data[_STATIC_REGISTERED] = True

    def trusted(call: ServiceCall) -> bool:
        """Calls without a user come from automations."""
        return call.context.user_id is None

    async def caller(call: ServiceCall) -> str:
        user = await hass.auth.async_get_user(call.context.user_id) if call.context.user_id else None
        return (user.name or "") if user else "Automation"

    async def set_mode(call: ServiceCall) -> None:
        data: dict[str, Any] = call.data
        await _require_manager(hass).async_set_mode(
            data["mode"],
            data["scope"],
            code=data.get("code"),
            force=data["force"],
            skip_delay=data["skip_delay"],
            trusted=trusted(call),
            name=await caller(call),
        )

    async def disarm(call: ServiceCall) -> None:
        await _require_manager(hass).async_disarm(
            call.data["scope"], code=call.data.get("code"), trusted=trusted(call), name=await caller(call)
        )

    async def enter_code(call: ServiceCall) -> ServiceResponse:
        return await _require_manager(hass).async_enter_code(call.data["code"])

    async def acknowledge(call: ServiceCall) -> None:
        await _require_manager(hass).async_acknowledge(
            await caller(call), code=call.data.get("code"), trusted=trusted(call)
        )

    async def panic(call: ServiceCall) -> None:
        await _require_manager(hass).async_panic(await caller(call))

    async def skip_delay(call: ServiceCall) -> None:
        await _require_manager(hass).async_skip_delay()

    async def open_door(call: ServiceCall) -> None:
        await _require_manager(hass).async_open_door(
            call.data["door"], code=call.data.get("code"), trusted=trusted(call)
        )

    register = hass.services.async_register
    register(DOMAIN, "set_mode", set_mode, schema=_SCHEMA_MODE)
    register(DOMAIN, "disarm", disarm, schema=_SCHEMA_DISARM)
    register(DOMAIN, "enter_code", enter_code, schema=_SCHEMA_CODE, supports_response=SupportsResponse.OPTIONAL)
    register(DOMAIN, "acknowledge", acknowledge, schema=_SCHEMA_OPTIONAL_CODE)
    register(DOMAIN, "panic", panic, schema=_SCHEMA_EMPTY)
    register(DOMAIN, "skip_delay", skip_delay, schema=_SCHEMA_EMPTY)
    register(DOMAIN, "open_door", open_door, schema=_SCHEMA_DOOR)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RoomFlowGuardConfigEntry) -> bool:
    """Start the manager and register the panel."""
    manager = RoomFlowGuardManager(hass)
    await manager.async_start()
    entry.runtime_data = manager
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{STATIC_URL}/{PANEL_FILE}?v={VERSION}",
        sidebar_title="RoomFlow Guard",
        sidebar_icon="mdi:shield-home",
        require_admin=True,
        config={},
        embed_iframe=False,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RoomFlowGuardConfigEntry) -> bool:
    """Stop the manager and remove the panel."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    return unloaded
