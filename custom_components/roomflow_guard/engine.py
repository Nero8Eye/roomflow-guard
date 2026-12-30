"""Alarm logic: which sensor leads to which reaction, delays, incidents and escalation.

This module does not import Home Assistant. Every method takes the current time as epoch seconds and
returns effects, which the manager carries out. All state is plain data, so it survives a restart.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from .codes import in_window
from .const import (
    CLASSES,
    CLOSE_SETTLE_SECONDS,
    HAZARDS,
    HOUSE,
    KIND_DURESS,
    KIND_INTRUSION,
    KIND_NOTICE,
    KIND_PANIC,
    KIND_PREALARM,
    KIND_SABOTAGE,
    KIND_TECHNICAL,
    NOTICE_COOLDOWN,
    RANK,
    REACTION_DELAYED,
    REACTION_INSTANT,
    REACTION_LIGHT,
    REACTION_NOTICE,
    REACTION_OFF,
    ROLE_CLASS,
    ROLE_HAZARD,
    ROLE_PANIC,
    ROLE_PERSON,
    ROLE_SHELL,
    ROLE_TAMPER,
    UNAVAILABLE_SECONDS,
)

Effect = dict[str, Any]


def new_state(mode: str) -> dict[str, Any]:
    """The state of a fresh installation."""
    return {
        "mode": mode,
        "overrides": {},  # "group:<id>" or "room:<id>" -> mode id, until the next change of the house mode
        "arming": None,
        "bypassed": {},  # entity id -> "closed" (until it closes) or "disarm" (until disarming)
        "incidents": {},  # kind -> incident
        "passes": {},  # door id -> temporary access
        "uses": {},  # person id -> number of uses of a limited code
        "last_alarm": None,
        "sensors": {},
    }


class Engine:
    """Evaluates sensors against the configuration."""

    def __init__(self, config: dict[str, Any], state: dict[str, Any], local: Callable[[float], datetime]) -> None:
        self.state = state
        # Last known sensor states. They are part of the state, so a change during a restart is noticed.
        self.sensors: dict[str, bool] = state.setdefault("sensors", {})
        self._local = local
        self._pending: dict[str, float] = {}  # sensors that have to stay active for a minimum time
        self._missing: dict[str, float] = {}  # unreachable since
        self._reported_missing: set[str] = set()
        self._noticed: dict[str, float] = {}
        self._pair_hits: dict[str, tuple[str, float]] = {}
        self.set_config(config)

    def set_config(self, config: dict[str, Any]) -> None:
        """Use another configuration and drop state that refers to removed items."""
        self.config = config
        self.modes = {m["id"]: m for m in config["modes"]}
        self.groups = {g["id"]: g for g in config["groups"]}
        self.rooms = {k: r for k, r in config["rooms"].items() if r["enabled"]}
        self.doors = {d["id"]: d for d in config["doors"]}
        self.disarmed_mode = next(m["id"] for m in config["modes"] if m["ha_state"] == "disarmed")
        self.sensor_room = {s: rid for rid, r in self.rooms.items() for s in r["sensors"]}
        contacts = {d["contact"] for d in config["doors"]}
        for tracked in (self._pending, self._missing, self._noticed, self.sensors, self.state["bypassed"]):
            for entity_id in [e for e in tracked if e not in self.sensor_room and e not in contacts]:
                del tracked[entity_id]
        self.room_groups = {rid: [g["id"] for g in config["groups"] if rid in g["rooms"]] for rid in self.rooms}
        self._pairs = {s: p for p in config["pairs"] for s in p["sensors"]}
        if self.state["mode"] not in self.modes:
            self.state["mode"] = self.disarmed_mode
        self.state["overrides"] = {
            scope: mode
            for scope, mode in self.state["overrides"].items()
            if mode in self.modes and self.scope_exists(scope)
        }
        arming = self.state["arming"]
        if arming and (arming["mode"] not in self.modes or not self.scope_exists(arming["scope"])):
            self.state["arming"] = None
        self.state["passes"] = {k: v for k, v in self.state["passes"].items() if k in self.doors}

    # ----- scopes and rules -----

    def scope_exists(self, scope: str) -> bool:
        kind, _, ident = scope.partition(":")
        return scope == HOUSE or (kind == "group" and ident in self.groups) or (kind == "room" and ident in self.rooms)

    def scope_rooms(self, scope: str) -> list[str]:
        kind, _, ident = scope.partition(":")
        if scope == HOUSE:
            return list(self.rooms)
        if kind == "group":
            return [r for r in self.groups[ident]["rooms"] if r in self.rooms]
        return [ident] if ident in self.rooms else []

    def is_disarmed_mode(self, mode_id: str) -> bool:
        return self.modes[mode_id]["ha_state"] == "disarmed"

    def reaction(
        self, room_id: str, cls: str, mode: str | None = None, overrides: dict[str, str] | None = None
    ) -> tuple[str, str]:
        """Reaction and the mode it comes from, optionally for a hypothetical mode and set of overrides."""
        mode = self.state["mode"] if mode is None else mode
        overrides = self.state["overrides"] if overrides is None else overrides
        room = self.rooms[room_id]
        room_mode = overrides.get(f"room:{room_id}")
        best = (REACTION_OFF, room_mode or mode)
        for group_id in self.room_groups[room_id] or [None]:
            active = room_mode or overrides.get(f"group:{group_id}") or mode
            group_rule = self.groups[group_id]["rules"].get(active, {}) if group_id else {}
            value = room["rules"].get(active, {}).get(cls) or group_rule.get(cls) or self.modes[active]["defaults"][cls]
            # A disarmed mode never raises an intrusion alarm, whatever a rule says.
            if self.is_disarmed_mode(active) and RANK[value] > RANK[REACTION_NOTICE]:
                value = REACTION_NOTICE
            if RANK[value] > RANK[best[0]] or (best[0] == REACTION_OFF and value == REACTION_OFF):
                best = (value, active)
        return best

    def room_armed(self, room_id: str) -> bool:
        return any(RANK[self.reaction(room_id, cls)[0]] >= RANK[REACTION_DELAYED] for cls in CLASSES)

    def armed_rooms(self) -> list[str]:
        return [r for r in self.rooms if self.room_armed(r)]

    def _after(self, scope: str, mode_id: str) -> tuple[str, dict[str, str]]:
        """House mode and overrides once a scope has been switched to a mode."""
        if scope == HOUSE:
            return mode_id, {}
        overrides = dict(self.state["overrides"])
        if scope.startswith("group:"):
            for room_id in self.scope_rooms(scope):
                overrides.pop(f"room:{room_id}", None)
        overrides[scope] = mode_id
        return self.state["mode"], overrides

    def is_weaker(self, scope: str, mode_id: str) -> bool:
        """Whether switching a scope to a mode lowers the protection of any room."""
        if self.state["incidents"] or self.state["arming"]:
            return True
        mode, overrides = self._after(scope, mode_id)
        for room_id in self.rooms:
            for cls in CLASSES:
                now = RANK[self.reaction(room_id, cls)[0]]
                if now >= RANK[REACTION_DELAYED] and RANK[self.reaction(room_id, cls, mode, overrides)[0]] < now:
                    return True
        return False

    def open_sensors(self, scope: str, mode_id: str) -> list[str]:
        """Open doors and windows that matter once the scope is armed in this mode."""
        mode, overrides = self._after(scope, mode_id)
        result = []
        for room_id in self.scope_rooms(scope):
            reaction, active = self.reaction(room_id, "shell", mode, overrides)
            if RANK[reaction] < RANK[REACTION_NOTICE]:
                continue
            for entity_id, sensor in self.rooms[room_id]["sensors"].items():
                if (
                    sensor["role"] == ROLE_SHELL
                    and self.sensors.get(entity_id)
                    and active not in sensor["ignore_modes"]
                ):
                    result.append(entity_id)
        return result

    def missing_sensors(self) -> list[str]:
        return sorted(e for e in self.sensor_room if e in self._missing or self.sensors.get(e) is None)

    def _sensor(self, entity_id: str) -> dict[str, Any]:
        return self.rooms[self.sensor_room[entity_id]]["sensors"][entity_id]

    # ----- arming -----

    def arm(
        self, scope: str, mode_id: str, now: float, *, force: bool = False, skip_delay: bool = False, by: str = ""
    ) -> tuple[list[str], list[Effect]]:
        """Arm a scope. Returns the sensors that prevent it and the effects."""
        delay = 0 if skip_delay else self.modes[mode_id]["exit_delay"]
        blocking = []
        for entity_id in self.open_sensors(scope, mode_id):
            sensor = self._sensor(entity_id)
            tolerated = sensor["allow_open"] or sensor["auto_bypass"] or (delay and sensor["exit_ok"])
            if not force and not tolerated:
                blocking.append(entity_id)
        if blocking:
            return blocking, [self._event("arm_failed", mode=mode_id, scope=scope, sensors=blocking)]
        self.state["arming"] = {
            "scope": scope,
            "mode": mode_id,
            "until": now + delay,
            "started": now,
            "force": force,
            "by": by,
        }
        if delay:
            return [], [self._event("arming", mode=mode_id, scope=scope, seconds=delay, by=by)]
        return [], self._finish_arming()

    def _finish_arming(self) -> list[Effect]:
        arming = self.state["arming"]
        self.state["arming"] = None
        scope, mode_id = arming["scope"], arming["mode"]
        bypass: dict[str, str] = {}
        blocking = []
        for entity_id in self.open_sensors(scope, mode_id):
            sensor = self._sensor(entity_id)
            if sensor["allow_open"]:
                bypass[entity_id] = "closed"
            elif sensor["auto_bypass"] or arming["force"]:
                bypass[entity_id] = "disarm"
            else:
                blocking.append(entity_id)
        if blocking:
            return [
                self._event("arm_failed", mode=mode_id, scope=scope, sensors=blocking),
                *self.one_shot(KIND_TECHNICAL, blocking, "arm_failed"),
            ]
        self.state["mode"], self.state["overrides"] = self._after(scope, mode_id)
        rooms = self.scope_rooms(scope)
        for entity_id in list(self.state["bypassed"]):
            if self.sensor_room.get(entity_id) in rooms:
                del self.state["bypassed"][entity_id]
        self.state["bypassed"].update(bypass)
        self._pair_hits.clear()
        return [self._event("armed", mode=mode_id, scope=scope, by=arming["by"], sensors=list(bypass))]

    def skip_delay(self) -> list[Effect]:
        """End a running exit delay at once."""
        return self._finish_arming() if self.state["arming"] else []

    def disarm(self, scope: str, now: float, *, by: str = "", mode_id: str | None = None) -> list[Effect]:
        """Disarm a scope and end the incidents that belong to it."""
        target = mode_id or self.disarmed_mode
        effects: list[Effect] = []
        arming = self.state["arming"]
        rooms = self.scope_rooms(scope)
        if arming and (scope == HOUSE or set(self.scope_rooms(arming["scope"])) <= set(rooms)):
            self.state["arming"] = None
        self.state["mode"], self.state["overrides"] = self._after(scope, target)
        for entity_id in list(self.state["bypassed"]):
            if self.sensor_room.get(entity_id) in rooms or scope == HOUSE:
                del self.state["bypassed"][entity_id]
        for entity_id in [e for e in self._pending if self.sensor_room.get(e) in rooms]:
            if ROLE_CLASS.get(self._sensor(entity_id)["role"]):
                del self._pending[entity_id]
        for kind, incident in list(self.state["incidents"].items()):
            if kind in HAZARDS:
                continue
            still_armed = any(r in self.rooms and self.room_armed(r) for r in incident["rooms"])
            if scope == HOUSE or (kind != KIND_PANIC and not still_armed):
                effects += self._end(kind, by)
        effects.append(self._event("disarmed", scope=scope, mode=target, by=by))
        return effects

    # ----- sensors -----

    def sensor_changed(self, entity_id: str, active: bool | None, now: float) -> list[Effect]:
        """Process a new sensor state; None means unreachable."""
        if entity_id not in self.sensor_room:
            contact = [d for d in self.doors.values() if d["contact"] == entity_id]
            if contact and active is not None:
                self.sensors[entity_id] = active
                return self.process(now)
            return []
        previous = self.sensors.get(entity_id)
        if active is None:
            # The last known state stays, so a window that was opened meanwhile triggers on its return.
            self._missing.setdefault(entity_id, now)
            self._pending.pop(entity_id, None)
            return []
        self._missing.pop(entity_id, None)
        self._reported_missing.discard(entity_id)
        self.sensors[entity_id] = active
        sensor = self._sensor(entity_id)
        if active:
            # The first state after a start is a baseline, except for hazards.
            if previous is True or (previous is None and sensor["role"] not in ROLE_HAZARD):
                return []
            if sensor["min_seconds"]:
                self._pending[entity_id] = now + sensor["min_seconds"]
                return []
            return self._trigger(entity_id, now) + self.process(now)

        self._pending.pop(entity_id, None)
        if self.state["bypassed"].get(entity_id) == "closed":
            del self.state["bypassed"][entity_id]
        arming = self.state["arming"]
        if arming and sensor["arm_on_close"] and previous:
            if self.sensor_room[entity_id] in self.scope_rooms(arming["scope"]):
                arming["until"] = min(arming["until"], now + CLOSE_SETTLE_SECONDS)
        effects: list[Effect] = []
        for kind in HAZARDS:
            incident = self.state["incidents"].get(kind)
            if incident and incident["acknowledged_by"] is not None and not self._hazard_active(incident):
                effects += self._end(kind, incident["acknowledged_by"])
        return effects + self.process(now)

    def _hazard_active(self, incident: dict[str, Any]) -> bool:
        return any(self.sensors.get(e) for e in incident["sensors"])

    def _suppressed(self, room_id: str) -> bool:
        """Rooms that are being left or that a visitor may enter right now."""
        arming = self.state["arming"]
        if arming and room_id in self.scope_rooms(arming["scope"]):
            return True
        return any(room_id in access["rooms"] for access in self.state["passes"].values())

    def _trigger(self, entity_id: str, now: float) -> list[Effect]:
        room_id = self.sensor_room[entity_id]
        sensor = self._sensor(entity_id)
        role = sensor["role"]
        if role in ROLE_HAZARD:
            return self._raise(ROLE_HAZARD[role], entity_id, now)
        if role == ROLE_PANIC:
            return self._raise(KIND_PANIC, entity_id, now)
        if role == ROLE_TAMPER:
            if self.room_armed(room_id):
                return self._raise(KIND_SABOTAGE, entity_id, now)
            return self.one_shot(KIND_TECHNICAL, [entity_id], "tamper")

        reaction, mode_id = self.reaction(room_id, ROLE_CLASS[role])
        local = self._local(now)
        if (
            reaction == REACTION_OFF
            or entity_id in self.state["bypassed"]
            or mode_id in sensor["ignore_modes"]
            or self._suppressed(room_id)
            or (
                sensor["ignore_from"]
                and sensor["ignore_to"]
                and in_window(local.hour * 60 + local.minute, sensor["ignore_from"], sensor["ignore_to"])
            )
        ):
            return []
        if reaction == REACTION_LIGHT:
            return [{"type": "room_light", "rooms": [room_id], "sensors": [entity_id]}]
        if not self._pair_complete(entity_id, now):
            return []
        if reaction == REACTION_NOTICE:
            if now - self._noticed.get(entity_id, -NOTICE_COOLDOWN) < NOTICE_COOLDOWN:
                return []
            self._noticed[entity_id] = now
            return [
                self._event("notice", rooms=[room_id], sensors=[entity_id], mode=mode_id),
                *self.one_shot(KIND_NOTICE, [entity_id], "sensor"),
            ]
        delay = self.modes[mode_id]["entry_delay"]
        if reaction == REACTION_INSTANT or sensor["instant"]:
            delay = 0
        return self._raise(KIND_INTRUSION, entity_id, now, delay=delay, mode_id=mode_id)

    def _pair_complete(self, entity_id: str, now: float) -> bool:
        """Sensors of a pair only count once a second one of them reacts in time."""
        pair = self._pairs.get(entity_id)
        if pair is None or KIND_INTRUSION in self.state["incidents"]:
            return True
        first = self._pair_hits.get(pair["id"])
        if first and first[0] != entity_id and now - first[1] <= pair["seconds"]:
            del self._pair_hits[pair["id"]]
            return True
        self._pair_hits[pair["id"]] = (entity_id, now)
        return False

    # ----- incidents -----

    def _raise(
        self,
        kind: str,
        entity_id: str | None,
        now: float,
        *,
        delay: float = 0,
        mode_id: str | None = None,
        by: str = "",
    ) -> list[Effect]:
        incident = self.state["incidents"].get(kind)
        room_id = self.sensor_room.get(entity_id) if entity_id else None
        fresh = incident is None
        if incident is None:
            incident = {
                "id": f"{kind}_{int(now)}",
                "kind": kind,
                "phase": "prealarm" if delay else "alarm",
                "started": now,
                "until": now + delay if delay else None,
                "alarm_at": None if delay else now,
                "mode": mode_id or self.state["mode"],
                "sensors": [],
                "rooms": [],
                "confirmed": kind != KIND_INTRUSION,
                "acknowledged_by": None,
                "done": [],
                "by": by,
            }
            self.state["incidents"][kind] = incident
        new_sensor = entity_id is not None and entity_id not in incident["sensors"]
        if new_sensor:
            incident["sensors"].append(entity_id)
        if room_id and room_id not in incident["rooms"]:
            incident["rooms"].append(room_id)
        if len(incident["sensors"]) > 1 or (entity_id and self._sensor(entity_id)["role"] == ROLE_PERSON):
            incident["confirmed"] = True

        if fresh and incident["phase"] == "prealarm":
            return [
                self._event("prealarm", **self._facts(incident), seconds=delay),
                *self.one_shot(KIND_PREALARM, incident["sensors"], "sensor", seconds=int(delay)),
            ]
        if fresh:
            return self._alarm(incident, now)
        if incident["phase"] == "prealarm" and not delay:
            return self._alarm(incident, now)
        if kind in HAZARDS and new_sensor and incident["acknowledged_by"] is not None:
            # Another detector reacts after the first one was silenced: warn again from the start.
            incident.update(acknowledged_by=None, done=[])
            return self._alarm(incident, now)
        return []

    def _alarm(self, incident: dict[str, Any], now: float) -> list[Effect]:
        incident.update(phase="alarm", until=None, alarm_at=now)
        facts = self._facts(incident)
        self.state["last_alarm"] = {**facts, "at": now}
        return [{"type": "incident_start", "incident": incident}, self._event("alarm", **facts)]

    def _end(self, kind: str, by: str) -> list[Effect]:
        incident = self.state["incidents"].pop(kind)
        return [
            {"type": "incident_end", "incident": incident, "by": by},
            self._event("all_clear", **self._facts(incident), by=by),
        ]

    def acknowledge(self, by: str, kinds: Iterable[str] | None = None) -> list[Effect]:
        """Stop the escalation. Hazards fall silent and end as soon as their detectors are quiet."""
        effects: list[Effect] = []
        for kind, incident in list(self.state["incidents"].items()):
            if (kinds and kind not in kinds) or incident["phase"] != "alarm" or incident["acknowledged_by"] is not None:
                continue
            incident["acknowledged_by"] = by
            effects.append(self._event("acknowledged", **self._facts(incident), by=by))
            if kind in HAZARDS:
                effects.append({"type": "silence", "incident": incident})
                if not self._hazard_active(incident):
                    effects += self._end(kind, by)
        return effects

    def panic(self, now: float, by: str = "") -> list[Effect]:
        """Raise a panic alarm without a sensor."""
        return self._raise(KIND_PANIC, None, now, by=by) + self.process(now)

    def duress(self, person_id: str) -> list[Effect]:
        """Alert silently after a duress code. No event and no incident, so nothing shows on a screen."""
        return self.one_shot(KIND_DURESS, [], "duress", person=person_id)

    def one_shot(self, kind: str, sensors: list[str], reason: str, **extra: Any) -> list[Effect]:
        """Steps of a chain that has no incident behind it."""
        incident = {
            "id": kind,
            "kind": kind,
            "phase": "notice",
            "mode": self.state["mode"],
            "sensors": sensors,
            "rooms": list(dict.fromkeys(self.sensor_room[s] for s in sensors if s in self.sensor_room)),
            "reason": reason,
            "acknowledged_by": None,
            **extra,
        }
        return [
            {"type": "step", "step": step, "incident": incident}
            for step in self.config["chains"][kind]
            if not step["modes"] or incident["mode"] in step["modes"]
        ]

    def _facts(self, incident: dict[str, Any]) -> dict[str, Any]:
        return {key: incident[key] for key in ("kind", "mode", "confirmed")} | {
            "rooms": list(incident["rooms"]),
            "sensors": list(incident["sensors"]),
        }

    def _event(self, event_type: str, **data: Any) -> Effect:
        return {"type": "event", "event": event_type, "data": data}

    # ----- doors -----

    def open_door(self, door_id: str, now: float, by: str = "") -> list[Effect]:
        """Open a door and let its groups rest for a while."""
        door = self.doors[door_id]
        rooms = [r for g in door["groups"] for r in self.scope_rooms(f"group:{g}")]
        self.state["passes"][door_id] = {
            "rooms": list(dict.fromkeys(rooms)),
            "until": now + door["seconds"],
            "warned": False,
        }
        return [
            {"type": "door_open", "door": door, "by": by},
            self._event("door_opened", door=door_id, by=by),
        ]

    # ----- time -----

    def process(self, now: float) -> list[Effect]:
        """Carry out everything that is due."""
        effects: list[Effect] = []
        for entity_id, due in list(self._pending.items()):
            if now >= due:
                del self._pending[entity_id]
                effects += self._trigger(entity_id, now)

        for entity_id, since in list(self._missing.items()):
            if entity_id in self._reported_missing or now < since + UNAVAILABLE_SECONDS:
                continue
            self._reported_missing.add(entity_id)
            sensor = self._sensor(entity_id)
            if sensor["tamper_on_unavailable"] and self.room_armed(self.sensor_room[entity_id]):
                effects += self._raise(KIND_SABOTAGE, entity_id, now)
            else:
                effects.append(self._event("technical", reason="unavailable", sensors=[entity_id]))
                effects += self.one_shot(KIND_TECHNICAL, [entity_id], "unavailable")

        for door_id, access in list(self.state["passes"].items()):
            if now < access["until"]:
                continue
            door = self.doors[door_id]
            if door["contact"] and self.sensors.get(door["contact"]):
                if not access["warned"]:
                    access["warned"] = True
                    effects.append(self._event("door_left_open", door=door_id))
                    effects += self.one_shot(KIND_TECHNICAL, [], "door_left_open", door=door_id)
                continue
            del self.state["passes"][door_id]
            effects.append({"type": "door_close", "door": door})

        arming = self.state["arming"]
        if arming and now >= arming["until"]:
            effects += self._finish_arming()

        for kind, incident in self.state["incidents"].items():
            if incident["phase"] == "prealarm":
                if now < incident["until"]:
                    continue
                effects += self._alarm(incident, now)
            for step in self.config["chains"][kind]:
                if step["id"] in incident["done"] or now < incident["alarm_at"] + step["delay"]:
                    continue
                skipped = (step["only_unacknowledged"] and incident["acknowledged_by"] is not None) or (
                    step["modes"] and incident["mode"] not in step["modes"]
                )
                if not skipped and step["only_confirmed"] and not incident["confirmed"]:
                    # Wait for a second sensor instead of skipping the step for good.
                    continue
                incident["done"].append(step["id"])
                if not skipped and not (kind in HAZARDS and incident["acknowledged_by"] is not None):
                    effects.append({"type": "step", "step": step, "incident": incident})
        return effects

    def next_deadline(self, now: float) -> float | None:
        """When `process` has to run again."""
        times = list(self._pending.values())
        times += [t + UNAVAILABLE_SECONDS for e, t in self._missing.items() if e not in self._reported_missing]
        times += [a["until"] for a in self.state["passes"].values() if not a["warned"]]
        if self.state["arming"]:
            times.append(self.state["arming"]["until"])
        for kind, incident in self.state["incidents"].items():
            if incident["phase"] == "prealarm":
                times.append(incident["until"])
                continue
            times += [
                incident["alarm_at"] + step["delay"]
                for step in self.config["chains"][kind]
                if step["id"] not in incident["done"] and incident["alarm_at"] + step["delay"] > now
            ]
        return min(times, default=None)

    # ----- views -----

    def panel_state(self, scope: str) -> str:
        """State of a scope in the terms of Home Assistant's alarm control panel."""
        rooms = self.scope_rooms(scope)
        for phase, name in (("alarm", "triggered"), ("prealarm", "pending")):
            for kind, incident in self.state["incidents"].items():
                if incident["phase"] == phase and (
                    scope == HOUSE or any(r in rooms for r in incident["rooms"]) or kind == KIND_PANIC
                ):
                    return name
        arming = self.state["arming"]
        if (
            arming
            and set(rooms) & set(self.scope_rooms(arming["scope"]))
            and (scope != HOUSE or arming["scope"] == HOUSE)
        ):
            return "arming"
        if scope == HOUSE:
            mode = self.modes[self.state["mode"]]["ha_state"]
            armed = [self.room_armed(r) for r in rooms]
            if mode == "disarmed" and any(armed):
                return "armed_custom_bypass"
            return mode
        overrides = self.state["overrides"]
        mode_id = overrides.get(scope)
        if mode_id is None and scope.startswith("room:"):
            mode_id = next(
                (overrides[f"group:{g}"] for g in self.room_groups[rooms[0]] if f"group:{g}" in overrides), None
            )
        return self.modes[mode_id or self.state["mode"]]["ha_state"]

    def partially_armed(self) -> bool:
        """Whether manual changes make rooms differ from the house mode."""
        mode = self.state["mode"]
        return any(
            self.reaction(room_id, cls)[0] != self.reaction(room_id, cls, mode, {})[0]
            for room_id in self.rooms
            for cls in CLASSES
        )

    def simulate(self, entity_id: str, mode_id: str) -> dict[str, Any]:
        """What a sensor would cause in a house mode, without changing anything."""
        if entity_id not in self.sensor_room:
            return {"reaction": REACTION_OFF, "reason": "not_assigned", "steps": []}
        room_id = self.sensor_room[entity_id]
        sensor = self._sensor(entity_id)
        role = sensor["role"]
        kind, reaction, delay, reason = None, REACTION_OFF, 0, "rule"
        if role in ROLE_HAZARD:
            kind, reaction, reason = ROLE_HAZARD[role], REACTION_INSTANT, "always"
        elif role == ROLE_PANIC:
            kind, reaction, reason = KIND_PANIC, REACTION_INSTANT, "always"
        elif role == ROLE_TAMPER:
            armed = any(RANK[self.reaction(room_id, cls, mode_id, {})[0]] >= RANK[REACTION_DELAYED] for cls in CLASSES)
            kind, reaction = (KIND_SABOTAGE, REACTION_INSTANT) if armed else (KIND_TECHNICAL, REACTION_NOTICE)
        else:
            reaction = self.reaction(room_id, ROLE_CLASS[role], mode_id, {})[0]
            if mode_id in sensor["ignore_modes"]:
                reaction, reason = REACTION_OFF, "ignored_mode"
            if reaction == REACTION_NOTICE:
                kind = KIND_NOTICE
            elif reaction in (REACTION_DELAYED, REACTION_INSTANT):
                kind = KIND_INTRUSION
                if reaction == REACTION_DELAYED and not sensor["instant"]:
                    delay = self.modes[mode_id]["entry_delay"]
        steps = [
            {**step, "delay": step["delay"] + delay}
            for step in (self.config["chains"][kind] if kind else [])
            if not step["modes"] or mode_id in step["modes"]
        ]
        return {
            "reaction": reaction,
            "reason": reason,
            "kind": kind,
            "entry_delay": delay,
            "min_seconds": sensor["min_seconds"],
            "pair": self._pairs.get(entity_id, {}).get("name", ""),
            "room": room_id,
            "steps": steps,
        }
