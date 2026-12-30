"""Reproduce key comparisons and the historical intersection threshold search."""
from pathlib import Path
import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parents[1] / "data"
DEST = DATA / "derived"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def calibration():
    # Only observed codes 1–5 enter the objective. Preserve simulated closures in
    # the historical trial. The sensitivity script uses the later count-only rule.
    raw = pd.read_csv(DATA / "calibration/intersection_comparison_cells.csv")
    best = pd.read_csv(DATA / "calibration/best_intersection_comparison_cells.csv")
    keys = ["time", "intersection_id", "real_category"]
    keep = raw.real_category < 6
    rows = raw.loc[keep].reset_index(drop=True)
    truth = rows.real_category.to_numpy(dtype=int)
    fixed = ((rows.sim_closed_segments > 0) | (rows.sim_functional_blocked_segments > 0)).to_numpy()
    x = rows.sim_sum_vehicle_count.to_numpy()
    original = rows.sim_category.to_numpy(dtype=int)
    check(len(raw) == 818 and len(rows) == 726 and fixed.sum() == 61, "Calibration population")
    check(np.array_equal(rows[keys].values, best[best.real_category < 6][keys].values), "Calibration keys")
    grading = pd.read_csv(DEST / "grading.csv")
    first = grading[(grading.arm == "Rule") & (grading.seed == 20260721)]
    check(sorted(map(tuple, first[keys].values)) == sorted(map(tuple, rows[keys].values)), "Different observations")
    fitted = np.searchsorted([1, 2, 3, 233], x, side="right") + 1
    pred = np.where(fixed, original, fitted)
    check(np.array_equal(pred, best.loc[best.real_category < 6, "sim_category"].to_numpy()), "Historical predictions")
    # Raising a predicted class from i to i+1 changes the L1 loss by a
    # known amount. Sum these increments over cells that cross each threshold.
    base = int(np.abs(np.where(fixed, original, 1) - truth).sum())
    costs = {}
    for i, limit in enumerate((10, 30, 90, 240), 1):
        loss_change = np.abs((i+1)-truth) - np.abs(i-truth)
        costs[i] = np.array([loss_change[(x >= j) & ~fixed].sum() for j in range(limit+1)])
    minimum = float("inf")
    winners = []
    tested = 0
    c = np.arange(1, 91)[:, None]
    d = np.arange(1, 241)[None, :]
    tail = costs[3][c] + costs[4][d]
    for a in range(1, 11):
        for b in range(a+1, 31):
            valid = (b < c) & (c < d)
            tested += int(valid.sum())
            grid = base + costs[1][a] + costs[2][b] + tail
            score = int(grid[valid].min())
            if score < minimum:
                winners = []
                minimum = score
            if score == minimum:
                winners.extend((a, b, int(i)+1, int(j)+1) for i, j in np.argwhere(valid & (grid == score)))
    check(minimum == np.abs(pred-truth).sum() == 849, "Calibration loss")
    check(winners == [(1, 2, 3, k) for k in range(233, 241)], "Unexpected minimizers")
    output = pd.DataFrame(winners, columns=["cat2_min","cat3_min","cat4_min","cat5_min"])
    output["nonclosure_cells"] = len(rows)
    output["fixed_simulated_closure_cells"] = int(fixed.sum())
    output["absolute_error_sum"] = minimum
    output["mae"] = minimum / len(rows)
    output["search_size"] = tested
    output.to_csv(DEST / "S7_calibration.csv", index=False)
    print(f"Earlier Rule: {tested:,} threshold sets, {len(winners)} tied minima, MAE {minimum/len(rows):.6f}.")


def main():
    calibration()
    def group(frame):
        check(not frame.duplicated(["arm", "seed"]).any(), "Duplicate pairing keys")
        return {k: d.set_index("seed").sort_index() for k, d in frame.groupby("arm")}
    def batch(name):
        return group(pd.read_csv(DATA / "series/tables" / name / "runs.csv"))
    study = group(pd.read_csv(DATA / "main/evidence/runs.csv"))
    controls = batch("controls")
    interruption = batch("interrupt")
    intervention = batch("interventions")
    out = []
    def compare(section, field, treatment, baseline, left, right, unit, target):
        a, b = left[treatment][field], right[baseline][field]
        check(a.index.equals(b.index) and len(a) == 50 and not (a-b).isna().any(), "Pairing")
        value = 100*(a.mean()/b.mean()-1) if unit == "%" else (a-b).mean()
        check(abs(value-target) < .0051, f"Unexpected result for {section}, {field}: {value}")
        out.append([section,field,treatment,baseline,a.mean(),b.mean(),value,unit,int((a<b).sum()),int((a==b).sum()),int((a>b).sum())])
    compare("5.2","mae","PDAT","Rule",study,study,"%",-12.20)
    compare("5.3.1","peak","PDAT","PDA",study,study,"%",-22.60)
    compare("5.3.1","trips","PDAT","PDA",study,study,"%",-.10)
    compare("5.3.1","T50","PDAT","PDA",study,study,"minutes",16.80)
    compare("S8a","peak","action_marginal_duration","full_pdat",controls,controls,"%",13.27)
    compare("S8c","peak","INT","pda",interruption,interruption,"%",9.64)
    compare("5.4.1","exit_pct","warning_issue_early30","base",intervention,intervention,"pp",1.75)
    df = pd.DataFrame(out, columns=["section","metric","treatment","reference","treatment_mean","reference_mean","change","unit","lower","tied","higher"])
    df.to_csv(DEST / "key_findings.csv", index=False, float_format="%.8f")
    print(df[["section","metric","change","unit","lower","tied","higher"]].round(4).to_string(index=False))


if __name__ == "__main__":
    main()
