"""Validation and defaults of the user configuration. This module does not import Home Assistant.

The normalized configuration is a plain dictionary, so it can be stored and sent to the panel as is.
Inheritance of a rule: mode default, then group, then room.
"""

from __future__ import annotations

import re
from typing import Any

from .const import (
    CHAINS,
    CLASSES,
    HA_STATES,
    ONE_SHOT_CHAINS,
    PERSON_KINDS,
    REACTIONS,
    ROLES,
    STEP_SCOPES,
    STEP_TYPES,
)

_ID = re.compile(r"^[a-z0-9_]{1,64}$")
_ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_LOCAL_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d$")


class ConfigError(ValueError):
    """The configuration contains an invalid value."""


def _text(value: Any, limit: int = 500) -> str:
    return str(value).strip()[:limit] if value is not None else ""


def _int(value: Any, default: int, low: int, high: int, name: str) -> int:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as err:
        raise ConfigError(f"{name}: not a number") from err
    if not low <= number <= high:
        raise ConfigError(f"{name}: must be between {low} and {high}")
    return number


def _choice(value: Any, options: tuple[str, ...], default: str, name: str) -> str:
    if value is None or value == "":
        return default
    if value not in options:
        raise ConfigError(f"{name}: unknown value {value}")
    return value


def _entities(value: Any, name: str) -> list[str]:
    result: list[str] = []
    for item in value or []:
        if not isinstance(item, str) or not _ENTITY.match(item):
            raise ConfigError(f"{name}: invalid entity {item}")
        if item not in result:
            result.append(item)
    return result


def _strings(value: Any) -> list[str]:
    return list(dict.fromkeys(str(item) for item in value or []))


def _ids(items: list[dict[str, Any]], name: str) -> None:
    seen: set[str] = set()
    for item in items:
        if not _ID.match(item["id"]):
            raise ConfigError(f"{name}: invalid id {item['id']}")
        if item["id"] in seen:
            raise ConfigError(f"{name}: duplicate id {item['id']}")
        seen.add(item["id"])


def _optional(pattern: re.Pattern[str], value: Any, name: str) -> str:
    text = _text(value)
    if text and not pattern.match(text):
        raise ConfigError(f"{name}: invalid value {text}")
    return text


def _rules(value: Any, modes: set[str], name: str) -> dict[str, dict[str, str]]:
    """Keep only explicit values; everything missing is inherited."""
    result: dict[str, dict[str, str]] = {}
    for mode_id, rule in (value or {}).items():
        if mode_id not in modes:
            continue
        explicit = {cls: _choice(rule[cls], REACTIONS, "off", name) for cls in CLASSES if (rule or {}).get(cls)}
        if explicit:
            result[mode_id] = explicit
    return result


def _mode(raw: dict[str, Any]) -> dict[str, Any]:
    name = _text(raw.get("name"), 60)
    if not name:
        raise ConfigError("mode: name missing")
    ha_state = _choice(raw.get("ha_state"), HA_STATES, "disarmed", "mode")
    defaults = raw.get("defaults") or {}
    armed = ha_state != "disarmed"
    return {
        "id": str(raw.get("id")),
        "name": name,
        "icon": _text(raw.get("icon"), 60) or "mdi:shield-outline",
        "ha_state": ha_state,
        "exit_delay": _int(raw.get("exit_delay"), 60, 0, 600, name),
        "entry_delay": _int(raw.get("entry_delay"), 45, 0, 600, name),
        # Modes that count as disarmed never react to intrusion with an alarm.
        "defaults": {
            cls: _choice(defaults.get(cls), REACTIONS if armed else REACTIONS[:3], "off", name) for cls in CLASSES
        },
        "blocks_auto_arm": bool(raw.get("blocks_auto_arm", False)),
    }


def _sensor(entity_id: str, raw: dict[str, Any], modes: set[str]) -> dict[str, Any]:
    return {
        "role": _choice(raw.get("role"), ROLES, "shell", entity_id),
        "min_seconds": _int(raw.get("min_seconds"), 0, 0, 3600, entity_id),
        "exit_ok": bool(raw.get("exit_ok", True)),
        "allow_open": bool(raw.get("allow_open", False)),
        "auto_bypass": bool(raw.get("auto_bypass", False)),
        "arm_on_close": bool(raw.get("arm_on_close", False)),
        "instant": bool(raw.get("instant", False)),
        "tamper_on_unavailable": bool(raw.get("tamper_on_unavailable", False)),
        "ignore_modes": [m for m in _strings(raw.get("ignore_modes")) if m in modes],
        "ignore_from": _optional(_TIME, raw.get("ignore_from"), entity_id),
        "ignore_to": _optional(_TIME, raw.get("ignore_to"), entity_id),
    }


