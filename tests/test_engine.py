"""Tests of the alarm logic without Home Assistant."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.roomflow_guard.codes import find_code, hash_code, in_window, is_valid
from custom_components.roomflow_guard.config import ConfigError, default_config, normalize
from custom_components.roomflow_guard.engine import Engine, new_state

DOOR = "binary_sensor.door"
HALL = "binary_sensor.hall"
WINDOW = "binary_sensor.window"
MOTION = "binary_sensor.motion"
SMOKE = "binary_sensor.smoke"
SMOKE2 = "binary_sensor.smoke2"
CAM = "binary_sensor.cam_person"
CONTACT = "binary_sensor.contact"


def make(**changes):
    raw = default_config("de")
    raw["rooms"] = {
        "stairs": {"sensors": {DOOR: {"role": "shell"}, HALL: {"role": "interior"}}},
        "living": {
            "sensors": {
                WINDOW: {"role": "shell", "exit_ok": False},
                MOTION: {"role": "interior"},
                SMOKE: {"role": "smoke"},
                SMOKE2: {"role": "smoke"},
            }
        },
        "attic": {"sensors": {CAM: {"role": "person"}}},
    }
    raw["groups"] = [
        {"id": "entry", "name": "Treppenhaus", "rooms": ["stairs"]},
        {"id": "flat", "name": "Wohnung", "rooms": ["living"]},
        {"id": "top", "name": "Estrich", "rooms": ["attic"]},
    ]
    raw["doors"] = [
        {"id": "front", "name": "Haustüre", "entity_id": "lock.front", "contact": CONTACT, "groups": ["entry"]}
    ]
    for key, value in changes.items():
        if key == "sensors":
            for entity, extra in value.items():
                for room in raw["rooms"].values():
                    if entity in room["sensors"]:
                        room["sensors"][entity].update(extra)
        else:
            raw[key] = value
    engine = Engine(normalize(raw), new_state("normal"), lambda ts: datetime.fromtimestamp(ts, UTC))
    for sensor in (DOOR, HALL, WINDOW, MOTION, SMOKE, SMOKE2, CAM, CONTACT):
        engine.sensor_changed(sensor, False, 0)
    return engine


def events(effects):
    return [e["event"] for e in effects if e["type"] == "event"]


def steps(effects):
    return [e["step"]["id"] for e in effects if e["type"] == "step"]


def armed(engine, mode="away", now=0):
    blocking, _ = engine.arm("house", mode, now, skip_delay=True)
    assert not blocking
    return engine


def test_default_config_is_stable():
    config = default_config("de")
    assert normalize(config) == config


def test_disarmed_ignores_intrusion_but_not_smoke():
    engine = make()
    assert engine.sensor_changed(DOOR, True, 10) == []
    effects = engine.sensor_changed(SMOKE, True, 11)
    assert "alarm" in events(effects)
    assert {"speak", "light", "notify"} <= set(steps(effects))
    assert engine.panel_state("house") == "triggered"


def test_exit_delay_then_armed():
    engine = make()
    blocking, effects = engine.arm("house", "away", 0)
    assert not blocking and events(effects) == ["arming"]
    assert engine.panel_state("house") == "arming"
    assert engine.sensor_changed(HALL, True, 5) == []
    assert engine.next_deadline(5) == 60
    assert events(engine.process(60)) == ["armed"]
    assert engine.panel_state("house") == "armed_away"


def test_open_window_blocks_arming_unless_forced():
    engine = make()
    engine.sensor_changed(WINDOW, True, 1)
    blocking, effects = engine.arm("house", "away", 2)
    assert blocking == [WINDOW] and events(effects) == ["arm_failed"]
    assert engine.state["mode"] == "normal"
    blocking, _ = engine.arm("house", "away", 3, force=True, skip_delay=True)
    assert not blocking and engine.state["bypassed"] == {WINDOW: "disarm"}
    engine.sensor_changed(WINDOW, False, 4)
    assert engine.sensor_changed(WINDOW, True, 5) == []


def test_door_left_open_during_exit_fails():
    engine = make()
    engine.sensor_changed(DOOR, True, 1)
    assert engine.arm("house", "away", 2)[0] == []
    assert "arm_failed" in events(engine.process(62))
    assert engine.panel_state("house") == "disarmed"


def test_allow_open_is_watched_after_closing():
    engine = make(sensors={WINDOW: {"allow_open": True}})
    engine.sensor_changed(WINDOW, True, 1)
    armed(engine, now=2)
    engine.sensor_changed(WINDOW, False, 3)
    assert "prealarm" in events(engine.sensor_changed(WINDOW, True, 4))


def test_arm_after_closing_shortens_exit_delay():
    engine = make(sensors={DOOR: {"arm_on_close": True}})
    engine.arm("house", "away", 0)
    engine.sensor_changed(DOOR, True, 5)
    engine.sensor_changed(DOOR, False, 8)
    assert engine.state["arming"]["until"] == 13


def test_prealarm_alarm_and_escalation():
    engine = armed(make())
    effects = engine.sensor_changed(DOOR, True, 100)
    assert events(effects) == ["prealarm"] and steps(effects) == ["speak"]
    assert engine.panel_state("house") == "pending"
    assert engine.panel_state("group:entry") == "pending"
    assert engine.panel_state("group:flat") == "armed_away"

    effects = engine.process(145)
    assert events(effects) == ["alarm"] and steps(effects) == ["light", "notify"]
    assert steps(engine.process(155)) == []  # the siren waits for a second sensor
    assert steps(engine.sensor_changed(HALL, True, 160)) == ["siren", "blink"]
    assert steps(engine.process(205)) == ["second"]
    assert steps(engine.process(325)) == ["neighbours"]
    assert steps(engine.process(445)) == ["siren_off", "remind"]
    assert engine.next_deadline(445) is None


def test_acknowledge_stops_escalation_but_not_the_alarm():
    engine = armed(make())
    engine.sensor_changed(DOOR, True, 100)
    engine.process(145)
    assert events(engine.acknowledge("Kim")) == ["acknowledged"]
    assert steps(engine.process(600)) == ["siren_off"]
    assert engine.panel_state("house") == "triggered"


def test_disarm_ends_incident():
    engine = armed(make())
    engine.sensor_changed(DOOR, True, 100)
    assert events(engine.disarm("house", 110, by="Alex")) == ["all_clear", "disarmed"]
    assert engine.process(500) == []
    assert engine.panel_state("house") == "disarmed"


def test_night_ignores_motion_inside():
    engine = armed(make(), "night")
    assert engine.sensor_changed(MOTION, True, 10) == []
    assert "prealarm" in events(engine.sensor_changed(WINDOW, True, 11))


def test_inheritance_and_strictest_group():
    raw = make().config
    raw["groups"][2]["rules"] = {"night": {"interior": "notice"}}
    raw["groups"].append(
        {"id": "extra", "name": "Extra", "rooms": ["attic"], "rules": {"night": {"interior": "instant"}}}
    )
    engine = make(groups=raw["groups"])
    assert engine.reaction("attic", "interior", "night") == ("instant", "night")
    assert engine.reaction("attic", "shell", "night") == ("delayed", "night")
    engine.rooms["attic"]["rules"] = {"night": {"interior": "light"}}
    assert engine.reaction("attic", "interior", "night") == ("light", "night")


def test_disarmed_mode_never_raises_an_alarm():
    raw = make().config
    raw["groups"][0]["rules"] = {"normal": {"shell": "instant"}}
    engine = make(groups=raw["groups"])
    effects = engine.sensor_changed(DOOR, True, 10)
    assert events(effects) == ["notice"]
    engine.sensor_changed(DOOR, False, 11)
    assert engine.sensor_changed(DOOR, True, 12) == []  # repeated notices are muted


def test_group_and_room_overrides():
    engine = make()
    engine.arm("group:flat", "away", 0, skip_delay=True)
    assert engine.panel_state("group:flat") == "armed_away"
    assert engine.panel_state("house") == "armed_custom_bypass"
    assert engine.partially_armed()
    assert engine.sensor_changed(DOOR, True, 5) == []
    engine.sensor_changed(WINDOW, True, 6)
    assert events(engine.disarm("group:flat", 7)) == ["all_clear", "disarmed"]
    armed(engine, now=8) if not engine.open_sensors("house", "away") else None
    engine.sensor_changed(WINDOW, False, 9)
    engine.sensor_changed(DOOR, False, 9)
    armed(engine, now=10)
    engine.disarm("room:living", 11)
    assert engine.sensor_changed(MOTION, True, 12) == []
    assert "prealarm" in events(engine.sensor_changed(HALL, True, 13))


def test_weaker_detection():
    engine = make()
    assert not engine.is_weaker("house", "night")
    armed(engine, "night")
    assert not engine.is_weaker("house", "away")
    armed(engine, "away")
    assert engine.is_weaker("house", "night")
    assert engine.is_weaker("group:flat", "normal")


def test_pair_needs_two_sensors():
    engine = armed(make(pairs=[{"id": "p", "name": "Flur", "sensors": [HALL, DOOR], "seconds": 30}]))
    assert engine.sensor_changed(HALL, True, 10) == []
    engine.sensor_changed(HALL, False, 11)
    assert engine.sensor_changed(DOOR, True, 50) == []
    assert "prealarm" in events(engine.sensor_changed(HALL, True, 60))


def test_minimum_duration():
    engine = armed(make(sensors={CAM: {"min_seconds": 20}}))
    assert engine.sensor_changed(CAM, True, 100) == []
    engine.sensor_changed(CAM, False, 110)
    assert engine.process(130) == []
    engine.sensor_changed(CAM, True, 200)
    assert events(engine.process(220)) == ["prealarm"]
    assert engine.state["incidents"]["intrusion"]["confirmed"]


def test_second_smoke_detector_warns_again():
    engine = make()
    engine.sensor_changed(SMOKE, True, 10)
    effects = engine.acknowledge("Alex")
    assert "silence" in [e["type"] for e in effects]
    assert "fire" in engine.state["incidents"]
    assert "speak" in steps(engine.sensor_changed(SMOKE2, True, 20))
    engine.acknowledge("Alex")
    engine.sensor_changed(SMOKE, False, 30)
    assert "fire" in engine.state["incidents"]
    assert "all_clear" in events(engine.sensor_changed(SMOKE2, False, 31))


def test_disarming_does_not_end_a_fire():
    engine = armed(make())
    engine.sensor_changed(SMOKE, True, 10)
    engine.disarm("house", 11)
    assert "fire" in engine.state["incidents"]


def test_unreachable_sensor():
    engine = armed(make(sensors={DOOR: {"tamper_on_unavailable": True}}))
    engine.sensor_changed(WINDOW, None, 100)
    engine.sensor_changed(DOOR, None, 100)
    assert engine.process(150) == []
    effects = engine.process(221)
    assert {"technical", "alarm"} <= set(events(effects))
    assert "sabotage" in engine.state["incidents"]


def test_opened_while_unreachable_or_restarting():
    engine = armed(make())
    engine.sensor_changed(WINDOW, None, 100)
    engine.process(300)
    assert "prealarm" in events(engine.sensor_changed(WINDOW, True, 400))

    engine = armed(make())
    again = Engine(engine.config, engine.state, lambda ts: datetime.fromtimestamp(ts, UTC))
    assert "prealarm" in events(again.sensor_changed(WINDOW, True, 5))


def test_restart_continues_the_prealarm():
    engine = armed(make())
    engine.sensor_changed(DOOR, True, 100)
    again = Engine(engine.config, engine.state, lambda ts: datetime.fromtimestamp(ts, UTC))
    assert events(again.process(200)) == ["alarm"]


def test_delivery_pass():
    engine = armed(make())
    effects = engine.open_door("front", 100, "Paket")
    assert [e["type"] for e in effects] == ["door_open", "event"]
    engine.sensor_changed(CONTACT, True, 101)
    assert engine.sensor_changed(DOOR, True, 101) == []
    assert "prealarm" in events(engine.sensor_changed(WINDOW, True, 102))  # the flat stays armed
    engine.disarm("house", 103)
    assert "door_left_open" in events(engine.process(221))
    effects = engine.sensor_changed(CONTACT, False, 230)
    assert "door_close" in [e["type"] for e in effects]
    assert not engine.state["passes"]


def test_duress_leaves_no_trace():
    engine = make()
    before = dict(engine.state["incidents"])
    effects = engine.duress("x")
    assert events(effects) == [] and steps(effects) == ["notify"]
    assert engine.state["incidents"] == before


def test_simulation_changes_nothing():
    engine = make()
    result = engine.simulate(WINDOW, "away")
    assert result["kind"] == "intrusion" and result["entry_delay"] == 45
    assert result["steps"][0]["delay"] == 45
    assert engine.state["incidents"] == {}


def test_invalid_configs():
    raw = default_config()
    raw["rooms"] = {"a": {"sensors": {DOOR: {}}}, "b": {"sensors": {DOOR: {}}}}
    with pytest.raises(ConfigError):
        normalize(raw)
    raw = default_config()
    raw["modes"] = [m for m in raw["modes"] if m["ha_state"] != "disarmed"]
    with pytest.raises(ConfigError):
        normalize(raw)


def test_codes_and_validity():
    hashes = {"a": {"code": hash_code("1234"), "duress": hash_code("9999")}}
    assert find_code("1234", hashes) == ("a", False)
    assert find_code("9999", hashes) == ("a", True)
    assert find_code("0000", hashes) is None
    assert in_window(23 * 60, "22:00", "06:00") and not in_window(12 * 60, "22:00", "06:00")
    raw = default_config()
    raw["people"] = [
        {
            "id": "p",
            "name": "Post",
            "kind": "delivery",
            "valid_from": "2026-12-30T10:00",
            "valid_until": "2026-12-30T12:00",
            "max_uses": 1,
        }
    ]
    person = normalize(raw)["people"][0]
    assert is_valid(person, datetime(2026, 12, 30, 11), 0)
    assert not is_valid(person, datetime(2026, 12, 30, 11), 1)
    assert not is_valid(person, datetime(2026, 12, 30, 12), 0)
    assert not person["can_disarm"] and not person["all_groups"]
