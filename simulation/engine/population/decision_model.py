from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

try:
    from .perception_model import PerceptionResult, perception_to_dict, stable_unit
except ImportError:  # pragma: no cover - supports direct script execution.
    from perception_model import PerceptionResult, perception_to_dict, stable_unit


DEFAULT_PRESSURE_WEIGHTS = {
    "general_info": 0.10,
    "official_warning": 1.00,
    "official_order": 1.20,
    "neighbor_warning": 0.35,
    "fire_within_5km": 0.80,
    "fire_within_2km": 1.40,
    "fire_within_1km": 2.20,
    "adjacent_fire": 2.80,
    "burning_building_within_1km": 0.80,
    "burning_building_within_500m": 1.80,
}


FIRE_PRESSURE_CUES = {
    "fire_within_5km",
    "fire_within_2km",
    "fire_within_1km",
    "adjacent_fire",
    "burning_building_within_1km",
    "burning_building_within_500m",
}


DEFAULT_PRESSURE_ADJUSTMENT = {
    "normalcy_suppression": 0.25,
    "panic_gain": 0.25,
    "confusion_penalty": 0.10,
}


@dataclass
class DecisionResult:
    household_id: str
    time: str
    hazard_level: str
    status_before: str
    status_after: str
    provisional_intent: str
    mobility_action: str
    coordination_mode: str
    pressure: float
    adjusted_pressure: float
    awareness_score: float
    readiness_score: float
    threshold: float
    allow_evacuation: bool
    immediate_trigger: bool
    departure_vehicle_id: str | None = None
    needs_pickup: bool = False
    reasons: list[str] = field(default_factory=list)
    perception: dict[str, Any] = field(default_factory=dict)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in ("", None):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        if value in ("", None):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def pressure_from_cues(cues: dict[str, bool], weights: dict[str, float] | None = None) -> float:
    weights = dict(DEFAULT_PRESSURE_WEIGHTS if weights is None else weights)
    return sum(float(weights.get(name, 0.0)) for name, present in cues.items() if present)


def calibrated_pressure_weights(rule_globals: dict[str, Any]) -> dict[str, float]:
    weights = dict(DEFAULT_PRESSURE_WEIGHTS)
    weights.update(rule_globals.get("readiness_pressure_weights") or {})

    fire_scale = _as_float(rule_globals.get("fire_pressure_scale"), 1.0)
    for cue_name in FIRE_PRESSURE_CUES:
        weights[cue_name] = float(weights.get(cue_name, 0.0)) * fire_scale

    if "neighbor_warning_weight" in rule_globals:
        weights["neighbor_warning"] = _as_float(rule_globals.get("neighbor_warning_weight"), weights["neighbor_warning"])
    if "general_info_weight" in rule_globals:
        weights["general_info"] = _as_float(rule_globals.get("general_info_weight"), weights["general_info"])
    return weights


def household_pressure_weights(household: dict[str, Any], rule_globals: dict[str, Any]) -> dict[str, float]:
    weights = calibrated_pressure_weights(rule_globals)
    params = household.get("behavior_params") or {}
    trust = max(0.0, min(1.0, _as_float(params.get("trust_official"), 0.8)))
    trust_reference = max(0.05, _as_float(rule_globals.get("trust_official_reference"), 0.8))
    official_multiplier = max(0.25, min(1.75, trust / trust_reference))
    for cue_name in ("general_info", "official_warning", "official_order"):
        weights[cue_name] = float(weights.get(cue_name, 0.0)) * official_multiplier

    risk = max(0.0, min(1.0, _as_float(params.get("risk_sensitivity"), 0.55)))
    risk_reference = max(0.05, _as_float(rule_globals.get("risk_sensitivity_reference"), 0.55))
    fire_multiplier = max(0.35, min(1.8, risk / risk_reference))
    for cue_name in FIRE_PRESSURE_CUES:
        weights[cue_name] = float(weights.get(cue_name, 0.0)) * fire_multiplier
    household.setdefault("extra", {})["last_pressure_multipliers"] = {
        "official_trust": round(official_multiplier, 4),
        "fire_risk_sensitivity": round(fire_multiplier, 4),
    }
    return weights


def hazard_level_from_cues(cues: dict[str, bool], fire_observation: dict[str, Any]) -> str:
    if cues.get("adjacent_fire") or cues.get("burning_building_within_500m"):
        return "EXTREME"
    if cues.get("fire_within_1km") or cues.get("official_order"):
        return "HIGH"
    if cues.get("fire_within_2km") or cues.get("official_warning") or cues.get("burning_building_within_1km"):
        return "MEDIUM"
    if cues.get("fire_within_5km") or cues.get("general_info") or cues.get("neighbor_warning"):
        return "LOW"
    fire_active = bool((fire_observation.get("fire_status") or {}).get("fire_active", False))
    return "LOW" if fire_active else "SAFE"


def update_internal_state(household: dict[str, Any], pressure: float, cues: dict[str, bool], hazard_level: str) -> None:
    internal = household.setdefault("internal_state", {})
    normalcy = _as_float(internal.get("normalcy_bias"), _as_float((household.get("behavior_params") or {}).get("normalcy_bias"), 0.8))
    confusion = _as_float(internal.get("confusion"), 0.0)
    panic = _as_float(internal.get("panic_level"), 0.0)

    if hazard_level in {"HIGH", "EXTREME"}:
        panic += 0.35 + 0.12 * pressure
        normalcy -= 0.06 + 0.02 * pressure
    elif hazard_level == "MEDIUM":
        panic += 0.12 + 0.05 * pressure
        normalcy -= 0.025 + 0.01 * pressure
    elif hazard_level == "LOW":
        panic += 0.03 * pressure
        normalcy -= 0.005 * pressure

    if cues.get("official_order") or cues.get("adjacent_fire"):
        confusion = max(0.0, confusion - 0.05)
    elif cues.get("general_info") and not cues.get("official_warning") and not cues.get("official_order"):
        confusion += 0.03

    panic = max(0.0, min(10.0, panic))
    normalcy = max(0.0, min(1.0, normalcy))
    confusion = max(0.0, min(1.0, confusion))

    internal["panic_level"] = round(panic, 4)
    internal["normalcy_bias"] = round(normalcy, 4)
    internal["confusion"] = round(confusion, 4)
    update_internal_state_narrative(household, hazard_level)


