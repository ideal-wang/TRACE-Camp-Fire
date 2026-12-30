"""Inspect, verify or execute the supplementary designs for TRACE v5."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments import literature, replay
from simulation import run as engine

DATA = ROOT / "data"
POLICY = ROOT / "policies"
RUNTIME = POLICY / "runtime"
INTERVENTIONS = engine._load(ROOT / "experiments/interventions.json")
ARMS = {
    "controls": ("full_pdat", "no_action_history", "action_marginal_duration"),
    "counting": ("interval_pda", "interval_pdat"),
    "interrupt": ("INT",),
    "interventions": ("base", *INTERVENTIONS),
    "replay": ("pd", "pda", "pdat"),
    "literature": tuple(literature.BASELINE_SPECS),
}
REFERENCES = {
    "counting": ("rule", "pda", "pdat"),
    "interrupt": ("rule", "pda", "pdat"),
    "literature": ("rule", "pdat"),
}
SEEDS = tuple(int(r["seed"]) for r in replay.rows(DATA / "series/seeds.csv"))


def identifiers(group, arm):
    return (replay.PD_SEED,) if (group, arm) == ("replay", "pd") else SEEDS


def case(group, arm, seed):
    if arm not in ARMS[group] or seed not in identifiers(group, arm):
        raise ValueError("Choose an arm and seed in the paired design. Use --list.")
    profile = RUNTIME / "pdat.json"
    destination = RUNTIME / "destination_compiled.json"
    stages = engine.STAGE_ORDER
    if group == "literature":
        profile = literature.INPUTS / "published_schedule_rule_profile.json"
        destination = literature.INPUTS / "nearest_exit_destination_profile.json"
        stages = stages[1:]
    elif group == "counting":
        profile = POLICY / "interval" / (arm.removeprefix("interval_") + ".json")
    elif group == "interrupt" or (group == "controls" and arm != "full_pdat"):
        profile = POLICY / "controls" / (arm + ".json")
    elif group == "replay":
        profile = RUNTIME / "p.json"
        stages = stages[4:]
    elif group == "interventions":
        stages = stages[:5]
    params = dict(seed=replay.PD_SEED if group == "replay" else seed,
                  destination=destination, official_id_mode="household" if group == "controls" else "sequential",
                  end_building_noon=group == "replay", spec=INTERVENTIONS.get(arm, {}),
                  no_official_pickup=group == "literature" and arm != "agentsoz2023_castlemaine")
    engine._profile(profile, params["seed"])
    engine._load(destination)
    return profile, params, stages


def preview(group, arm, seed):
    profile, params, selected = case(group, arm, seed)
    out = Path("preview")
    commands = engine.configure(environment=out/"environment", initial=out/"state",
                                out=out, profile=profile, dry_run=True, **params)
    actual = [s for s in commands if s.stage in selected]
    if tuple(s.stage for s in actual) != selected or any(not Path(s.command[1]).is_file() for s in actual):
        raise ValueError(f"Incomplete case {group}/{arm}")
    plan = dict(group=group, arm=arm, seed=seed, stages=list(selected), spec=params["spec"],
                building_end="12:00" if group=="replay" else "13:05")
    if group == "replay":
        plan.update(pd_seed=replay.PD_SEED, fixed_trips=replay.SIZE)
        if arm != "pd":
            plan["stages"].insert(0, "substitute_times")
    else:
        plan.update(destination=params["destination"].relative_to(ROOT).as_posix(),
                    official_id_mode=params["official_id_mode"], pickup=not params["no_official_pickup"])
        if group == "literature":
            plan["stages"].insert(0, "literature_behavior")
        else:
            plan["behavior"] = profile.relative_to(ROOT).as_posix()
    if group == "interventions" and arm == "base":
        plan["reference"] = "main/pdat"
    return plan


def verify():
    if len(set(SEEDS)) != len(SEEDS) or len(SEEDS) != 50 or SEEDS[0] != replay.PD_SEED:
        raise ValueError("The paired seed list is incomplete")
    main = replay.rows(DATA / "main/evidence/runs.csv")
    keys = {(r["arm"].lower(), int(r["seed"])): r for r in main}
    if len(main) != 250 or set(keys) != {(a,s) for a in engine.POLICIES for s in SEEDS}:
        raise ValueError("Unexpected main design")
    totals = {"main":len(main)}
    for group, arms in ARMS.items():
        for arm in arms:
            preview(group, arm, SEEDS[0])
        rows = replay.rows(DATA / "series/tables" / group / "runs.csv")
        expected = {(a,s) for a in arms for s in identifiers(group,a)}
        totals[group] = len(expected)
        expected.update((a,s) for a in REFERENCES.get(group, ()) for s in SEEDS)
        if len(rows) != len(expected) or {(r["arm"],int(r["seed"])) for r in rows} != expected:
            raise ValueError(f"Missing or duplicate rows in {group}")
        for r in rows:
            arm, seed = r["arm"], int(r["seed"])
            reference = ("pdat" if group == "interventions" and arm == "base"
                         else arm if arm in REFERENCES.get(group,()) else None)
            source = "main_" + reference if reference else "series"
            if r["source"] != source or r["group"] != group:
                raise ValueError(f"Source mismatch in {group}/{arm}/{seed}")
            if reference:
                baseline = keys[reference,seed]
                for field in ("peak", "trips", "exits", "T50", "exit_pct"):
                    if abs(float(r[field])-float(baseline[field])) > 1e-8:
                        raise ValueError(f"Reused reference mismatch {group}/{arm}/{seed}/{field}")
    if sum(totals.values()) != 1851:
        raise ValueError(totals)
    print("Verified 1,851 design entries including 50 shared intervention baselines.", totals)


def execute(args):
    g, a, s = args.group, args.arm, args.seed
    plan = preview(g, a, s)
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return
    if not args.inputs or not args.output:
        raise ValueError("Use --dry-run for a preview or provide --inputs and a new --output.")
    out = args.output.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("Choose an empty case directory")
    if g == "replay":
        if not args.pd_trips or not args.pd_trips.is_file() or len(replay.rows(args.pd_trips)) != replay.SIZE:
            raise ValueError("Provide 15,488 expanded PD trips from seed 20260721 via --pd-trips.")
        if a != "pd" and not (args.donor_trips and args.donor_trips.is_file()):
            raise ValueError("Provide matching expanded donor trips via --donor-trips.")
        if a == "pd" and args.donor_trips:
            raise ValueError("The original PD run has no donor.")
    elif args.pd_trips or args.donor_trips:
        raise ValueError("Trip files apply only to S3 replay")
    profile, params, selected = case(g, a, s)
    env, state = engine.prepare_inputs(args.inputs, out)
    profile = engine.prepare_profile(profile, params["seed"], out / "inputs/behavior.json")
    cmd = engine.configure(environment=env, initial=state, out=out, profile=profile, **params)
    engine._save(out / "inputs/case.json", plan)
    departures = None
    if g == "literature":
        literature.build_published_behavior_output(a, state, out / "behavior", s)
    if g == "replay":
        departures = args.pd_trips
        if a != "pd":
            departures = out / "inputs/fixed_departures.csv"
            replay.export_schedule(args.pd_trips, args.donor_trips, departures)
    engine.run_stages(cmd, out=out, departures=departures, selected=selected, spec=params["spec"])
    if g == "interventions" and a in ("base","pickup_fast","pickup_slow"):
        from experiments.assistance import outcomes
        engine._save(out / "assistance.json", outcomes(out, s, a))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list", action="store_true")
    modes.add_argument("--verify", action="store_true")
    modes.add_argument("--dry-run", action="store_true")
    parser.add_argument("--group", choices=ARMS)
    parser.add_argument("--arm")
    parser.add_argument("--seed", type=int)
    for option in ("inputs","output","pd-trips","donor-trips"):
        parser.add_argument("--"+option, type=Path)
    args = parser.parse_args()
    if args.list:
        print(json.dumps(ARMS, indent=2))
    elif args.verify:
        verify()
    else:
        if not args.group or not args.arm or not args.seed:
            parser.error("Choose --list, --verify or specify --group, --arm and --seed.")
        try:
            execute(args)
        except (ValueError, FileNotFoundError) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()

