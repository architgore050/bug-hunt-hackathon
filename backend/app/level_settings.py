"""Per-event level enablement and bounded-runner practice policy.

Both policies live in the event configuration JSON (``app.events.config``) so
the organizer console can change them through the existing config revision
endpoint (step-up + reason) without a schema migration:

``levels``::

    {"enabled": {"1": true, "2": true, "3": false, "4": false}}

Levels 3 and 4 default to OFF: the event is a two-level event unless an
organizer turns a later level on. The four-level flow is linear, so the ACTIVE
levels are the contiguous prefix of enabled levels (1, 2, ...): enabling
Level 4 while Level 3 is off has no effect until Level 3 is on too. Level 1
must stay enabled (an event always has at least its first level).

``execution``::

    {"practice_enabled": true, "min_level": 2, "free_form": true}

The bounded command runner (the "terminal") is a Level 2+ practice surface
when enabled; Level 1 never has one. ``free_form`` widens the runner from the
server-published command allowlist to a participant-typed command line (still
one argv, no shell, bounded by the wall limit and output cap). It defaults to
FALSE: an event only accepts typed commands when the organizer opts in.
Absent config keeps the conservative default: practice OFF, minimum Level 3
(the historical editable-workspace gate).

This module is pure policy: callers read the event config and pass it in.
"""

from __future__ import annotations

LEVEL_COUNT = 4

DEFAULT_LEVEL_ENABLED: dict[int, bool] = {1: True, 2: True, 3: False, 4: False}

DEFAULT_EXECUTION_MIN_LEVEL = 3
DEFAULT_EXECUTION_PRACTICE_ENABLED = False
DEFAULT_EXECUTION_FREE_FORM = False
# The runner is a practice surface for Levels 2-4 only: Level 1 is the
# bug-hunting level and stays terminal-free by policy, whatever the config says.
EXECUTION_MIN_ALLOWED_LEVEL = 2


def _enabled_raw(event_config: dict | None) -> dict:
    levels = (event_config or {}).get("levels")
    if not isinstance(levels, dict):
        return {}
    enabled = levels.get("enabled")
    return enabled if isinstance(enabled, dict) else {}


def levels_enabled(event_config: dict | None) -> dict[int, bool]:
    """The configured boolean for every level, filling absent levels with defaults."""
    raw = _enabled_raw(event_config)
    result = dict(DEFAULT_LEVEL_ENABLED)
    for n in range(1, LEVEL_COUNT + 1):
        value = raw.get(str(n), raw.get(n))
        if isinstance(value, bool):
            result[n] = value
    # Level 1 is the entry point of the event and can never be configured off.
    result[1] = True
    return result


def active_level_numbers(event_config: dict | None) -> list[int]:
    """The contiguous prefix of enabled levels, e.g. [1, 2] when 3 and 4 are off."""
    enabled = levels_enabled(event_config)
    active: list[int] = []
    for n in range(1, LEVEL_COUNT + 1):
        if not enabled[n]:
            break
        active.append(n)
    return active


def level_enabled(event_config: dict | None, level_no: int) -> bool:
    try:
        return int(level_no) in active_level_numbers(event_config)
    except (TypeError, ValueError):
        return False


def last_active_level(event_config: dict | None) -> int:
    active = active_level_numbers(event_config)
    return active[-1] if active else 1


def execution_policy(event_config: dict | None) -> tuple[bool, int]:
    """(practice_enabled, min_level) with the conservative defaults applied."""
    execution = (event_config or {}).get("execution")
    if not isinstance(execution, dict):
        return DEFAULT_EXECUTION_PRACTICE_ENABLED, DEFAULT_EXECUTION_MIN_LEVEL
    enabled = execution.get("practice_enabled")
    practice = enabled if isinstance(enabled, bool) else DEFAULT_EXECUTION_PRACTICE_ENABLED
    raw_min = execution.get("min_level")
    try:
        min_level = int(raw_min)
    except (TypeError, ValueError):
        min_level = DEFAULT_EXECUTION_MIN_LEVEL
    if isinstance(raw_min, bool) or min_level < EXECUTION_MIN_ALLOWED_LEVEL or min_level > LEVEL_COUNT:
        min_level = DEFAULT_EXECUTION_MIN_LEVEL
    return practice, min_level


def execution_allowed(event_config: dict | None, level_no: int) -> bool:
    """True when the bounded runner may run for this level of this event."""
    practice, min_level = execution_policy(event_config)
    if not practice:
        return False
    try:
        level = int(level_no)
    except (TypeError, ValueError):
        return False
    if level < EXECUTION_MIN_ALLOWED_LEVEL or level < min_level:
        return False
    return level_enabled(event_config, level)


def execution_free_form(event_config: dict | None) -> bool:
    """True when the runner accepts a typed command line instead of only the
    server-published allowlist. Fail-closed: anything but a real True is off."""
    execution = (event_config or {}).get("execution")
    if not isinstance(execution, dict):
        return DEFAULT_EXECUTION_FREE_FORM
    value = execution.get("free_form")
    return value if isinstance(value, bool) else DEFAULT_EXECUTION_FREE_FORM


def validate_levels_config(event_config: dict) -> list[str]:
    """Problems with the ``levels`` block of a proposed event config (empty = valid)."""
    levels = event_config.get("levels")
    if levels is None:
        return []
    if not isinstance(levels, dict):
        return ["levels must be an object."]
    unknown = sorted(set(levels) - {"enabled"})
    if unknown:
        return [f"levels has unknown keys: {', '.join(unknown)}."]
    enabled = levels.get("enabled")
    if enabled is None:
        return []
    if not isinstance(enabled, dict):
        return ["levels.enabled must be an object keyed by level number."]
    problems = []
    for key, value in enabled.items():
        if str(key) not in {str(n) for n in range(1, LEVEL_COUNT + 1)}:
            problems.append(f"levels.enabled has unknown level '{key}'.")
        elif not isinstance(value, bool):
            problems.append(f"levels.enabled.{key} must be true or false.")
    if enabled.get("1") is False or enabled.get(1) is False:
        problems.append("Level 1 must stay enabled.")
    return problems


def validate_execution_config(event_config: dict) -> list[str]:
    """Problems with the ``execution`` block of a proposed event config (empty = valid)."""
    execution = event_config.get("execution")
    if execution is None:
        return []
    if not isinstance(execution, dict):
        return ["execution must be an object."]
    unknown = sorted(set(execution) - {"practice_enabled", "min_level", "free_form"})
    if unknown:
        return [f"execution has unknown keys: {', '.join(unknown)}."]
    problems = []
    if "practice_enabled" in execution and not isinstance(execution["practice_enabled"], bool):
        problems.append("execution.practice_enabled must be true or false.")
    if "free_form" in execution and not isinstance(execution["free_form"], bool):
        problems.append("execution.free_form must be true or false.")
    if "min_level" in execution:
        raw = execution["min_level"]
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < EXECUTION_MIN_ALLOWED_LEVEL or raw > LEVEL_COUNT:
            problems.append(f"execution.min_level must be an integer {EXECUTION_MIN_ALLOWED_LEVEL}..{LEVEL_COUNT}.")
    return problems