def update_internal_state_narrative(household: dict[str, Any], hazard_level: str) -> None:
    internal = household.setdefault("internal_state", {})
    if hazard_level in {"HIGH", "EXTREME"}:
        internal["current_goal"] = "Evacuate or secure help immediately."
        internal["subjective_impression"] = "The wildfire threat feels urgent and personally relevant."
        internal["world_assessment"] = "The household is in a dangerous evacuation situation."
    elif hazard_level == "MEDIUM":
        internal["current_goal"] = "Prepare to evacuate and coordinate household members."
        internal["subjective_impression"] = "The situation feels serious enough to prepare."
        internal["world_assessment"] = "Evacuation may be needed soon."
    elif hazard_level == "LOW":
        internal["current_goal"] = "Monitor updates and check household readiness."
        internal["subjective_impression"] = "There are wildfire cues, but the threat is not immediate yet."
        internal["world_assessment"] = "The broader area may be at risk."
    else:
        internal["current_goal"] = "Maintain safety and assess the situation."
        internal["subjective_impression"] = "No clear danger perceived yet."
        internal["world_assessment"] = "Everything seems normal for now."


def dynamic_psych_state(panic: float, normalcy: float, confusion: float) -> str:
    if confusion >= 0.6:
        return "confused"
    if panic >= 6.0:
        return "distressed"
    if panic >= 2.0 or normalcy <= 0.45:
        return "concerned"
    return "calm"


def _simulation_minute(value: str) -> int:
    text = str(value or "")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%H:%M:%S", "%H:%M"):
        try:
            parsed = datetime.strptime(text, fmt)
            return max(0, parsed.hour * 60 + parsed.minute - 390)
        except ValueError:
            continue
    return 0


def _time_bin(minute: int) -> str:
    if minute < 90:
        return "early_000_075"
    if minute < 180:
        return "morning_090_165"
    if minute < 300:
        return "midday_180_285"
    return "late_300_plus"


def _elapsed_bin(value: int | None) -> str:
    if value is None or value < 0:
        return "pre_cue"
    if value <= 30:
        return "elapsed_000_030"
    if value <= 60:
        return "elapsed_045_060"
    if value <= 120:
        return "elapsed_075_120"
    return "elapsed_135_plus"


def dynamic_policy_context(
    household: dict[str, Any],
    cues: dict[str, bool],
    hazard_level: str,
    before: dict[str, float],
    perception: PerceptionResult | None = None,
) -> dict[str, str]:
    official = "order" if cues.get("official_order") else "warning" if cues.get("official_warning") else "info" if cues.get("general_info") else "none"
    minute = _simulation_minute(perception.time if perception else "")
    extra = household.setdefault("extra", {})
    if hazard_level not in {"SAFE", "UNKNOWN"} and "dynamic_first_hazard_minute" not in extra:
        extra["dynamic_first_hazard_minute"] = minute
    if official != "none" and "dynamic_first_official_minute" not in extra:
        extra["dynamic_first_official_minute"] = minute
    first_hazard = extra.get("dynamic_first_hazard_minute")
    first_official = extra.get("dynamic_first_official_minute")
    action_state = dict(household.get("action_state") or {})
    semantic = dict(perception.semantic_area or {}) if perception else {}
    return {
        "archetype_id": str(household.get("archetype_id") or "ANY"),
        "semantic_area_id": str(semantic.get("area_id") or "UNKNOWN"),
        "hazard_level": str(hazard_level or "UNKNOWN").upper(),
        "official_signal": official,
        "neighbor_alarm": "true" if cues.get("neighbor_warning") else "false",
        "psych_state_before": dynamic_psych_state(before["panic"], before["normalcy"], before["confusion"]),
        "time_bin": _time_bin(minute),
        "hazard_elapsed_bin": _elapsed_bin(None if first_hazard is None else minute - _as_int(first_hazard)),
        "official_elapsed_bin": _elapsed_bin(None if first_official is None else minute - _as_int(first_official)),
        "previous_action_before": str(action_state.get("last_physical_action") or "UNKNOWN").upper(),
        "current_action_before": str(action_state.get("current_physical_action") or "UNKNOWN").upper(),
        "current_coordination_before": str(action_state.get("current_coordination_mode") or "unknown").lower(),
        "has_vehicle": "true" if household.get("has_vehicle") else "false",
        "has_smartphone": "true" if household.get("has_smartphone") else "false",
    }


def select_dynamic_policy_cell(policy: dict[str, Any], context: dict[str, str]) -> dict[str, Any] | None:
    cells = list(policy.get("cells") or [])
    for lookup in policy.get("lookup_levels") or []:
        fields = list(lookup.get("fields") or [])
        key = "\u001f".join(str(context.get(field, "UNKNOWN")) for field in fields)
        index = (lookup.get("indexes") or {}).get(key)
        if index is not None:
            index = _as_int(index, -1)
            if 0 <= index < len(cells):
                return cells[index]
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    for cell in cells:
        match = dict(cell.get("match") or {})
        if any(str(value) != "ANY" and str(value) != context.get(field) for field, value in match.items()):
            continue
        specificity = sum(1 for value in match.values() if str(value) != "ANY")
        candidates.append((specificity, _as_int(cell.get("samples"), 0), cell))
    return max(candidates, key=lambda item: (item[0], item[1]))[2] if candidates else None


def sequential_action_context(
    household: dict[str, Any],
    cues: dict[str, bool],
    hazard_level: str,
    before: dict[str, float],
    mode: str,
    perception: PerceptionResult | None = None,
) -> dict[str, str]:
    context = dynamic_policy_context(
        household=household,
        cues=cues,
        hazard_level=hazard_level,
        before=before,
        perception=perception,
    )
    extra = household.setdefault("extra", {})
    previous_key = (
        "sequential_action_shadow_last_token"
        if mode == "shadow"
        else "sequential_action_last_token"
    )
    context["previous_teacher_action"] = str(extra.get(previous_key) or "START").upper()
    return context


def select_sequential_action_cell(
    runtime_policy: dict[str, Any],
    context: dict[str, str],
) -> tuple[dict[str, Any] | None, str | None]:
    for level in runtime_policy.get("levels") or []:
        fields = list(level.get("fields") or [])
        key = "\u001f".join(str(context.get(field, "unknown")) for field in fields)
        cell = (level.get("_runtime_index") or {}).get(key)
        if cell is not None:
            return cell, str(level.get("level") or "unknown")
    return None, None


def select_action_duration_cell(
    runtime_policy: dict[str, Any],
    context: dict[str, str],
) -> tuple[dict[str, Any] | None, str | None]:
    for level in runtime_policy.get("levels") or []:
        fields = list(level.get("fields") or [])
        key = "\u001f".join(str(context.get(field, "unknown")) for field in fields)
        cell = (level.get("_runtime_index") or {}).get(key)
        if cell is not None:
            return cell, str(level.get("level") or "unknown")
    return None, None


