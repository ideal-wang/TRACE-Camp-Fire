"""Decode the structured observations and responses used in paired v5 intervals."""
import json
import re
from typing import Any


def has_age_band(persona: str, pattern: str) -> bool:
    return bool(re.search(pattern, persona))


def infer_archetype(agent: dict[str, Any]) -> str:
    capacity = agent.get("evacuation_capacity") or {}
    persona = str(agent.get("persona", "")).lower()
    has_vehicle = str(capacity.get("vehicle_ownership", "")).lower() == "yes"
    has_phone = str(capacity.get("smartphone_ownership", "")).lower() == "yes"
    disabled = any(token in persona for token in ("disability", "disabled", "mobility"))
    elderly = has_age_band(persona, r"(6[5-9]|[7-9][0-9])-year-old") or "older" in persona or "elderly" in persona
    child = has_age_band(persona, r"\b([0-9]|1[0-7])-year-old")
    family = any(token in persona for token in ("wife", "husband", "children", "child")) or child

    if disabled and not has_vehicle and not has_phone:
        return "disabled_no_vehicle_no_phone"
    if not has_vehicle and has_phone:
        return "no_vehicle_phone_needs_pickup"
    if elderly and has_vehicle and has_phone:
        return "elderly_vehicle_phone"
    if (disabled or elderly) and has_vehicle and not has_phone:
        return "vulnerable_vehicle_no_phone"
    if has_vehicle and not has_phone:
        return "vehicle_no_phone_independent"
    if has_vehicle and has_phone and family:
        return "vehicle_phone_family_with_children"
    if has_vehicle and has_phone:
        return "vehicle_phone_independent"
    return "other"


def parse_json_response(text: Any) -> dict[str, Any] | None:
    if text in ("", None):
        return None
    raw = str(text).strip()
    try:
        payload = json.loads(raw)
        return payload if isinstance(payload, dict) else None
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        try:
            payload = json.loads(raw[start : end + 1])
            return payload if isinstance(payload, dict) else None
        except json.JSONDecodeError:
            return None
    return None



STATE_RE = {
    "panic_before": re.compile(r"Panic Level:\s*([0-9.]+)", re.I),
    "normalcy_before": re.compile(r"Normalcy Bias:\s*([0-9.]+)", re.I),
    "confusion_before": re.compile(r"Confusion:\s*([0-9.]+)", re.I),
}

PREVIOUS_ACTION_RE = re.compile(
    r"physical behavior from 30 to 15 minutes ago was\s+(.+?)\s+with coordination mode\s+(.+?)\.",
    re.I,
)
CURRENT_ACTION_RE = re.compile(
    r"physical behavior in the last 15 minutes was\s+(.+?)\s+with coordination mode\s+(.+?)\.",
    re.I,
)


def section(prompt: str, name: str) -> str:
    match = re.search(rf"\[{re.escape(name)}\](.*?)(?=\n\s*\[[A-Z][A-Z /_-]+\]|\Z)", prompt, re.S)
    return match.group(1).strip() if match else ""


def number(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def state_before(prompt: str) -> dict[str, float | None]:
    block = section(prompt, "CURRENT INTERNAL STATE")
    out: dict[str, float | None] = {}
    for field, pattern in STATE_RE.items():
        match = pattern.search(block)
        out[field] = number(match.group(1)) if match else None
    return out


def official_signal(prompt: str) -> str:
    block = section(prompt, "OFFICIAL BROADCASTS").lower()
    applies = "applies_to_current_location': true" in block or '"applies_to_current_location": true' in block
    if not applies and "applies_to_current_location" in block:
        return "none"
    if any(token in block for token in ("evacuation order", "'level': 'order'", '"level": "order"')):
        return "order"
    if any(token in block for token in ("evacuation warning", "'level': 'warning'", '"level": "warning"')):
        return "warning"
    if block and "no new online official information" not in block:
        return "info"
    return "none"


def neighbor_alarm(prompt: str) -> bool:
    block = section(prompt, "NEARBY AGENTS INFORMATION").lower()
    if not block:
        return False
    negative = "no nearby person clearly appears highly alarmed" in block
    return not negative and any(token in block for token in ("alarm", "panic", "evacuat", "warn", "leaving"))


def semantic_area(prompt: str) -> str:
    match = re.search(r"area_id['\"]?\s*:\s*['\"]([^'\"]+)", prompt)
    return match.group(1) if match else "UNKNOWN"


def previous_actions(prompt: str) -> dict[str, str]:
    block = section(prompt, "PREVIOUS ACTIONS")
    previous = PREVIOUS_ACTION_RE.search(block)
    current = CURRENT_ACTION_RE.search(block)
    return {
        "previous_action_before": previous.group(1).strip().upper() if previous else "UNKNOWN",
        "current_action_before": current.group(1).strip().upper() if current else "UNKNOWN",
        "current_coordination_before": current.group(2).strip().lower() if current else "unknown",
    }


def time_bin(minute: int) -> str:
    if minute < 90:
        return "early_000_075"
    if minute < 180:
        return "morning_090_165"
    if minute < 300:
        return "midday_180_285"
    return "late_300_plus"


def elapsed_bin(value: int | None) -> str:
    if value is None or value < 0:
        return "pre_cue"
    if value <= 30:
        return "elapsed_000_030"
    if value <= 60:
        return "elapsed_045_060"
    if value <= 120:
        return "elapsed_075_120"
    return "elapsed_135_plus"


def enrich_elapsed_context(rows: list[dict[str, Any]]) -> None:
    by_agent: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        by_agent.setdefault((str(row["source_run"]), str(row["agent_id"])), []).append(row)
    for agent_rows in by_agent.values():
        first_hazard: int | None = None
        first_official: int | None = None
        for row in sorted(agent_rows, key=lambda item: (int(item["minute"]), int(item["step"]))):
            minute = int(row["minute"])
            hazard = str(row.get("hazard_level") or "UNKNOWN").upper()
            official = str(row.get("official_signal") or "none").lower()
            if first_hazard is None and hazard not in {"SAFE", "UNKNOWN"}:
                first_hazard = minute
            if first_official is None and official != "none":
                first_official = minute
            hazard_elapsed = None if first_hazard is None else minute - first_hazard
            official_elapsed = None if first_official is None else minute - first_official
            row["hazard_elapsed_bin"] = elapsed_bin(hazard_elapsed)
            row["official_elapsed_bin"] = elapsed_bin(official_elapsed)


def psych_state(panic: float | None, normalcy: float | None, confusion: float | None) -> str:
    if confusion is not None and confusion >= 0.6:
        return "confused"
    if panic is not None and panic >= 6.0:
        return "distressed"
    if (panic is not None and panic >= 2.0) or (normalcy is not None and normalcy <= 0.45):
        return "concerned"
    return "calm"
