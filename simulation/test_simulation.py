"""Small checks for the public simulation code. Run python -m unittest simulation.test_simulation."""
import json
from pathlib import Path
import tempfile
import unittest

from .engine.population.expand_household_vehicle_demand import expand_departures
from .interventions import _events, shifted_closures
from .run import POLICIES, ROOT, STAGE_ORDER, configure, prepare_profile


class SimulationTest(unittest.TestCase):
    def test_paired_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            runtime = ROOT / "policies/runtime"
            for policy, (source, target) in POLICIES.items():
                with self.subTest(policy=policy):
                    seed = 20260722
                    profile = prepare_profile(runtime / f"{source}.json", seed, out / "profile.json")
                    seq = json.loads(profile.read_bytes())["global_defaults"].get("sequential_action_policy")
                    if policy in ("pda", "pdat"):
                        self.assertEqual(seq["global_seed"], seed)
                        self.assertEqual(seq.get("duration_mode") == "semi_markov", policy == "pdat")
                    stages = configure(seed=seed, environment=out / "environment", initial=out / "initial",
                                       out=out, profile=profile, destination=runtime / f"{target}.json")
                    self.assertEqual(tuple(s.stage for s in stages), STAGE_ORDER)
                    commands = {s.stage: s.command for s in stages}
                    demand = commands["demand"]
                    self.assertEqual(demand[demand.index("--random-seed") + 1], str(seed))
                    self.assertEqual(demand[demand.index("--occupancy-mode") + 1], "transfer")
                    if policy == "pd":
                        self.assertEqual(source, "p")
                        self.assertIn(str(runtime / "destination_compiled.json"), commands["destination"])

    def test_transfers_and_service_exclusion(self):
        households = [dict(household_id="h", num_vehicles=3)]
        persons = [dict(household_id="h", person_id=str(i), age=age) for i, age in enumerate([35, 16, 15])]
        trip = dict(household_id="h", driver_person_id="0", passenger_count=3, onboard_passenger_count=3)
        trips = [dict(trip, vehicle_id="h_veh01"), dict(trip, vehicle_id="official_pickup_1")]
        rows, summary = expand_departures(trips, households, persons, 1.0, 16, 20260721)
        self.assertEqual(summary["extra_departures"], 1)
        self.assertEqual(summary["official_service_vehicle_departures_not_expanded"], 1)
        for field in ("passenger_count", "onboard_passenger_count"):
            self.assertEqual(sum(r[field] for r in rows), 6)

    def test_closure_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            original, target = Path(tmp) / "source.json", Path(tmp) / "target.json"
            features = [{"properties": {"intersection_id": i, ("9:30" if i % 2 else "09:30"): "6"}}
                        for i in range(91)]
            features.append({"properties": {"intersection_id": 91, "14:00": "7"}})
            original.write_text(json.dumps({"features": features}), encoding="utf-8")
            for delta in (-30, 30):
                shifted_closures(original, target, {"block_shift_min": delta})
                events = _events(json.loads(target.read_bytes())["features"])
                self.assertEqual(events, [(i, t + delta, v) for i, t, v in _events(features)])
            shifted_closures(original, target, {"removed_nist_category": 6, "replacement_category": 1})
            self.assertEqual(_events(json.loads(target.read_bytes())["features"]), [(91, 840, 7)])