def _weighted_action_sample(
    probabilities: dict[str, float],
    sample_u: float,
) -> str | None:
    total = sum(max(0.0, _as_float(value, 0.0)) for value in probabilities.values())
    if total <= 0.0:
        return None
    threshold = max(0.0, min(1.0, sample_u)) * total
    cumulative = 0.0
    for action, value in probabilities.items():
        cumulative += max(0.0, _as_float(value, 0.0))
        if threshold <= cumulative:
            return str(action)
    return str(next(reversed(probabilities))) if probabilities else None


def _sample_action_duration_steps(
    *,
    duration_cell: dict[str, Any],
    sample_u: float,
    time_step_minutes: int,
    scale: float,
) -> tuple[int, int]:
    probabilities = {
        str(minutes): max(0.0, _as_float(probability, 0.0))
        for minutes, probability in dict(
            duration_cell.get("duration_min_probabilities") or {}
        ).items()
    }
    sampled_minutes_value = _weighted_action_sample(probabilities, sample_u)
    sampled_minutes = max(1, _as_int(sampled_minutes_value, time_step_minutes))
    scaled_minutes = max(1.0, sampled_minutes * max(0.05, scale))
    sampled_steps = max(1, int(math.ceil(scaled_minutes / max(1, time_step_minutes))))
    return sampled_minutes, sampled_steps


def evaluate_sequential_action_policy(
    household: dict[str, Any],
    cues: dict[str, bool],
    hazard_level: str,
    before: dict[str, float],
    rule_globals: dict[str, Any],
    allow: bool,
    immediate: bool,
    status_before: str,
    perception: PerceptionResult,
    time_step_minutes: int = 15,
) -> dict[str, Any]:
    config = dict(rule_globals.get("sequential_action_policy") or {})
    mode = str(config.get("mode") or "off").strip().lower()
    if mode not in {"shadow", "active"}:
        result = {"mode": "off", "applied": False}
        household.setdefault("extra", {})["sequential_action_last"] = result
        return result
    if status_before in {"DEPARTED", "ENROUTE", "ARRIVED", "ESCAPED", "STRANDED", "PARTIALLY_DEPARTED"}:
        result = {
            "mode": mode,
            "applied": False,
            "matched": False,
            "fallback_reason": "post_departure_scope",
        }
        household.setdefault("extra", {})["sequential_action_last"] = result
        return result

    runtime_policy = dict(config.get("runtime_policy") or {})
    context = sequential_action_context(
        household=household,
        cues=cues,
        hazard_level=hazard_level,
        before=before,
        mode=mode,
        perception=perception,
    )
    cell, backoff_level = select_sequential_action_cell(runtime_policy, context)
    if cell is None:
        result = {
            "mode": mode,
            "applied": False,
            "matched": False,
            "context": context,
            "fallback_reason": "no_supported_cell",
        }
        household.setdefault("extra", {})["sequential_action_last"] = result
        return result

    params = household.get("behavior_params") or {}
    readiness = household.setdefault("readiness", {})
    has_vehicle = bool(household.get("has_vehicle") and first_vehicle_id(household))
    needs_pickup = bool(params.get("needs_pickup", False) or not has_vehicle)
    awareness_score = _as_float(readiness.get("awareness_score"), 0.0)
    has_awareness_cue = bool(
        awareness_score > 0.0
        or status_before != "UNAWARE"
        or any(cues.get(name) for name in (
            "general_info",
            "official_warning",
            "official_order",
            "neighbor_warning",
            "fire_within_5km",
            "fire_within_2km",
            "fire_within_1km",
            "adjacent_fire",
            "burning_building_within_1km",
            "burning_building_within_500m",
        ))
    )
    preparation_initialized = bool(readiness.get("preparation_initialized"))
    remaining_steps = max(0, _as_int(readiness.get("preparation_remaining_steps"), 0))
    departure_ready = bool(
        has_awareness_cue
        and has_vehicle
        and (
            immediate
            or (allow and preparation_initialized and remaining_steps <= 0)
        )
    )
    pedestrian_enabled = bool(config.get("pedestrian_mode_enabled", False))

    probabilities = {
        str(action): max(0.0, _as_float(value, 0.0))
        for action, value in dict(cell.get("probabilities") or {}).items()
    }
    legal = {
        "MONITOR": True,
        "PREPARE": has_awareness_cue and status_before != "WAITING_FOR_PICKUP",
        "WAIT_COORDINATION": has_awareness_cue,
        "REQUEST_PICKUP": has_awareness_cue and needs_pickup,
        "DEPART_DRIVE": departure_ready,
        "DEPART_AS_PASSENGER": has_awareness_cue and needs_pickup,
        "DEPART_FOOT": has_awareness_cue,
        "FOLLOW_DEPARTURE": has_awareness_cue,
    }
    masked_probabilities = {
        action: probability if legal.get(action, False) else 0.0
        for action, probability in probabilities.items()
    }
    legal_actions = [action for action, is_legal in legal.items() if is_legal]
    masked_actions = [
        action for action, probability in probabilities.items()
        if probability > 0.0 and not legal.get(action, False)
    ]
    decision_step = _simulation_minute(perception.time)
    seed = int(config["global_seed"])
    duration_policy = dict(config.get("runtime_duration_policy") or {})
    duration_enabled = bool(
        duration_policy
        and str(config.get("duration_mode") or "off").lower() == "semi_markov"
    )
    persistent_actions = {
        str(action)
        for action in config.get(
            "duration_persistent_actions",
            ["MONITOR", "PREPARE", "WAIT_COORDINATION", "REQUEST_PICKUP"],
        )
    }
    duration_state_key = (
        "sequential_action_duration_shadow_state"
        if mode == "shadow"
        else "sequential_action_duration_state"
    )
    extra = household.setdefault("extra", {})
    duration_state = dict(extra.get(duration_state_key) or {})
    held_action = str(duration_state.get("action") or "")
    remaining_hold_steps = max(0, _as_int(duration_state.get("remaining_steps"), 0))
    duration_interrupted_reason = None
    if duration_enabled and held_action and remaining_hold_steps > 0:
        interrupt_on_immediate_danger = bool(
            config.get("duration_interrupt_on_immediate_danger", False)
        )
        if interrupt_on_immediate_danger and immediate:
            duration_interrupted_reason = "immediate_danger"
            extra.pop(duration_state_key, None)
        elif legal.get(held_action, False) and held_action in persistent_actions:
            duration_state["remaining_steps"] = remaining_hold_steps - 1
            extra[duration_state_key] = duration_state
            result = {
                "mode": mode,
                "applied": mode == "active",
                "matched": True,
                "backoff_level": backoff_level,
                "support_rows": cell.get("support_rows"),
                "context": context,
                "probabilities": probabilities,
                "masked_probabilities": masked_probabilities,
                "legal_actions": legal_actions,
                "masked_actions": masked_actions,
                "selected_action": held_action,
                "resolved_action": held_action,
                "resolution_reason": "semi_markov_hold",
                "sample_u": None,
                "has_awareness_cue": has_awareness_cue,
                "departure_ready": departure_ready,
                "preparation_initialized": preparation_initialized,
                "preparation_remaining_steps_before": remaining_steps,
                "fallback_reason": None,
                "duration_mode": "semi_markov",
                "duration_held": True,
                "duration_sampled_minutes": duration_state.get("sampled_minutes"),
                "duration_sampled_steps": duration_state.get("sampled_steps"),
                "duration_remaining_steps_before": remaining_hold_steps,
                "duration_remaining_steps_after": remaining_hold_steps - 1,
                "duration_backoff_level": duration_state.get("backoff_level"),
                "duration_support_spells": duration_state.get("support_spells"),
                "duration_sample_u": duration_state.get("sample_u"),
                "duration_interrupted_reason": None,
            }
            extra["sequential_action_last"] = result
            if mode == "shadow":
                extra["sequential_action_shadow_last_token"] = held_action
            else:
                extra["sequential_action_last_token"] = held_action
            return result
        else:
            duration_interrupted_reason = "held_action_became_illegal"
            extra.pop(duration_state_key, None)

    sample_u = stable_unit(
        "sequential_action_policy_v05",
        seed,
        household.get("household_id"),
        decision_step,
        mode,
    )
    selected = _weighted_action_sample(masked_probabilities, sample_u)
    if selected is None:
        result = {
            "mode": mode,
            "applied": False,
            "matched": True,
            "backoff_level": backoff_level,
            "support_rows": cell.get("support_rows"),
            "context": context,
            "legal_actions": legal_actions,
            "masked_actions": masked_actions,
            "fallback_reason": "empty_distribution_after_legal_mask",
            "sample_u": round(sample_u, 8),
        }
        household.setdefault("extra", {})["sequential_action_last"] = result
        return result

    resolved = selected
    resolution_reason = "direct"
    if selected == "DEPART_AS_PASSENGER":
        resolved = "REQUEST_PICKUP"
        resolution_reason = "pickup_not_executed_until_pickup_stage"
    elif selected == "DEPART_FOOT" and not pedestrian_enabled:
        resolved = "REQUEST_PICKUP"
        resolution_reason = "pedestrian_mode_not_calibrated"
    elif selected == "FOLLOW_DEPARTURE":
        if departure_ready:
            resolved = "DEPART_DRIVE"
            resolution_reason = "follow_resolved_to_available_driver"
        elif needs_pickup:
            resolved = "REQUEST_PICKUP"
            resolution_reason = "follow_resolved_to_pickup"
        else:
            resolved = "PREPARE"
            resolution_reason = "follow_resolved_to_preparation"

    result = {
        "mode": mode,
        "applied": mode == "active",
        "matched": True,
        "backoff_level": backoff_level,
        "support_rows": cell.get("support_rows"),
        "context": context,
        "probabilities": probabilities,
        "masked_probabilities": masked_probabilities,
        "legal_actions": legal_actions,
        "masked_actions": masked_actions,
        "selected_action": selected,
        "resolved_action": resolved,
        "resolution_reason": resolution_reason,
        "sample_u": round(sample_u, 8),
        "has_awareness_cue": has_awareness_cue,
        "departure_ready": departure_ready,
        "preparation_initialized": preparation_initialized,
        "preparation_remaining_steps_before": remaining_steps,
        "fallback_reason": None,
        "duration_mode": "semi_markov" if duration_enabled else "off",
        "duration_held": False,
        "duration_interrupted_reason": duration_interrupted_reason,
    }
    if duration_enabled and selected in persistent_actions:
        duration_context = dict(context)
        duration_context["selected_action"] = selected
        duration_cell, duration_backoff_level = select_action_duration_cell(
            duration_policy,
            duration_context,
        )
        if duration_cell is not None:
            duration_sample_u = stable_unit(
                "sequential_action_duration_v051",
                seed,
                household.get("household_id"),
                decision_step,
                selected,
                mode,
            )
            duration_scale = _as_float(config.get("duration_scale"), 1.0)
            duration_scale *= _as_float(
                dict(config.get("duration_scale_by_action") or {}).get(selected),
                1.0,
            )
            sampled_minutes, sampled_steps = _sample_action_duration_steps(
                duration_cell=duration_cell,
                sample_u=duration_sample_u,
                time_step_minutes=time_step_minutes,
                scale=duration_scale,
            )
            duration_state = {
                "action": selected,
                "sampled_minutes": sampled_minutes,
                "sampled_steps": sampled_steps,
                "remaining_steps": max(0, sampled_steps - 1),
                "started_minute": decision_step,
                "backoff_level": duration_backoff_level,
                "support_spells": duration_cell.get("support_spells"),
                "sample_u": round(duration_sample_u, 8),
            }
            extra[duration_state_key] = duration_state
            result.update(
                {
                    "duration_sampled_minutes": sampled_minutes,
                    "duration_sampled_steps": sampled_steps,
                    "duration_remaining_steps_before": sampled_steps,
                    "duration_remaining_steps_after": max(0, sampled_steps - 1),
                    "duration_backoff_level": duration_backoff_level,
                    "duration_support_spells": duration_cell.get("support_spells"),
                    "duration_sample_u": round(duration_sample_u, 8),
                }
            )
        else:
            result["duration_fallback_reason"] = "no_supported_duration_cell"
            extra.pop(duration_state_key, None)
    else:
        extra.pop(duration_state_key, None)
    extra["sequential_action_last"] = result
    if mode == "shadow":
        extra["sequential_action_shadow_last_token"] = selected
    else:
        extra["sequential_action_last_token"] = selected
    return result