def _room(area_id: str, raw: dict[str, Any], modes: set[str]) -> dict[str, Any]:
    sensors: dict[str, Any] = {}
    for entity_id, sensor in (raw.get("sensors") or {}).items():
        _entities([entity_id], area_id)
        sensors[entity_id] = _sensor(entity_id, sensor or {}, modes)
    return {
        "enabled": bool(raw.get("enabled", True)),
        "outdoor": bool(raw.get("outdoor", False)),
        "siren_allowed": bool(raw.get("siren_allowed", True)),
        "sensors": sensors,
        "cameras": _entities(raw.get("cameras"), area_id),
        "speakers": _entities(raw.get("speakers"), area_id),
        "lights": _entities(raw.get("lights"), area_id),
        "sirens": _entities(raw.get("sirens"), area_id),
        "rules": _rules(raw.get("rules"), modes, area_id),
    }


def _step(kind: str, raw: dict[str, Any], modes: set[str], doors: set[str]) -> dict[str, Any]:
    step_type = raw.get("type")
    if step_type not in STEP_TYPES:
        raise ConfigError(f"{kind}: unknown step {step_type}")
    return {
        "id": str(raw.get("id")),
        "type": step_type,
        "delay": 0 if kind in ONE_SHOT_CHAINS else _int(raw.get("delay"), 0, 0, 86400, kind),
        "only_unacknowledged": bool(raw.get("only_unacknowledged", False)),
        "only_confirmed": bool(raw.get("only_confirmed", False)),
        "modes": [m for m in _strings(raw.get("modes")) if m in modes],
        "scope": _choice(raw.get("scope"), STEP_SCOPES, "group", kind),
        # Notify targets: "kind:resident", "person:<id>" or "notify:<action or entity name>".
        "targets": _strings(raw.get("targets")),
        "critical": bool(raw.get("critical", False)),
        "image": bool(raw.get("image", True)),
        "attach_file": bool(raw.get("attach_file", False)),
        "message": _text(raw.get("message")),
        "volume": _int(raw.get("volume"), 60, 0, 100, kind),
        "entities": _entities(raw.get("entities"), kind),
        "event_name": _text(raw.get("event_name"), 60),
        "doors": [d for d in _strings(raw.get("doors")) if d in doors],
    }


def _person(raw: dict[str, Any], groups: set[str], doors: set[str]) -> dict[str, Any]:
    name = _text(raw.get("name"), 60)
    if not name:
        raise ConfigError("person: name missing")
    kind = _choice(raw.get("kind"), PERSON_KINDS, "resident", name)
    resident = kind == "resident"
    return {
        "id": str(raw.get("id")),
        "name": name,
        "kind": kind,
        "enabled": bool(raw.get("enabled", True)),
        "notify": _strings(raw.get("notify")),
        "can_arm": bool(raw.get("can_arm", resident)),
        "can_disarm": bool(raw.get("can_disarm", resident)),
        "can_acknowledge": bool(raw.get("can_acknowledge", resident)),
        "can_create_delivery": bool(raw.get("can_create_delivery", resident)),
        "all_groups": bool(raw.get("all_groups", resident)),
        "groups": [g for g in _strings(raw.get("groups")) if g in groups],
        "doors": [d for d in _strings(raw.get("doors")) if d in doors],
        "doors_only_on_alarm": bool(raw.get("doors_only_on_alarm", False)),
        "valid_from": _optional(_LOCAL_DATETIME, raw.get("valid_from"), name),
        "valid_until": _optional(_LOCAL_DATETIME, raw.get("valid_until"), name),
        "weekdays": sorted({_int(d, 0, 0, 6, name) for d in raw.get("weekdays") or []}),
        "time_from": _optional(_TIME, raw.get("time_from"), name),
        "time_to": _optional(_TIME, raw.get("time_to"), name),
        "max_uses": _int(raw.get("max_uses"), 0, 0, 1000, name),
    }


