"""Find floors, areas and the entities that matter for security, with a suggested role per sensor."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from .const import (
    DOMAIN,
    ROLE_GAS,
    ROLE_INTERIOR,
    ROLE_PERSON,
    ROLE_SHELL,
    ROLE_SMOKE,
    ROLE_TAMPER,
    ROLE_WATER,
)

_ROLE_BY_CLASS = {
    "door": ROLE_SHELL,
    "window": ROLE_SHELL,
    "opening": ROLE_SHELL,
    "garage_door": ROLE_SHELL,
    "motion": ROLE_INTERIOR,
    "occupancy": ROLE_INTERIOR,
    "presence": ROLE_INTERIOR,
    "smoke": ROLE_SMOKE,
    "carbon_monoxide": ROLE_GAS,
    "gas": ROLE_GAS,
    "moisture": ROLE_WATER,
    "tamper": ROLE_TAMPER,
}
# Selectable, but without a suggestion.
_OTHER_CLASSES = ("vibration", "sound", "safety", "lock", "problem")
_PERSON_HINTS = ("person", "people", "human")
_DOOR_DOMAINS = ("lock", "cover", "switch", "button", "script", "input_boolean")
_RUN_DOMAINS = ("automation", "script", "scene", "switch", "input_boolean", "input_button", "button")


def _name(hass: HomeAssistant, entry: er.RegistryEntry) -> str:
    state = hass.states.get(entry.entity_id)
    return (state.name if state else None) or entry.name or entry.original_name or entry.entity_id


def discover(hass: HomeAssistant) -> dict[str, Any]:
    """Return everything the panel offers for selection."""
    area_reg = ar.async_get(hass)
    entity_reg = er.async_get(hass)
    device_reg = dr.async_get(hass)

    floors = [{"id": f.floor_id, "name": f.name, "level": f.level} for f in fr.async_get(hass).floors.values()]
    floors.sort(key=lambda f: (f["level"] if f["level"] is not None else 0, f["name"]))
    areas: dict[str, dict[str, Any]] = {
        area.id: {
            "name": area.name,
            "floor_id": area.floor_id,
            "sensors": [],
            "cameras": [],
            "speakers": [],
            "lights": [],
            "sirens": [],
        }
        for area in area_reg.async_list_areas()
    }

    entries = [e for e in entity_reg.entities.values() if not e.disabled_by and e.platform != DOMAIN]
    camera_devices = {e.device_id for e in entries if e.domain == "camera" and e.device_id}
    names: dict[str, str] = {}
    seen: set[str] = set()

    def area_of(entry: er.RegistryEntry) -> str | None:
        if entry.area_id:
            return entry.area_id
        device = device_reg.async_get(entry.device_id) if entry.device_id else None
        return device.area_id if device else None

    for entry in entries:
        entity_id = entry.entity_id
        seen.add(entity_id)
        area = areas.get(area_of(entry) or "")
        if area is None:
            continue
        if entry.domain == "binary_sensor":
            device_class = entry.device_class or entry.original_device_class or ""
            role = _ROLE_BY_CLASS.get(device_class)
            if role is None and device_class not in _OTHER_CLASSES:
                continue
            if role == ROLE_INTERIOR and entry.device_id in camera_devices:
                # Cameras report the same motion several times; only person detection is reliable enough.
                text = f"{entity_id} {entry.unique_id} {entry.original_name or ''}".lower()
                role = ROLE_PERSON if any(hint in text for hint in _PERSON_HINTS) else None
            state = hass.states.get(entity_id)
            reachable = state is not None and state.state not in ("unavailable",)
            area["sensors"].append(
                {"entity_id": entity_id, "device_class": device_class, "suggest": role, "reachable": reachable}
            )
        elif entry.domain == "camera":
            area["cameras"].append(entity_id)
        elif entry.domain == "media_player":
            area["speakers"].append(entity_id)
        elif entry.domain == "light":
            area["lights"].append(entity_id)
        elif entry.domain == "siren":
            area["sirens"].append(entity_id)
        else:
            continue
        names[entity_id] = _name(hass, entry)

    for area in areas.values():
        area["sensors"].sort(key=lambda s: s["entity_id"])
        for key in ("cameras", "speakers", "lights", "sirens"):
            area[key].sort()

    def pick(domains: tuple[str, ...]) -> list[str]:
        result = sorted(s.entity_id for s in hass.states.async_all(domains))
        for entity_id in result:
            if (state := hass.states.get(entity_id)) is not None:
                names.setdefault(entity_id, state.name)
        return result

    services = sorted(hass.services.async_services_for_domain("notify"))
    return {
        "floors": floors,
        "areas": areas,
        "doors": pick(_DOOR_DOMAINS),
        "contacts": [
            s
            for s in pick(("binary_sensor",))
            if hass.states.get(s).attributes.get("device_class") in ("door", "opening", "garage_door")
        ],
        "runnable": pick(_RUN_DOMAINS),
        "speakers": pick(("media_player",)),
        "tts": pick(("tts",)),
        "notify": [s for s in services if s not in ("send_message", "persistent_notification", "notify")]
        + pick(("notify",)),
        "names": names,
    }


def suggest_rooms(discovery: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Rooms with their suggested sensors, and one group per floor."""
    rooms: dict[str, Any] = {}
    for area_id, area in discovery["areas"].items():
        sensors = {s["entity_id"]: {"role": s["suggest"]} for s in area["sensors"] if s["suggest"] and s["reachable"]}
        if not sensors:
            continue
        rooms[area_id] = {
            "sensors": sensors,
            "cameras": area["cameras"][:1],
            "speakers": area["speakers"][:1],
            "lights": area["lights"],
            "sirens": area["sirens"],
        }
    groups = []
    for index, floor in enumerate(discovery["floors"], start=1):
        members = [a for a in rooms if discovery["areas"][a]["floor_id"] == floor["id"]]
        if members:
            groups.append({"id": f"group_{index}", "name": floor["name"], "rooms": members})
    return rooms, groups
