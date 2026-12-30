"""Glue between Home Assistant and the alarm engine: sensors in, effects out, codes, storage and status."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .codes import find_code, hash_code, is_valid, random_code, valid_format
from .config import default_config, normalize
from .const import (
    DOMAIN,
    HAZARDS,
    HOUSE,
    KIND_DURESS,
    KIND_TECHNICAL,
    LOG_SIZE,
    ROLE_SHELL,
    STATE_STORAGE_KEY,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .discovery import discover, suggest_rooms
from .engine import Effect, Engine, new_state
from .outputs import ACK_ACTION, Outputs
from .texts import text

_LOGGER = logging.getLogger(__name__)

_SENSOR_SAVE_DELAY = 30
_TEST_SECONDS = 5


class GuardError(ServiceValidationError):
    """An action was refused. The key tells the frontend why."""

    def __init__(self, key: str, message: str) -> None:
        super().__init__(message)
        self.key = key


def _is_active(entity_id: str, state: str | None) -> bool | None:
    """Translate an entity state: True is open or triggered, None is unreachable."""
    if state in (None, STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if entity_id.startswith("lock."):
        return state in ("unlocked", "open", "opening", "unlocking", "jammed")
    if entity_id.startswith("cover."):
        return state != "closed"
    return state == "on"


class RoomFlowGuardManager:
    """Owns the engine, the configuration and the stored state."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._config_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True)
        self._state_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STATE_STORAGE_KEY, private=True)
        self.config: dict[str, Any] = {}
        self.codes: dict[str, dict[str, str]] = {}
        self.engine: Engine
        self.outputs = Outputs(hass, self)
        self.discovery: dict[str, Any] = {}
        self.log: list[dict[str, Any]] = []
        self._listeners: list[CALLBACK_TYPE] = []
        self._config_listeners: list[CALLBACK_TYPE] = []
        self._event_listeners: list[Callable[[str, dict[str, Any]], None]] = []
        self._unsub: list[CALLBACK_TYPE] = []
        self._unsub_states: CALLBACK_TYPE | None = None
        self._timer: CALLBACK_TYPE | None = None
        self._started = False
        self._failures = 0
        self._locked_until = 0.0
        self._code_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._saving: asyncio.Task[None] | None = None
        self._dirty = False

    # ----- life cycle -----

    async def async_start(self) -> None:
        """Load everything and follow the sensors."""
        self.discovery = discover(self.hass)
        stored = await self._config_store.async_load()
        if stored:
            self.config = normalize(stored["config"])
            self.codes = stored.get("codes", {})
        else:
            config = default_config(self.hass.config.language)
            rooms, groups = suggest_rooms(self.discovery)
            self.config = normalize({**config, "rooms": rooms, "groups": groups})
            await self._async_save_config()
        saved = await self._state_store.async_load() or {}
        self.log = saved.get("log", [])
        disarmed = next(m["id"] for m in self.config["modes"] if m["ha_state"] == "disarmed")
        self.engine = Engine(
            self.config,
            {**new_state(disarmed), **saved.get("engine", {})},
            lambda ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)),
        )
        self._track_states()
        self._unsub += [
            self.hass.bus.async_listen("mobile_app_notification_action", self._handle_mobile_action),
            async_track_time_interval(self.hass, self._hourly, timedelta(hours=1)),
            async_at_started(self.hass, self._handle_started),
        ]

    async def async_stop(self) -> None:
        """Stop all listeners and store the state."""
        for unsub in self._unsub:
            unsub()
        self._unsub.clear()
        if self._unsub_states:
            self._unsub_states()
            self._unsub_states = None
        if self._timer:
            self._timer()
            self._timer = None
        self.outputs.stop()
        for task in list(self._tasks):
            task.cancel()
        await self._state_store.async_save(self._stored_state())

    async def _handle_started(self, _hass: HomeAssistant) -> None:
        self._started = True
        self.discovery = discover(self.hass)
        self.add_log("started")
        self._read_all()

    @callback
    def _read_all(self) -> None:
        """Compare all sensors with their last known state."""
        effects: list[Effect] = []
        for entity_id in self._tracked():
            state = self.hass.states.get(entity_id)
            effects += self.engine.sensor_changed(
                entity_id, _is_active(entity_id, state.state if state else None), self._now()
            )
        self._apply(effects + self.engine.process(self._now()))

    def _tracked(self) -> list[str]:
        contacts = [d["contact"] for d in self.config["doors"] if d["contact"]]
        return list(dict.fromkeys([*self.engine.sensor_room, *contacts]))

    def _track_states(self) -> None:
        if self._unsub_states:
            self._unsub_states()
        self._unsub_states = async_track_state_change_event(self.hass, self._tracked(), self._handle_state)

    @callback
    def _handle_state(self, event: Event[EventStateChangedData]) -> None:
        if not self._started:
            return
        entity_id = event.data["entity_id"]
        new = event.data["new_state"]
        active = _is_active(entity_id, new.state if new else None)
        effects = self.engine.sensor_changed(entity_id, active, self._now())
        self._state_store.async_delay_save(self._stored_state, _SENSOR_SAVE_DELAY)
        self._apply(effects, important=bool(effects))

    @callback
    def _handle_mobile_action(self, event: Event) -> None:
        action = str(event.data.get("action", ""))
        if not action.startswith(ACK_ACTION):
            return
        user = event.context.user_id
        self.hass.async_create_task(self._async_mobile_ack(action.removeprefix(f"{ACK_ACTION}_"), user))

    async def _async_mobile_ack(self, kind: str, user_id: str | None) -> None:
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        self._apply(self.engine.acknowledge(user.name if user and user.name else "App", [kind]))

    async def _hourly(self, _now: datetime) -> None:
        await self.hass.async_add_executor_job(self.outputs.delete_old_images, self.config["settings"]["image_hours"])

    # ----- timing and effects -----

    def _now(self) -> float:
        return dt_util.utcnow().timestamp()

    @callback
    def _schedule(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        now = self._now()
        deadline = self.engine.next_deadline(now)
        if deadline is not None:
            self._timer = async_call_later(self.hass, max(0.05, deadline - now + 0.01), self._handle_timer)

    @callback
    def _handle_timer(self, _now: datetime) -> None:
        self._timer = None
        self._apply(self.engine.process(self._now()))

    @callback
    def _apply(self, effects: list[Effect], important: bool = True) -> None:
        """Carry out effects, then store, reschedule and inform the entities."""
        trial = self.config["settings"]["trial"]
        for effect in effects:
            kind = effect["type"]
            if kind == "event":
                self._log_event(effect["event"], effect["data"])
                self.fire_event(effect["event"], effect["data"])
            elif kind == "step":
                self._start_step(effect["step"], effect["incident"], trial)
            elif trial:
                continue
            elif kind == "incident_start":
                self.outputs.take_picture(effect["incident"])
            elif kind == "incident_end":
                self._run(self._async_end(effect["incident"]), "all_clear")
            elif kind == "silence":
                self._run(self.outputs.silence(), "siren_off")
            elif kind == "room_light":
                self._run(self.outputs.room_light(effect["rooms"]), "light_on")
            elif kind == "door_open":
                self._run(self.outputs.open_door(effect["door"]), "open_door")
            elif kind == "door_close":
                self._run(self.outputs.close_door(effect["door"]), "open_door")
        self._schedule()
        if important:
            self._save_soon()
        for listener in list(self._listeners):
            listener()

    async def _async_end(self, incident: dict[str, Any]) -> None:
        if not any(i["phase"] == "alarm" for i in self.engine.state["incidents"].values()):
            await self.outputs.restore()
        await self.outputs.all_clear(incident)

    def _start_step(self, step: dict[str, Any], incident: dict[str, Any], trial: bool) -> None:
        # The incident may change or end while the step runs.
        incident = {**incident, "rooms": list(incident["rooms"]), "sensors": list(incident["sensors"])}
        targets = ", ".join(self.outputs.targets(step, incident)) if step["type"] == "notify" else ""
        name = self.text(f"step.{step['type']}", targets=targets or self.text("nobody"))
        title = self.text(f"title.{incident['kind']}")
        if trial:
            self.add_log("trial_step", title=title, step=name)
            return
        if incident["kind"] != KIND_DURESS:
            self.add_log("step", title=title, step=name)
        self._run(self.outputs.run_step(step, incident), step["type"], silent=incident["kind"] == KIND_DURESS)

    def _run(self, coro: Any, step: str, silent: bool = False) -> None:
        """Run an output in the background; a failing device must never stop the others."""

        async def guarded() -> None:
            try:
                await coro
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("RoomFlow Guard step %s failed: %s", step, err)
                if not silent:
                    self.add_log("failed", step=self.text(f"step.{step}"), error=str(err)[:200])

        task = self.hass.async_create_task(guarded(), f"{DOMAIN}_{step}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @callback
    def fire_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Tell automations what happened, by bus event and event entity."""
        payload = {**data, "trial": self.config["settings"]["trial"]}
        self.hass.bus.async_fire(f"{DOMAIN}_event", {"type": event_type, **payload})
        for listener in list(self._event_listeners):
            listener(event_type, payload)

    # ----- names and texts -----

    def text(self, key: str, **params: Any) -> str:
        return text(self.hass.config.language, key, **params)

    def entity_name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.name if state else self.discovery.get("names", {}).get(entity_id, entity_id)

    def room_name(self, room_id: str) -> str:
        return self.discovery.get("areas", {}).get(room_id, {}).get("name", room_id)

    def scope_name(self, scope: str) -> str:
        kind, _, ident = scope.partition(":")
        if kind == "group":
            return self.engine.groups[ident]["name"] if ident in self.engine.groups else ident
        return self.room_name(ident) if kind == "room" else self.text("house")

    def params(self, incident: dict[str, Any]) -> dict[str, Any]:
        """Placeholders that messages and announcements may use."""
        settings = self.config["settings"]
        person = next((p["name"] for p in self.config["people"] if p["id"] == incident.get("person")), "")
        door = self.engine.doors.get(incident.get("door", ""), {}).get("name", "")
        kind = incident["kind"]
        return {
            "title": self.text(f"title.{kind}"),
            "sensor": ", ".join(self.entity_name(s) for s in incident["sensors"]) or self.text(f"title.{kind}"),
            "room": ", ".join(self.room_name(r) for r in incident["rooms"]) or self.text("house"),
            "mode": self.engine.modes.get(incident["mode"], {}).get("name", ""),
            "seconds": incident.get("seconds", ""),
            "address": settings["address"],
            "phone": settings["phone"],
            "person": person,
            "door": door,
        }

    def _by(self, name: str) -> str:
        return self.text("by", name=name) if name else ""

    def add_log(self, key: str, **params: Any) -> None:
        """Append a readable line to the history."""
        self.log.append({"at": self._now(), "type": key, "text": self.text(f"log.{key}", **params)})
        del self.log[:-LOG_SIZE]

    def _log_event(self, event_type: str, data: dict[str, Any]) -> None:
        if event_type == "step":
            return
        mode = self.engine.modes.get(data.get("mode", ""), {}).get("name", "")
        self.add_log(
            event_type,
            scope=self.scope_name(data.get("scope", HOUSE)),
            mode=mode,
            who=data.get("by", "") if event_type in ("arming", "acknowledged") else self._by(data.get("by", "")),
            seconds=int(data.get("seconds", 0)),
            sensor=", ".join(self.entity_name(s) for s in data.get("sensors", [])) or "–",
            room=", ".join(
                dict.fromkeys(
                    self.room_name(r)
                    for r in data.get("rooms")
                    or [self.engine.sensor_room[s] for s in data.get("sensors", []) if s in self.engine.sensor_room]
                )
            )
            or self.text("house"),
            title=self.text(f"title.{data['kind']}") if "kind" in data else "",
            door=self.engine.doors.get(data.get("door", ""), {}).get("name", ""),
        )

    # ----- codes -----

    def codes_active(self) -> bool:
        """Whether at least one person can use a code."""
        return any(p["enabled"] and self.codes.get(p["id"], {}).get("code") for p in self.config["people"])

    def _error(self, key: str, **params: Any) -> GuardError:
        return GuardError(key, self.text(f"err.{key}", **params))

    async def _async_verify(self, code: str) -> tuple[dict[str, Any], bool]:
        """Return the person of a valid code and whether it is the duress code."""
        async with self._code_lock:
            now = self._now()
            if now < self._locked_until:
                raise self._error("locked", seconds=int(self._locked_until - now) + 1)
            found = None
            if valid_format(code):
                found = await self.hass.async_add_executor_job(find_code, code, self.codes)
            person = next((p for p in self.config["people"] if found and p["id"] == found[0]), None)
            uses = self.engine.state["uses"].get(person["id"], 0) if person else 0
            if person and found and is_valid(person, dt_util.now(), uses):
                self._failures = 0
                return person, found[1]
            self._failures += 1
            settings = self.config["settings"]
            if self._failures >= settings["max_failures"]:
                self._failures = 0
                self._locked_until = now + settings["lock_seconds"]
                self._apply(
                    [
                        {"type": "event", "event": "locked_out", "data": {}},
                        *self.engine.one_shot(KIND_TECHNICAL, [], "locked_out"),
                    ]
                )
                raise self._error("locked", seconds=settings["lock_seconds"])
            self._apply([{"type": "event", "event": "wrong_code", "data": {}}])
            raise self._error("wrong_code")

    def _covers(self, person: dict[str, Any], scope: str) -> bool:
        if person["all_groups"]:
            return True
        allowed = {r for g in person["groups"] for r in self.engine.scope_rooms(f"group:{g}")}
        rooms = self.engine.scope_rooms(scope)
        return scope != HOUSE and bool(rooms) and set(rooms) <= allowed

    async def _async_authorize(
        self, code: str | None, right: str, scope: str, *, trusted: bool = False
    ) -> tuple[str, dict[str, Any] | None]:
        """Check a code for one right. Returns the name for the history and the person."""
        if code:
            person, duress = await self._async_verify(code)
            if not person[right] or not self._covers(person, scope):
                raise self._error("not_allowed")
            if duress:
                self._apply(self.engine.duress(person["id"]))
            self._count_use(person)
            return person["name"], person
        if not self.codes_active():
            return "", None
        if trusted and self.config["settings"]["trust_automations"]:
            return "Automation", None
        raise self._error("code_required")

    def _count_use(self, person: dict[str, Any]) -> None:
        if person["max_uses"]:
            uses = self.engine.state["uses"]
            uses[person["id"]] = uses.get(person["id"], 0) + 1

    # ----- actions -----

    def _check_scope(self, scope: str) -> None:
        if not self.engine.scope_exists(scope):
            raise self._error("unknown", name=scope)

    def resolve_mode(self, value: str) -> str:
        """Find a mode by id or by name."""
        for mode in self.config["modes"]:
            if value == mode["id"] or value.casefold() == mode["name"].casefold():
                return mode["id"]
        raise self._error("unknown", name=value)

    async def async_set_mode(
        self,
        mode: str,
        scope: str = HOUSE,
        *,
        code: str | None = None,
        force: bool = False,
        skip_delay: bool = False,
        trusted: bool = False,
        name: str = "",
    ) -> None:
        """Switch the house, a group or a room to a mode."""
        self._check_scope(scope)
        mode_id = self.resolve_mode(mode)
        engine = self.engine
        if engine.is_disarmed_mode(mode_id):
            await self.async_disarm(scope, code=code, trusted=trusted, mode_id=mode_id, name=name)
            return
        current = engine.modes[engine.state["mode"]]
        if trusted and current["blocks_auto_arm"]:
            self.add_log("auto_blocked", mode=current["name"])
            self._apply([])
            return
        if any(k not in HAZARDS for k in engine.state["incidents"]):
            raise self._error("incident")
        if engine.is_weaker(scope, mode_id):
            name = (await self._async_authorize(code, "can_disarm", scope, trusted=trusted))[0] or name
        elif code or self.config["settings"]["arm_code_required"]:
            name = (await self._async_authorize(code, "can_arm", scope, trusted=trusted))[0] or name
        blocking, effects = engine.arm(scope, mode_id, self._now(), force=force, skip_delay=skip_delay, by=name)
        self._apply(effects)
        if blocking:
            raise self._error("open", sensor=", ".join(self.entity_name(s) for s in blocking))

    async def async_disarm(
        self,
        scope: str = HOUSE,
        *,
        code: str | None = None,
        trusted: bool = False,
        mode_id: str | None = None,
        name: str = "",
    ) -> None:
        """Disarm the house, a group or a room."""
        self._check_scope(scope)
        engine = self.engine
        # Switching between modes without protection needs no code.
        if code or engine.is_weaker(scope, mode_id or engine.disarmed_mode):
            name = (await self._async_authorize(code, "can_disarm", scope, trusted=trusted))[0] or name
        self._apply(engine.disarm(scope, self._now(), by=name, mode_id=mode_id))

    async def async_enter_code(self, code: str) -> dict[str, Any]:
        """Do everything a code allows right now: open doors, disarm or stop the escalation."""
        person, duress = await self._async_verify(code)
        engine = self.engine
        now = self._now()
        by = person["name"]
        done: list[str] = []
        alarms = [k for k in engine.state["incidents"] if k not in HAZARDS]
        if duress:
            self._apply(engine.duress(person["id"]))
        if person["can_disarm"]:
            if person["all_groups"]:
                if alarms or engine.state["arming"] or engine.armed_rooms():
                    self._apply(engine.disarm(HOUSE, now, by=by))
                    done.append("disarmed")
            else:
                for group_id in person["groups"]:
                    rooms = engine.scope_rooms(f"group:{group_id}")
                    if any(engine.room_armed(r) for r in rooms):
                        self._apply(engine.disarm(f"group:{group_id}", now, by=by))
                        done.append("disarmed")
        if person["can_acknowledge"] and any(
            i["phase"] == "alarm" and i["acknowledged_by"] is None for i in engine.state["incidents"].values()
        ):
            self._apply(engine.acknowledge(by))
            done.append("acknowledged")
        if person["doors"] and (alarms or not person["doors_only_on_alarm"]):
            for door_id in person["doors"]:
                await self.async_open_door_unchecked(door_id, by)
            done.append("door_opened")
        if done:
            self._count_use(person)
            self._apply([])
        return {"name": by, "done": list(dict.fromkeys(done))}

    async def async_acknowledge(self, name: str, *, code: str | None = None, trusted: bool = False) -> None:
        """Stop the escalation. Only hazards fall silent without a code, or an intruder could stop the alarm."""
        others = [k for k in self.engine.state["incidents"] if k not in HAZARDS]
        kinds = None
        if code:
            person, duress = await self._async_verify(code)
            if not person["can_acknowledge"]:
                raise self._error("not_allowed")
            if duress:
                self._apply(self.engine.duress(person["id"]))
            name = person["name"]
        elif others and self.codes_active() and not (trusted and self.config["settings"]["trust_automations"]):
            if len(others) == len(self.engine.state["incidents"]):
                raise self._error("code_required")
            kinds = HAZARDS
        self._apply(self.engine.acknowledge(name or "Dashboard", kinds))

    async def async_panic(self, name: str = "") -> None:
        """Raise a panic alarm."""
        self._apply(self.engine.panic(self._now(), name))

    async def async_skip_delay(self) -> None:
        """Arm at once instead of waiting for the exit delay."""
        self._apply(self.engine.skip_delay())

    async def async_open_door(self, door_id: str, *, code: str | None = None, trusted: bool = False) -> None:
        """Open a door for somebody, authorized by a resident's code."""
        if door_id not in self.engine.doors:
            raise self._error("unknown", name=door_id)
        name, _person = await self._async_authorize(code, "can_disarm", HOUSE, trusted=trusted)
        await self.async_open_door_unchecked(door_id, name)

    async def async_open_door_unchecked(self, door_id: str, name: str) -> None:
        """Open a door after the caller has checked the authorization."""
        self._apply(self.engine.open_door(door_id, self._now(), name))

    async def async_create_delivery(self, name: str, door_id: str, hours: int, *, code: str | None) -> dict[str, Any]:
        """Create a code for one use within a time window. The code is returned once and only stored as a hash."""
        if door_id not in self.engine.doors:
            raise self._error("unknown", name=door_id)
        by, _person = await self._async_authorize(code, "can_create_delivery", HOUSE)
        now = dt_util.now()
        uses = self.engine.state["uses"]
        people = [p for p in self.config["people"] if p["kind"] != "delivery" or is_valid(p, now, uses.get(p["id"], 0))]
        person_id = f"delivery_{int(self._now())}"
        while any(p["id"] == person_id for p in people):
            person_id += "_1"
        until = now + timedelta(hours=hours)
        people.append(
            {
                "id": person_id,
                "name": name or self.engine.doors[door_id]["name"],
                "kind": "delivery",
                "doors": [door_id],
                "valid_from": now.strftime("%Y-%m-%dT%H:%M"),
                "valid_until": until.strftime("%Y-%m-%dT%H:%M"),
                "max_uses": 1,
            }
        )
        fresh = random_code()
        while await self.hass.async_add_executor_job(find_code, fresh, self.codes):
            fresh = random_code()
        self.codes[person_id] = {"code": await self.hass.async_add_executor_job(hash_code, fresh)}
        self._use_config(normalize({**self.config, "people": people}))
        await self._async_save_config()
        self.add_log("delivery", name=people[-1]["name"], who=self._by(by))
        self._apply([])
        return {"code": fresh, "valid_until": until.timestamp()}

    # ----- administration -----

    def _require_disarmed(self) -> None:
        """Settings stay locked while armed, so an open tablet is no way around the code."""
        if self.codes_active() and (
            self.engine.armed_rooms() or self.engine.state["incidents"] or self.engine.state["arming"]
        ):
            raise self._error("armed")

    async def async_save_config(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Validate, store and apply a configuration."""
        self._require_disarmed()
        self._use_config(normalize(raw))
        await self._async_save_config()
        self._track_states()
        self.add_log("config")
        self._read_all()
        return self.config

    def _use_config(self, config: dict[str, Any]) -> None:
        self.config = config
        ids = {p["id"] for p in config["people"]}
        self.codes = {k: v for k, v in self.codes.items() if k in ids}
        self.engine.set_config(config)
        self.engine.state["uses"] = {k: v for k, v in self.engine.state["uses"].items() if k in ids}
        for listener in list(self._config_listeners):
            listener()

    async def async_set_code(self, person_id: str, code: str | None, duress: bool = False) -> None:
        """Set or remove the code of a person."""
        self._require_disarmed()
        if not any(p["id"] == person_id for p in self.config["people"]):
            raise self._error("unknown", name=person_id)
        key = "duress" if duress else "code"
        entry = dict(self.codes.get(person_id, {}))
        entry.pop(key, None)
        if code:
            if not valid_format(code):
                raise self._error("code_format")
            others = {**self.codes, person_id: entry}
            if await self.hass.async_add_executor_job(find_code, code, others):
                raise self._error("code_used")
            entry[key] = await self.hass.async_add_executor_job(hash_code, code)
            self.engine.state["uses"].pop(person_id, None)
        self.codes = {**self.codes, person_id: entry}
        await self._async_save_config()
        self._apply([])

    async def async_test_step(self, kind: str, step_id: str, room_id: str | None) -> None:
        """Really carry out one step for a few seconds, also during the trial run."""
        step = next((s for s in self.config["chains"].get(kind, []) if s["id"] == step_id), None)
        if step is None:
            raise self._error("unknown", name=step_id)
        rooms = [room_id] if room_id in self.engine.rooms else list(self.engine.rooms)[:1]
        sensors = [s for r in rooms for s, c in self.engine.rooms[r]["sensors"].items() if c["role"] == ROLE_SHELL][:1]
        incident = {
            "id": f"test_{int(self._now())}",
            "kind": kind,
            "phase": "test",
            "mode": self.engine.state["mode"],
            "sensors": sensors,
            "rooms": rooms,
            "seconds": 30,
            "reason": "test",
        }
        try:
            await self.outputs.run_step(step, incident)
        except HomeAssistantError as err:
            raise GuardError("failed", str(err)) from err

        async def finish() -> None:
            await asyncio.sleep(_TEST_SECONDS)
            if not any(i["phase"] == "alarm" for i in self.engine.state["incidents"].values()):
                await self.outputs.restore()

        if step["type"] in ("light_on", "light_blink", "siren_on"):
            self._run(finish(), "siren_off")

    def refresh_discovery(self) -> dict[str, Any]:
        self.discovery = discover(self.hass)
        return self.discovery

    # ----- storage -----

    async def _async_save_config(self) -> None:
        await self._config_store.async_save({"config": self.config, "codes": self.codes})

    @callback
    def _save_soon(self) -> None:
        """Store the state at once; changes during a write are stored right after it."""
        self._dirty = True
        if self._saving is None or self._saving.done():
            self._saving = self.hass.async_create_task(self._async_save_state(), f"{DOMAIN}_save")

    async def _async_save_state(self) -> None:
        while self._dirty:
            self._dirty = False
            await self._state_store.async_save(self._stored_state())

    @callback
    def _stored_state(self) -> dict[str, Any]:
        return {"engine": self.engine.state, "log": self.log}

    # ----- listeners and status -----

    def _add(self, listeners: list[Any], listener: Any) -> CALLBACK_TYPE:
        listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in listeners:
                listeners.remove(listener)

        return remove

    @callback
    def add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call a function after every change of the state."""
        return self._add(self._listeners, listener)

    @callback
    def add_config_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call a function after every change of the configuration."""
        return self._add(self._config_listeners, listener)

    @callback
    def add_event_listener(self, listener: Callable[[str, dict[str, Any]], None]) -> CALLBACK_TYPE:
        """Call a function for every event."""
        return self._add(self._event_listeners, listener)

    def problems(self) -> list[str]:
        """Assigned sensors that are unreachable."""
        return self.engine.missing_sensors()

    def open_now(self) -> list[str]:
        """All assigned doors and windows that are open."""
        return [
            s
            for s, r in self.engine.sensor_room.items()
            if self.engine.rooms[r]["sensors"][s]["role"] == ROLE_SHELL and self.engine.sensors.get(s)
        ]

    def checks(self) -> list[str]:
        """Setup gaps that would weaken the protection."""
        people = [p for p in self.config["people"] if p["enabled"]]
        chains = self.config["chains"]
        notify = [s for steps in chains.values() for s in steps if s["type"] == "notify"]
        result = []
        if not self.engine.sensor_room:
            result.append("no_sensors")
        if not self.codes_active():
            result.append("no_codes")
        if not any(p["notify"] for p in people if p["kind"] == "resident"):
            result.append("no_phone")
        neighbours = any(p["kind"] == "neighbour" and p["notify"] for p in people)
        if neighbours and not (self.config["settings"]["address"] and self.config["settings"]["phone"]):
            result.append("no_address")
        if any(s["type"] == "speak" for c in chains.values() for s in c) and not self.config["settings"]["tts_entity"]:
            result.append("no_tts")
        if not any(s["type"] == "notify" for s in chains["intrusion"]) or not notify:
            result.append("no_notify")
        if not any(c["role"] in ("smoke", "gas") for r in self.engine.rooms.values() for c in r["sensors"].values()):
            result.append("no_smoke")
        return result

    def status(self, admin: bool = False) -> dict[str, Any]:
        """Live state for the dashboard card and the panel."""
        engine = self.engine
        state = engine.state
        now = self._now()
        incidents = []
        for incident in state["incidents"].values():
            facts = self.params(incident)
            incidents.append(
                {
                    "id": incident["id"],
                    "kind": incident["kind"],
                    "phase": incident["phase"],
                    "title": facts["title"],
                    "sensor": facts["sensor"],
                    "room": facts["room"],
                    "rooms": incident["rooms"],
                    "until": incident["until"],
                    "started": incident["started"],
                    "confirmed": incident["confirmed"],
                    "acknowledged_by": incident["acknowledged_by"],
                    "camera": self.outputs.alarm_camera(incident),
                    "needs_code": incident["kind"] not in HAZARDS and self.codes_active(),
                }
            )
        arming = state["arming"]
        result: dict[str, Any] = {
            "now": now,
            "trial": self.config["settings"]["trial"],
            "mode": state["mode"],
            "state": engine.panel_state(HOUSE),
            "partial": engine.partially_armed(),
            "modes": [
                {
                    "id": m["id"],
                    "name": m["name"],
                    "icon": m["icon"],
                    "armed": m["ha_state"] != "disarmed",
                    "open": [self.entity_name(s) for s in engine.open_sensors(HOUSE, m["id"])],
                }
                for m in self.config["modes"]
            ],
            "arming": arming
            and {
                "scope": arming["scope"],
                "name": self.scope_name(arming["scope"]),
                "mode": engine.modes[arming["mode"]]["name"],
                "until": arming["until"],
            },
            "incidents": incidents,
            "groups": [
                {
                    "id": g["id"],
                    "name": g["name"],
                    "rooms": g["rooms"],
                    "state": engine.panel_state(f"group:{g['id']}"),
                    "mode": state["overrides"].get(f"group:{g['id']}", state["mode"]),
                    "manual": f"group:{g['id']}" in state["overrides"],
                }
                for g in self.config["groups"]
            ],
            "rooms": [
                {
                    "id": r,
                    "name": self.room_name(r),
                    "state": engine.panel_state(f"room:{r}"),
                    "armed": engine.room_armed(r),
                    "manual": f"room:{r}" in state["overrides"],
                    "open": [self.entity_name(s) for s in self.open_now() if engine.sensor_room[s] == r],
                }
                for r in engine.rooms
            ],
            "open": [self.entity_name(s) for s in self.open_now()],
            "bypassed": [self.entity_name(s) for s in state["bypassed"]],
            "missing": [self.entity_name(s) for s in self.problems()],
            "codes": self.codes_active(),
            "arm_code": self.codes_active() and self.config["settings"]["arm_code_required"],
            "locked_until": self._locked_until if self._locked_until > now else None,
            "doors": [
                {"id": d["id"], "name": d["name"], "open_until": state["passes"].get(d["id"], {}).get("until")}
                for d in self.config["doors"]
            ],
        }
        if admin:
            result["checks"] = self.checks()
            result["log"] = self.log[::-1]
            result["has_code"] = {k: {"code": "code" in v, "duress": "duress" in v} for k, v in self.codes.items()}
        return result
