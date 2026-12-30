"""Link archived cognition and action calls for the v5 paired estimator."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path
import re

import context

REFERENCE = Path(__file__).resolve().parents[1] / "inputs/transitions.csv.gz"
FIELDS = """source_run agent_id step minute archetype_id semantic_area_id hazard_level
official_signal neighbor_alarm psych_state_before time_bin hazard_elapsed_bin
official_elapsed_bin previous_action_before current_action_before current_coordination_before
has_vehicle has_smartphone panic_delta normalcy_delta confusion_delta intent_type urgency
dialogue_need dialogue_goal physical_action coordination_mode""".split()


def residents(folder):
    people, metadata = {}, {}
    for path in folder.glob("*_state.json"):
        state = json.loads(path.read_bytes())
        person = str(state["id"])
        key = state["persona"].strip()
        if not key or key in people or not person or person in metadata:
            raise ValueError("Expected one distinct persona per resident")
        people[key] = person
        capacity = state.get("evacuation_capacity") or {}
        metadata[person] = {
            "archetype_id": context.infer_archetype(state),
            "has_vehicle": str(capacity.get("vehicle_ownership")).lower() == "yes",
            "has_smartphone": str(capacity.get("smartphone_ownership")).lower() == "yes",
        }
    if not people:
        raise ValueError("No resident state files found")
    return people, metadata


def cognition(prompt, payload):
    intent = payload.get("provisional_intent") or {}
    before = context.state_before(prompt)
    fields = {
        "semantic_area_id": context.semantic_area(prompt),
        "official_signal": context.official_signal(prompt),
        "neighbor_alarm": context.neighbor_alarm(prompt),
        "psych_state_before": context.psych_state(
            before["panic_before"], before["normalcy_before"], before["confusion_before"]
        ),
        **context.previous_actions(prompt),
    }
    for name, field in (("panic", "panic_level"), ("normalcy", "normalcy_bias"), ("confusion", "confusion")):
        a, b = context.number(payload.get(field)), before[name + "_before"]
        if a is None or b is None or not math.isfinite(a - b):
            return None
        fields[name + "_delta"] = a - b
    for name in ("intent_type", "urgency", "dialogue_need", "dialogue_goal"):
        fields[name] = intent.get(name)
    if fields["intent_type"]:
        return str(intent.get("intent_reasoning") or "").strip(), fields


def action(prompt, payload):
    block = prompt.partition("[OWN PROVISIONAL INTENTION]")[2].strip()
    if not block:
        return None
    try:
        own = json.loads(block.splitlines()[0])
    except json.JSONDecodeError:
        return None
    fields = {
        "hazard_level": str(payload.get("hazard_level") or "UNKNOWN").upper(),
        "physical_action": payload.get("physical_action"),
        "coordination_mode": payload.get("coordination_mode"),
    }
    if (isinstance(own, dict) and fields["physical_action"]
            and fields["hazard_level"] != "UNKNOWN" and fields["coordination_mode"] is not None):
        return str(own.get("intent_reasoning") or "").strip(), fields


def pair(batch, states, calls):
    people, metadata = residents(states)
    pool = {"action": {}, "cognition": {}}
    previous = -1
    with calls.open("rb") as stream:
        for line in stream:
            record = json.loads(line)
            stage = record.get("stage")
            if stage not in pool:
                continue
            prompt, step = record["prompt"], int(record["step"])
            persona = prompt.partition("[PERSONA]")[2].partition("[CORE ")[0].strip()
            if persona not in people:
                raise ValueError("Unmatched persona")
            key = people[persona], step
            if step < previous:
                if step != 0 or stage != "cognition":
                    raise ValueError("Invalid execution restart")
                pool = {"action": {}, "cognition": {}}
            previous = step
            if key in pool[stage]:
                raise ValueError("Repeated resident, step and stage within one execution")
            if stage == "cognition":
                clock = re.search(r"Time:\s+(\d\d):(\d\d)", prompt.partition("[ENVIRONMENT OBSERVATION]")[2])
                if not clock or 60 * int(clock[1]) + int(clock[2]) != 405 + step * 15:
                    raise ValueError("Decision time disagrees with step")
            response = context.parse_json_response(record.get("response"))
            parse = cognition if stage == "cognition" else action
            pool[stage][key] = parse(prompt, response) if response is not None else None

    rows = []
    for (person, step), cog in pool["cognition"].items():
        act = pool["action"].get((person, step))
        if not cog or not act or not cog[0] or cog[0] != act[0]:
            continue
        if metadata[person]["archetype_id"] == "other":
            continue
        minute = 15 * (step + 1)
        rows.append({"source_run": batch, "agent_id": person, "step": step,
                     "minute": minute, "time_bin": context.time_bin(minute),
                     **metadata[person], **cog[1], **act[1]})
    context.enrich_elapsed_context(rows)
    return rows


def compare(rows, batches):
    def keyed(row):
        return row["source_run"], row["agent_id"], str(row["step"])

    with gzip.open(REFERENCE, "rt", encoding="utf-8-sig", newline="") as stream:
        expected = {keyed(r): r for r in csv.DictReader(stream) if r["source_run"] in batches}
    if {k[0] for k in expected} != batches or len(expected) != len(rows):
        raise ValueError("Batch coverage or row count differs from public transitions")
    for row in rows:
        target = expected.pop(keyed(row), None)
        if target is None:
            raise ValueError("Unmatched resident interval")
        for field in FIELDS:
            value = "" if row[field] is None else str(row[field])
            if value != target[field]:
                raise ValueError("Transition field differs: " + field)
    print("All linked fields agree with the released intervals.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=3, action="append", required=True,
                        metavar=("BATCH", "STATES", "CALLS"), help="Repeat for each independent batch")
    parser.add_argument("--check", action="store_true", help="Compare selected batches with the release")
    parser.add_argument("--output", type=Path, help="New .csv.gz file for linked intervals")
    args = parser.parse_args()
    if not args.check and not args.output:
        parser.error("select --check or provide --output")
    if args.output and not args.output.name.endswith(".csv.gz"):
        parser.error("--output must end with .csv.gz")
    batches = {batch for batch, _, _ in args.run}
    if len(batches) != len(args.run):
        parser.error("batch keys must be unique")
    rows = []
    for batch, states, calls in args.run:
        current = pair(batch, Path(states), Path(calls))
        print(batch, len(current), "paired intervals", flush=True)
        rows.extend(current)
    if args.check:
        compare(rows, batches)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(args.output, "xt", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
