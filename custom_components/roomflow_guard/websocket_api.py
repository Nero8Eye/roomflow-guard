"""Websocket commands used by the panel and the dashboard card."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .config import ConfigError
from .const import DOMAIN, HOUSE
from .manager import GuardError, RoomFlowGuardManager
from .texts import text

_Handler = Callable[[RoomFlowGuardManager, websocket_api.ActiveConnection, dict[str, Any]], Awaitable[Any]]


def _manager(hass: HomeAssistant) -> RoomFlowGuardManager | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


async def _respond(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any], handler: _Handler
) -> None:
    """Run a handler and translate refusals into websocket errors."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", text(hass.config.language, "err.not_loaded"))
        return
    try:
        connection.send_result(msg["id"], await handler(manager, connection, msg))
    except GuardError as err:
        connection.send_error(msg["id"], err.key, str(err))
    except ConfigError as err:
        connection.send_error(msg["id"], "invalid_config", str(err))


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all commands of this integration."""
    for command in (ws_get_config, ws_save_config, ws_subscribe, ws_action, ws_set_code, ws_simulate, ws_test_step):
        websocket_api.async_register_command(hass, command)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_config"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get_config(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the configuration and everything that can be selected."""

    async def handler(manager: RoomFlowGuardManager, *_: Any) -> Any:
        return {"config": manager.config, "discovery": manager.refresh_discovery()}

    await _respond(hass, connection, msg, handler)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/save_config", vol.Required("config"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_config(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Validate, store and apply a configuration."""

    async def handler(manager: RoomFlowGuardManager, *_: Any) -> Any:
        return {"config": await manager.async_save_config(msg["config"])}

    await _respond(hass, connection, msg, handler)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send the live status now and after every change."""
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", text(hass.config.language, "err.not_loaded"))
        return
    admin = connection.user.is_admin

    last: dict[str, Any] = {}

    @callback
    def push() -> None:
        # Sensors report often; only send what the frontend would show differently.
        status = manager.status(admin)
        now = status.pop("now")
        if status != last:
            last.clear()
            last.update(status)
            connection.send_message(websocket_api.event_message(msg["id"], {"now": now, **status}))

    unsub = [manager.add_listener(push), manager.add_config_listener(push)]

    @callback
    def remove() -> None:
        for item in unsub:
            item()

    connection.subscriptions[msg["id"]] = remove
    connection.send_result(msg["id"])
    push()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/action",
        vol.Required("action"): vol.In(
            ("set_mode", "disarm", "enter_code", "acknowledge", "panic", "skip_delay", "open_door", "delivery")
        ),
        vol.Optional("mode"): str,
        vol.Optional("scope", default=HOUSE): str,
        vol.Optional("code"): vol.Any(str, None),
        vol.Optional("force", default=False): bool,
        vol.Optional("door", default=""): str,
        vol.Optional("name", default=""): str,
        vol.Optional("hours", default=12): vol.All(int, vol.Range(min=1, max=336)),
    }
)
@websocket_api.async_response
async def ws_action(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Run an action from the dashboard. Codes are checked by the manager, also for administrators."""

    async def handler(manager: RoomFlowGuardManager, *_: Any) -> Any:
        action = msg["action"]
        code = msg.get("code") or None
        user = connection.user.name or ""
        if action == "set_mode":
            await manager.async_set_mode(msg.get("mode", ""), msg["scope"], code=code, force=msg["force"], name=user)
        elif action == "disarm":
            await manager.async_disarm(msg["scope"], code=code, name=user)
        elif action == "enter_code":
            return await manager.async_enter_code(code or "")
        elif action == "acknowledge":
            await manager.async_acknowledge(user, code=code)
        elif action == "panic":
            await manager.async_panic(user)
        elif action == "skip_delay":
            await manager.async_skip_delay()
        elif action == "open_door":
            await manager.async_open_door(msg["door"], code=code)
        elif action == "delivery":
            return await manager.async_create_delivery(msg["name"][:60], msg["door"], msg["hours"], code=code)
        return {}

    await _respond(hass, connection, msg, handler)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_code",
        vol.Required("person"): str,
        vol.Optional("code"): vol.Any(str, None),
        vol.Optional("duress", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_code(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Set or remove the code of a person."""

    async def handler(manager: RoomFlowGuardManager, *_: Any) -> Any:
        await manager.async_set_code(msg["person"], msg.get("code") or None, msg["duress"])
        return {}

    await _respond(hass, connection, msg, handler)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/simulate", vol.Required("entity_id"): str, vol.Required("mode"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_simulate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Explain what a sensor would cause in a mode."""

    async def handler(manager: RoomFlowGuardManager, *_: Any) -> Any:
        return manager.engine.simulate(msg["entity_id"], manager.resolve_mode(msg["mode"]))

    await _respond(hass, connection, msg, handler)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/test_step",
        vol.Required("kind"): str,
        vol.Required("step"): str,
        vol.Optional("room"): vol.Any(str, None),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_test_step(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Really carry out one step for a few seconds."""

    async def handler(manager: RoomFlowGuardManager, *_: Any) -> Any:
        await manager.async_test_step(msg["kind"], msg["step"], msg.get("room"))
        return {}

    await _respond(hass, connection, msg, handler)
