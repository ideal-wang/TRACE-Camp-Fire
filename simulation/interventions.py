"""Redistribute requested releases and modify closure timing for the published scenarios."""
from __future__ import annotations

from pathlib import Path
import json, csv, re
from datetime import datetime, timedelta

def apply_regional_delays(output, area_delays):
    directory = output / "destination"
    source = directory / "vehicle_departures_with_destinations.csv"
    target = directory / "vehicle_departures_staged.csv"
    with (output / "behavior/household_decision_timeseries.csv").open(encoding="utf-8-sig", newline="") as f:
        areas = {r["household_id"]: r["semantic_area_id"] for r in csv.DictReader(f)}
    with source.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    audit = ["counterfactual_natural_departure_time", "counterfactual_release_delay_min", "counterfactual_release_area"]
    for row in rows:
        area = areas.get(row["household_id"], "")
        delay = area_delays.get(area, 0)
        natural = row["time"]
        if natural and delay:
            row["time"] = (datetime.fromisoformat(natural) + timedelta(minutes=delay)).isoformat(sep=" ")
        row.update(dict(zip(audit, (natural, delay, area))))
    rows.sort(key=lambda row: (row["time"], row["vehicle_id"]))
    with target.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields + audit)
        w.writeheader()
        w.writerows(rows)
    return target


_CLOCK_KEY = re.compile(r"(?:[01]?\d|2[0-3]):[0-5]\d")


def _time_values(properties):
    values = {}
    for key, value in properties.items():
        if _CLOCK_KEY.fullmatch(key) and value not in ("", None):
            hour, minute = map(int, key.split(":"))
            t = 60 * hour + minute
            if t in values and values[t] != value:
                raise ValueError(f"Conflicting closure fields at {key}")
            values[t] = value
    return values


def _events(features):
    return sorted((p["intersection_id"], t, int(float(v)))
                  for f in features for p in [f["properties"]]
                  for t, v in _time_values(p).items() if int(float(v)) >= 6)


def shifted_closures(original, target, spec):
    """Change routing only. Validation uses the original intersection observations."""
    geo = json.loads(Path(original).read_text(encoding="utf-8-sig"))
    baseline = _events(geo["features"])
    delta = spec.get("block_shift_min", 0)
    removed = spec.get("removed_nist_category")
    if len(baseline) != 92 or (delta not in (-30, 30) if removed is None else delta != 0):
        raise ValueError("Unexpected Camp Fire closure data or intervention")
    expected = [(i, t + delta, v) for i, t, v in baseline if v != removed]
    if any(not 405 <= t <= 870 or t % 15 for _, t, _ in expected):
        raise ValueError("Closure outside the 06:45–14:30 road grid")
    for feature in geo["features"]:
        props = feature["properties"]
        values = {t + delta: str(spec["replacement_category"]) if int(float(v)) == removed else v
                  for t, v in _time_values(props).items() if not delta or 405 <= t + delta <= 870}
        for key in list(props):
            if _CLOCK_KEY.fullmatch(key):
                del props[key]
        for t in sorted(set(range(390, 871, 15)) | values.keys()):
            props[f"{t // 60}:{t % 60:02d}"] = values.get(t, "")
        props["status_at_11_00"] = values.get(660, "")
        props["nonempty_time_count"] = str(len(values))
    if _events(geo["features"]) != expected:
        raise ValueError("Shifted routing events disagree with the prescribed intervention")
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(json.dumps(geo, ensure_ascii=False) + "\n", encoding="utf-8")
    return target
