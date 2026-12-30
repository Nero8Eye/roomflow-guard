"""Codes and rights of people. This module does not import Home Assistant."""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any

import bcrypt

from .const import CODE_MAX, CODE_MIN

_ROUNDS = 10


def valid_format(code: Any) -> bool:
    """Codes are digits only, so every keypad can enter them."""
    return isinstance(code, str) and code.isascii() and code.isdigit() and CODE_MIN <= len(code) <= CODE_MAX


def hash_code(code: str) -> str:
    """Hash a code. Blocking: run it in an executor."""
    return bcrypt.hashpw(code.encode(), bcrypt.gensalt(rounds=_ROUNDS)).decode()


def find_code(code: str, hashes: dict[str, dict[str, str]]) -> tuple[str, bool] | None:
    """Return the person id and whether it is the duress code. Blocking: run it in an executor.

    All hashes are checked, so the duration does not reveal which entry matched.
    """
    found: tuple[str, bool] | None = None
    for person_id, entry in hashes.items():
        for key, duress in (("code", False), ("duress", True)):
            if entry.get(key) and bcrypt.checkpw(code.encode(), entry[key].encode()) and found is None:
                found = (person_id, duress)
    return found


def random_code(length: int = 6) -> str:
    """A random numeric code."""
    return "".join(secrets.choice("0123456789") for _ in range(length))


def in_window(minutes: int, start: str, end: str) -> bool:
    """Whether a time of day is inside a window that may cross midnight. Without both ends it always is."""
    if not start or not end:
        return True
    low, high = (int(t[:2]) * 60 + int(t[3:]) for t in (start, end))
    if low <= high:
        return low <= minutes < high
    return minutes >= low or minutes < high


def is_valid(person: dict[str, Any], now: datetime, uses: int) -> bool:
    """Whether a person's code may be used at this local time."""
    if not person["enabled"]:
        return False
    stamp = now.strftime("%Y-%m-%dT%H:%M")
    if person["valid_from"] and stamp < person["valid_from"]:
        return False
    if person["valid_until"] and stamp >= person["valid_until"]:
        return False
    if person["weekdays"] and now.weekday() not in person["weekdays"]:
        return False
    if not in_window(now.hour * 60 + now.minute, person["time_from"], person["time_to"]):
        return False
    return not person["max_uses"] or uses < person["max_uses"]
