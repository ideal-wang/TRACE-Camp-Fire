"""Validate the native PDAT run and prepare the Figure 4 tables in memory."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parents[1]
TIMES = ("08:30", "09:30", "10:30")


def build(inputs):
    case = inputs / "archive" / "validated_case"
    meta = json.loads((case / 'run.json').read_text(encoding="utf-8-sig"))
    identity = (meta["policy"], meta["scenario"], meta["seed"], meta["fire_mapping"])
    if identity != ("pdat", "base", 20260721, "native"):
        raise ValueError("Figure 4 input mismatch: unexpected policy, scenario, seed or fire mapping")
    main = pd.read_csv(BASE / "data/main/evidence/time_runs.csv")
    main = main.loc[(main.arm=="PDAT") & (main.seed==meta["seed"]) & (main["mode"]=="native")].sort_values("minute")
    if main.minute.tolist() != list(range(0, 481, 15)):
        raise ValueError("Figure 4 input mismatch: invalid decision grid")
    decisions = main[["clock","released"]].rename(columns={"clock":"time","released":"released_households"}).reset_index(drop=True)
    home = pd.read_csv(inputs / "data/household_assignment.csv")
    dep = pd.read_csv(case / "behavior/vehicle_departures.csv",usecols=["household_id","origin_x","origin_y","time"])
    if not (len(home)==11161 and home.household_id.is_unique and dep.household_id.isin(home.household_id).all()):
        raise ValueError("Figure 4 input mismatch: household IDs or number of homes")
    dep["release_time"] = dep.time.str[11:16]
    if not dep.release_time.isin(decisions.time).all():
        raise ValueError("Figure 4 input mismatch: release times outside decision grid")
    joint = home.merge(dep,how="left",on="household_id",validate="one_to_one")
    used = joint[joint.release_time.notna()]
    if len(used) != 10388:
        raise ValueError("Figure 4 input mismatch: unexpected number of releases")
    for xy in ["x","y"]:
        np.testing.assert_allclose(used["home_"+xy],used["origin_"+xy],rtol=0,atol=0.00051)
    cumulative = joint.release_time.value_counts().reindex(decisions.time, fill_value=0).cumsum()
    np.testing.assert_array_equal(cumulative.to_numpy(), decisions.released_households.to_numpy())
    fields = ["time", "new_departures", "active_vehicles"]
    road = pd.read_csv(case / "road/road_step_summary.csv")[fields]
    road["time"] = road.time.str[11:16]
    if road.time.tolist() != decisions.time.tolist()[1:]:
        raise ValueError("Figure 4 input mismatch: road summary timestamps")
    series = road[["time","new_departures","active_vehicles"]].rename(columns={"new_departures":"entries","active_vehicles":"vehicles"}).merge(decisions,on="time",validate="one_to_one")
    np.testing.assert_array_equal(series.vehicles.to_numpy(), main.active.to_numpy()[1:])
    np.testing.assert_array_equal(series.entries.to_numpy(), main.first_entries.to_numpy()[1:])
    states = pd.read_csv(case / "road/road_state_by_step.csv", usecols=["time","edge_id","vehicle_count","vehicle_storage_capacity_count","vehicle_storage_ratio"])
    states["time"] = states.time.str[11:16]
    states[["u","v","key"]] = states.edge_id.str.split("|", expand=True, regex=False).astype("int64")
    directions = states.rename(columns={"vehicle_count":"vehicles","vehicle_storage_capacity_count":"storage","vehicle_storage_ratio":"ratio"})[["time","u","v","key","vehicles","storage","ratio"]]
    if directions.duplicated(["time", "u", "v", "key"]).any():
        raise ValueError("Figure 4 input mismatch: duplicate directed links")
    if directions.groupby("time").size().to_dict() != dict.fromkeys(road.time, 4013):
        raise ValueError("Figure 4 input mismatch: incomplete directed link records")
    if not ((directions.storage>0).all() and (directions.vehicles>=0).all()):
        raise ValueError("Figure 4 input mismatch: invalid link storage or counts")
    np.testing.assert_array_equal((directions.vehicles/directions.storage).round(4),directions.ratio)
    links = directions.loc[directions.time.isin(TIMES)].copy()
    links["u"],links["v"] = np.minimum(links.u,links.v),np.maximum(links.u,links.v)
    links = links.groupby(["time","u","v","key"],as_index=False).ratio.max().rename(columns={"ratio":"max_ratio"})
    if links.groupby("time").size().to_dict() != dict.fromkeys(TIMES, 2020):
        raise ValueError("Figure 4 input mismatch: incomplete map link records")

    print("Households, released, directional rows, map rows:", len(home), len(used), len(directions), len(links))
    print(series[series.time.isin(TIMES)].to_string(index=False))
    print(series.loc[[series.entries.idxmax(),series.vehicles.idxmax()]].to_string(index=False))
    return joint, series.set_index("time"), directions, links
