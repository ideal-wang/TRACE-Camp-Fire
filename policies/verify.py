"""Recompile the v5 policy estimates and compare the public runtime objects."""
from __future__ import annotations

import argparse
import csv
from copy import deepcopy
import gzip
import json
from pathlib import Path

import pandas as pd

from compiler import actions, destinations, durations, psychology

HERE = Path(__file__).resolve().parent
TRACE_FILE = "inputs/transitions.csv.gz"
RUN_KEY = ["source_run", "agent_id"]
SEQ = "sequential_action_policy"


def read(path):
    return json.loads((HERE / path).read_bytes())


def records(path):
    with gzip.open(HERE / path, "rt", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def onset_mask(rows):
    """An initial label, a label change or a gap starts a new episode."""
    require(not rows.duplicated(RUN_KEY + ["step"]).any(), "Duplicate linked interval")
    groups = rows.groupby(RUN_KEY, sort=False)
    delta = groups.step.diff()
    require((delta.dropna() > 0).all(), "Unordered within-resident records")
    require(groups.minute.diff().fillna(0).eq(15 * delta.fillna(0)).all(), "Unexpected time step")
    return delta.ne(1) | rows.teacher_action.ne(groups.teacher_action.shift())


def action_table(rows, schema, status):
    classes = [r["token"] for r in schema["action_vocabulary"] if r["token"] != "ABSTAIN"]
    levels = actions.export_full_policy(rows, schema["hierarchical_backoff"], classes)
    return {
        "schema_id": schema["schema_id"], "version": schema["version"], "status": status,
        "teacher_trace": TRACE_FILE, "source_runs": rows.source_run.nunique(),
        "scope_rows": len(rows), "agent_sequences": rows.agent_key.nunique(),
        "classes": classes, "smoothing_alpha": 0.5, "levels": levels,
        **{k: schema[k] for k in ("legal_transition_graph", "executor_gates", "runtime_selection", "fallback")},
    }


def duration_table(completed):
    return {
        "schema_id": "action_duration_policy_v051", "version": "0.5.1",
        "status": "v5_completed_spells", "teacher_trace": TRACE_FILE,
        "persistent_actions": durations.PERSISTENT_ACTIONS, "source_time_step_minutes": 15,
        "duration_support_minutes": durations.DURATION_SUPPORT_MINUTES,
        "maximum_duration_minutes": max(durations.DURATION_SUPPORT_MINUTES),
        "right_censoring": "excluded_from_distribution_retained_in_audit",
        "smoothing_alpha": durations.SMOOTHING_ALPHA, "levels": durations.build_levels(completed),
    }


def by_activity(table):
    """Use activity-wide probabilities while preserving support gates and lookup order."""
    out = deepcopy(table)
    out["status"] = "v5_duration_activity_marginal"
    pooled = {c["context"]["selected_action"]: c for c in table["levels"][-1]["cells"]}
    require(set(pooled) == set(table["persistent_actions"]), "Missing pooled distribution")
    for level in out["levels"]:
        for cell in level["cells"]:
            ref = pooled[cell["context"]["selected_action"]]
            for name in ("duration_min_probabilities", "mean_duration_min", "median_observed_duration_min"):
                cell[name] = ref[name]
            cell["marginal_support_spells"] = ref["support_spells"]
    return out


def controls(onsets, schema, t_table, pdat):
    """S8a and S8c use the onset estimator, including when removing history."""
    reduced = deepcopy(schema)
    reduced["context_fields"].remove("previous_teacher_action")
    for level in reduced["hierarchical_backoff"]:
        level["fields"].remove("previous_teacher_action")
    yield "schema_no_history", reduced
    yield "action_no_history", action_table(onsets, reduced, "v5_action_no_history")
    yield "duration_activity_marginal", by_activity(t_table)
    variants = {
        "no_action_history": {"profile_path": "action_no_history.json", "schema_path": "schema_no_history.json"},
        "action_marginal_duration": {"duration_profile_path": "duration_activity_marginal.json"},
        "INT": {"duration_interrupt_on_immediate_danger": True},
    }
    for arm, updates in variants.items():
        obj = deepcopy(pdat)
        seq = obj["global_defaults"][SEQ]
        for key in ("profile_path", "schema_path", "duration_profile_path"):
            seq[key] = "../runtime/" + seq[key]
        seq.update(updates)
        yield arm, obj


def build():
    """Fit all four policies from linked decisions and resident-run destinations."""
    transitions = records(TRACE_FILE)
    choices = records("inputs/agent_destinations.csv.gz")
    roster = {(x["source_run"], x["agent_id"]) for x in choices}
    require(len(roster) == len(choices), "Duplicate resident-run destination row")
    require(all((x["source_run"], x["agent_id"]) in roster for x in transitions), "Unlinked resident")
    p = psychology.fit(transitions)
    n_transitions = len(transitions)
    del transitions
    geography = read("runtime/destination_rule.json")
    d = destinations.fit(choices, geography)
    frame = pd.read_csv(HERE / TRACE_FILE, dtype={"agent_id": str}, low_memory=False)
    frame["teacher_action"] = frame.apply(actions.teacher_action, axis=1)
    labeled = actions.normalize_context(frame)
    schema = read("runtime/action_schema.json")
    classes = [item["token"] for item in schema["action_vocabulary"] if item["token"] != "ABSTAIN"]
    eligible = labeled[labeled.teacher_action.isin(classes)].copy()
    keep = onset_mask(eligible)
    onsets = eligible.loc[keep]
    require(onsets.agent_key.nunique() == eligible.agent_key.nunique(), "Missing first onset")
    onset_table = action_table(onsets, schema, "v5_activity_onsets")
    interval_table = action_table(eligible, schema, "v5_eligible_intervals")
    spells = durations.extract_spells(labeled)
    persistent = spells[spells.selected_action.isin(durations.PERSISTENT_ACTIONS)]
    observed = persistent[~persistent.right_censored]
    t = duration_table(observed)
    rule = read("runtime/rule.json")
    config = read("inputs/settings.json")
    dynamic = {**config["dynamic"], **p, "transition_rows": n_transitions}
    runtime = {"action_schema": schema, "destination_rule": geography, "rule": rule,
               "destination_compiled": d, "action_table": onset_table,
               "duration_table": t, "psychology_table": p}
    for name in ("p", "pda", "pdat"):
        obj = deepcopy(rule)
        obj["metadata"]["profile"] = name
        obj["global_defaults"]["dynamic_llm_policy"] = dynamic
        if name != "p":
            obj["global_defaults"][SEQ] = config[name]
        runtime[name] = obj
    interval = {k: runtime[k] for k in ("action_schema", "duration_table", "pda", "pdat")}
    interval["action_table"] = interval_table
    variants = dict(controls(onsets, schema, t, runtime["pdat"]))
    cases = {"runtime": runtime, "interval": interval, "controls": variants}

    def cells(table):
        return sum(len(level["cells"]) for level in table["levels"])

    counts = {
        "transition_rows": n_transitions, "destination_agent_runs": len(choices),
        "action_fit_rows": len(eligible), "all_action_spells": len(spells),
        "persistent_spells": len(persistent), "right_censored_persistent_spells": len(persistent)-len(observed),
        "duration_fit_spells": len(observed), "psychology_cells": len(p["cells"]),
        "action_cells": cells(interval_table), "duration_cells": cells(t),
        "destination_archetypes": len(d["archetype_profile_mixtures"]),
        "activity_onsets": len(onsets), "onset_action_cells": cells(onset_table),
    }
    rows = eligible.assign(is_onset=keep)
    example = rows[(rows.source_run == "memory") & (rows.agent_id == "01002")]
    return cases, counts, example, rows, persistent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write regenerated profiles and intermediate tables to a new directory.")
    args = parser.parse_args()
    if args.output is not None and args.output.exists():
        parser.error("Choose a new output directory.")
    cases, counts, example, rows, spells = build()
    require(counts == read("counts.json"), f"Unexpected fit counts: {counts}")
    checked = 0
    for folder, members in cases.items():
        for name, result in members.items():
            filename = f"{folder}/{name}.json"
            require(result == read(filename), f"Policy mismatch: {filename}")
            if name in ("pda", "pdat", "INT", "action_marginal_duration", "no_action_history"):
                seq = result["global_defaults"][SEQ]
                for k in ("profile_path", "schema_path", "duration_profile_path"):
                    if k in seq:
                        target = (HERE / folder / seq[k]).resolve()
                        require(target.is_relative_to(HERE) and target.is_file(), f"Broken policy link: {target}")
            if not (folder == "runtime" and name in ("rule", "destination_rule", "action_schema")):
                checked += 1
    saved = pd.read_csv(HERE / "example.csv", dtype={k: str for k in ("agent_id", "neighbor_alarm", "has_vehicle", "has_smartphone")})
    pd.testing.assert_frame_equal(example.reset_index(drop=True), saved, check_dtype=False, atol=1e-12, rtol=1e-12)
    if args.output is not None:
        args.output.mkdir(parents=True, exist_ok=False)
        for folder, members in cases.items():
            (args.output / folder).mkdir()
            for name, result in members.items():
                dest = args.output / folder / (name + ".json")
                dest.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        for name, table in (("activity_intervals", rows), ("activity_onsets", rows[rows.is_onset]),
                            ("persistent_spells", spells)):
            table.to_csv(args.output / (name + ".csv.gz"), index=False)
        example.to_csv(args.output / "example.csv", index=False)
        (args.output / "counts.json").write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")
    print(f"Compared {checked} policy files, sample counts and the S6 example with the released values.")
    print(f"P {counts['transition_rows']:,} transitions | D {counts['destination_agent_runs']:,} histories | "
          f"A {counts['activity_onsets']:,} onsets in {counts['action_fit_rows']:,} intervals | "
          f"T {counts['duration_fit_spells']:,} completed spells")


if __name__ == "__main__":
    main()

