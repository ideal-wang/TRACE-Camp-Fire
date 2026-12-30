"""Label teacher actions and fit the hierarchical smoothed action tables."""
from __future__ import annotations
import pandas as pd

def clean(value: object, default: str = "unknown") -> str:
    if pd.isna(value):
        return default
    text = str(value).strip()
    return text if text else default


def as_bool(value: object) -> bool:
    return clean(value, "false").lower() in {"true", "1", "yes"}


def teacher_action(row: pd.Series) -> str:
    current = clean(row.get("current_action_before"), "STAY").upper()
    if current != "STAY":
        return "OUT_OF_SCOPE_ENROUTE"

    coordination = clean(row.get("coordination_mode"), "none").lower()
    physical = clean(row.get("physical_action"), "").upper()
    intent = clean(row.get("intent_type"), "").upper()
    has_vehicle = as_bool(row.get("has_vehicle"))

    if coordination in {"request_pickup", "pickup"} and not has_vehicle:
        return "REQUEST_PICKUP"
    if physical == "EVACUATE_DRIVE":
        return "DEPART_DRIVE" if has_vehicle else "DEPART_AS_PASSENGER"
    if physical == "EVACUATE_FOOT":
        return "DEPART_FOOT"
    if physical == "FOLLOW":
        return "FOLLOW_DEPARTURE"
    if intent == "EVAC_PREPARE" or (intent == "EVACUATE_NOW" and physical in {"", "STAY", "UNKNOWN"}):
        return "PREPARE"
    if intent in {"WAIT_COORDINATION", "REGROUP_FAMILY", "REGOUP_FAMILY"}:
        return "WAIT_COORDINATION"
    if intent == "REQUEST_HELP":
        return "WAIT_COORDINATION" if has_vehicle else "REQUEST_PICKUP"
    if intent in {"ASSESS", "ASK_INFO", "FOLLOW_OTHERS", "SHELTER_TEMP"} or physical in {"", "STAY", "UNKNOWN"}:
        return "MONITOR"
    return "ABSTAIN"


def normalize_context(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    string_fields = [
        "archetype_id",
        "semantic_area_id",
        "hazard_level",
        "official_signal",
        "psych_state_before",
        "time_bin",
        "hazard_elapsed_bin",
        "official_elapsed_bin",
    ]
    for field in string_fields:
        out[field] = out[field].map(clean)
    out["neighbor_alarm"] = out["neighbor_alarm"].map(as_bool).map(lambda x: "true" if x else "false")
    out["has_vehicle"] = out["has_vehicle"].map(as_bool).map(lambda x: "true" if x else "false")
    out["has_smartphone"] = out["has_smartphone"].map(as_bool).map(lambda x: "true" if x else "false")
    out["source_run"] = out["source_run"].map(clean)
    out["agent_id"] = out["agent_id"].map(clean)
    out["agent_key"] = out["source_run"] + "::" + out["agent_id"]
    out["step"] = pd.to_numeric(out["step"], errors="coerce").fillna(-1).astype(int)
    out = out.sort_values(["source_run", "agent_id", "step"], kind="stable")
    out["previous_teacher_action"] = (
        out.groupby(["source_run", "agent_id"], sort=False)["teacher_action"].shift(1).fillna("START")
    )
    return out


def build_cells(
    train: pd.DataFrame,
    level: dict,
    classes: list[str],
    alpha: float = 0.5,
) -> dict[tuple[str, ...], dict]:
    fields = level["fields"]
    grouped = train.groupby(fields, dropna=False, sort=False)
    result: dict[tuple[str, ...], dict] = {}
    for raw_key, group in grouped:
        key = raw_key if isinstance(raw_key, tuple) else (raw_key,)
        rows = len(group)
        agents = group["agent_key"].nunique()
        runs = group["source_run"].nunique()
        if (
            rows < level["minimum_rows"]
            or agents < level["minimum_agents"]
            or runs < level["minimum_source_runs"]
        ):
            continue
        counts = group["teacher_action"].value_counts().to_dict()
        denom = rows + alpha * len(classes)
        probs = {token: (counts.get(token, 0) + alpha) / denom for token in classes}
        result[tuple(map(str, key))] = {
            "rows": rows,
            "agents": agents,
            "runs": runs,
            "counts": counts,
            "probs": probs,
        }
    return result


def prepare_level_maps(train: pd.DataFrame, levels: list[dict], classes: list[str]) -> list[tuple[dict, dict]]:
    return [(level, build_cells(train, level, classes)) for level in levels]

def export_full_policy(
    frame: pd.DataFrame,
    levels: list[dict],
    classes: list[str],
) -> list[dict]:
    json_levels = []
    for level, cell_map in prepare_level_maps(frame, levels, classes):
        level_cells = []
        for key, cell in cell_map.items():
            probs = cell["probs"]
            top_action = max(classes, key=lambda token: (probs[token], -classes.index(token)))
            key_dict = dict(zip(level["fields"], key))
            level_cells.append(
                {
                    "context": key_dict,
                    "support_rows": cell["rows"],
                    "support_agents": cell["agents"],
                    "support_source_runs": cell["runs"],
                    "top_action": top_action,
                    "probabilities": probs,
                }
            )
        json_levels.append(
            {
                "level": level["level"],
                "fields": level["fields"],
                "eligibility": {
                    "minimum_rows": level["minimum_rows"],
                    "minimum_agents": level["minimum_agents"],
                    "minimum_source_runs": level["minimum_source_runs"],
                },
                "cells": level_cells,
            }
        )
    return json_levels