def _door(raw: dict[str, Any], groups: set[str]) -> dict[str, Any]:
    name = _text(raw.get("name"), 60)
    if not name:
        raise ConfigError("door: name missing")
    entity_id = _text(raw.get("entity_id"))
    if not _ENTITY.match(entity_id):
        raise ConfigError(f"{name}: entity missing")
    contact = _text(raw.get("contact"))
    if contact and not _ENTITY.match(contact):
        raise ConfigError(f"{name}: invalid contact")
    return {
        "id": str(raw.get("id")),
        "name": name,
        "entity_id": entity_id,
        "contact": contact,
        "groups": [g for g in _strings(raw.get("groups")) if g in groups],
        "seconds": _int(raw.get("seconds"), 120, 5, 3600, name),
        "relock": bool(raw.get("relock", True)),
        "speakers": _entities(raw.get("speakers"), name),
        "message": _text(raw.get("message")),
        "volume": _int(raw.get("volume"), 60, 0, 100, name),
    }


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate a configuration and fill in all defaults."""
    raw = raw or {}
    modes = [_mode(m) for m in raw.get("modes") or []]
    _ids(modes, "modes")
    if not any(m["ha_state"] == "disarmed" for m in modes):
        raise ConfigError("modes: at least one disarmed mode is required")
    if not any(m["ha_state"] != "disarmed" for m in modes):
        raise ConfigError("modes: at least one armed mode is required")
    mode_ids = {m["id"] for m in modes}

    rooms = {
        str(area_id): _room(str(area_id), room or {}, mode_ids) for area_id, room in (raw.get("rooms") or {}).items()
    }
    owners: dict[str, str] = {}
    for area_id, room in rooms.items():
        for entity_id in room["sensors"]:
            if entity_id in owners:
                raise ConfigError(f"{entity_id}: assigned to two rooms ({owners[entity_id]}, {area_id})")
            owners[entity_id] = area_id

    groups = []
    for item in raw.get("groups") or []:
        name = _text(item.get("name"), 60)
        if not name:
            raise ConfigError("group: name missing")
        groups.append(
            {
                "id": str(item.get("id")),
                "name": name,
                "rooms": [r for r in _strings(item.get("rooms")) if r in rooms],
                "rules": _rules(item.get("rules"), mode_ids, name),
            }
        )
    _ids(groups, "groups")
    group_ids = {g["id"] for g in groups}

    doors = [_door(d, group_ids) for d in raw.get("doors") or []]
    _ids(doors, "doors")
    door_ids = {d["id"] for d in doors}

    people = [_person(p, group_ids, door_ids) for p in raw.get("people") or []]
    _ids(people, "people")

    raw_chains = raw.get("chains") or {}
    chains: dict[str, list[dict[str, Any]]] = {}
    for kind in CHAINS:
        steps = [_step(kind, s, mode_ids, door_ids) for s in raw_chains.get(kind) or []]
        _ids(steps, kind)
        chains[kind] = sorted(steps, key=lambda s: s["delay"])

    pairs = []
    for item in raw.get("pairs") or []:
        sensors = [s for s in _strings(item.get("sensors")) if s in owners]
        pairs.append(
            {
                "id": str(item.get("id")),
                "name": _text(item.get("name"), 60),
                "sensors": sensors,
                "seconds": _int(item.get("seconds"), 60, 5, 3600, "pairs"),
            }
        )
        if len(sensors) < 2:
            raise ConfigError(f"{pairs[-1]['name'] or 'pair'}: needs at least two sensors")
    _ids(pairs, "pairs")
    paired = [s for p in pairs for s in p["sensors"]]
    if len(paired) != len(set(paired)):
        raise ConfigError("pairs: a sensor can only be in one pair")

    settings = raw.get("settings") or {}
    return {
        "settings": {
            "trial": bool(settings.get("trial", True)),
            "arm_code_required": bool(settings.get("arm_code_required", False)),
            "trust_automations": bool(settings.get("trust_automations", False)),
            "max_failures": _int(settings.get("max_failures"), 5, 3, 20, "settings"),
            "lock_seconds": _int(settings.get("lock_seconds"), 60, 10, 3600, "settings"),
            "image_hours": _int(settings.get("image_hours"), 24, 1, 720, "settings"),
            "tts_entity": _text(settings.get("tts_entity")),
            "dashboard_path": _text(settings.get("dashboard_path")) or "/lovelace",
            "address": _text(settings.get("address")),
            "phone": _text(settings.get("phone"), 40),
        },
        "modes": modes,
        "groups": groups,
        "rooms": rooms,
        "pairs": pairs,
        "doors": doors,
        "people": people,
        "chains": chains,
    }


_NAMES = {
    "de": ("Normal", "Gäste", "Nacht", "Abwesend", "Ferien"),
    "en": ("Normal", "Guests", "Night", "Away", "Vacation"),
}


def default_config(language: str = "en") -> dict[str, Any]:
    """The configuration of a fresh installation, without rooms and groups. It starts as a trial run."""
    normal, guests, night, away, vacation = _NAMES.get(language, _NAMES["en"])
    delayed = {"shell": "delayed", "interior": "delayed"}
    residents = ["kind:resident"]
    return normalize(
        {
            "modes": [
                {"id": "normal", "name": normal, "ha_state": "disarmed", "icon": "mdi:home-outline"},
                {
                    "id": "guests",
                    "name": guests,
                    "ha_state": "disarmed",
                    "icon": "mdi:account-group-outline",
                    "blocks_auto_arm": True,
                },
                {
                    "id": "night",
                    "name": night,
                    "ha_state": "armed_night",
                    "icon": "mdi:weather-night",
                    "exit_delay": 0,
                    "entry_delay": 30,
                    "defaults": {"shell": "delayed", "interior": "off"},
                },
                {
                    "id": "away",
                    "name": away,
                    "ha_state": "armed_away",
                    "icon": "mdi:shield-lock-outline",
                    "defaults": delayed,
                },
                {
                    "id": "vacation",
                    "name": vacation,
                    "ha_state": "armed_vacation",
                    "icon": "mdi:bag-suitcase-outline",
                    "defaults": delayed,
                },
            ],
            "chains": {
                "prealarm": [
                    {"id": "speak", "type": "speak", "scope": "house"},
                ],
                "intrusion": [
                    {"id": "light", "type": "light_on", "scope": "group"},
                    {"id": "notify", "type": "notify", "targets": residents, "critical": True},
                    {"id": "siren", "type": "siren_on", "delay": 10, "scope": "group", "only_confirmed": True},
                    {"id": "blink", "type": "light_blink", "delay": 10, "scope": "room", "only_confirmed": True},
                    {
                        "id": "second",
                        "type": "notify",
                        "delay": 60,
                        "targets": ["kind:contact"],
                        "critical": True,
                        "only_unacknowledged": True,
                    },
                    {
                        "id": "neighbours",
                        "type": "notify",
                        "delay": 180,
                        "targets": ["kind:neighbour"],
                        "image": False,
                        "only_unacknowledged": True,
                        "modes": ["away", "vacation"],
                    },
                    {"id": "siren_off", "type": "siren_off", "delay": 300, "scope": "house"},
                    {
                        "id": "remind",
                        "type": "notify",
                        "delay": 300,
                        "targets": residents,
                        "critical": True,
                        "only_unacknowledged": True,
                    },
                ],
                "fire": [
                    {"id": "speak", "type": "speak", "scope": "house", "volume": 90},
                    {"id": "light", "type": "light_on", "scope": "house"},
                    {"id": "notify", "type": "notify", "targets": residents, "critical": True},
                    {
                        "id": "second",
                        "type": "notify",
                        "delay": 60,
                        "targets": ["kind:contact", "kind:neighbour"],
                        "critical": True,
                        "image": False,
                        "only_unacknowledged": True,
                    },
                ],
                "water": [{"id": "notify", "type": "notify", "targets": residents, "critical": True}],
                "sabotage": [{"id": "notify", "type": "notify", "targets": residents, "critical": True}],
                "panic": [
                    {
                        "id": "notify",
                        "type": "notify",
                        "targets": [*residents, "kind:contact", "kind:neighbour"],
                        "critical": True,
                    },
                    {"id": "light", "type": "light_on", "scope": "house"},
                ],
                "duress": [
                    {
                        "id": "notify",
                        "type": "notify",
                        "targets": [*residents, "kind:contact"],
                        "critical": True,
                        "image": False,
                    }
                ],
                "notice": [{"id": "notify", "type": "notify", "targets": residents}],
                "technical": [{"id": "notify", "type": "notify", "targets": residents, "image": False}],
            },
        }
    )
