"""Shared v5 data access, paired comparisons and category errors."""
from pathlib import Path as P
import json
import numpy as np
import pandas as pd

ROOT = P(__file__).resolve().parent.parent
R, O = ROOT / "data", ROOT / "figures"
C, S, W = R / "main", R / "series", R / "derived"
D, B = C / "runs/pdat_20260721", S / "tables"


def js(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def df(path):
    return pd.read_csv(path, encoding="utf-8-sig")


def tb(group, table="runs"):
    return df(B / group / (table + ".csv"))


ids = list(df(S / "seeds.csv").seed)
arms = ["Rule", "P", "PD", "PDA", "PDAT"]
SCENARIOS = {
    "replay": ["pd", "pda", "pdat"],
    "controls": ["full_pdat", "no_action_history", "action_marginal_duration"],
    "interventions": [
        "base", "warning_issue_early30", "warning_issue_late30", "staged_east_first",
        "block_early30", "block_late30", "pickup_fast", "pickup_slow",
        "class6_blockage_prevented", "main_roads_capacity_plus_10",
        "main_roads_capacity_plus_20", "main_roads_capacity_plus_30",
        "main_roads_capacity_plus_50"
    ],
    "literature": [
        "rule", "pdat", "pishahang2025_wise_epif_poisson", "agentsoz2023_castlemaine",
        "grajdura2022", "iabwem2022_zero", "iabwem2022_rayleigh", "beloglazov2016_dynamic",
        "beloglazov2016_static_basin", "beloglazov2016_static_montrose",
        "beloglazov2016_static_tremont", "roxborough2023_gate_observed",
        "roxborough2023_self_reported"
    ],
    "counting": ["rule", "pda", "pdat", "interval_pda", "interval_pdat"],
    "interrupt": ["rule", "pda", "pdat", "INT"],
}


def separate(t, group=None):
    """Always align rows by pairing identifier. The replay shares one PD roster."""
    order = arms if group is None else SCENARIOS[group]
    values = {name: block.set_index("seed") for name, block in t.groupby("arm", sort=False)}
    if set(values) != set(order) or t.arm.isna().any():
        raise ValueError(f"Unexpected configurations in {group or 'main'}")
    ordered = {}
    for name in order:
        block = values[name]
        keys = [20260721] if (group, name) == ("replay", "pd") else ids
        if not block.index.is_unique or set(block.index) != set(keys):
            raise ValueError(f"Pairing identifiers differ for {group or 'main'} / {name}")
        ordered[name] = block.loc[keys]
    return ordered


main = df(C / "evidence/runs.csv")
M = separate(main)
rep, ctl, intv, lit, cnt, urg = (separate(tb(name), name) for name in SCENARIOS)


def hm(minutes):
    return "%02d:%02d" % divmod(int(minutes) + 390, 60)


def ci(x):
    """Descriptive two-sided Student t interval across the 50 identifiers."""
    x = np.asarray(x)
    if x.size != 50 or not np.isfinite(x).all():
        raise ValueError("The 49-df interval requires all 50 paired values")
    mean = x.mean()
    half_width = x.std(ddof=1) * 2.00957523449 / np.sqrt(len(x))
    return mean, mean - half_width, mean + half_width


cols = [
    "intersection_nonblock_mae", "segment_nonblock_mae", "corridor_nonblock_mae",
    "calibration_road_nonblock_mae", "holdout_road_nonblock_mae"
]
weight_map = js(C / "evidence/weights.json")
weights = np.array([weight_map[c] for c in cols])
if set(cols) != set(weight_map) or not np.isclose(weights.sum(), 1):
    raise ValueError("Incomplete or inconsistent scoring weights")


def rat(left, right):
    if len(right) != 1 and not left.index.equals(right.index):
        raise ValueError("Unpaired error ratios")
    return (left[cols].to_numpy() / right[cols].to_numpy() * weights).sum(axis=1)


ts = df(C / "evidence/time_runs.csv")
observations = df(C / "evidence/observations.csv")
# Each character is keyed to a row of observations.csv in its distributed order.
# Select the views by name and road. The last two overlap the first.
intersection = observations.view.eq("intersection").to_numpy()
diagnostic = observations.road.isin(["Bille Rd", "Neal Rd", "Skyway"]).to_numpy()
masks = {
    cols[0]: intersection,
    cols[1]: observations.view.eq("segment").to_numpy(),
    cols[2]: observations.view.eq("corridor").to_numpy(),
    cols[3]: intersection & ~diagnostic,
    cols[4]: intersection & diagnostic,
}
obs = observations.loc[intersection].reset_index(drop=True)
grades = pd.read_csv(C / "evidence/grades.csv", dtype={"updated": str})
if not grades.updated.str.len().eq(len(observations)).all():
    raise ValueError("Every encoded grade string must align with the full observation file")
all_predictions = {
    name: np.array([[int(x) for x in row] for row in block.updated], dtype=np.int16)
    for name, block in separate(grades).items()
}
pred = {name: values[:, intersection] for name, values in all_predictions.items()}
truth = obs.grade.to_numpy()
err = {name: abs(values - truth) for name, values in pred.items()}
# Take the smaller code in a tie, including the two tied cells in Figure 5.
frequency = np.array([(pred["PDAT"] == k).sum(axis=0) for k in range(1, 6)])
modal = 1 + frequency.argmax(axis=0)
cm = np.histogram2d(truth, modal, bins=np.arange(.5, 6))[0].astype(int)


def diag(sel):
    rule, pdat = [err[a][:, sel].mean() for a in ["Rule", "PDAT"]]
    baseline = abs(truth[sel] - 4).mean()
    n = sel.sum()
    return [n, rule, pdat, baseline, 100*(1-pdat/rule), (pdat-baseline)*n, (rule-pdat)*n]


win = [diag(mask) for mask in (obs.minute >= 0, obs.minute < 105, obs.minute >= 105, obs.minute.between(120, 360))]
balance = [diag(truth == code) for code in range(1, 6)]
roadlist = sorted(obs.road.unique())
road = df(D / "road/road_step_summary.csv")
beh = df(D / "behavior/step_summary.csv")
t0 = ts[(ts.seed == 20260721) & (ts.arm == "PDAT")].sort_values("minute")