def select_psychology_state_delta(
    cell: dict[str, Any],
    policy: dict[str, Any],
    household_id: Any,
    simulation_minute: int,
) -> tuple[dict[str, float], dict[str, Any]]:
    """Select a mean or one observed joint delta, on a dedicated random stream.

    Sampling counts teacher rows, rather than drawing each psychological
    coordinate separately. It preserves within-row dependence but introduces
    no persistent household trait or temporal residual correlation.
    """
    mode = str(policy.get("psychology_transition_mode", "conditional_mean"))
    if mode not in {"conditional_mean", "empirical_joint"}:
        raise ValueError(f"Unknown psychology_transition_mode: {mode}")
    learned = dict(cell.get("mean_state_delta") or {})
    audit: dict[str, Any] = {"mode": mode, "sample_u": None, "fallback_reason": None}
    if mode == "conditional_mean":
        return learned, audit
    distribution = list(cell.get("joint_state_delta_distribution") or [])
    cumulative_counts = cell.get("joint_cumulative_counts")
    total = int(cumulative_counts[-1]) if cumulative_counts else sum(int(item["count"]) for item in distribution)
    if total <= 0:
        audit["fallback_reason"] = "no_complete_joint_samples_use_conditional_mean"
        return learned, audit
    sample_u = stable_unit(
        "psychology_joint_empirical_v1",
        _as_int(policy.get("psychology_random_seed"), 20260721),
        household_id,
        simulation_minute,
    )
    target = min(total - 1, int(sample_u * total))
    if cumulative_counts:
        index = bisect_right(cumulative_counts, target)
        audit.update({"sample_u": sample_u, "sample_index": index, "support_joint_rows": total})
        return dict(distribution[index]["delta"]), audit
    cumulative = 0
    for index, item in enumerate(distribution):
        cumulative += int(item["count"])
        if target < cumulative:
            audit.update({"sample_u": sample_u, "sample_index": index, "support_joint_rows": total})
            return dict(item["delta"]), audit
    raise RuntimeError("Invalid joint psychology distribution")


