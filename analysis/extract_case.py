"""Export one completed v5 main case in the format of data/main/evidence."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

EVIDENCE = Path(__file__).resolve().parents[1] / "data/main/evidence"
ARMS = {"rule": "Rule", "p": "P", "pd": "PD", "pda": "PDA", "pdat": "PDAT"}
VIEWS = {"intersection": "intersection_id", "segment": "segment_id", "corridor": "corridor"}
ROAD_GROUPS = {
    "calibration": {"Clark Rd", "Elliott Rd", "Foster Rd", "Pearson Rd", "Pentz Rd", "Wagstaff Rd"},
    "holdout": {"Bille Rd", "Neal Rd", "Skyway"},
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def minute(timestamp):
    return int(timestamp[11:13]) * 60 + int(timestamp[14:16]) - 390


def identity(case):
    plan = read(case / "inputs/case.json")
    check(plan["mapping"] == "native" and plan["building_end"] == "13:05"
          and plan["landscape_end"] == "12:00" and not plan["dry_run"],
          "Expected a main-series simulation plan")
    return ARMS[plan["policy"]], int(plan["seed"])


def cut_points(row):
    return tuple(int(row[f"cat{i}_min"]) for i in range(2, 6))


def grade(case):
    """Keep simulated closures, exclude observed closures, align to the public observation key."""
    predictions, metrics, common = {}, {}, {}
    by_road = defaultdict(list)
    for view, site in VIEWS.items():
        directory = case / f"validation_{view}"
        stem = "intersection" if view == "intersection" else "road"
        summary = read(directory / f"{stem}_validation_summary.json")
        if view == "intersection":
            check(cut_points(summary["best_threshold"]) == (1, 2, 3, 233), "Wrong intersection cuts")
        else:
            candidates = rows(directory / "threshold_candidate_metrics.csv")
            fixed = [float(r["nonblock_mae"]) for r in candidates if cut_points(r) == (1, 2, 3, 216)]
            check(len(fixed) == 1, f"Missing or repeated fixed threshold for {view}")
            common[f"common_{view}_mae"] = fixed[0]

        errors = []
        for r in rows(directory / f"{view}_comparison_cells.csv"):
            observed = int(r["real_category"])
            if observed >= 6:
                continue
            predicted = int(r["sim_category"])
            road = r.get("main_road") or r[site]
            key = view, minute(r["time"]), r[site], road, observed
            check(key not in predictions and 1 <= predicted <= 7, f"Invalid cell {key}")
            predictions[key] = predicted
            errors.append(abs(predicted - observed))
            if view == "intersection":
                by_road[road].append(errors[-1])
        value = float(summary["overall_metrics"]["nonblock_mae"])
        check(abs(value - mean(errors)) <= 0.0000500001, f"{view} summary disagrees with cells")
        metrics[f"{view}_nonblock_mae"] = value

    keys = [(r["view"], int(r["minute"]), r["site"], r["road"], int(r["grade"]))
            for r in rows(EVIDENCE / "observations.csv")]
    check(len(keys) == len(predictions) == 1674 and set(keys) == predictions.keys(),
          "Case cells differ from the v5 observations")
    codes = "".join(str(predictions[key]) for key in keys)
    # Preserve the validation stage's road-level rounding before pooling.
    roads = list(rows(case / "validation_intersection/metrics_by_main_road.csv"))
    check(set(by_road) == set.union(*ROAD_GROUPS.values()), "Unexpected intersection road names")
    for label, names in ROAD_GROUPS.items():
        selected = [r for r in roads if r["main_road"] in names]
        check(len(selected) == len(names) and {r["main_road"] for r in selected} == names,
              f"Missing or repeated road in {label}")
        total = 0
        for r in selected:
            errors = by_road[r["main_road"]]
            value = float(r["nonblock_mae"])
            check(len(errors) == int(r["nonblock_cells"]) and abs(value - mean(errors)) <= 0.0000500001,
                  f"Road summary disagrees with cells for {r['main_road']}")
            total += len(errors) * value
        metrics[f"{label}_road_nonblock_mae"] = total / sum(len(by_road[k]) for k in names)
    errors = [error for group in by_road.values() for error in group]
    metrics.update(mae=mean(errors), exact_pct=100 * errors.count(0) / len(errors),
                   within_one_pct=100 * sum(x <= 1 for x in errors) / len(errors))
    return metrics, common, codes


def time_series(case, arm, seed):
    behavior = list(rows(case / "behavior/step_summary.csv"))
    road = list(rows(case / "road/road_step_summary.csv"))
    check(len(behavior) == 33 and len(road) == 32, "Incomplete 06:30–14:30 clock")
    releases = {}
    for r in rows(case / "behavior/vehicle_departures.csv"):
        check(r["household_id"] not in releases, "Duplicate household release")
        releases[r["household_id"]] = minute(r["time"])
    demand = case / "road/vehicle_demand"
    details = read(demand / "demand_summary.json")
    check(int(details["random_seed"]) == seed, "Demand seed differs from simulation plan")
    check(details["occupancy_conservation_mode"] == "transfer_extra_driver_from_source_vehicle",
          "Expected a v5 main case with occupant transfer")
    vehicles, scheduled = set(), Counter()
    for r in rows(demand / "vehicle_departures_expanded.csv"):
        check(r["vehicle_id"] not in vehicles, "Duplicate vehicle")
        vehicles.add(r["vehicle_id"])
        scheduled[minute(r["time"])] += 1
    trips = len(vehicles)
    check(trips > 0, "No vehicle trips")
    series = []
    # The first road row records the end of the first 15-minute interval.
    for i, b in enumerate(behavior):
        t = 15 * i
        r = road[i - 1] if i else dict(active_vehicles=0, escaped_vehicles=0, new_departures=0,
                                        new_rerouted=0, blocked_waiting_vehicles=0, burning_buildings=0)
        check(minute(b["time"]) == t and (not i or r["time"] == b["time"]), "Clock mismatch")
        counts = json.loads(b["status_counts_json"])
        check(sum(counts.values()) == 11161, "Unexpected household count")
        exits = int(r["escaped_vehicles"])
        series.append(dict(
            arm=arm, mode="native", clock=b["time"][11:16], minute=t,
            aware=11161 - counts.get("UNAWARE", 0), preparing=counts.get("PREPARING", 0),
            released=int(b["cumulative_departures"]), scheduled=scheduled[t],
            active=int(r["active_vehicles"]), exits=exits, exit_pct=100 * exits / trips,
            first_entries=int(r["new_departures"]), reroutes=int(r["new_rerouted"]),
            blocked=int(r["blocked_waiting_vehicles"]), seed=seed,
            burning_buildings=int(r["burning_buildings"])))
    summary = read(case / "road/road_adapter_summary.json")
    check(len(releases) == series[-1]["released"], "Household release total differs")
    check(trips == int(summary["vehicles_loaded"]) and exits == int(summary["escaped_vehicle_count"]),
          "Trip or exit total differs from road summary")
    peak = max(series, key=lambda row: row["active"])
    metrics = dict(
        released=len(releases), median_release=median(releases.values()), mean_release=mean(releases.values()),
        aware_0900=series[10]["aware"], preparing_0900=series[10]["preparing"],
        released_0900=series[10]["released"], released_1000=series[14]["released"],
        released_1200=series[22]["released"], trips=trips,
        trips_due=sum(n for t, n in scheduled.items() if t <= 480),
        scheduled_0900=sum(n for t, n in scheduled.items() if t <= 150),
        max_scheduled=max(scheduled.values()), peak=peak["active"], peak_min=peak["minute"],
        exits=exits, exit_pct=100 * exits / trips,
        T50=next((r["minute"] for r in series if 2 * r["exits"] >= trips), None),
        remaining=trips - exits, reroutes=sum(r["reroutes"] for r in series),
        max_blocked=max(r["blocked"] for r in series), demand_seed=seed,
        occupancy_mode=details["occupancy_conservation_mode"])
    return metrics, series


def extract(case, output, rule_case=None):
    arm, seed = identity(case)
    values, common, codes = grade(case)
    measures, series = time_series(case, arm, seed)
    if rule_case:
        check(arm != "Rule" and identity(rule_case) == ("Rule", seed), "Use a same-seed Rule case")
        reference = grade(rule_case)[0]
    elif arm == "Rule":
        reference = values
    else:
        print(f"Normalizing to the published Rule components for seed {seed}.")
        paired = [r for r in rows(EVIDENCE / "runs.csv") if r["arm"] == "Rule" and int(r["seed"]) == seed]
        check(len(paired) == 1, "No unique paired Rule reference")
        reference = paired[0]
    weights = read(EVIDENCE / "weights.json")
    check(set(weights) == {k for k in values if k.endswith("_nonblock_mae")}
          and abs(sum(weights.values()) - 1) < 1e-12, "Invalid scoring weights")
    score = sum(w * values[k] / float(reference[k]) for k, w in weights.items())
    stats = dict(arm=arm, mode="native", seed=seed, **values, **measures, score=score, **common)
    output.mkdir(parents=True, exist_ok=True)
    check(not any(output.iterdir()), "Use an empty output directory")
    for name, records in [("runs", [stats]), ("grades", [dict(arm=arm, seed=seed, updated=codes)]),
                          ("time_runs", series)]:
        with (output / f"{name}.csv").open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)
    print(f"Exported {arm} seed {seed} to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path, help="Completed output of simulation/run.py")
    parser.add_argument("--output", required=True, type=Path, help="New or empty directory for three CSVs")
    parser.add_argument("--rule-case", type=Path, help="Same-seed Rule output for local normalization")
    args = parser.parse_args()
    extract(args.case, args.output, args.rule_case)
