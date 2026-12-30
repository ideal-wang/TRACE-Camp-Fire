"""S3. Substitute release times on the PD roster and check all paired schedules."""
from pathlib import Path
import csv

ROOT = Path(__file__).resolve().parents[1]
PD_SEED = 20260721
SIZE = 15488


def identity(row):
    if row["vehicle_id"].startswith("official_pickup_"):
        return "official", row["household_id"]
    return "private", row["vehicle_id"]


def rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as data:
        return list(csv.DictReader(data))


def export_schedule(pd_path, donor_path, target):
    """Retain pickup assignments and all other fields for external road simulation."""
    base = rows(pd_path)
    donor = rows(donor_path)
    times = {identity(r):r["time"] for r in donor}
    if len(times) != len(donor) or len(base) != SIZE or len({identity(r) for r in base}) != SIZE:
        raise ValueError("Invalid donor or PD vehicle IDs")
    for trip in base:
        trip["time"] = times.get(identity(trip), trip["time"])
    base.sort(key=lambda r: (r["time"], r["vehicle_id"]))
    with Path(target).open("x", encoding="utf-8-sig", newline="") as dst:
        writer = csv.DictWriter(dst, fieldnames=list(base[0]))
        writer.writeheader()
        writer.writerows(base)


def substitute(base, request, official, slots, times):
    """The public inputs use integer roster slots. Unmatched donor trips have slot -1."""
    keep = slots >= 0
    pos = slots[keep]
    if len(set(pos)) != len(pos) or (pos >= len(base)).any() or len(base) != SIZE:
        raise ValueError("Invalid matching")
    current = base.copy()
    current[pos] = times[keep]
    counts = dict(trips=len(base), donor_trips=len(slots), matched_trips=len(pos),
                  unmatched_trips=len(base)-len(pos), changed_times=int((current != base).sum()),
                  earlier=int((current < base).sum()), later=int((current > base).sum()),
                  matched_official_trips=int(official[pos].sum()),
                  release_before_request=int(((request >= 0) & (current < request)).sum()))
    return current, counts


def verify():
    import numpy as np
    source = ROOT / "data/series/tables/replay"
    truth = {(r["arm"], int(r["seed"])): r for r in rows(source / "matching.csv")}
    runs = {(r["arm"], int(r["seed"])): r for r in rows(source / "runs.csv")}
    if set(runs) != set(truth) | {("pd", PD_SEED)} or len(truth) != 100:
        raise ValueError("Expected a single original plus 100 schedule substitutions")
    with np.load(ROOT / "data/replay/schedules.npz", allow_pickle=False) as d:
        base, req, official = d["pd"], d["request"], d["official"]
        if sum(req >= 0) != 716 or sum(official) != 84 or (base < req).any():
            raise ValueError("Invalid reference pickup schedule")
        slot, minute, offset = d["donor_slot"], d["donor_minute"], d["offsets"]
        seen = set()
        for i, (arm, seed) in enumerate(zip(d["arm"], d["seed"], strict=True)):
            key = str(arm), int(seed)
            seen.add(key)
            ix = slice(offset[i], offset[i+1])
            _, stats = substitute(base, req, official, slot[ix], minute[ix])
            for k,v in stats.items():
                if any(v != int(table[key][k]) for table in [truth, runs]):
                    raise ValueError(f"Schedule mismatch {key} {k}")
        if seen != set(truth):
            raise ValueError("Missing or extra schedules")
    print("S3 verified 100 schedules on 15,488 trips and 716 fixed helper assignments.")


if __name__ == "__main__":
    verify()

