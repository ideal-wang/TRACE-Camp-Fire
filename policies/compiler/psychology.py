"""Fit the conditional psychological updates used by the Camp Fire policy."""
from __future__ import annotations
import json
import math
from collections import Counter, defaultdict
from statistics import mean, pstdev
from typing import Any

CATEGORICAL_FIELDS = ("intent_type", "urgency", "dialogue_need", "dialogue_goal", "physical_action", "coordination_mode")
DELTA_FIELDS = ("panic_delta", "normalcy_delta", "confusion_delta")
MATCH_FIELDS = (
    "archetype_id",
    "semantic_area_id",
    "hazard_level",
    "official_signal",
    "neighbor_alarm",
    "psych_state_before",
    "time_bin",
    "hazard_elapsed_bin",
    "official_elapsed_bin",
    "previous_action_before",
    "current_action_before",
    "current_coordination_before",
    "has_vehicle",
    "has_smartphone",
)

def number(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def distribution(rows: list[dict[str, str]], field: str) -> dict[str, float]:
    counts = Counter(str(row.get(field) or "UNKNOWN") for row in rows if row.get(field) not in (None, ""))
    total = sum(counts.values())
    return {key: round(value / total, 6) for key, value in sorted(counts.items())} if total else {}


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def aggregate_cell(match: dict[str, str], rows: list[dict[str, str]], level: str) -> dict[str, Any]:
    deltas: dict[str, float] = {}
    uncertainty: dict[str, dict[str, float]] = {}
    for field in DELTA_FIELDS:
        vals = [number(row.get(field)) for row in rows]
        vals = [value for value in vals if value is not None]
        deltas[field] = round(mean(vals), 6) if vals else 0.0
        uncertainty[field] = {
            "std": round(pstdev(vals), 6) if len(vals) > 1 else 0.0,
            "p25": round(percentile(vals, 0.25), 6),
            "median": round(percentile(vals, 0.50), 6),
            "p75": round(percentile(vals, 0.75), 6),
        }
    distributions = {field: distribution(rows, field) for field in CATEGORICAL_FIELDS}
    unique_agents = len({(row.get("source_run"), row.get("agent_id")) for row in rows})
    return {
        "match": match,
        "level": level,
        "samples": len(rows),
        "agent_run_count": unique_agents,
        "mean_state_delta": deltas,
        "state_delta_uncertainty": uncertainty,
        "distributions": distributions,
    }


def grouped(rows: list[dict[str, str]], fields: tuple[str, ...]) -> dict[tuple[str, ...], list[dict[str, str]]]:
    out: dict[tuple[str, ...], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        values = []
        for field in fields:
            value = str(row.get(field) or "UNKNOWN")
            if field in {"neighbor_alarm", "has_vehicle", "has_smartphone"}:
                value = "true" if value.lower() in {"true", "1", "yes"} else "false"
            values.append(value)
        out[tuple(values)].append(row)
    return dict(out)


def match_from_key(fields: tuple[str, ...], key: tuple[str, ...]) -> dict[str, str]:
    match = {field: "ANY" for field in MATCH_FIELDS}
    for field, value in zip(fields, key):
        match[field] = value
    return match


def add_level(
    cells: list[dict[str, Any]],
    rows: list[dict[str, str]],
    fields: tuple[str, ...],
    level: str,
    min_samples: int,
) -> None:
    for key, items in grouped(rows, fields).items():
        if len(items) >= min_samples:
            cells.append(aggregate_cell(match_from_key(fields, key), items, level))

LEVELS = (
    (
        "rich_exact",
        (
            "archetype_id",
            "semantic_area_id",
            "hazard_level",
            "official_signal",
            "neighbor_alarm",
            "psych_state_before",
            "time_bin",
            "hazard_elapsed_bin",
            "official_elapsed_bin",
            "previous_action_before",
            "current_action_before",
            "current_coordination_before",
            "has_vehicle",
            "has_smartphone",
        ),
    ),
    ("archetype_area_hazard_psych", ("archetype_id", "semantic_area_id", "hazard_level", "psych_state_before")),
    (
        "archetype_hazard_signal_psych",
        ("archetype_id", "hazard_level", "official_signal", "neighbor_alarm", "psych_state_before"),
    ),
    ("archetype_hazard_psych", ("archetype_id", "hazard_level", "psych_state_before")),
    ("archetype_hazard", ("archetype_id", "hazard_level")),
    ("hazard_psych", ("hazard_level", "psych_state_before")),
    ("hazard", ("hazard_level",)),
)


def fit(rows: list[dict[str, str]]) -> dict:
    cells = []
    min_samples = 20
    levels = LEVELS
    for level, fields in levels:
        add_level(cells, rows, fields, level, min_samples)

    level_rank = {level: index for index, (level, _) in enumerate(levels)}
    cells.sort(
        key=lambda cell: (
            level_rank.get(str(cell["level"]), len(level_rank)),
            -cell["samples"],
            json.dumps(cell["match"], sort_keys=True),
        )
    )
    lookup_levels = []
    for level, fields in sorted(levels, key=lambda item: (-len(item[1]), level_rank[item[0]])):
        indexes = {}
        for index, cell in enumerate(cells):
            if cell["level"] != level:
                continue
            key = "\u001f".join(str(cell["match"].get(field, "ANY")) for field in fields)
            indexes[key] = index
        lookup_levels.append({"level": level, "fields": list(fields), "indexes": indexes})
    return {"cells": cells, "lookup_levels": lookup_levels}
