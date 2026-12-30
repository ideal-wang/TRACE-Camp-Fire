"""Build the shared regional exit priors and archetype route-preference mixtures."""
from __future__ import annotations
import json
import math
from copy import deepcopy
from collections import Counter, defaultdict
from typing import Any

EXIT_NAMES = [
    "Skyway_West_to_Chico",
    "Neal_Rd_South",
    "Clark_Rd_South",
    "Pentz_Rd_South",
    "Pentz_Rd_North",
]

def rows_by_run(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[row.get("source_run") or "unknown_run"].append(row)
    return dict(grouped)


def weighted_mean(items: list[tuple[float, float]], default: float) -> float:
    total_weight = sum(weight for _, weight in items)
    if total_weight <= 0:
        return default
    return sum(value * weight for value, weight in items) / total_weight


def run_weight(run_rows: list[dict[str, str]]) -> float:
    return math.sqrt(max(1, len(run_rows)))

def exit_bias(rows: list[dict[str, str]]) -> dict[str, float]:
    distributions = []
    for run_rows in rows_by_run(rows).values():
        counts = Counter(row.get("destination_name") for row in run_rows if row.get("destination_name") in EXIT_NAMES)
        total = sum(counts.values())
        if total > 0:
            distributions.append(({name: counts.get(name, 0) / total for name in EXIT_NAMES}, run_weight(run_rows)))
    if not distributions:
        return {name: 1.0 / len(EXIT_NAMES) for name in EXIT_NAMES}
    return {name: round(weighted_mean([(dist[name], weight) for dist, weight in distributions], 0.0), 5) for name in EXIT_NAMES}


def profile_from_rows(rows: list[dict[str, str]]) -> str:
    profiles: list[tuple[str, float]] = []
    for run_rows in rows_by_run(rows).values():
        run_profiles = []
        for row in run_rows:
            raw = row.get("exit_choice_profile")
            if not raw:
                continue
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if payload.get("profile"):
                run_profiles.append(str(payload["profile"]))
        if run_profiles:
            profiles.append((Counter(run_profiles).most_common(1)[0][0], run_weight(run_rows)))
    if not profiles:
        return "balanced"
    votes: Counter[str] = Counter()
    for profile, weight in profiles:
        votes[profile] += weight
    return votes.most_common(1)[0][0]

def normalize_weights(weights: dict[str, float], names: list[str]) -> dict[str, float]:
    raw = {name: max(0.0, float(weights.get(name, 0.0))) for name in names}
    total = sum(raw.values())
    if total <= 0:
        return {name: 1.0 / len(names) for name in names}
    return {name: raw[name] / total for name in names}


def blend_weights(base: dict[str, Any], llm: dict[str, Any], names: list[str], llm_weight: float) -> dict[str, float]:
    base_norm = normalize_weights({k: float(v) for k, v in base.items()}, names)
    llm_norm = normalize_weights({k: float(v) for k, v in llm.items()}, names)
    return {
        name: round((1.0 - llm_weight) * base_norm[name] + llm_weight * llm_norm[name], 5)
        for name in names
    }

def baseline_profile_for_archetype(archetype_id: str, profiles: dict[str, Any]) -> str:
    archetype = str(archetype_id or "").lower()
    for rule in profiles.get("archetype_profile_rules") or []:
        if str(rule.get("contains") or "").lower() in archetype:
            return str(rule.get("profile") or profiles.get("default_profile") or "balanced")
    return str(profiles.get("default_profile") or "balanced")


def fit(rows: list[dict[str, str]], baseline: dict[str, Any], alpha: float = 0.15) -> dict[str, Any]:
    """Compile the published shared-area variant from the agent-level trace projection."""
    groups = defaultdict(list)
    for row in rows:
        archetype = row.get("archetype_id", "")
        if archetype and archetype != "other":
            groups[archetype].append(row)

    out = deepcopy(baseline)
    area_priors = out["area_exit_priors"]
    mixtures = {}
    for archetype, items in sorted(groups.items()):
        if len(items) < 10:
            continue
        # One extracted prior record per archetype. Its confidence weights each
        # exit equally before the historical five-exit renormalization.
        run_count = len(rows_by_run(items))
        confidence = round(min(0.90, 0.45 + min(len(items), 150) / 350.0 + min(run_count, 4) * 0.04), 4)
        bias = {name: weight * confidence for name, weight in exit_bias(items).items()}
        mixtures[archetype] = {
            "baseline_profile": baseline_profile_for_archetype(archetype, baseline),
            "llm_profile": profile_from_rows(items),
            "llm_weight": alpha,
            "blend": "linear_impedance_exponent",
        }
        # Each update takes the previous area's vector as its input. Ordering
        # matters because each intermediate vector is rounded to five places.
        for area, prior in area_priors.items():
            area_priors[area] = blend_weights(prior, bias, out["exit_names"], alpha * 0.35)
    out["archetype_profile_mixtures"] = mixtures
    out["metadata"] = {
        "version": "llm_informed_destination_profiles_v0.3",
        "purpose": "Destination priors blended from baseline geographic priors and LLM-informed route preference records.",
        "conditional_destination_priors": False,
        "destination_llm_weight": alpha,
        "destination_area_llm_weights": {},
        "profile_blend_mode": "linear_impedance_exponent",
        "profile_rules_policy": "preserve calibrated baseline rules; do not prepend hard LLM overrides",
        "runtime_use": "Read by destination_choice_model.py before road simulation.",
    }
    return out
