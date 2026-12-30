from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

try:
    from .abm_state import MODEL_VERSION
    from .decision_model import decision_to_dict, step_household_decision
    from .perception_model import format_sim_time, parse_sim_time, perceive_household
    from .social_interaction_model import SOCIAL_MODEL_VERSION, build_social_observations
except ImportError:  # pragma: no cover - supports direct script execution.
    from abm_state import MODEL_VERSION
    from decision_model import decision_to_dict, step_household_decision
    from perception_model import format_sim_time, parse_sim_time, perceive_household
    from social_interaction_model import SOCIAL_MODEL_VERSION, build_social_observations


ENGINE_VERSION = "rule_behavior_engine_v5"
TERMINAL_OR_ROAD_STATUSES = {"DEPARTED", "ENROUTE", "ARRIVED", "ESCAPED", "STRANDED", "ROUTE_FAILED"}


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def deterministic_stratified_household_sample(
    households: list[dict[str, Any]],
    limit: int,
    seed: int,
) -> list[dict[str, Any]]:
    """Proportionally sample archetype-by-1 km spatial strata without file-order bias."""
    limit = max(0, min(int(limit), len(households)))
    if limit >= len(households):
        return list(households)
    if limit == 0:
        return []

    strata: dict[tuple[str, int, int], list[dict[str, Any]]] = defaultdict(list)
    for household in households:
        location = household.get("home_location") or {}
        lat = float(location.get("lat") or 0.0)
        lon = float(location.get("lon") or 0.0)
        key = (
            str(household.get("archetype_id") or "UNKNOWN"),
            int(math.floor(lat * 100.0)),
            int(math.floor(lon * 100.0)),
        )
        strata[key].append(household)

    allocations: dict[tuple[str, int, int], int] = {}
    remainders: list[tuple[float, str, tuple[str, int, int]]] = []
    for key, group in strata.items():
        exact = limit * len(group) / len(households)
        base = int(math.floor(exact))
        allocations[key] = base
        tie = hashlib.sha256(f"{seed}|{key}".encode("utf-8")).hexdigest()
        remainders.append((exact - base, tie, key))
    remaining = limit - sum(allocations.values())
    for _, _, key in sorted(remainders, key=lambda item: (-item[0], item[1]))[:remaining]:
        allocations[key] += 1

    selected_ids: set[str] = set()
    for key, group in strata.items():
        ranked = sorted(
            group,
            key=lambda household: hashlib.sha256(
                f"{seed}|{household.get('household_id')}".encode("utf-8")
            ).hexdigest(),
        )
        selected_ids.update(
            str(household.get("household_id")) for household in ranked[: allocations[key]]
        )
    return [
        household for household in households
        if str(household.get("household_id")) in selected_ids
    ]


def load_rule_globals(path: Path) -> dict[str, Any]:
    payload = load_json(path)
    if isinstance(payload, dict):
        rule_globals = dict(payload.get("global_defaults") or {})
        sequential = dict(rule_globals.get("sequential_action_policy") or {})
        policy_path_value = sequential.get("profile_path")
        if policy_path_value and str(sequential.get("mode") or "off").lower() in {"shadow", "active"}:
            policy_path = Path(str(policy_path_value))
            if not policy_path.is_absolute():
                policy_path = (path.parent / policy_path).resolve()
            runtime_policy = load_json(policy_path)
            for level in runtime_policy.get("levels") or []:
                fields = list(level.get("fields") or [])
                level["_runtime_index"] = {
                    "\u001f".join(str((cell.get("context") or {}).get(field, "unknown")) for field in fields): cell
                    for cell in level.get("cells") or []
                }
            sequential["profile_path"] = str(policy_path)
            sequential["runtime_policy"] = runtime_policy
            sequential["loaded_cell_count"] = sum(
                len(level.get("cells") or []) for level in runtime_policy.get("levels") or []
            )
            duration_path_value = sequential.get("duration_profile_path")
            if duration_path_value:
                duration_path = Path(str(duration_path_value))
                if not duration_path.is_absolute():
                    duration_path = (path.parent / duration_path).resolve()
                runtime_duration_policy = load_json(duration_path)
                for level in runtime_duration_policy.get("levels") or []:
                    fields = list(level.get("fields") or [])
                    level["_runtime_index"] = {
                        "\u001f".join(
                            str((cell.get("context") or {}).get(field, "unknown"))
                            for field in fields
                        ): cell
                        for cell in level.get("cells") or []
                    }
                sequential["duration_profile_path"] = str(duration_path)
                sequential["runtime_duration_policy"] = runtime_duration_policy
                sequential["loaded_duration_cell_count"] = sum(
                    len(level.get("cells") or [])
                    for level in runtime_duration_policy.get("levels") or []
                )
            rule_globals["sequential_action_policy"] = sequential
        return rule_globals
    return {}


