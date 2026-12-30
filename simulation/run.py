"""Run one of the five paired TRACE v5 Camp Fire policies."""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from .engine.population.pipeline import STAGE_ORDER, build_stage_commands
    from .inputs import prepare_inputs
    from .interventions import apply_regional_delays, shifted_closures
else:
    from engine.population.pipeline import STAGE_ORDER, build_stage_commands
    from inputs import prepare_inputs
    from interventions import apply_regional_delays, shifted_closures

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
POLICIES = {
    "rule": ("rule", "destination_rule"),
    "p": ("p", "destination_rule"),
    "pd": ("p", "destination_compiled"),
    "pda": ("pda", "destination_compiled"),
    "pdat": ("pdat", "destination_compiled"),
}


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _profile(source, seed):
    source = Path(source).resolve(strict=True)
    profile = _load(source)
    seq = profile.get("global_defaults", {}).get("sequential_action_policy")
    if seq:
        seq["global_seed"] = seed
        for key in ("profile_path", "schema_path", "duration_profile_path"):
            if seq.get(key):
                seq[key] = str((source.parent / seq[key]).resolve(strict=True))
    return profile


def prepare_profile(source, seed, destination):
    """Bind action paths and the paired behavior seed in a private working copy."""
    destination = Path(destination).resolve()
    if destination == Path(source).resolve():
        raise ValueError("Use a separate destination for the seeded policy")
    _save(destination, _profile(source, seed))
    return destination


def configure(*, seed, environment, initial, out, profile, destination,
              official_id_mode="sequential", spec=None, end_building_noon=False,
              no_official_pickup=False, dry_run=False):
    """Build the v5 stage list, including explicit supplementary interventions."""
    spec = spec or {}
    environment, initial, out = (Path(p).resolve() for p in (environment, initial, out))
    case = _load(HERE / "camp_fire.json")
    road, pickup = case["road"], case["pickup"]
    road["demand_random_seed"] = seed
    road["demand_output_dir"] = str(out / "road/vehicle_demand")
    data = environment / "data"
    road["road_supply_timeline_path"] = str(data / "incidents/nist_road_supply_timeline.csv")
    road["local_safety_points_path"] = str(data / "incidents/nist_local_safety_points.json")
    case["outputs"] = {k: str(out / k) for k in STAGE_ORDER if k != "demand"}
    if official_id_mode not in ("household", "sequential"):
        raise ValueError("Invalid official vehicle identifier mode")
    pickup["official_id_mode"] = official_id_mode
    pickup["enable_official_pickup"] = not no_official_pickup
    if "official_response_delay_min" in spec:
        pickup["official_response_delay_min"] = spec["official_response_delay_min"]
    if "block_shift_min" in spec or "removed_nist_category" in spec:
        target = out / "inputs/closures.geojson"
        if not dry_run:
            shifted_closures(data / "nist_real_intersection_points.geojson", target, spec)
        road["nist_intersection_points_path"] = str(target)
    if "effective_lane_multiplier" in spec:
        road["road_lane_multipliers"] = dict.fromkeys(spec["roads"], spec["effective_lane_multiplier"])
    if not dry_run:
        _save(out / "inputs/clock.json", dict(mapping="native", landscape_end="12:00",
                                               building_end="12:00" if end_building_noon else "13:05"))
    return build_stage_commands(dict(scenario=case, environment_dir=environment,
                                     initial_state_dir=initial, evacuation_rule_profiles=Path(profile).resolve(),
                                     destination_choice_profiles=Path(destination).resolve()), sys.executable)


def run_stages(stages, *, out, spec=None, departures=None, selected=None):
    """Run the requested stages in dependency order. Fixed trips skip demand generation."""
    spec = spec or {}
    out = Path(out).resolve()
    selected = set(STAGE_ORDER if selected is None else selected)
    if selected.difference(STAGE_ORDER):
        raise ValueError(f"Unknown stages: {sorted(selected.difference(STAGE_ORDER))}")
    clock = _load(out / "inputs/clock.json")
    if clock["building_end"] == "12:00" and departures is None:
        raise ValueError("The noon building clock is only for fixed-trip replay")
    if departures is not None:
        departures = Path(departures).resolve(strict=True)
        selected.intersection_update(("road", "validation_corridor", "validation_segment",
                                      "validation_intersection"))
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", OMP_NUM_THREADS="1",
               OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", CAMPFIRE_FIRE_MAPPING_MODE="native",
               TRACE_BUILDING_END=clock["building_end"])
    for stage in stages:
        if stage.stage not in selected:
            continue
        cmd = list(stage.command)
        if stage.stage == "behavior" and "issue_shift_min" in spec:
            cmd[1:1] = [str(ROOT / "experiments/warning_clock.py"), str(spec["issue_shift_min"])]
        if stage.stage == "demand" and "area_release_delay_min" in spec:
            cmd[cmd.index("--departures") + 1] = str(apply_regional_delays(out, spec["area_release_delay_min"]))
        if stage.stage == "road" and departures is not None:
            cmd[cmd.index("--departures") + 1] = str(departures)
        print(f"Running {stage.stage}", flush=True)
        subprocess.run(cmd, cwd=HERE, env=env, check=True)
        if not stage.marker.is_file():
            raise RuntimeError(f"{stage.stage} did not produce {stage.marker.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=str.lower, choices=POLICIES, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--inputs", type=Path, help="External environment and population data")
    parser.add_argument("--output", type=Path, help="Empty working directory for one case")
    parser.add_argument("--dry-run", action="store_true", help="Check the public configuration without writing files")
    args = parser.parse_args()
    with (ROOT / "data/series/seeds.csv").open(encoding="utf-8-sig", newline="") as stream:
        seeds = [int(row["seed"]) for row in csv.DictReader(stream)]
    if len(set(seeds)) != 50 or len(seeds) != 50 or args.seed not in seeds:
        parser.error("Select one of the 50 paired seeds in data/series/seeds.csv.")
    runtime = ROOT / "policies/runtime"
    source, destination = [runtime / f"{key}.json" for key in POLICIES[args.policy]]
    out = (args.output or Path("preview")).expanduser().resolve()
    _profile(source, args.seed)
    _load(destination)
    profile = out / "inputs/behavior.json"
    if args.dry_run:
        environment, initial = out / "inputs/environment", out / "inputs/initial_state"
    else:
        if not args.inputs or not args.output:
            parser.error("External --inputs and a new --output are required. See simulation/README.md.")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            parser.error("Choose an empty --output for this case.")
        try:
            environment, initial = prepare_inputs(args.inputs, out)
        except (ValueError, OSError, KeyError) as exc:
            parser.error(str(exc))
        prepare_profile(source, args.seed, profile)
    stages = configure(seed=args.seed, environment=environment, initial=initial, out=out,
                       profile=profile, destination=destination, dry_run=args.dry_run)
    if tuple(s.stage for s in stages) != STAGE_ORDER or any(not Path(s.command[1]).is_file() for s in stages):
        raise RuntimeError("The v5 simulation stages are incomplete")
    plan = dict(policy=args.policy, seed=args.seed, behavior=source.name, destination=destination.name,
                mapping="native", landscape_end="12:00", building_end="13:05", occupancy_mode="transfer",
                demand_seed=args.seed, stages=list(STAGE_ORDER), dry_run=args.dry_run)
    print(json.dumps(plan, indent=2), flush=True)
    if not args.dry_run:
        _save(out / "inputs/case.json", plan)
        run_stages(stages, out=out)


if __name__ == "__main__":
    main()