def apply_dynamic_llm_state(
    household: dict[str, Any],
    cues: dict[str, bool],
    hazard_level: str,
    rule_globals: dict[str, Any],
    before: dict[str, float],
    perception: PerceptionResult | None = None,
) -> dict[str, Any]:
    policy = dict(rule_globals.get("dynamic_llm_policy") or {})
    shared_weight = _as_float(policy.get("dynamic_llm_weight"), 0.0)
    psychology_weight = max(0.0, min(1.0, _as_float(policy.get("psychology_llm_weight"), shared_weight)))
    action_weight = max(0.0, min(1.0, _as_float(policy.get("action_llm_weight"), shared_weight)))
    if psychology_weight <= 0.0 and action_weight <= 0.0:
        return {}
    context = dynamic_policy_context(household, cues, hazard_level, before, perception=perception)
    cell = select_dynamic_policy_cell(policy, context)
    if cell is None:
        return {"psychology_weight": psychology_weight, "action_weight": action_weight, "context": context, "matched": False}

    internal = household.setdefault("internal_state", {})
    learned, psychology_sampling = select_psychology_state_delta(
        cell, policy, household.get("household_id"),
        _simulation_minute(perception.time if perception else ""),
    )
    bounds = {"panic": (0.0, 10.0), "normalcy": (0.0, 1.0), "confusion": (0.0, 1.0)}
    delta_names = {"panic": "panic_delta", "normalcy": "normalcy_delta", "confusion": "confusion_delta"}
    state_keys = {"panic": "panic_level", "normalcy": "normalcy_bias", "confusion": "confusion"}
    replace_mode = str(policy.get("state_update_mode") or "") == "replace_llm_transition"
    for short, state_key in state_keys.items():
        baseline_after = _as_float(internal.get(state_key), before[short])
        learned_after = before[short] + _as_float(learned.get(delta_names[short]), 0.0)
        if replace_mode:
            blended = before[short] + psychology_weight * (learned_after - before[short])
        else:
            blended = baseline_after + psychology_weight * (learned_after - baseline_after)
        lo, hi = bounds[short]
        internal[state_key] = round(max(lo, min(hi, blended)), 4)

    distributions = dict(cell.get("distributions") or {})
    physical = dict(distributions.get("physical_action") or {})
    intents = dict(distributions.get("intent_type") or {})
    p_evac_action = sum(_as_float(physical.get(name), 0.0) for name in ("EVACUATE_DRIVE", "EVACUATE_FOOT", "FOLLOW"))
    p_evac_intent = _as_float(intents.get("EVACUATE_NOW"), 0.0) + 0.5 * _as_float(intents.get("FOLLOW_OTHERS"), 0.0)
    p_prepare = sum(_as_float(intents.get(name), 0.0) for name in ("EVAC_PREPARE", "REGROUP_FAMILY"))
    p_evac = max(0.0, min(0.999, 0.5 * p_evac_action + 0.5 * p_evac_intent))
    cap = max(0.0, _as_float(policy.get("action_pressure_cap"), 3.0))
    action_pressure = min(cap, -math.log(max(0.001, 1.0 - p_evac)) + 0.25 * p_prepare) * action_weight
    result = {
        "psychology_weight": psychology_weight,
        "action_weight": action_weight,
        "state_update_mode": policy.get("state_update_mode", "blend_handcrafted_and_llm"),
        "matched": True,
        "cell_level": cell.get("level"),
        "cell_samples": cell.get("samples"),
        "psychology_transition_mode": psychology_sampling["mode"],
        "psychology_sample_u": psychology_sampling["sample_u"],
        "psychology_sampling_fallback_reason": psychology_sampling["fallback_reason"],
        "psychology_selected_delta": learned,
        "psychology_cell_id": cell.get("cell_id"),
        "context": context,
        "action_pressure": round(action_pressure, 4),
        "evacuation_probability": round(p_evac, 4),
        "prepare_probability": round(p_prepare, 4),
        "dominant_intent": max(intents, key=intents.get) if intents else None,
        "dominant_physical_action": max(physical, key=physical.get) if physical else None,
    }
    household.setdefault("extra", {})["dynamic_llm_last"] = result
    return result


def update_readiness(
    household: dict[str, Any],
    pressure: float,
    cues: dict[str, bool],
    adjustment: dict[str, float] | None = None,
    threshold_shift: float = 0.0,
) -> tuple[float, bool, bool]:
    adjustment = dict(DEFAULT_PRESSURE_ADJUSTMENT if adjustment is None else adjustment)
    internal = household.setdefault("internal_state", {})
    readiness = household.setdefault("readiness", {})
    normalcy = _as_float(internal.get("normalcy_bias"), 0.8)
    confusion = _as_float(internal.get("confusion"), 0.0)
    panic = _as_float(internal.get("panic_level"), 0.0)

    adjusted = (
        pressure * (1.0 - float(adjustment.get("normalcy_suppression", 0.25)) * normalcy)
        + float(adjustment.get("panic_gain", 0.25)) * panic
        - float(adjustment.get("confusion_penalty", 0.1)) * confusion
    )
    adjusted = max(0.0, adjusted)

    readiness["awareness_score"] = round(_as_float(readiness.get("awareness_score"), 0.0) + min(1.0, pressure * 0.25), 4)
    readiness["readiness_score"] = round(_as_float(readiness.get("readiness_score"), 0.0) + adjusted, 4)
    readiness["last_trigger_reason"] = ",".join([name for name, present in cues.items() if present])

    base_threshold = _as_float(
        readiness.get("evacuation_threshold"),
        _as_float((household.get("behavior_params") or {}).get("evacuation_threshold"), 4.5),
    )
    threshold = max(0.1, base_threshold + float(threshold_shift))
    readiness["effective_evacuation_threshold"] = round(threshold, 4)
    immediate = bool(cues.get("adjacent_fire") or cues.get("fire_within_1km") or cues.get("burning_building_within_500m"))
    allow = bool(readiness["readiness_score"] >= threshold or immediate)
    return round(adjusted, 4), allow, immediate


