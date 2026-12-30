"""End-to-end tests inside Home Assistant: entities, codes, chains, doors, websocket and storage."""

from __future__ import annotations

import sys
from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.roomflow_guard.manager import GuardError
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

DOMAIN = "roomflow_guard"
DOOR = "binary_sensor.door"
WINDOW = "binary_sensor.window"
MOTION = "binary_sensor.motion"
SMOKE = "binary_sensor.smoke"
HOUSE = "alarm_control_panel.roomflow_guard_house"
CLASSES = {DOOR: "door", WINDOW: "window", MOTION: "motion", SMOKE: "smoke"}


@pytest.fixture
async def guard(hass: HomeAssistant, freezer):
    hass.config.components.update({"http", "frontend", "panel_custom"})
    hass.http = MagicMock(async_register_static_paths=AsyncMock())
    assert await async_setup_component(hass, "websocket_api", {})
    areas = ar.async_get(hass)
    stairs = areas.async_create("Treppenhaus").id
    living = areas.async_create("Wohnzimmer").id
    registry = er.async_get(hass)
    for entity_id, area in ((DOOR, stairs), (WINDOW, living), (MOTION, living), (SMOKE, living)):
        entry = registry.async_get_or_create(
            "binary_sensor",
            "test",
            entity_id,
            suggested_object_id=entity_id.split(".")[1],
            original_device_class=CLASSES[entity_id],
        )
        registry.async_update_entity(entry.entity_id, area_id=area)
        hass.states.async_set(entity_id, "off", {"device_class": CLASSES[entity_id], "friendly_name": entity_id})
    for entity_id in ("light.a", "siren.a", "siren.nursery", "lock.front", "media_player.a", "tts.a"):
        hass.states.async_set(entity_id, "off")
    calls = {
        name: async_mock_service(hass, *name.split("."))
        for name in (
            "notify.mobile_app_alex",
            "notify.mobile_app_kim",
            "notify.signal_nachbar",
            "light.turn_on",
            "light.turn_off",
            "siren.turn_on",
            "siren.turn_off",
            "scene.create",
            "scene.turn_on",
            "media_player.volume_set",
            "tts.speak",
            "lock.unlock",
            "lock.lock",
            "automation.trigger",
        )
    }
    entry = MockConfigEntry(domain=DOMAIN, title="RoomFlow Guard", unique_id=DOMAIN)
    entry.add_to_hass(hass)
    with (
        patch("homeassistant.components.panel_custom.async_register_panel", AsyncMock()),
        patch("homeassistant.components.frontend.add_extra_js_url"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    manager = entry.runtime_data

    async def tick(seconds: float) -> None:
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()

    async def configure(**settings) -> None:
        raw = deepcopy(manager.config)
        raw["settings"] = {
            **raw["settings"],
            "trial": False,
            "tts_entity": "tts.a",
            "address": "Musterweg 1",
            "phone": "000",
            **settings,
        }
        raw["rooms"][living].update(lights=["light.a"], sirens=["siren.a"], speakers=["media_player.a"])
        raw["rooms"][stairs].update(sirens=["siren.nursery"], siren_allowed=False)
        raw["groups"] = [
            {"id": "entry", "name": "Treppenhaus", "rooms": [stairs]},
            {"id": "flat", "name": "Wohnung", "rooms": [living]},
        ]
        raw["doors"] = [
            {
                "id": "front",
                "name": "Haustüre",
                "entity_id": "lock.front",
                "groups": ["entry"],
                "speakers": ["media_player.a"],
            }
        ]
        raw["people"] = [
            {"id": "alex", "name": "Alex", "notify": ["mobile_app_alex"]},
            {"id": "kim", "name": "Kim", "notify": ["mobile_app_kim"]},
            {
                "id": "nb",
                "name": "Nachbar",
                "kind": "neighbour",
                "notify": ["signal_nachbar"],
                "can_disarm": True,
                "groups": ["entry"],
                "doors": ["front"],
                "doors_only_on_alarm": True,
            },
        ]
        await manager.async_save_config(raw)
        await manager.async_set_code("alex", "1234")
        await manager.async_set_code("alex", "9999", duress=True)
        await manager.async_set_code("nb", "5555")
        await hass.async_block_till_done()

    return MagicMock(
        manager=manager, calls=calls, tick=tick, configure=configure, entry=entry, stairs=stairs, living=living
    )


def texts(calls):
    return [c.data["message"] for c in calls]


async def test_suggested_setup_and_entities(hass: HomeAssistant, guard):
    config = deepcopy(guard.manager.config)
    assert config["settings"]["trial"]
    assert config["rooms"][guard.living]["sensors"][SMOKE]["role"] == "smoke"
    assert hass.states.get(HOUSE).state == "disarmed", hass.states.async_entity_ids()
    assert hass.states.get("select.roomflow_guard_house_mode").state == "Normal"
    assert hass.states.get("binary_sensor.roomflow_guard_alarm_active").state == "off"
    assert guard.manager.checks()


async def test_trial_run_does_nothing(hass: HomeAssistant, guard):
    hass.states.async_set(SMOKE, "on", {"device_class": "smoke"})
    await hass.async_block_till_done()
    assert hass.states.get(HOUSE).state == "triggered"
    assert not any(guard.calls[c] for c in guard.calls)
    assert any(line["type"] == "trial_step" for line in guard.manager.log)


async def test_full_intrusion(hass: HomeAssistant, guard):
    await guard.configure()
    calls = guard.calls
    await guard.manager.async_set_mode("away", skip_delay=True)
    assert hass.states.get(HOUSE).state == "armed_away"
    hass.states.async_set(WINDOW, "on", {"friendly_name": "Fenster"})
    await hass.async_block_till_done()
    assert hass.states.get(HOUSE).state == "pending"
    assert len(calls["tts.speak"]) == 1

    await guard.tick(46)
    assert hass.states.get(HOUSE).state == "triggered"
    data = calls["notify.mobile_app_alex"][0].data
    assert "Wohnzimmer" in data["message"]
    assert data["data"]["channel"] == "alarm_stream"
    assert any(a["action"] == "ROOMFLOW_GUARD_ACK_intrusion" for a in data["data"]["actions"])
    assert calls["light.turn_on"] and calls["scene.create"]
    assert not calls["siren.turn_on"]

    hass.states.async_set(MOTION, "on")
    await hass.async_block_till_done()
    await guard.tick(11)
    assert [c.data["entity_id"] for c in calls["siren.turn_on"]] == [["siren.a"]]
    assert not calls["notify.signal_nachbar"]
    await guard.tick(175)
    assert "Musterweg 1" in texts(calls["notify.signal_nachbar"])[0]

    with pytest.raises(GuardError):
        await guard.manager.async_disarm(code="0000")
    await guard.manager.async_disarm(code="1234")
    await hass.async_block_till_done()
    assert hass.states.get(HOUSE).state == "disarmed"
    assert calls["siren.turn_off"] and calls["scene.turn_on"]
    assert (
        "beendet" in texts(calls["notify.signal_nachbar"])[-1] or "ended" in texts(calls["notify.signal_nachbar"])[-1]
    )
    lights = len(calls["light.turn_on"]) + len(calls["light.turn_off"])
    await guard.tick(5)
    assert len(calls["light.turn_on"]) + len(calls["light.turn_off"]) == lights


async def test_sirens_stay_off_where_forbidden(hass: HomeAssistant, guard):
    await guard.configure()
    await guard.manager.async_set_mode("away", skip_delay=True)
    hass.states.async_set(DOOR, "on")
    await hass.async_block_till_done()
    await guard.tick(46)
    hass.states.async_set(MOTION, "on")
    await hass.async_block_till_done()
    await guard.tick(11)
    assert "siren.nursery" not in [e for c in guard.calls["siren.turn_on"] for e in c.data["entity_id"]]


async def test_code_rules(hass: HomeAssistant, guard):
    await guard.configure()
    manager = guard.manager
    await manager.async_set_mode("away", skip_delay=True)
    with pytest.raises(GuardError) as err:
        await manager.async_set_mode("night")
    assert err.value.key == "code_required"
    with pytest.raises(GuardError) as err:
        await manager.async_save_config(manager.config)
    assert err.value.key == "armed"
    with pytest.raises(GuardError) as err:
        await manager.async_disarm(code="5555")
    assert err.value.key == "not_allowed"
    # Automations need the explicit permission.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "disarm", {}, blocking=True, context=Context())
    manager.config["settings"]["trust_automations"] = True
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "disarm", {}, blocking=True, context=Context(user_id="abc"))
    await hass.services.async_call(DOMAIN, "disarm", {}, blocking=True, context=Context())
    assert hass.states.get(HOUSE).state == "disarmed"


async def test_lockout(hass: HomeAssistant, guard, freezer):
    await guard.configure()
    for _ in range(4):
        with pytest.raises(GuardError) as err:
            await guard.manager.async_enter_code("0000")
        assert err.value.key == "wrong_code"
    with pytest.raises(GuardError) as err:
        await guard.manager.async_enter_code("0000")
    assert err.value.key == "locked"
    with pytest.raises(GuardError):
        await guard.manager.async_enter_code("1234")
    freezer.tick(61)
    assert (await guard.manager.async_enter_code("1234"))["name"] == "Alex"


async def test_neighbour_code_opens_the_door_only_during_an_alarm(hass: HomeAssistant, guard):
    await guard.configure()
    manager = guard.manager
    await manager.async_enter_code("5555")
    await hass.async_block_till_done()
    assert not guard.calls["lock.unlock"]
    await manager.async_set_mode("away", skip_delay=True)
    hass.states.async_set(DOOR, "on")
    await hass.async_block_till_done()
    await guard.tick(46)
    result = await manager.async_enter_code("5555")
    await hass.async_block_till_done()
    assert result["done"] == ["disarmed", "door_opened"]
    assert guard.calls["lock.unlock"]
    assert hass.states.get("alarm_control_panel.roomflow_guard_wohnung").state == "armed_away"
    await guard.tick(121)
    assert guard.calls["lock.lock"]


async def test_duress_code(hass: HomeAssistant, guard):
    await guard.configure()
    await guard.manager.async_set_mode("away", skip_delay=True)
    log = len(guard.manager.log)
    await guard.manager.async_enter_code("9999")
    await hass.async_block_till_done()
    assert hass.states.get(HOUSE).state == "disarmed"
    assert len(guard.calls["notify.mobile_app_kim"]) == 1
    assert not guard.calls["notify.mobile_app_alex"]
    assert [line["type"] for line in guard.manager.log[log:]] == ["disarmed"]


async def test_delivery_code_works_once(hass: HomeAssistant, guard):
    await guard.configure()
    manager = guard.manager
    await manager.async_set_mode("away", skip_delay=True)
    with pytest.raises(GuardError):
        await manager.async_create_delivery("Post", "front", 4, code=None)
    result = await manager.async_create_delivery("Post", "front", 4, code="1234")
    assert result["code"].isdigit()
    assert result["code"] not in str(manager.codes) + str(manager.config)
    assert (await manager.async_enter_code(result["code"]))["done"] == ["door_opened"]
    await hass.async_block_till_done()
    assert guard.calls["lock.unlock"] and guard.calls["tts.speak"]
    assert hass.states.get(HOUSE).state == "armed_away"
    with pytest.raises(GuardError):
        await manager.async_enter_code(result["code"])


async def test_acknowledge_from_phone_and_dashboard(hass: HomeAssistant, guard):
    await guard.configure()
    await guard.manager.async_set_mode("away", skip_delay=True)
    hass.states.async_set(WINDOW, "on")
    await hass.async_block_till_done()
    await guard.tick(46)
    with pytest.raises(GuardError) as err:
        await guard.manager.async_acknowledge("Tablet")
    assert err.value.key == "code_required"
    hass.bus.async_fire("mobile_app_notification_action", {"action": "ROOMFLOW_GUARD_ACK_intrusion"})
    await hass.async_block_till_done()
    assert guard.manager.engine.state["incidents"]["intrusion"]["acknowledged_by"] == "App"
    await guard.tick(200)
    assert not guard.calls["notify.signal_nachbar"]


async def test_guest_mode_blocks_automations(hass: HomeAssistant, guard):
    await guard.configure()
    await guard.manager.async_set_mode("guests")
    await hass.services.async_call(DOMAIN, "set_mode", {"mode": "Away"}, blocking=True)
    assert hass.states.get(HOUSE).state == "disarmed"
    await guard.manager.async_set_mode("away", skip_delay=True)
    assert hass.states.get(HOUSE).state == "armed_away"


async def test_standard_panel_card(hass: HomeAssistant, guard):
    await guard.configure()
    target = {"entity_id": HOUSE}
    await hass.services.async_call("alarm_control_panel", "alarm_arm_night", target, blocking=True)
    assert hass.states.get(HOUSE).state == "armed_night"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("alarm_control_panel", "alarm_disarm", {**target, "code": "1111"}, blocking=True)
    await hass.services.async_call("alarm_control_panel", "alarm_disarm", {**target, "code": "1234"}, blocking=True)
    assert hass.states.get(HOUSE).state == "disarmed"


async def test_automation_and_event_steps(hass: HomeAssistant, guard):
    await guard.configure()
    config = deepcopy(guard.manager.config)
    config["chains"]["notice"] = [
        {"id": "a", "type": "run", "entities": ["automation.mine"]},
        {"id": "b", "type": "event", "event_name": "signal"},
    ]
    config["groups"][0]["rules"] = {"normal": {"shell": "notice"}}
    await guard.manager.async_save_config(config)
    hass.states.async_set(DOOR, "on")
    await hass.async_block_till_done()
    assert guard.calls["automation.trigger"][0].data["entity_id"] == "automation.mine"
    state = hass.states.get("event.roomflow_guard_event")
    assert state.attributes["event_type"] == "step" and state.attributes["name"] == "signal"


async def test_failing_notification_does_not_stop_the_chain(hass: HomeAssistant, guard):
    await guard.configure()
    config = deepcopy(guard.manager.config)
    config["people"][0]["notify"] = ["mobile_app_gone"]
    await guard.manager.async_save_config(config)
    hass.states.async_set(SMOKE, "on")
    await hass.async_block_till_done()
    assert guard.calls["notify.mobile_app_kim"] and guard.calls["light.turn_on"]
    assert any(line["type"] == "failed" for line in guard.manager.log)


async def test_state_survives_reload(hass: HomeAssistant, guard):
    await guard.configure()
    await guard.manager.async_set_mode("away", skip_delay=True)
    with (
        patch("homeassistant.components.panel_custom.async_register_panel", AsyncMock()),
        patch("homeassistant.components.frontend.async_remove_panel"),
    ):
        assert await hass.config_entries.async_unload(guard.entry.entry_id)
        hass.states.async_set(WINDOW, "on")
        assert await hass.config_entries.async_setup(guard.entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(HOUSE).state == "pending"
    assert (await guard.entry.runtime_data.async_enter_code("1234"))["done"] == ["disarmed"]


async def test_picture_is_saved(hass: HomeAssistant, guard, tmp_path):
    await guard.configure()
    hass.config.media_dirs = {"local": str(tmp_path)}
    hass.states.async_set("camera.a", "idle")
    guard.manager.engine.rooms[guard.living]["cameras"] = ["camera.a"]
    # The camera integration needs image libraries that a test environment does not have.
    camera = MagicMock(async_get_image=AsyncMock(return_value=MagicMock(content=b"jpg")))
    with patch.dict(sys.modules, {"homeassistant.components.camera": camera}):
        hass.states.async_set(SMOKE, "on")
        await hass.async_block_till_done(wait_background_tasks=True)
    files = list((tmp_path / DOMAIN).iterdir())
    assert len(files) == 1
    assert guard.calls["notify.mobile_app_alex"][0].data["data"]["image"].endswith(files[0].name)


async def test_status_has_no_secrets(hass: HomeAssistant, guard):
    await guard.configure()
    status = str(guard.manager.status(admin=True))
    assert "$2b$" not in status
    assert "checks" not in guard.manager.status(admin=False)
