"""Extract spells and fit their duration distributions from the action sequence."""
from __future__ import annotations
from typing import Any
import pandas as pd

PERSISTENT_ACTIONS = [
    "MONITOR",
    "PREPARE",
    "WAIT_COORDINATION",
    "REQUEST_PICKUP",
]
DURATION_SUPPORT_MINUTES = list(range(15, 121, 15))
SMOOTHING_ALPHA = 0.25
LEVELS = [
    {
        "level": "D0_ARCHETYPE_SIGNAL_STATE",
        "fields": [
            "selected_action",
            "archetype_id",
            "official_signal",
            "psych_state_before",
        ],
        "minimum_spells": 20,
        "minimum_agents": 8,
        "minimum_source_runs": 2,
    },
    {
        "level": "D1_ARCHETYPE_SIGNAL",
        "fields": ["selected_action", "archetype_id", "official_signal"],
        "minimum_spells": 24,
        "minimum_agents": 10,
        "minimum_source_runs": 2,
    },
    {
        "level": "D2_SIGNAL_STATE",
        "fields": ["selected_action", "official_signal", "psych_state_before"],
        "minimum_spells": 30,
        "minimum_agents": 12,
        "minimum_source_runs": 2,
    },
    {
        "level": "D3_ARCHETYPE",
        "fields": ["selected_action", "archetype_id"],
        "minimum_spells": 40,
        "minimum_agents": 16,
        "minimum_source_runs": 2,
    },
    {
        "level": "D4_ACTION_GLOBAL",
        "fields": ["selected_action"],
        "minimum_spells": 50,
        "minimum_agents": 20,
        "minimum_source_runs": 2,
    },
]

def normalize(value: Any) -> str:
    if pd.isna(value) or value in ("", None):
        return "unknown"
    return str(value)


def extract_spells(trace: pd.DataFrame) -> pd.DataFrame:
    scoped = trace[~trace["teacher_action"].eq("OUT_OF_SCOPE_ENROUTE")]
    scoped = scoped.sort_values(["agent_key", "minute", "step"])
    rows: list[dict[str, Any]] = []
    for agent_key, group in scoped.groupby("agent_key", sort=False):
        group = group.sort_values(["minute", "step"]).reset_index(drop=True)
        start = 0
        for index in range(1, len(group) + 1):
            if (
                index < len(group)
                and group.loc[index, "teacher_action"]
                == group.loc[start, "teacher_action"]
            ):
                continue
            start_row = group.loc[start]
            action = str(start_row["teacher_action"])
            censored = index == len(group)
            if censored:
                raw_duration = (
                    float(group.loc[index - 1, "minute"])
                    - float(start_row["minute"])
                    + 15.0
                )
                next_action = None
            else:
                raw_duration = (
                    float(group.loc[index, "minute"])
                    - float(start_row["minute"])
                )
                next_action = str(group.loc[index, "teacher_action"])
            snapped = int(round(max(15.0, raw_duration) / 15.0) * 15)
            clipped = min(max(DURATION_SUPPORT_MINUTES), snapped)
            row = {
                "source_run": normalize(start_row["source_run"]),
                "agent_key": str(agent_key),
                "selected_action": action,
                "spell_start_minute": int(start_row["minute"]),
                "spell_start_step": int(start_row["step"]),
                "observations_in_spell": index - start,
                "raw_duration_minutes": raw_duration,
                "duration_minutes": clipped,
                "right_censored": censored,
                "next_action": next_action,
            }
            for field in [
                "archetype_id",
                "official_signal",
                "psych_state_before",
                "hazard_level",
                "time_bin",
                "has_vehicle",
            ]:
                row[field] = normalize(start_row.get(field))
            rows.append(row)
            start = index
    return pd.DataFrame(rows)


def build_levels(
    spells: pd.DataFrame,
) -> list[dict[str, Any]]:
    exported: list[dict[str, Any]] = []
    for level in LEVELS:
        fields = level["fields"]
        cells: list[dict[str, Any]] = []
        group_key: Any = fields[0] if len(fields) == 1 else fields
        for key, group in spells.groupby(group_key, dropna=False, sort=True):
            if len(fields) == 1:
                values = (key,)
            else:
                values = tuple(key)
            if len(group) < level["minimum_spells"]:
                continue
            if group["agent_key"].nunique() < level["minimum_agents"]:
                continue
            if group["source_run"].nunique() < level["minimum_source_runs"]:
                continue
            counts = group["duration_minutes"].value_counts().to_dict()
            denominator = len(group) + SMOOTHING_ALPHA * len(
                DURATION_SUPPORT_MINUTES
            )
            probabilities = {
                str(minutes): round(
                    (int(counts.get(minutes, 0)) + SMOOTHING_ALPHA)
                    / denominator,
                    10,
                )
                for minutes in DURATION_SUPPORT_MINUTES
            }
            context = {
                field: normalize(value)
                for field, value in zip(fields, values)
            }
            cell = {
                "context": context,
                "support_spells": int(len(group)),
                "support_agents": int(group["agent_key"].nunique()),
                "support_source_runs": int(group["source_run"].nunique()),
                "duration_min_probabilities": probabilities,
                "mean_duration_min": round(
                    sum(
                        int(minutes) * probability
                        for minutes, probability in probabilities.items()
                    ),
                    4,
                ),
                "median_observed_duration_min": float(
                    group["duration_minutes"].median()
                ),
            }
            cells.append(cell)
        exported.append(
            {
                "level": level["level"],
                "fields": fields,
                "minimum_spells": level["minimum_spells"],
                "minimum_agents": level["minimum_agents"],
                "minimum_source_runs": level["minimum_source_runs"],
                "cells": cells,
            }
        )
    return exported
