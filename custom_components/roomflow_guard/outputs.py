"""Carry out the steps of an alarm chain: messages, lights, sirens, announcements, scripts and doors."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    DOMAIN,
    KIND_DURESS,
    KIND_FIRE,
    KIND_NOTICE,
    KIND_PANIC,
    KIND_TECHNICAL,
    STEP_EVENT,
    STEP_LIGHT_BLINK,
    STEP_LIGHT_ON,
    STEP_NOTIFY,
    STEP_OPEN_DOOR,
    STEP_RUN,
    STEP_SIREN_OFF,
    STEP_SIREN_ON,
    STEP_SPEAK,
)
from .texts import fill

if TYPE_CHECKING:
    from .manager import RoomFlowGuardManager

_LOGGER = logging.getLogger(__name__)

ACK_ACTION = "ROOMFLOW_GUARD_ACK"
_SNAPSHOT_SCENE = f"{DOMAIN}_before_alarm"
_CAMERA_TIMEOUT = 5
_BLINK_SECONDS = 1.0
_LOCK_FEATURE_OPEN = 1


class Outputs:
    """Talks to the devices of the house."""

    def __init__(self, hass: HomeAssistant, manager: RoomFlowGuardManager) -> None:
        self._hass = hass
        self._manager = manager
        self._blink: asyncio.Task | None = None
        self._lights_saved = False
        self._sirens: set[str] = set()
        self._notified: dict[str, set[str]] = {}  # incident id -> notify targets, for the all-clear
        self._images: dict[str, asyncio.Task[str | None]] = {}

    # ----- helpers -----

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        await self._hass.services.async_call(domain, service, data, blocking=True)

    def _rooms(self, scope: str, incident: dict[str, Any]) -> list[str]:
        """Rooms of a step's scope; without a known room the whole house is meant."""
        engine = self._manager.engine
        hit = [r for r in incident["rooms"] if r in engine.rooms]
        if scope == "house" or not hit:
            return list(engine.rooms)
        if scope == "room":
            return hit
        groups = {g for r in hit for g in engine.room_groups[r]}
        return list(dict.fromkeys([*hit, *(r for g in groups for r in engine.scope_rooms(f"group:{g}"))]))

    def _collect(self, key: str, scope: str, incident: dict[str, Any]) -> list[str]:
        rooms = self._manager.engine.rooms
        return list(
            dict.fromkeys(
                entity
                for room_id in self._rooms(scope, incident)
                if key != "sirens" or rooms[room_id]["siren_allowed"]
                for entity in rooms[room_id][key]
                if self._available(entity)
            )
        )

    def _available(self, entity_id: str) -> bool:
        state = self._hass.states.get(entity_id)
        return state is not None and state.state != "unavailable"

    # ----- steps -----

    async def run_step(self, step: dict[str, Any], incident: dict[str, Any]) -> None:
        """Carry out one step."""
        kind = step["type"]
        if kind == STEP_NOTIFY:
            await self._notify(step, incident)
        elif kind == STEP_LIGHT_ON:
            await self._light_on(self._collect("lights", step["scope"], incident))
        elif kind == STEP_LIGHT_BLINK:
            await self._start_blinking(self._collect("lights", step["scope"], incident))
        elif kind == STEP_SIREN_ON:
            sirens = self._collect("sirens", step["scope"], incident)
            if sirens:
                self._sirens.update(sirens)
                await self._call("siren", "turn_on", {"entity_id": sirens})
        elif kind == STEP_SIREN_OFF:
            await self.sirens_off()
        elif kind == STEP_SPEAK:
            key = f"say.{incident['kind']}"
            message = step["message"] or self._manager.text(key)
            if message == key:
                message = self._manager.text("say.default")
            speakers = self._collect("speakers", step["scope"], incident)
            await self.speak(speakers, fill(message, self._manager.params(incident)), step["volume"])
        elif kind == STEP_RUN:
            await asyncio.gather(*(self._run(e, incident) for e in step["entities"]))
        elif kind == STEP_EVENT:
            self._manager.fire_event(
                "step",
                {
                    "name": step["event_name"],
                    "kind": incident["kind"],
                    "mode": incident["mode"],
                    "rooms": incident["rooms"],
                    "sensors": incident["sensors"],
                },
            )
        elif kind == STEP_OPEN_DOOR:
            for door_id in step["doors"]:
                await self._manager.async_open_door_unchecked(door_id, "")

    async def _run(self, entity_id: str, incident: dict[str, Any]) -> None:
        domain = entity_id.split(".")[0]
        if domain == "automation":
            await self._call("automation", "trigger", {"entity_id": entity_id})
        elif domain == "script":
            params = self._manager.params(incident)
            variables = {**params, "kind": incident["kind"], "rooms": incident["rooms"], "sensors": incident["sensors"]}
            await self._call("script", "turn_on", {"entity_id": entity_id, "variables": variables})
        elif domain in ("button", "input_button"):
            await self._call(domain, "press", {"entity_id": entity_id})
        else:
            await self._call("homeassistant", "turn_on", {"entity_id": entity_id})

    # ----- light and siren -----

    async def _save_lights(self) -> None:
        """Remember all lights once per alarm, so they can be restored afterwards."""
        if self._lights_saved:
            return
        lights = [e for r in self._manager.engine.rooms.values() for e in r["lights"] if self._available(e)]
        if not lights:
            return
        self._lights_saved = True
        await self._call(
            "scene", "create", {"scene_id": _SNAPSHOT_SCENE, "snapshot_entities": list(dict.fromkeys(lights))}
        )

    async def _light_on(self, lights: list[str]) -> None:
        if lights:
            await self._save_lights()
            await self._call("light", "turn_on", {"entity_id": lights, "brightness_pct": 100})

    async def room_light(self, rooms: list[str]) -> None:
        """Plain light reaction outside of an alarm."""
        lights = self._collect("lights", "room", {"rooms": rooms})
        if lights:
            await self._call("light", "turn_on", {"entity_id": lights})

    async def _start_blinking(self, lights: list[str]) -> None:
        if not lights:
            return
        await self._save_lights()
        self._stop_blinking()

        async def blink() -> None:
            on = True
            while True:
                try:
                    if on:
                        await self._call(
                            "light", "turn_on", {"entity_id": lights, "brightness_pct": 100, "transition": 0}
                        )
                    else:
                        await self._call("light", "turn_off", {"entity_id": lights, "transition": 0})
                except HomeAssistantError as err:
                    _LOGGER.warning("Blinking failed: %s", err)
                on = not on
                await asyncio.sleep(_BLINK_SECONDS)

        self._blink = self._hass.async_create_background_task(blink(), f"{DOMAIN}_blink")

    def _stop_blinking(self) -> None:
        if self._blink:
            self._blink.cancel()
            self._blink = None

    async def sirens_off(self) -> None:
        """Switch off all sirens, including those that ran before a restart."""
        known = {e for r in self._manager.engine.rooms.values() for e in r["sirens"]} | self._sirens
        self._sirens.clear()
        sirens = [e for e in known if self._available(e)]
        if sirens:
            await self._call("siren", "turn_off", {"entity_id": sirens})

    async def silence(self) -> None:
        """Stop everything that makes noise or flashes."""
        self._stop_blinking()
        await self.sirens_off()

    async def restore(self) -> None:
        """Silence and bring the lights back to their state before the alarm."""
        await self.silence()
        if self._lights_saved:
            self._lights_saved = False
            await self._call("scene", "turn_on", {"entity_id": f"scene.{_SNAPSHOT_SCENE}"})

    def stop(self) -> None:
        """Stop background work on unload."""
        self._stop_blinking()
        for task in self._images.values():
            task.cancel()
        self._images.clear()

    # ----- speech -----

    async def speak(self, speakers: list[str], message: str, volume: int) -> None:
        """Announce a text on media players."""
        tts = self._manager.config["settings"]["tts_entity"]
        if not speakers or not tts:
            return
        try:
            await self._call("media_player", "volume_set", {"entity_id": speakers, "volume_level": volume / 100})
        except HomeAssistantError as err:
            _LOGGER.debug("Setting the volume failed: %s", err)
        await self._call("tts", "speak", {"entity_id": tts, "media_player_entity_id": speakers, "message": message})

    # ----- messages -----

    def targets(self, step: dict[str, Any], incident: dict[str, Any]) -> dict[str, bool]:
        """Resolve recipients to notify targets; the value tells whether it is an outsider."""
        people = self._manager.config["people"]
        result: dict[str, bool] = {}
        for target in step["targets"]:
            kind, _, ident = target.partition(":")
            if kind == "notify":
                result.setdefault(ident, False)
                continue
            for person in people:
                if not person["enabled"] or (person["kind"] if kind == "kind" else person["id"]) != ident:
                    continue
                if incident["kind"] == KIND_DURESS and person["id"] == incident.get("person"):
                    # The phone of the person under pressure must stay silent.
                    continue
                for service in person["notify"]:
                    result.setdefault(service, person["kind"] == "neighbour")
        if incident["kind"] == KIND_DURESS:
            own = next((p["notify"] for p in people if p["id"] == incident.get("person")), [])
            result = {t: o for t, o in result.items() if t not in own}
        return result

    async def _notify(self, step: dict[str, Any], incident: dict[str, Any]) -> None:
        manager = self._manager
        params = manager.params(incident)
        camera = self._camera(incident)
        image = await self._image(incident, camera) if step["image"] and camera else None
        reason = incident.get("reason")
        key = (
            f"msg.{reason}"
            if reason in ("unavailable", "tamper", "arm_failed", "door_left_open", "locked_out")
            else f"msg.{incident['kind']}"
        )
        targets = self.targets(step, incident)
        if not targets:
            return

        async def send(target: str, outsider: bool) -> None:
            template = step["message"] or manager.text("msg.neighbour" if outsider else key)
            data = self._message(target, step, incident, fill(template, params), image, camera)
            await self._send(target, data)

        results = await asyncio.gather(*(send(t, o) for t, o in targets.items()), return_exceptions=True)
        failed = []
        for target, result in zip(targets, results, strict=True):
            if isinstance(result, BaseException):
                failed.append(f"{target}: {result}")
            else:
                self._notified.setdefault(incident["id"], set()).add(target)
        if failed:
            raise HomeAssistantError("; ".join(failed))

    def _message(
        self,
        target: str,
        step: dict[str, Any],
        incident: dict[str, Any],
        message: str,
        image: str | None,
        camera: str | None,
    ) -> dict[str, Any]:
        manager = self._manager
        payload: dict[str, Any] = {"title": manager.params(incident)["title"], "message": message}
        if not target.startswith("mobile_app_"):
            if step["attach_file"] and image:
                payload["data"] = {"attachments": [str(self._image_dir() / Path(image).name)]}
            return payload
        dashboard = manager.config["settings"]["dashboard_path"]
        data: dict[str, Any] = {"tag": f"{DOMAIN}_{incident['id']}", "clickAction": dashboard, "url": dashboard}
        if step["critical"]:
            data.update(
                {
                    "ttl": 0,
                    "priority": "high",
                    "channel": "alarm_stream",
                    "push": {
                        "interruption-level": "critical",
                        "sound": {"name": "default", "critical": 1, "volume": 1.0},
                    },
                }
            )
        if image:
            data["image"] = image
        actions = []
        if camera and step["image"]:
            actions.append({"action": "URI", "title": manager.text("btn.live"), "uri": f"entityId:{camera}"})
        if incident["phase"] == "alarm":
            actions.append({"action": f"{ACK_ACTION}_{incident['kind']}", "title": manager.text("btn.ack")})
        if incident["kind"] not in (KIND_NOTICE, KIND_TECHNICAL, KIND_DURESS, KIND_FIRE):
            actions.append({"action": "URI", "title": manager.text("btn.disarm"), "uri": dashboard})
        if actions:
            data["actions"] = actions
        payload["data"] = data
        return payload

    async def _send(self, target: str, data: dict[str, Any]) -> None:
        if target.startswith("notify."):
            await self._call(
                "notify", "send_message", {"entity_id": target, "title": data["title"], "message": data["message"]}
            )
        else:
            await self._call("notify", target, data)

    async def all_clear(self, incident: dict[str, Any]) -> None:
        """Tell everybody who was alerted that the alarm is over."""
        targets = self._notified.pop(incident["id"], set())
        title = self._manager.params(incident)["title"]
        data: dict[str, Any] = {
            "title": self._manager.text("title.all_clear"),
            "message": self._manager.text("msg.all_clear", title=title),
        }
        for target in targets:
            payload = dict(data)
            if target.startswith("mobile_app_"):
                payload["data"] = {"tag": f"{DOMAIN}_{incident['id']}"}
            try:
                await self._send(target, payload)
            except HomeAssistantError as err:
                _LOGGER.warning("All-clear to %s failed: %s", target, err)
        self._images.pop(incident["id"], None)

    # ----- pictures -----

    def _camera(self, incident: dict[str, Any]) -> str | None:
        """First reachable camera near the incident. Indoor cameras stay off limits while disarmed."""
        engine = self._manager.engine
        if not incident["rooms"]:
            return None
        rooms = [r for r in incident["rooms"] if r in engine.rooms]
        rooms += [r for r in self._rooms("group", incident) if r not in rooms]
        private = incident["kind"] in (KIND_NOTICE, KIND_TECHNICAL) and engine.is_disarmed_mode(engine.state["mode"])
        for room_id in rooms:
            if private and not engine.rooms[room_id]["outdoor"]:
                continue
            for camera in engine.rooms[room_id]["cameras"]:
                if self._available(camera):
                    return camera
        return None

    def alarm_camera(self, incident: dict[str, Any]) -> str | None:
        """Camera shown on the dashboard during an alarm."""
        return None if incident["kind"] == KIND_PANIC else self._camera(incident)

    def _image_dir(self) -> Path:
        media = self._hass.config.media_dirs.get("local") or self._hass.config.path("media")
        return Path(media) / DOMAIN

    def take_picture(self, incident: dict[str, Any]) -> None:
        """Save a picture right at the start of an alarm, independent of any message."""
        if camera := self.alarm_camera(incident):
            self._picture_task(incident["id"], camera)

    def _picture_task(self, incident_id: str, camera: str) -> asyncio.Task[str | None]:
        task = self._images.get(incident_id)
        if task is None:
            task = self._hass.async_create_background_task(self._snapshot(camera, incident_id), f"{DOMAIN}_image")
            self._images[incident_id] = task
        return task

    async def _image(self, incident: dict[str, Any], camera: str) -> str | None:
        incident_id = incident["id"]
        if incident["phase"] != "alarm":
            return await self._snapshot(camera, incident_id)
        return await self._picture_task(incident_id, camera)

    async def _snapshot(self, camera: str, incident_id: str) -> str | None:
        from homeassistant.components.camera import async_get_image

        try:
            picture = await async_get_image(self._hass, camera, timeout=_CAMERA_TIMEOUT)
        except (HomeAssistantError, TimeoutError) as err:
            _LOGGER.warning("No picture from %s: %s", camera, err)
            return None
        folder = self._image_dir()
        name = f"{time.strftime('%Y%m%d_%H%M%S')}_{incident_id}.jpg"

        def write() -> None:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(picture.content)

        try:
            await self._hass.async_add_executor_job(write)
        except OSError as err:
            _LOGGER.warning("Picture could not be saved: %s", err)
            return None
        return f"/media/local/{DOMAIN}/{name}"

    def delete_old_images(self, hours: int) -> None:
        """Remove expired pictures. Blocking: run it in an executor."""
        folder = self._image_dir()
        if not folder.is_dir():
            return
        limit = time.time() - hours * 3600
        for file in folder.glob("*.jpg"):
            try:
                if file.stat().st_mtime < limit:
                    file.unlink()
            except OSError as err:
                _LOGGER.warning("Picture could not be deleted: %s", err)

    # ----- doors -----

    async def open_door(self, door: dict[str, Any]) -> None:
        """Open a door and tell the visitor what to do."""
        entity_id = door["entity_id"]
        domain = entity_id.split(".")[0]
        target = {"entity_id": entity_id}
        if domain == "lock":
            state = self._hass.states.get(entity_id)
            features = int(state.attributes.get("supported_features", 0)) if state else 0
            await self._call("lock", "open" if features & _LOCK_FEATURE_OPEN else "unlock", target)
        elif domain == "cover":
            await self._call("cover", "open_cover", target)
        elif domain == "button":
            await self._call("button", "press", target)
        else:
            await self._call("homeassistant", "turn_on", target)
        await self.speak(door["speakers"], door["message"] or self._manager.text("say.door"), door["volume"])

    async def close_door(self, door: dict[str, Any]) -> None:
        """Lock again. Covers stay open, because nobody checks whether something is in the way."""
        domain = door["entity_id"].split(".")[0]
        if not door["relock"]:
            return
        if domain == "lock":
            await self._call("lock", "lock", {"entity_id": door["entity_id"]})
        elif domain in ("switch", "input_boolean"):
            await self._call("homeassistant", "turn_off", {"entity_id": door["entity_id"]})