def set_action_state(
    household: dict[str, Any],
    physical_action: str,
    coordination_mode: str,
    phase: str,
    destination_name: str | None = None,
    destination_type: str | None = None,
) -> None:
    action = household.setdefault("action_state", {})
    action["last_physical_action"] = action.get("current_physical_action", "STAY")
    action["last_coordination_mode"] = action.get("current_coordination_mode", "none")
    action["current_physical_action"] = physical_action
    action["current_coordination_mode"] = coordination_mode
    action["current_action_phase"] = phase
    action["current_destination_name"] = destination_name
    action["current_destination_type"] = destination_type


def choose_provisional_intent(household: dict[str, Any], cues: dict[str, bool], allow: bool) -> str:
    params = household.get("behavior_params") or {}
    if params.get("needs_pickup") and (allow or cues.get("official_warning") or cues.get("official_order")):
        return "REQUEST_HELP"
    if allow:
        return "EVACUATE_NOW"
    if cues.get("official_warning") or cues.get("fire_within_5km"):
        if household.get("has_child_member") or household.get("has_elderly_member") or household.get("has_disabled_member"):
            return "REGROUP_FAMILY"
        return "EVAC_PREPARE"
    if cues.get("neighbor_warning") or cues.get("general_info"):
        return "ASSESS"
    return "ASSESS"


def first_vehicle_id(household: dict[str, Any]) -> str | None:
    vehicle_ids = household.get("vehicle_ids") or []
    return str(vehicle_ids[0]) if vehicle_ids else None


def initialize_preparation_delay_steps(
    household: dict[str, Any],
    cues: dict[str, bool],
    rule_globals: dict[str, Any] | None,
    time_step_minutes: int,
) -> int:
    rule_globals = dict(rule_globals or {})
    prep_model = dict(rule_globals.get("preparation_time_model") or {})
    mode = str(prep_model.get("mode") or "profile_minutes").strip().lower()
    params = household.get("behavior_params") or {}
    prep_min = max(0.0, _as_float(params.get("preparation_time_min"), 0.0))
    scale = _as_float(rule_globals.get("preparation_time_scale"), 1.0)
    offset_min = _as_float(rule_globals.get("preparation_time_offset_min"), 0.0)
    prep_min = max(0.0, prep_min * scale + offset_min)

    immediate = bool(cues.get("adjacent_fire") or cues.get("fire_within_1km") or cues.get("burning_building_within_500m"))
    if immediate and mode != "empirical_total_awareness_to_departure":
        prep_min = min(prep_min, max(0.0, _as_float(prep_model.get("immediate_danger_max_min"), 15.0)))
    if rule_globals.get("preparation_time_max_min") not in ("", None):
        prep_min = min(prep_min, max(0.0, _as_float(rule_globals.get("preparation_time_max_min"), prep_min)))

    household.setdefault("extra", {})["initialized_preparation_time_min"] = round(prep_min, 3)
    household["extra"]["preparation_time_mode"] = mode
    step_minutes = max(1, int(time_step_minutes))
    if mode == "empirical_total_awareness_to_departure":
        steps = max(0, int(round(prep_min / step_minutes)))
    else:
        steps = max(0, int(math.ceil(prep_min / step_minutes)))
    household["extra"]["initialized_preparation_steps"] = steps
    return steps


def apply_dynamic_action_preparation_adjustment(
    household: dict[str, Any],
    baseline_steps: int,
    dynamic_result: dict[str, Any] | None,
    rule_globals: dict[str, Any] | None,
    time_step_minutes: int,
) -> int:
    """Translate an LLM evacuation-action probability into a bounded preparation correction.

    The evidence-informed preparation duration remains the baseline. A distilled
    action policy can only shorten it by the explicitly declared maximum number
    of steps, scaled once by action weight and the matched cell's evacuation
    probability. Missing/policies therefore leave preparation unchanged.
    """

    baseline_steps = max(0, int(baseline_steps))
    policy = dict((rule_globals or {}).get("dynamic_llm_policy") or {})
    max_reduction = max(0, _as_int(policy.get("action_preparation_max_reduction_steps"), 0))
    result = dict(dynamic_result or {})
    action_weight = max(0.0, min(1.0, _as_float(result.get("action_weight"), 0.0)))
    evacuation_probability = max(
        0.0,
        min(1.0, _as_float(result.get("evacuation_probability"), 0.0)),
    )
    reduction = min(
        baseline_steps,
        max_reduction,
        max(0, int(round(max_reduction * action_weight * evacuation_probability))),
    )
    adjusted_steps = max(0, baseline_steps - reduction)
    extra = household.setdefault("extra", {})
    extra["dynamic_llm_baseline_preparation_steps"] = baseline_steps
    extra["dynamic_llm_preparation_reduction_steps"] = reduction
    extra["dynamic_llm_adjusted_preparation_steps"] = adjusted_steps
    extra["dynamic_llm_preparation_reduction_min"] = reduction * max(1, int(time_step_minutes))
    if result:
        result["preparation_baseline_steps"] = baseline_steps
        result["preparation_reduction_steps"] = reduction
        result["preparation_adjusted_steps"] = adjusted_steps
        extra["dynamic_llm_last"] = result
    return adjusted_steps