def apply_behavior_overrides(rule_globals: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(rule_globals)
    for key, value in (overrides or {}).items():
        if value not in ("", None):
            merged[key] = value
    return merged


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in ("", None):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def apply_household_behavior_overrides(households: list[dict[str, Any]], overrides: dict[str, Any] | None) -> None:
    overrides = dict(overrides or {})
    delay_controls = {
        "general_alert_delay_min": (
            _as_float(overrides.get("general_alert_delay_scale"), 1.0),
            _as_float(overrides.get("general_alert_delay_offset_min"), 0.0),
        ),
        "order_alert_delay_min": (
            _as_float(overrides.get("order_alert_delay_scale"), 1.0),
            _as_float(overrides.get("order_alert_delay_offset_min"), 0.0),
        ),
    }
    for household in households:
        params = household.setdefault("behavior_params", {})
        for param_name, (scale, offset) in delay_controls.items():
            if scale == 1.0 and offset == 0.0:
                continue
            current = _as_float(params.get(param_name), 0.0)
            params[param_name] = max(0, int(round(current * scale + offset)))
        receptive_scale = _as_float(overrides.get("awareness_receptivity_scale"), 1.0)
        receptive_offset = _as_float(overrides.get("awareness_receptivity_offset_min"), 0.0)
        if receptive_scale != 1.0 or receptive_offset != 0.0:
            current = _as_float(params.get("empirical_awareness_time_min_from_0600"), 120.0)
            params["empirical_awareness_time_min_from_0600"] = round(
                max(0.0, current * receptive_scale + receptive_offset),
                3,
            )


def build_fire_runtime(
    environment_dir: Path,
    simulation_start_time: str,
    activation_time: str,
    time_step_minutes: int,
    fire_spread_data_dir: Path | None = None,
    building_burn_data_path: Path | None = None,
    building_location_data_path: Path | None = None,
):
    """Load the native environment prepared for this run."""

    environment_dir = environment_dir.resolve()
    environment_root = str(environment_dir)
    if environment_root not in sys.path:
        sys.path.insert(0, environment_root)

    try:
        fire_runtime_module = importlib.import_module("core.fire_runtime")
    except ModuleNotFoundError as exc:
        missing = exc.name or str(exc)
        raise RuntimeError(
            "The fire runtime could not be imported because "
            f"'{missing}' is not installed in this Python environment. "
            "Install the dependencies listed in requirements.txt for fire-aware runs."
        ) from exc

    data_dir = environment_dir / "data"
    settings = SimpleNamespace(
        fire_spread_data_dir=fire_spread_data_dir or (data_dir / "fire_spread_data"),
        building_burn_data_path=building_burn_data_path or (data_dir / "building_burn_data.csv"),
        building_location_data_path=building_location_data_path or (data_dir / "building_location_data.csv"),
        simulation_start_time=simulation_start_time,
        activation_time=activation_time,
        time_step_minutes=int(time_step_minutes),
        snapshot_pattern="ca_output_step_*.npz",
        fire_grid_key="grid_state",
        grid_value_mode="binary_accumulated",
        smc_time_step_seconds=300,
        lat_range=(39.65, 39.90),
        lon_range=(-121.70, -121.40),
        local_radius_cells=3,
        direction_search_radius_km=6.0,
        nearby_building_search_radius_km=0.5,
        approach_threshold_km=0.15,
        max_fire_perception_km=5.0,
    )
    return fire_runtime_module.build_fire_runtime(settings)


def should_query_fire_observation(household: dict[str, Any]) -> bool:
    status = str(household.get("status", "UNAWARE"))
    return status not in TERMINAL_OR_ROAD_STATUSES


def get_fire_observation_for_household(
    fire_runtime: Any | None,
    household: dict[str, Any],
    current_time: str,
) -> dict[str, Any] | None:
    if fire_runtime is None or not should_query_fire_observation(household):
        return None
    location = household.get("home_location") or {}
    lat = location.get("lat")
    lon = location.get("lon")
    if lat is None or lon is None:
        return None
    try:
        payload = fire_runtime.get_agent_observation_payload(
            agent_location={"lat": float(lat), "lon": float(lon)},
            home_building_id=household.get("home_building_id"),
        )
    except Exception as exc:
        return {
            "source": "fire_runtime_error",
            "time": current_time,
            "error": str(exc),
        }
    payload = dict(payload or {})
    payload.setdefault("source", "fire_runtime")
    return payload


def get_cached_fire_observation_for_household(
    fire_runtime: Any | None,
    household: dict[str, Any],
    current_time: str,
    cache: dict[tuple[str, float, float], dict[str, Any]],
    cache_precision: int,
) -> tuple[dict[str, Any] | None, bool]:
    if fire_runtime is None or not should_query_fire_observation(household):
        return None, False
    location = household.get("home_location") or {}
    lat = location.get("lat")
    lon = location.get("lon")
    if lat is None or lon is None:
        return None, False
    try:
        key = (current_time, round(float(lat), cache_precision), round(float(lon), cache_precision))
    except (TypeError, ValueError):
        return None, False
    if key in cache:
        return cache[key], False
    payload = get_fire_observation_for_household(fire_runtime, household, current_time)
    if payload is not None:
        cache[key] = payload
    return payload, payload is not None


class FastFireObservationProvider:
    """Fast household fire perception using the fire frames.

    This uses both fire grids and building records but avoids calling the
    per-agent sensor extractor for every household. Each simulation step
    builds spatial indices once, then household queries are cheap.
    """

    def __init__(self, fire_runtime: Any):
        self.fire_runtime = fire_runtime
        self.geometry = fire_runtime.geometry
        self.current_time: str | None = None
        self.current_frame = None
        self.lat_range = tuple(float(x) for x in fire_runtime.lat_range)
        self.lon_range = tuple(float(x) for x in fire_runtime.lon_range)
        self.ref_lat = (self.lat_range[0] + self.lat_range[1]) / 2.0
        self._np = None
        self._tree_cls = None
        self._active_tree = None
        self._burned_tree = None
        self._building_tree = None
        self._building_xy = None

    def _ensure_deps(self):
        if self._np is not None:
            return
        import numpy as np
        from scipy.spatial import cKDTree

        self._np = np
        self._tree_cls = cKDTree

    def set_time(self, current_time: str) -> None:
        self._ensure_deps()
        self.fire_runtime.env.set_time(parse_sim_time(current_time))
        self.current_time = current_time
        self.current_frame = self.fire_runtime.current_frame
        self._active_tree = None
        self._burned_tree = None
        self._building_tree = None
        self._building_xy = None

        frame = self.current_frame
        if frame is None:
            return
        grid = getattr(frame, "fire_grid", None)
        if grid is None:
            return

        np = self._np
        active = np.argwhere(grid == 1)
        burned = np.argwhere(grid == 2)
        if len(active) > 0:
            self._active_tree = self._tree_cls(self._cell_indices_to_xy(active, grid.shape))
        if len(burned) > 0:
            self._burned_tree = self._tree_cls(self._cell_indices_to_xy(burned, grid.shape))

        building_points = []
        for rec in getattr(frame, "building_fire", None) or []:
            if not isinstance(rec, dict):
                continue
            if not (bool(rec.get("on_fire")) or str(rec.get("state", "")).lower() in {"ignite", "fire"}):
                continue
            lat = rec.get("lat")
            lon = rec.get("lon")
            if lat is None or lon is None:
                continue
            try:
                building_points.append(self._local_xy(float(lon), float(lat)))
            except (TypeError, ValueError):
                continue
        if building_points:
            self._building_xy = np.asarray(building_points, dtype=float)
            self._building_tree = self._tree_cls(self._building_xy)

    def _coord_to_index(self, lat: float, lon: float, grid_shape: tuple[int, int]) -> tuple[int, int]:
        return self.geometry.index(lat, lon, grid_shape, clip=True)

    def _cell_indices_to_xy(self, cells, grid_shape: tuple[int, int]):
        np = self._np
        lats, lons = self.geometry.coordinates(cells[:, 0], cells[:, 1], grid_shape)
        x = lons * 111_320.0 * np.cos(np.radians(self.ref_lat))
        y = lats * 110_540.0
        return np.column_stack([x, y])

    def _local_xy(self, lon: float, lat: float):
        np = self._np
        return (
            lon * 111_320.0 * float(np.cos(np.radians(self.ref_lat))),
            lat * 110_540.0,
        )

    def _nearest_km(self, tree: Any, xy: tuple[float, float]) -> float:
        if tree is None:
            return 999.0
        dist_m, _ = tree.query([xy], k=1)
        return round(float(dist_m[0]) / 1000.0, 4)

    def observation_for_household(self, household: dict[str, Any]) -> dict[str, Any] | None:
        if not should_query_fire_observation(household):
            return None
        loc = household.get("home_location") or {}
        lat = loc.get("lat")
        lon = loc.get("lon")
        if lat is None or lon is None:
            return None
        try:
            lat_f = float(lat)
            lon_f = float(lon)
        except (TypeError, ValueError):
            return None

        frame = self.current_frame
        if frame is None or getattr(frame, "fire_grid", None) is None:
            return {
                "source": "fire_runtime_fast",
                "time": self.current_time,
                "fire_status": {"fire_active": False, "nearest_active_fire_km": 999.0, "nearest_burned_area_km": 999.0},
                "local_area_status": {"current_area_state": "safe_area", "adjacent_fire": False},
                "building_risk": {"nearby_burning_buildings": 0, "nearest_burning_building_km": None},
            }

        np = self._np
        grid = frame.fire_grid
        r, c = self._coord_to_index(lat_f, lon_f, grid.shape)
        radius = 3
        r0 = max(0, r - radius)
        r1 = min(grid.shape[0], r + radius + 1)
        c0 = max(0, c - radius)
        c1 = min(grid.shape[1], c + radius + 1)
        local = grid[r0:r1, c0:c1]
        total = int(local.size) if local.size else 1
        burning_count = int(np.sum(local == 1))
        burned_count = int(np.sum(local == 2))
        cell_state = int(grid[r, c])
        if not self.geometry.contains(lat_f, lon_f):
            burning_count = burned_count = 0
            cell_state = 0
        area_state = {0: "safe_area", 1: "actively_burning_area", 2: "burned_area"}.get(cell_state, "unknown_area")

        xy = self._local_xy(lon_f, lat_f)
        nearest_fire_km = self._nearest_km(self._active_tree, xy)
        nearest_burned_km = self._nearest_km(self._burned_tree, xy)

        nearest_building_km = None
        nearby_buildings = 0
        if self._building_tree is not None:
            dist_m, _ = self._building_tree.query([xy], k=1)
            nearest_building_km = round(float(dist_m[0]) / 1000.0, 4)
            nearby_buildings = len(self._building_tree.query_ball_point([xy], r=500.0)[0])

        fire_active = self._active_tree is not None
        return {
            "source": "fire_runtime_fast",
            "time": self.current_time,
            "fire_status": {
                "fire_active": fire_active,
                "nearest_active_fire_km": nearest_fire_km,
                "nearest_burned_area_km": nearest_burned_km,
                "active_fire_bearing": "UNKNOWN",
                "arrival_direction": "UNKNOWN",
                "spread_toward_direction": "UNKNOWN",
                "arrival_info_exposed": nearest_fire_km <= 2.0,
                "arrival_info_exposure_reason": "fast_fire_distance" if nearest_fire_km <= 2.0 else "hidden",
                "fire_is_approaching": nearest_fire_km <= 5.0,
                "distance_change_km": 0.0,
            },
            "local_area_status": {
                "current_area_state": area_state,
                "local_area_fully_burned": burned_count / total >= 0.95,
                "local_burning_density": round(float(burning_count / total), 3),
                "local_burned_density": round(float(burned_count / total), 3),
                "adjacent_fire": bool(burning_count > 0),
            },
            "building_risk": {
                "nearby_burning_buildings": int(nearby_buildings),
                "nearest_burning_building_km": nearest_building_km,
            },
            "analysis": {
                "fire_frame_ca_step": (getattr(frame, "metadata", {}) or {}).get("ca_step"),
                "agent_grid_index": {"row": r, "col": c},
            },
        }


def iter_times(start_time: str, end_time: str, step_minutes: int) -> list[str]:
    start = parse_sim_time(start_time)
    end = parse_sim_time(end_time)
    current = start
    out: list[str] = []
    while current <= end:
        out.append(format_sim_time(current))
        current += timedelta(minutes=step_minutes)
    return out


def mark_vehicle_departed(
    vehicle_by_id: dict[str, dict[str, Any]],
    vehicle_id: str,
    time_str: str,
    household: dict[str, Any],
) -> dict[str, Any] | None:
    vehicle = vehicle_by_id.get(vehicle_id)
    if vehicle is None:
        return None
    if vehicle.get("status") not in {"NOT_DEPARTED", "WAITING", "READY"}:
        return None
    vehicle["status"] = "DEPARTED"
    vehicle["departure_time"] = time_str
    vehicle["destination_type"] = vehicle.get("destination_type") or "exit"
    vehicle["navigation_state"] = dict(vehicle.get("navigation_state") or {})
    vehicle["navigation_state"]["active"] = False
    vehicle["navigation_state"]["mode"] = "drive"
    return {
        "time": time_str,
        "vehicle_id": vehicle_id,
        "household_id": household.get("household_id"),
        "origin_lat": (vehicle.get("origin") or {}).get("lat"),
        "origin_lon": (vehicle.get("origin") or {}).get("lon"),
        "origin_x": (vehicle.get("origin") or {}).get("x"),
        "origin_y": (vehicle.get("origin") or {}).get("y"),
        "driver_person_id": vehicle.get("driver_person_id"),
        "passenger_count": vehicle.get("passenger_count"),
        "vehicle_weight": vehicle.get("vehicle_weight", 1.0),
        "household_archetype_id": household.get("archetype_id"),
        "household_size": household.get("household_size"),
        "needs_mobility_support": (household.get("behavior_params") or {}).get("needs_mobility_support"),
        "readiness_score": (household.get("readiness") or {}).get("readiness_score"),
        "evacuation_threshold": (household.get("readiness") or {}).get("evacuation_threshold"),
        "trust_official": (household.get("behavior_params") or {}).get("trust_official"),
        "risk_sensitivity": (household.get("behavior_params") or {}).get("risk_sensitivity"),
        "route_risk_aversion": (household.get("behavior_params") or {}).get("route_risk_aversion"),
        "preparation_time_min": (household.get("extra") or {}).get(
            "initialized_preparation_time_min",
            (household.get("behavior_params") or {}).get("preparation_time_min"),
        ),
    }


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        keys: list[str] = []
        seen = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
        fieldnames = keys
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_departure_curve(departures: list[dict[str, Any]], all_times: list[str]) -> list[dict[str, Any]]:
    by_time: Counter[str] = Counter(str(row["time"]) for row in departures)
    cumulative = 0
    rows: list[dict[str, Any]] = []
    for time_str in all_times:
        count = int(by_time.get(time_str, 0))
        cumulative += count
        rows.append(
            {
                "time": time_str,
                "departed_vehicles": count,
                "cumulative_departed_vehicles": cumulative,
            }
        )
    return rows


def summarize_run(
    households: list[dict[str, Any]],
    vehicles: list[dict[str, Any]],
    departures: list[dict[str, Any]],
    times: list[str],
    use_fire_runtime: bool = True,
    fire_observation_mode: str = "fast",
    enable_social_interaction: bool = True,
    social_neighbor_radius_m: float = 80.0,
    behavior_overrides: dict[str, Any] | None = None,
    full_household_count: int | None = None,
    household_sample_seed: int = 20260721,
) -> dict[str, Any]:
    status_counts = Counter(str(h.get("status", "UNKNOWN")) for h in households)
    vehicle_status_counts = Counter(str(v.get("status", "UNKNOWN")) for v in vehicles)
    by_archetype = Counter(str(row.get("household_archetype_id")) for row in departures)
    departure_times = [row["time"] for row in departures]
    return {
        "engine_version": ENGINE_VERSION,
        "state_model_version": MODEL_VERSION,
        "use_fire_runtime": use_fire_runtime,
        "fire_observation_mode": fire_observation_mode,
        "enable_social_interaction": enable_social_interaction,
        "social_model_version": SOCIAL_MODEL_VERSION if enable_social_interaction else "disabled",
        "social_neighbor_radius_m": social_neighbor_radius_m if enable_social_interaction else None,
        "behavior_overrides": dict(behavior_overrides or {}),
        "fire_observation_source": (
            f"fire_runtime_{fire_observation_mode}"
        ),
        "start_time": times[0] if times else None,
        "end_time": times[-1] if times else None,
        "steps": len(times),
        "households": len(households),
        "full_household_count": full_household_count if full_household_count is not None else len(households),
        "household_sample_method": (
            "proportional_archetype_spatial_strata_deterministic_hash"
            if full_household_count is not None and len(households) < full_household_count
            else "full_population"
        ),
        "household_sample_seed": int(household_sample_seed),
        "vehicles": len(vehicles),
        "departed_vehicles": len(departures),
        "household_status_counts": dict(status_counts.most_common()),
        "vehicle_status_counts": dict(vehicle_status_counts.most_common()),
        "departures_by_archetype": dict(by_archetype.most_common()),
        "first_departure_time": min(departure_times) if departure_times else None,
        "last_departure_time": max(departure_times) if departure_times else None,
        "note": (
            "Behavior-layer runner only. Vehicles are marked DEPARTED here and are advanced "
            "through road/fire dynamics by road_network_adapter.py."
        ),
    }


class DecisionStream:
    """Write rows in event order without retaining an in-memory copy."""
    def __init__(self, folder):
        folder.mkdir(exist_ok=True, parents=True)
        self.file = (folder / "household_decision_timeseries.csv").open("w", newline="", encoding="utf-8")
        self.writer = None

    def append(self, row):
        if self.writer is None:
            self.writer = csv.DictWriter(self.file, fieldnames=list(row))
            self.writer.writeheader()
        self.writer.writerow(row)

    def finish(self):
        self.file.close()


def run_behavior_layer(
    environment_dir: Path,
    initial_state_dir: Path,
    rule_profile_path: Path,
    output_dir: Path,
    start_time: str = "2018-11-08 06:30:00",
    end_time: str = "2018-11-08 14:30:00",
    time_step_minutes: int = 15,
    limit_households: int | None = None,
    household_sample_seed: int = 20260721,
    use_fire_runtime: bool = True,
    simulation_start_time: str = "2018-11-08 06:30:00",
    activation_time: str = "2018-11-08 06:30:00",
    fire_observation_mode: str = "fast",
    fire_cache_precision: int = 3,
    fire_spread_data_dir: Path | None = None,
    building_burn_data_path: Path | None = None,
    building_location_data_path: Path | None = None,
    enable_social_interaction: bool = True,
    social_neighbor_radius_m: float = 80.0,
    behavior_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    households = load_json(initial_state_dir / "household_states.json")
    vehicles = load_json(initial_state_dir / "vehicle_states.json")
    full_household_count = len(households)
    if limit_households is not None:
        households = deterministic_stratified_household_sample(
            households,
            int(limit_households),
            int(household_sample_seed),
        )
        keep_ids = {str(h["household_id"]) for h in households}
        vehicles = [v for v in vehicles if str(v.get("household_id")) in keep_ids]

    apply_household_behavior_overrides(households, behavior_overrides)
    rule_globals = apply_behavior_overrides(load_rule_globals(rule_profile_path), behavior_overrides)
    vehicle_by_id = {str(v["vehicle_id"]): v for v in vehicles}
    times = iter_times(start_time, end_time, time_step_minutes)
    fire_runtime = None
    fast_fire_provider = None
    if not use_fire_runtime:
        raise ValueError("The v5 behavior model needs the native fire runtime")
    if use_fire_runtime:
        if fire_observation_mode not in {"fast", "exact"}:
            raise ValueError("fire_observation_mode must be 'fast' or 'exact'")
        fire_runtime = build_fire_runtime(
            environment_dir=environment_dir,
            simulation_start_time=simulation_start_time,
            activation_time=activation_time,
            time_step_minutes=time_step_minutes,
            fire_spread_data_dir=fire_spread_data_dir,
            building_burn_data_path=building_burn_data_path,
            building_location_data_path=building_location_data_path,
        )
        if fire_observation_mode == "fast":
            fast_fire_provider = FastFireObservationProvider(fire_runtime)
    fire_observation_cache: dict[tuple[str, float, float], dict[str, Any]] = {}

    decision_rows = DecisionStream(output_dir)
    departure_rows: list[dict[str, Any]] = []
    step_summary_rows: list[dict[str, Any]] = []

    for step_idx, time_str in enumerate(times):
        if fast_fire_provider is not None:
            fast_fire_provider.set_time(time_str)
        elif fire_runtime is not None:
            fire_runtime.env.set_time(parse_sim_time(time_str))

        step_status_counts: Counter[str] = Counter()
        step_action_counts: Counter[str] = Counter()
        step_departures = 0
        fire_observation_requests = 0
        fire_observation_runtime_queries = 0
        social_warning_households = 0
        social_warning_events = 0
        base_perceptions: dict[str, Any] = {}
        fire_observations_by_household: dict[str, dict[str, Any] | None] = {}

        for household in households:
            runtime_query = False
            if fast_fire_provider is not None:
                fire_observation = fast_fire_provider.observation_for_household(household)
            else:
                fire_observation, runtime_query = get_cached_fire_observation_for_household(
                    fire_runtime,
                    household,
                    time_str,
                    fire_observation_cache,
                    fire_cache_precision,
                )
            if fire_observation is not None:
                fire_observation_requests += 1
            if runtime_query:
                fire_observation_runtime_queries += 1
            household_id = str(household.get("household_id"))
            fire_observations_by_household[household_id] = fire_observation
            base_perceptions[household_id] = perceive_household(
                household=household,
                current_time=time_str,
                fire_observation=fire_observation,
                social_observation=None,
            )

        social_observations = (
            build_social_observations(
                households=households,
                base_perceptions=base_perceptions,
                current_time=time_str,
                neighbor_radius_m=social_neighbor_radius_m,
            )
            if enable_social_interaction
            else {}
        )

        for household in households:
            household_id = str(household.get("household_id"))
            social_observation = social_observations.get(household_id, {})
            if social_observation.get("neighbor_warning"):
                social_warning_households += 1
                social_warning_events += int(social_observation.get("warning_count") or 0)
            perception = perceive_household(
                household=household,
                current_time=time_str,
                fire_observation=fire_observations_by_household.get(household_id),
                social_observation=social_observation,
            )
            psychology_before = dict(household.get("internal_state") or {})
            decision = step_household_decision(
                household=household,
                perception=perception,
                rule_globals=rule_globals,
                time_step_minutes=time_step_minutes,
            )
            decision_dict = decision_to_dict(decision)
            sequential_last = dict(
                ((household.get("extra") or {}).get("sequential_action_last") or {})
            )
            psychology_after = household.get("internal_state") or {}
            psychology_last = ((household.get("extra") or {}).get("dynamic_llm_last") or {})
            decision_rows.append(
                {
                    "step": step_idx,
                    "panic_before": psychology_before.get("panic_level", 0.0),
                    "normalcy_before": psychology_before.get("normalcy_bias", 0.8),
                    "confusion_before": psychology_before.get("confusion", 0.0),
                    "panic_after": psychology_after.get("panic_level", 0.0),
                    "normalcy_after": psychology_after.get("normalcy_bias", 0.8),
                    "confusion_after": psychology_after.get("confusion", 0.0),
                    "psychology_transition_mode": psychology_last.get("psychology_transition_mode", "conditional_mean"),
                    "psychology_sample_u": psychology_last.get("psychology_sample_u"),
                    "psychology_sampling_fallback_reason": psychology_last.get("psychology_sampling_fallback_reason"),
                    "psychology_cell_id": psychology_last.get("psychology_cell_id"),
                    "time": time_str,
                    "household_id": decision.household_id,
                    "archetype_id": household.get("archetype_id"),
                    "status_before": decision.status_before,
                    "status_after": decision.status_after,
                    "hazard_level": decision.hazard_level,
                    "provisional_intent": decision.provisional_intent,
                    "mobility_action": decision.mobility_action,
                    "coordination_mode": decision.coordination_mode,
                    "pressure": decision.pressure,
                    "adjusted_pressure": decision.adjusted_pressure,
                    "awareness_score": decision.awareness_score,
                    "readiness_score": decision.readiness_score,
                    "threshold": decision.threshold,
                    "allow_evacuation": decision.allow_evacuation,
                    "immediate_trigger": decision.immediate_trigger,
                    "departure_vehicle_id": decision.departure_vehicle_id,
                    "needs_pickup": decision.needs_pickup,
                    "reasons": ";".join(decision.reasons),
                    "semantic_area_id": (decision_dict.get("perception", {}).get("semantic_area") or {}).get("area_id"),
                    "neighbor_warning": bool(social_observation.get("neighbor_warning", False)),
                    "social_warning_count": social_observation.get("warning_count", 0),
                    "nearby_warning_speaker_count": social_observation.get("nearby_warning_speaker_count", 0),
                    "departing_neighbor_count": social_observation.get("departing_neighbor_count", 0),
                    "nearest_warning_distance_m": social_observation.get("nearest_warning_distance_m"),
                    "warning_sender_ids": ";".join(str(x) for x in social_observation.get("warning_sender_ids", [])),
                    "dynamic_llm_matched": bool(((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("matched", False)),
                    "dynamic_llm_cell_level": ((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("cell_level"),
                    "dynamic_llm_cell_samples": ((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("cell_samples"),
                    "dynamic_llm_action_pressure": ((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("action_pressure", 0.0),
                    "dynamic_llm_evacuation_probability": ((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("evacuation_probability"),
                    "dynamic_llm_dominant_intent": ((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("dominant_intent"),
                    "dynamic_llm_dominant_physical_action": ((household.get("extra") or {}).get("dynamic_llm_last") or {}).get("dominant_physical_action"),
                    "dynamic_llm_preparation_baseline_steps": (household.get("extra") or {}).get("dynamic_llm_baseline_preparation_steps"),
                    "dynamic_llm_preparation_reduction_steps": (household.get("extra") or {}).get("dynamic_llm_preparation_reduction_steps", 0),
                    "dynamic_llm_preparation_adjusted_steps": (household.get("extra") or {}).get("dynamic_llm_adjusted_preparation_steps"),
                    "sequential_action_mode": sequential_last.get("mode", "off"),
                    "sequential_action_applied": bool(sequential_last.get("applied", False)),
                    "sequential_action_matched": bool(sequential_last.get("matched", False)),
                    "sequential_action_backoff_level": sequential_last.get("backoff_level"),
                    "sequential_action_support_rows": sequential_last.get("support_rows"),
                    "sequential_action_previous_token": (
                        sequential_last.get("context") or {}
                    ).get("previous_teacher_action"),
                    "sequential_action_selected": sequential_last.get("selected_action"),
                    "sequential_action_resolved": sequential_last.get("resolved_action"),
                    "sequential_action_resolution_reason": sequential_last.get("resolution_reason"),
                    "sequential_action_fallback_reason": sequential_last.get("fallback_reason"),
                    "sequential_action_legal_actions": ";".join(
                        str(value) for value in sequential_last.get("legal_actions") or []
                    ),
                    "sequential_action_masked_actions": ";".join(
                        str(value) for value in sequential_last.get("masked_actions") or []
                    ),
                    "sequential_action_sample_u": sequential_last.get("sample_u"),
                    "sequential_action_departure_ready": sequential_last.get("departure_ready"),
                    "sequential_action_preparation_before": sequential_last.get(
                        "preparation_remaining_steps_before"
                    ),
                    "sequential_action_preparation_after": sequential_last.get(
                        "preparation_remaining_steps_after"
                    ),
                    "sequential_duration_mode": sequential_last.get("duration_mode", "off"),
                    "sequential_duration_held": bool(
                        sequential_last.get("duration_held", False)
                    ),
                    "sequential_duration_sampled_minutes": sequential_last.get(
                        "duration_sampled_minutes"
                    ),
                    "sequential_duration_sampled_steps": sequential_last.get(
                        "duration_sampled_steps"
                    ),
                    "sequential_duration_remaining_before": sequential_last.get(
                        "duration_remaining_steps_before"
                    ),
                    "sequential_duration_remaining_after": sequential_last.get(
                        "duration_remaining_steps_after"
                    ),
                    "sequential_duration_backoff_level": sequential_last.get(
                        "duration_backoff_level"
                    ),
                    "sequential_duration_support_spells": sequential_last.get(
                        "duration_support_spells"
                    ),
                    "sequential_duration_sample_u": sequential_last.get(
                        "duration_sample_u"
                    ),
                    "sequential_duration_interrupted_reason": sequential_last.get(
                        "duration_interrupted_reason"
                    ),
                    "sequential_duration_fallback_reason": sequential_last.get(
                        "duration_fallback_reason"
                    ),
                }
            )
            if decision.departure_vehicle_id:
                dep = mark_vehicle_departed(vehicle_by_id, decision.departure_vehicle_id, time_str, household)
                if dep:
                    departure_rows.append(dep)
                    step_departures += 1
            step_status_counts[str(household.get("status", "UNKNOWN"))] += 1
            step_action_counts[str((household.get("action_state") or {}).get("current_physical_action", "UNKNOWN"))] += 1

        if rule_globals.get("log_step_progress"):
            print(json.dumps({"behavior_step": step_idx, "time": time_str, "households": len(households), "cumulative_departures": len(departure_rows)}), flush=True)
        step_summary_rows.append(
            {
                "step": step_idx,
                "time": time_str,
                "departures": step_departures,
                "cumulative_departures": len(departure_rows),
                "status_counts_json": json.dumps(dict(step_status_counts), ensure_ascii=False),
                "action_counts_json": json.dumps(dict(step_action_counts), ensure_ascii=False),
                "fire_observation_requests": fire_observation_requests,
                "fire_observation_runtime_queries": fire_observation_runtime_queries,
                "fire_observation_cache_size": len(fire_observation_cache),
                "social_warning_households": social_warning_households,
                "social_warning_events": social_warning_events,
            }
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    departure_curve = build_departure_curve(departure_rows, times)
    decision_rows.finish()
    write_csv(output_dir / "vehicle_departures.csv", departure_rows)
    write_csv(output_dir / "departure_curve.csv", departure_curve)
    write_csv(output_dir / "step_summary.csv", step_summary_rows)
    save_json(output_dir / "household_states_after_behavior.json", households)
    save_json(output_dir / "vehicle_states_after_behavior.json", vehicles)
    summary = summarize_run(
        households,
        vehicles,
        departure_rows,
        times,
        use_fire_runtime=use_fire_runtime,
        fire_observation_mode=fire_observation_mode,
        enable_social_interaction=enable_social_interaction,
        social_neighbor_radius_m=social_neighbor_radius_m,
        behavior_overrides=behavior_overrides,
        full_household_count=full_household_count,
        household_sample_seed=household_sample_seed,
    )
    if fire_runtime is not None:
        summary["fire_mapping"] = fire_runtime.debug_summary()["fire_mapping"]
    save_json(output_dir / "evacuation_behavior_summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run rule-based household evacuation behavior layer.")
    parser.add_argument("--initial-state-dir", type=Path, required=True)
    parser.add_argument("--rule-profiles", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--start-time", default="2018-11-08 06:30:00")
    parser.add_argument("--end-time", default="2018-11-08 14:30:00")
    parser.add_argument("--time-step-minutes", type=int, default=15)
    parser.add_argument("--limit-households", type=int, default=None)
    parser.add_argument("--household-sample-seed", type=int, default=20260721)
    parser.add_argument("--use-fire-runtime", action="store_true", required=True)
    parser.add_argument("--fire-observation-mode", choices=("fast", "exact"), default="fast")
    parser.add_argument(
        "--environment-dir",
        type=Path,
        required=True,
    )
    parser.add_argument("--simulation-start-time", default="2018-11-08 06:30:00")
    parser.add_argument("--activation-time", default="2018-11-08 06:30:00")
    parser.add_argument("--fire-cache-precision", type=int, default=3)
    parser.add_argument("--fire-spread-data-dir", type=Path, default=None)
    parser.add_argument("--building-burn-data-path", type=Path, default=None)
    parser.add_argument("--building-location-data-path", type=Path, default=None)
    parser.add_argument("--disable-social-interaction", action="store_true")
    parser.add_argument("--social-neighbor-radius-m", type=float, default=80.0)
    parser.add_argument("--threshold-shift", type=float, default=None)
    parser.add_argument("--fire-pressure-scale", type=float, default=None)
    parser.add_argument("--neighbor-warning-weight", type=float, default=None)
    parser.add_argument("--general-info-weight", type=float, default=None)
    parser.add_argument("--preparation-time-scale", type=float, default=None)
    parser.add_argument("--preparation-time-offset-min", type=float, default=None)
    parser.add_argument("--preparation-time-max-min", type=float, default=None)
    parser.add_argument("--awareness-receptivity-scale", type=float, default=None)
    parser.add_argument("--awareness-receptivity-offset-min", type=float, default=None)
    parser.add_argument("--general-alert-delay-scale", type=float, default=None)
    parser.add_argument("--general-alert-delay-offset-min", type=float, default=None)
    parser.add_argument("--order-alert-delay-scale", type=float, default=None)
    parser.add_argument("--order-alert-delay-offset-min", type=float, default=None)
    args = parser.parse_args()

    behavior_overrides = {
        "threshold_shift": args.threshold_shift,
        "fire_pressure_scale": args.fire_pressure_scale,
        "neighbor_warning_weight": args.neighbor_warning_weight,
        "general_info_weight": args.general_info_weight,
        "preparation_time_scale": args.preparation_time_scale,
        "preparation_time_offset_min": args.preparation_time_offset_min,
        "preparation_time_max_min": args.preparation_time_max_min,
        "awareness_receptivity_scale": args.awareness_receptivity_scale,
        "awareness_receptivity_offset_min": args.awareness_receptivity_offset_min,
        "general_alert_delay_scale": args.general_alert_delay_scale,
        "general_alert_delay_offset_min": args.general_alert_delay_offset_min,
        "order_alert_delay_scale": args.order_alert_delay_scale,
        "order_alert_delay_offset_min": args.order_alert_delay_offset_min,
    }
    behavior_overrides = {key: value for key, value in behavior_overrides.items() if value not in ("", None)}

    summary = run_behavior_layer(
        initial_state_dir=args.initial_state_dir,
        rule_profile_path=args.rule_profiles,
        output_dir=args.output_dir,
        start_time=args.start_time,
        end_time=args.end_time,
        time_step_minutes=args.time_step_minutes,
        limit_households=args.limit_households,
        household_sample_seed=args.household_sample_seed,
        use_fire_runtime=args.use_fire_runtime,
        environment_dir=args.environment_dir,
        simulation_start_time=args.simulation_start_time,
        activation_time=args.activation_time,
        fire_observation_mode=args.fire_observation_mode,
        fire_cache_precision=args.fire_cache_precision,
        fire_spread_data_dir=args.fire_spread_data_dir,
        building_burn_data_path=args.building_burn_data_path,
        building_location_data_path=args.building_location_data_path,
        enable_social_interaction=not args.disable_social_interaction,
        social_neighbor_radius_m=args.social_neighbor_radius_m,
        behavior_overrides=behavior_overrides,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
