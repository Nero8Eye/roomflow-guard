"""Constants of RoomFlow Guard. This module does not import Home Assistant."""

from __future__ import annotations

DOMAIN = "roomflow_guard"
VERSION = "0.1.0"

STORAGE_KEY = f"{DOMAIN}.config"
STATE_STORAGE_KEY = f"{DOMAIN}.state"
STORAGE_VERSION = 1

STATIC_URL = f"/{DOMAIN}_static"
CARD_FILE = "roomflow-guard-card.js"
PANEL_FILE = "roomflow-guard-panel.js"
PANEL_ELEMENT = "roomflow-guard-panel"
PANEL_URL_PATH = "roomflow-guard"

# Reactions ordered by strictness. The strictest one wins when a room is in several groups.
REACTION_OFF = "off"
REACTION_LIGHT = "light"
REACTION_NOTICE = "notice"
REACTION_DELAYED = "delayed"
REACTION_INSTANT = "instant"
REACTIONS = (REACTION_OFF, REACTION_LIGHT, REACTION_NOTICE, REACTION_DELAYED, REACTION_INSTANT)
RANK = {name: rank for rank, name in enumerate(REACTIONS)}

# Sensor classes that a rule distinguishes.
SHELL = "shell"
INTERIOR = "interior"
CLASSES = (SHELL, INTERIOR)

ROLE_SHELL = "shell"
ROLE_INTERIOR = "interior"
ROLE_PERSON = "person"
ROLE_SMOKE = "smoke"
ROLE_GAS = "gas"
ROLE_WATER = "water"
ROLE_TAMPER = "tamper"
ROLE_PANIC = "panic"
ROLES = (
    ROLE_SHELL,
    ROLE_INTERIOR,
    ROLE_PERSON,
    ROLE_SMOKE,
    ROLE_GAS,
    ROLE_WATER,
    ROLE_TAMPER,
    ROLE_PANIC,
)
ROLE_CLASS = {ROLE_SHELL: SHELL, ROLE_INTERIOR: INTERIOR, ROLE_PERSON: INTERIOR}

KIND_NOTICE = "notice"
KIND_PREALARM = "prealarm"
KIND_INTRUSION = "intrusion"
KIND_FIRE = "fire"
KIND_WATER = "water"
KIND_SABOTAGE = "sabotage"
KIND_PANIC = "panic"
KIND_DURESS = "duress"
KIND_TECHNICAL = "technical"
CHAINS = (
    KIND_PREALARM,
    KIND_INTRUSION,
    KIND_FIRE,
    KIND_WATER,
    KIND_SABOTAGE,
    KIND_PANIC,
    KIND_DURESS,
    KIND_NOTICE,
    KIND_TECHNICAL,
)
# Chains without an incident behind them: all steps run at once.
ONE_SHOT_CHAINS = (KIND_PREALARM, KIND_DURESS, KIND_NOTICE, KIND_TECHNICAL)
HAZARDS = (KIND_FIRE, KIND_WATER)
ROLE_HAZARD = {ROLE_SMOKE: KIND_FIRE, ROLE_GAS: KIND_FIRE, ROLE_WATER: KIND_WATER}

STEP_NOTIFY = "notify"
STEP_LIGHT_ON = "light_on"
STEP_LIGHT_BLINK = "light_blink"
STEP_SIREN_ON = "siren_on"
STEP_SIREN_OFF = "siren_off"
STEP_SPEAK = "speak"
STEP_RUN = "run"
STEP_EVENT = "event"
STEP_OPEN_DOOR = "open_door"
STEP_TYPES = (
    STEP_NOTIFY,
    STEP_LIGHT_ON,
    STEP_LIGHT_BLINK,
    STEP_SIREN_ON,
    STEP_SIREN_OFF,
    STEP_SPEAK,
    STEP_RUN,
    STEP_EVENT,
    STEP_OPEN_DOOR,
)
STEP_SCOPES = ("room", "group", "house")

PERSON_KINDS = ("resident", "contact", "neighbour", "guest", "delivery")

HA_STATES = (
    "disarmed",
    "armed_home",
    "armed_away",
    "armed_night",
    "armed_vacation",
    "armed_custom_bypass",
)

HOUSE = "house"

EVENT_TYPES = (
    "arming",
    "armed",
    "disarmed",
    "arm_failed",
    "notice",
    "prealarm",
    "alarm",
    "step",
    "acknowledged",
    "all_clear",
    "wrong_code",
    "locked_out",
    "door_opened",
    "door_left_open",
    "technical",
)

# A sensor must stay unreachable this long before it is reported.
UNAVAILABLE_SECONDS = 120
# Repeated notices of the same sensor are muted for this long.
NOTICE_COOLDOWN = 60
# Remaining exit delay once a door with "arm after closing" closes; bridges contact bounce.
CLOSE_SETTLE_SECONDS = 5
LOG_SIZE = 200
CODE_MIN = 4
CODE_MAX = 10