def step_household_decision(
    household: dict[str, Any],
    perception: PerceptionResult,
    rule_globals: dict[str, Any] | None = None,
    time_step_minutes: int = 15,
) -> DecisionResult:
    rule_globals = dict(rule_globals or {})
    weights = household_pressure_weights(household, rule_globals)
    adjustment = rule_globals.get("pressure_adjustment") or DEFAULT_PRESSURE_ADJUSTMENT
    threshold_shift = _as_float(rule_globals.get("threshold_shift"), 0.0)

    status_before = str(household.get("status", "UNAWARE"))
    cues = dict(perception.pressure_cues)
    pressure = round(pressure_from_cues(cues, weights), 4)
    hazard_level = hazard_level_from_cues(cues, perception.fire_observation)
    internal_before = household.setdefault("internal_state", {})
    before = {
        "panic": _as_float(internal_before.get("panic_level"), 0.0),
        "normalcy": _as_float(internal_before.get("normalcy_bias"), 0.8),
        "confusion": _as_float(internal_before.get("confusion"), 0.0),
    }
    dynamic_policy = dict(rule_globals.get("dynamic_llm_policy") or {})
    replace_psychology = str(dynamic_policy.get("state_update_mode") or "") == "replace_llm_transition"
    if not replace_psychology:
        update_internal_state(household, pressure, cues, hazard_level)
    dynamic_result = apply_dynamic_llm_state(
        household,
        cues,
        hazard_level,
        rule_globals,
        before,
        perception=perception,
    )
    if replace_psychology:
        update_internal_state_narrative(household, hazard_level)
    adjusted, allow, immediate = update_readiness(household, pressure, cues, adjustment, threshold_shift=threshold_shift)
    prep_model = dict(rule_globals.get("preparation_time_model") or {})
    action_pressure = _as_float(dynamic_result.get("action_pressure"), 0.0)
    if action_pressure > 0.0:
        readiness_dynamic = household.setdefault("readiness", {})
        readiness_dynamic["readiness_score"] = round(_as_float(readiness_dynamic.get("readiness_score"), 0.0) + action_pressure, 4)
        allow = bool(_as_float(readiness_dynamic.get("readiness_score"), 0.0) >= _as_float(readiness_dynamic.get("effective_evacuation_threshold"), 4.5) or immediate)
    awareness_forces_allow = dynamic_policy.get("empirical_awareness_forces_allow")
    if awareness_forces_allow is None:
        awareness_forces_allow = bool(prep_model.get("start_at_empirical_awareness", False))
    if cues.get("empirical_awareness_event") and bool(awareness_forces_allow):
        allow = True

    readiness = household.setdefault("readiness", {})
    params = household.get("behavior_params") or {}
    departure_vehicle_id = None
    needs_pickup = bool(params.get("needs_pickup", False))
    mobility_action = "STAY"
    coordination_mode = "none"
    phase = "idle"

    if cues.get("empirical_awareness_event") and not household.get("first_empirical_awareness_time"):
        household["first_empirical_awareness_time"] = perception.time
        household["first_empirical_awareness_source"] = str(
            perception.social_observation.get("empirical_awareness_source") or "unknown"
        )
    if cues.get("general_info") and not household.get("received_general_alert"):
        household["received_general_alert"] = True
        household["first_general_alert_time"] = perception.time
    if cues.get("official_warning") and not household.get("received_evacuation_warning"):
        household["received_evacuation_warning"] = True
        household["first_warning_time"] = perception.time
    if cues.get("official_order") and not household.get("received_evacuation_order"):
        household["received_evacuation_order"] = True
        household["first_order_time"] = perception.time
    if cues.get("neighbor_warning") and not household.get("received_neighbor_warning"):
        household["received_neighbor_warning"] = True
        household["first_neighbor_warning_time"] = perception.time
    if any(cues.get(cue_name) for cue_name in FIRE_PRESSURE_CUES) and not household.get("observed_fire_firsthand"):
        household["observed_fire_firsthand"] = True
        household["first_fire_observation_time"] = perception.time
    if cues.get("neighbor_warning"):
        step_warning_count = max(1, _as_int(perception.social_observation.get("warning_count"), 1))
        household["social_warning_count"] = _as_int(household.get("social_warning_count"), 0) + step_warning_count

    status = status_before
    provisional_intent = choose_provisional_intent(household, cues, allow)
    sequential_result = evaluate_sequential_action_policy(
        household=household,
        cues=cues,
        hazard_level=hazard_level,
        before=before,
        rule_globals=rule_globals,
        allow=allow,
        immediate=immediate,
        status_before=status_before,
        perception=perception,
        time_step_minutes=time_step_minutes,
    )
    sequential_active = bool(
        sequential_result.get("mode") == "active"
        and sequential_result.get("applied")
        and sequential_result.get("resolved_action")
    )

    if sequential_active:
        sequential_action = str(sequential_result["resolved_action"])
        if sequential_action == "MONITOR":
            mobility_action = "STAY"
            if status_before == "PREPARING":
                status = "PREPARING"
                phase = "preparing_paused"
            elif status_before == "WAITING_FOR_PICKUP":
                status = "WAITING_FOR_PICKUP"
                coordination_mode = "request_pickup"
                phase = "waiting"
            elif status_before in {"AWARE", "CONCERNED"}:
                status = status_before
                phase = "idle"
            elif any(cues.get(name) for name in (
                "general_info",
                "official_warning",
                "official_order",
                "neighbor_warning",
                "fire_within_5km",
                "fire_within_2km",
                "fire_within_1km",
                "adjacent_fire",
            )):
                status = "AWARE"
                phase = "idle"
            else:
                status = "UNAWARE"
                phase = "idle"
        elif sequential_action == "PREPARE":
            if not bool(readiness.get("preparation_initialized")):
                readiness["preparation_remaining_steps"] = initialize_preparation_delay_steps(
                    household,
                    cues,
                    rule_globals,
                    time_step_minutes,
                )
                readiness["preparation_initialized"] = True
                household["preparation_started_time"] = (
                    household.get("preparation_started_time") or perception.time
                )
            elif status_before == "PREPARING":
                readiness["preparation_remaining_steps"] = max(
                    0,
                    _as_int(readiness.get("preparation_remaining_steps"), 0) - 1,
                )
            remaining_steps = max(0, _as_int(readiness.get("preparation_remaining_steps"), 0))
            readiness["preparation_remaining_min"] = remaining_steps * max(1, int(time_step_minutes))
            household["evacuation_decision_time"] = (
                household.get("evacuation_decision_time") or perception.time
            )
            mobility_action = "PREPARING_TO_EVACUATE"
            coordination_mode = (
                "regroup"
                if household.get("has_child_member") or household.get("has_elderly_member")
                else "none"
            )
            phase = "preparing"
            status = "PREPARING"
        elif sequential_action == "WAIT_COORDINATION":
            mobility_action = "STAY"
            coordination_mode = "regroup"
            if status_before == "PREPARING":
                status = "PREPARING"
                phase = "preparing_paused"
            elif status_before == "WAITING_FOR_PICKUP":
                status = "WAITING_FOR_PICKUP"
                coordination_mode = "request_pickup"
                phase = "waiting"
            else:
                status = "CONCERNED"
                phase = "coordinating"
        elif sequential_action == "REQUEST_PICKUP":
            mobility_action = "STAY"
            coordination_mode = "request_pickup"
            phase = "waiting"
            status = "WAITING_FOR_PICKUP"
            household["evacuation_decision_time"] = (
                household.get("evacuation_decision_time") or perception.time
            )
        elif sequential_action == "DEPART_DRIVE":
            departure_vehicle_id = first_vehicle_id(household)
            if departure_vehicle_id:
                mobility_action = "EVACUATE_DRIVE"
                coordination_mode = "none"
                phase = "moving"
                status = "DEPARTED"
                household["evacuation_decision_time"] = (
                    household.get("evacuation_decision_time") or perception.time
                )
                household["departure_time"] = (
                    household.get("departure_time") or perception.time
                )
            else:
                mobility_action = "STAY"
                coordination_mode = "request_pickup"
                phase = "waiting"
                status = "WAITING_FOR_PICKUP"
                sequential_result["execution_fallback"] = "vehicle_missing_at_execution"
        else:
            raise RuntimeError(f"Unsupported resolved sequential action: {sequential_action}")
        sequential_result["status_after"] = status
        sequential_result["mobility_action_after"] = mobility_action
        sequential_result["preparation_remaining_steps_after"] = max(
            0, _as_int(readiness.get("preparation_remaining_steps"), 0)
        )
        household.setdefault("extra", {})["sequential_action_last"] = sequential_result
    elif status_before in {"DEPARTED", "ENROUTE", "ARRIVED", "ESCAPED", "STRANDED"}:
        mobility_action = "EVACUATE_DRIVE" if status_before in {"DEPARTED", "ENROUTE"} else "STAY"
        phase = "moving" if status_before in {"DEPARTED", "ENROUTE"} else "sheltering"
        status = status_before
    elif status_before == "WAITING_FOR_PICKUP":
        mobility_action = "STAY"
        coordination_mode = "request_pickup"
        phase = "waiting"
        status = "WAITING_FOR_PICKUP"
    elif status_before == "PREPARING":
        remaining_steps = max(0, _as_int(readiness.get("preparation_remaining_steps"), 0) - 1)
        readiness["preparation_remaining_steps"] = remaining_steps
        readiness["preparation_remaining_min"] = max(0, remaining_steps * int(time_step_minutes))
        if remaining_steps <= 0:
            if needs_pickup:
                mobility_action = "STAY"
                coordination_mode = "request_pickup"
                phase = "waiting"
                status = "WAITING_FOR_PICKUP"
            elif household.get("has_vehicle") and first_vehicle_id(household):
                departure_vehicle_id = first_vehicle_id(household)
                mobility_action = "EVACUATE_DRIVE"
                coordination_mode = "none"
                phase = "moving"
                status = "DEPARTED"
                household["departure_time"] = household.get("departure_time") or perception.time
            else:
                mobility_action = "STAY"
                coordination_mode = "request_pickup"
                phase = "waiting"
                status = "WAITING_FOR_PICKUP"
        else:
            mobility_action = "PREPARING_TO_EVACUATE"
            coordination_mode = "regroup" if household.get("has_child_member") or household.get("has_elderly_member") else "none"
            phase = "preparing"
            status = "PREPARING"
    elif allow:
        household["evacuation_decision_time"] = household.get("evacuation_decision_time") or perception.time
        if not bool(readiness.get("preparation_initialized")):
            readiness["preparation_remaining_steps"] = initialize_preparation_delay_steps(
                household,
                cues,
                rule_globals,
                time_step_minutes,
            )
            readiness["preparation_remaining_steps"] = apply_dynamic_action_preparation_adjustment(
                household,
                readiness["preparation_remaining_steps"],
                dynamic_result,
                rule_globals,
                time_step_minutes,
            )
        base_steps = max(0, _as_int(readiness.get("preparation_remaining_steps"), 0))
        readiness["preparation_initialized"] = True
        readiness["preparation_remaining_steps"] = base_steps
        readiness["preparation_remaining_min"] = max(0, base_steps * int(time_step_minutes))
        household["preparation_started_time"] = household.get("preparation_started_time") or perception.time
        if base_steps <= 0:
            if needs_pickup:
                mobility_action = "STAY"
                coordination_mode = "request_pickup"
                phase = "waiting"
                status = "WAITING_FOR_PICKUP"
            elif household.get("has_vehicle") and first_vehicle_id(household):
                departure_vehicle_id = first_vehicle_id(household)
                mobility_action = "EVACUATE_DRIVE"
                phase = "moving"
                status = "DEPARTED"
                household["departure_time"] = household.get("departure_time") or perception.time
            else:
                mobility_action = "STAY"
                coordination_mode = "request_pickup"
                phase = "waiting"
                status = "WAITING_FOR_PICKUP"
        else:
            mobility_action = "PREPARING_TO_EVACUATE"
            coordination_mode = "regroup" if household.get("has_child_member") or household.get("has_elderly_member") else "none"
            phase = "preparing"
            status = "PREPARING"
    elif cues.get("official_warning") or cues.get("fire_within_5km"):
        mobility_action = "STAY"
        coordination_mode = "regroup" if household.get("has_child_member") or household.get("has_elderly_member") else "ask_info"
        phase = "preparing" if coordination_mode == "regroup" else "idle"
        status = "CONCERNED"
    elif cues.get("general_info") or cues.get("neighbor_warning"):
        mobility_action = "STAY"
        coordination_mode = "ask_info"
        phase = "idle"
        status = "AWARE"
    else:
        mobility_action = "STAY"
        coordination_mode = "none"
        phase = "idle"
        status = "UNAWARE"

    household["status"] = status
    set_action_state(household, mobility_action, coordination_mode, phase)
    if departure_vehicle_id:
        household["departure_time"] = household.get("departure_time") or perception.time

    readiness_score = _as_float(readiness.get("readiness_score"), 0.0)
    threshold = _as_float(readiness.get("effective_evacuation_threshold"), _as_float(readiness.get("evacuation_threshold"), 4.5))
    return DecisionResult(
        household_id=str(household.get("household_id")),
        time=perception.time,
        hazard_level=hazard_level,
        status_before=status_before,
        status_after=status,
        provisional_intent=provisional_intent,
        mobility_action=mobility_action,
        coordination_mode=coordination_mode,
        pressure=pressure,
        adjusted_pressure=adjusted,
        awareness_score=_as_float(readiness.get("awareness_score"), 0.0),
        readiness_score=readiness_score,
        threshold=threshold,
        allow_evacuation=allow,
        immediate_trigger=immediate,
        departure_vehicle_id=departure_vehicle_id,
        needs_pickup=needs_pickup,
        reasons=list(perception.pressure_reasons),
        perception=perception_to_dict(perception),
    )


def decision_to_dict(result: DecisionResult) -> dict[str, Any]:
    return {
        "household_id": result.household_id,
        "time": result.time,
        "hazard_level": result.hazard_level,
        "status_before": result.status_before,
        "status_after": result.status_after,
        "provisional_intent": result.provisional_intent,
        "mobility_action": result.mobility_action,
        "coordination_mode": result.coordination_mode,
        "pressure": result.pressure,
        "adjusted_pressure": result.adjusted_pressure,
        "awareness_score": result.awareness_score,
        "readiness_score": result.readiness_score,
        "threshold": result.threshold,
        "allow_evacuation": result.allow_evacuation,
        "immediate_trigger": result.immediate_trigger,
        "departure_vehicle_id": result.departure_vehicle_id,
        "needs_pickup": result.needs_pickup,
        "reasons": result.reasons,
        "perception": result.perception,
    }
