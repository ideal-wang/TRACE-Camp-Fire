from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from types import MethodType, SimpleNamespace
from typing import Any

import networkx as nx


ROAD_ADAPTER_VERSION = "road_network_adapter_v5"
DEFAULT_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
FIRE_ROAD_SLOWDOWN_MODES = {"literature_screening"}
NIST_INTERSECTION_BLOCK_MODES = {"node_only"}

# NIST categories 6 and 7 are the only sources of driving closure whenever
# direct NIST intersection observations are enabled. These guards are applied
# after all user-supplied slowdown parameters.
NIST_BLOCK_CLOSURE_GUARD_OVERRIDES = {
    "close_if_active_fire_on_edge": False,
    "close_if_affected_fire_on_edge": False,
    "close_if_burning_building_close_to_edge": False,
    "enable_functional_block": False,
}

# Screening priors derived from Rohaert et al. (2025), Table 1. The time
# multipliers are 84.0 km/h divided by the observed mean free-flow speeds at
# extinction coefficients 0.05, 0.10, 0.15, and 0.20 m^-1. Mapping the Camp
# Fire grid/building categories to those smoke levels remains an explicit model
# assumption and must be tested in sensitivity analysis.
FIRE_ROAD_SLOWDOWN_LITERATURE_SCREENING_DEFAULTS = {
    "affected_fire_factor": 1.3748,
    "affected_fire_high_factor": 1.5909,
    "active_fire_factor": 1.6867,
    "active_fire_critical_factor": 1.7872,
    "nearest_fire_penalties": (),
    "building_close_m": 0.0,
    "building_high_m": 25.0,
    "building_medium_m": 60.0,
    "building_low_m": 120.0,
    "building_high_factor": 1.6867,
    "building_medium_factor": 1.5909,
    "building_low_factor": 1.3748,
    "building_count_factor_per_building": 0.0,
    "building_count_factor_max": 0.0,
    "hazard_factor_cap": 1.7872,
    "environment_hazard_fusion_mode": "max",
    "traffic_hazard_fusion_mode": "max",
}

BASE_HIGHWAY_CAPACITY_FACTOR = {
    "motorway": 1.125,
    "trunk": 0.99,
    "primary": 0.9,
    "secondary": 0.72,
    "tertiary": 0.585,
    "residential": 0.45,
    "unclassified": 0.405,
    "service": 0.315,
}
DEFAULT_FLOW_CAPACITY_VPH_PER_LANE = 1900.0


def normalize_road_name(value: str | None) -> str:
    text = str(value or "").strip().lower()
    text = text.replace(".", "")
    text = " ".join(text.split())
    replacements = {
        " road": " rd",
        " avenue": " ave",
        " drive": " dr",
        " lane": " ln",
        " street": " st",
    }
    for old, new in replacements.items():
        if text.endswith(old):
            text = text[: -len(old)] + new
            break
    return text


def parse_road_capacity_multipliers(value: str | None) -> dict[str, float]:
    if not value:
        return {}
    raw = str(value).strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("--road-capacity-multipliers JSON must be an object")
        return {str(key): float(item) for key, item in payload.items()}

    out: dict[str, float] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"Road capacity multiplier must use road=value format: {item}")
        road_name, multiplier = item.split("=", 1)
        out[road_name.strip()] = float(multiplier)
    return out


def parse_road_lane_multipliers(value: str | None) -> dict[str, float]:
    """Parse effective-lane multipliers used by infrastructure scenarios.

    Unlike ``road_capacity_multipliers`` (the storage-only control),
    these multipliers change the effective lane count and therefore affect
    both edge storage and per-hour discharge capacity in the flow model.
    """
    parsed = parse_road_capacity_multipliers(value)
    invalid = {name: multiplier for name, multiplier in parsed.items() if multiplier <= 0.0}
    if invalid:
        raise ValueError(f"Road lane multipliers must be positive: {invalid}")
    return parsed


def parse_dynamic_replan_profiles(value: str | None) -> dict[str, dict[str, float]]:
    if not value:
        return {}
    payload = json.loads(str(value))
    if not isinstance(payload, dict):
        raise ValueError("--dynamic-replan-archetype-profiles must be a JSON object")
    out: dict[str, dict[str, float]] = {}
    for archetype_id, raw_profile in payload.items():
        if not isinstance(raw_profile, dict):
            raise ValueError(f"Dynamic replan profile for {archetype_id!r} must be an object")
        profile = {
            "information_probability": max(
                0.0,
                min(1.0, safe_float(raw_profile.get("information_probability"), 1.0)),
            ),
            "threshold_multiplier": max(
                0.1,
                safe_float(raw_profile.get("threshold_multiplier"), 1.0),
            ),
            "interval_multiplier": max(
                0.1,
                safe_float(raw_profile.get("interval_multiplier"), 1.0),
            ),
        }
        out[str(archetype_id)] = profile
    return out


@dataclass
class RoadNavigationState:
    active: bool = False
    travel_mode: str = "drive"
    mode: str = "drive"
    destination_name: str | None = None
    destination_type: str | None = None
    destination_lat: float | None = None
    destination_lon: float | None = None
    planned_at: str | None = None
    last_replan_reason: str | None = None
    replan_count: int = 0
    next_waypoint_idx: int = 0
    route_distance_m: float | None = None
    route_eta_min: float | None = None
    route_edges: list[dict[str, Any]] = field(default_factory=list)
    current_edge_id: str | None = None
    current_edge_index: int = 0
    current_road_name: str | None = None
    distance_on_edge_m: float = 0.0
    vehicle_weight: float = 1.0
    pedestrian_weight: float = 1.0
    planned_route_cost_s: float | None = None
    last_replan_time: str | None = None
    initial_route_choice_mode: str = "shortest_path"
    initial_route_candidate_count: int = 1
    initial_route_selected_index: int = 0
    initial_route_selected_cost_ratio: float = 1.0


@dataclass
class RoadVehicle:
    vehicle_id: str
    household_id: str
    origin: dict[str, float]
    location: dict[str, float]
    departure_time: str
    passenger_count: int = 0
    onboard_passenger_count: int = 0
    pickup_passenger_count: int = 0
    vehicle_weight: float = 1.0
    household_archetype_id: str | None = None
    destination_name: str | None = None
    destination_type: str | None = None
    status: str = "PENDING"
    route_status: str | None = None
    route_message: str | None = None
    escape_time: str | None = None
    trajectory_queue: list[dict[str, Any]] = field(default_factory=list)
    navigation_state: RoadNavigationState = field(default_factory=RoadNavigationState)
    route_risk_aversion: float = 0.5
    trip_phase: str = "to_exit"
    pickup_route_required: bool = False
    pickup_stop: dict[str, float] | None = None
    pickup_service_ready_time: str | None = None
    pickup_completed_time: str | None = None
    blocked_since: str | None = None
    abandoned_vehicle: bool = False
    abandonment_time: str | None = None
    abandonment_reason: str | None = None
    local_safety_name: str | None = None
    interval_entered_edge_ids: list[str] = field(default_factory=list)


def stable_unit_interval(*parts: Any) -> float:
    payload = "|".join(str(part) for part in parts).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return int.from_bytes(digest[:8], "big") / float(2**64)


def stable_gumbel(*parts: Any) -> float:
    unit = min(1.0 - 1e-12, max(1e-12, stable_unit_interval(*parts)))
    return -math.log(-math.log(unit))


def route_edge_ids(payload: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        str(edge.get("edge_id"))
        for edge in ((payload.get("meta") or {}).get("route_edges") or [])
        if edge.get("edge_id") is not None
    )


def route_overlap_ratio(candidate: dict[str, Any], reference: dict[str, Any]) -> float:
    candidate_edges = set(route_edge_ids(candidate))
    reference_edges = set(route_edge_ids(reference))
    if not candidate_edges or not reference_edges:
        return 0.0
    return len(candidate_edges & reference_edges) / len(candidate_edges | reference_edges)


def select_multi_path_candidate(
    candidates: list[dict[str, Any]],
    *,
    vehicle: RoadVehicle,
    current_time: str,
    logit_scale: float,
    familiarity_weight: float,
    random_seed: int,
) -> tuple[int, list[dict[str, float]]]:
    if not candidates:
        raise ValueError("At least one route candidate is required")
    costs = [
        sum(safe_float(edge.get("travel_time_s"), 0.0) for edge in ((item.get("meta") or {}).get("route_edges") or []))
        for item in candidates
    ]
    positive_costs = [cost for cost in costs if cost > 0]
    best_cost = min(positive_costs) if positive_costs else 1.0
    risk = max(0.0, min(1.0, float(vehicle.route_risk_aversion)))
    effective_scale = max(0.0, float(logit_scale)) * (1.25 - 0.5 * risk)
    effective_familiarity = max(0.0, float(familiarity_weight)) * (1.0 - 0.5 * risk)
    diagnostics: list[dict[str, float]] = []
    for index, (candidate, cost) in enumerate(zip(candidates, costs)):
        ratio = cost / best_cost if best_cost else 1.0
        overlap = route_overlap_ratio(candidate, candidates[0])
        shock = effective_scale * stable_gumbel(
            "multi_path_choice",
            random_seed,
            vehicle.vehicle_id,
            current_time,
            vehicle.destination_name or "",
            index,
        )
        perceived_cost = ratio - effective_familiarity * overlap - shock
        diagnostics.append(
            {
                "candidate_index": float(index),
                "cost_ratio": ratio,
                "baseline_overlap": overlap,
                "gumbel_shock": shock,
                "perceived_cost": perceived_cost,
            }
        )
    selected = min(range(len(candidates)), key=lambda index: diagnostics[index]["perceived_cost"])
    return selected, diagnostics


def resolve_graph_node(graph: Any, raw_node: Any) -> Any:
    if raw_node in graph:
        return raw_node
    for candidate in (str(raw_node), safe_int(raw_node, -1)):
        if candidate in graph:
            return candidate
    raise KeyError(f"Graph node not found: {raw_node}")


def build_multi_path_candidates(
    engine: Any,
    base_payload: dict[str, Any],
    *,
    interval_min: int,
    travel_mode: str,
    candidate_count: int,
    overlap_penalty: float,
    max_cost_ratio: float,
) -> tuple[list[dict[str, Any]], Counter[str]]:
    requested = max(1, min(5, int(candidate_count)))
    counts: Counter[str] = Counter()
    if requested <= 1 or base_payload.get("status") != "success":
        return [base_payload], counts

    mode = "walk" if str(travel_mode).lower() in {"walk", "foot", "pedestrian"} else "drive"
    weight = "walk_dynamic_time" if mode == "walk" else "drive_dynamic_time"
    base_meta = base_payload.get("meta") or {}
    try:
        origin_node = resolve_graph_node(engine.graph, base_meta.get("origin_node"))
        destination_node = resolve_graph_node(engine.graph, base_meta.get("dest_node"))
    except (KeyError, TypeError):
        counts["missing_route_nodes"] += 1
        return [base_payload], counts

    base_cost = sum(
        safe_float(edge.get("travel_time_s"), 0.0)
        for edge in (base_meta.get("route_edges") or [])
    )
    if base_cost <= 0:
        counts["missing_base_cost"] += 1
        return [base_payload], counts

    candidates = [base_payload]
    signatures = {route_edge_ids(base_payload)}
    used_edges: Counter[str] = Counter(route_edge_ids(base_payload))
    max_attempts = max(2, (requested - 1) * 3)

    for attempt in range(max_attempts):
        if len(candidates) >= requested:
            break
        penalty = max(0.0, float(overlap_penalty)) * (1.0 + 0.35 * attempt)

        def alternative_weight(u: Any, v: Any, _: Any) -> float:
            _, edge = engine.road_state_manager.best_edge_between(u, v, weight)
            edge_cost = safe_float(edge.get(weight), engine.config.closed_time_s)
            edge_id = str(edge.get("edge_id") or f"{u}|{v}")
            return edge_cost * (1.0 + penalty * used_edges[edge_id])

        try:
            nodes = nx.shortest_path(
                engine.graph,
                origin_node,
                destination_node,
                weight=alternative_weight,
            )
            edges = engine._nodes_to_edges(nodes, weight, mode)
        except (nx.NetworkXNoPath, nx.NodeNotFound, KeyError, ValueError):
            counts["generation_failed"] += 1
            continue
        if not edges:
            counts["empty_alternative"] += 1
            continue
        total_time = sum(safe_float(edge.get("travel_time_s"), 0.0) for edge in edges)
        total_distance = sum(safe_float(edge.get("length_m"), 0.0) for edge in edges)
        if total_time >= engine.config.closed_time_s:
            counts["closed_alternative"] += 1
            continue
        if total_time / base_cost > max(1.0, float(max_cost_ratio)):
            counts["over_cost_limit"] += 1
            continue
        signature = tuple(str(edge.get("edge_id")) for edge in edges)
        if signature in signatures:
            counts["duplicate_alternative"] += 1
            continue

        trajectory = engine._sample_edges(edges, interval_min, mode)
        for edge in edges:
            edge.pop("_geometry", None)
        candidate_index = len(candidates)
        payload = {
            **base_payload,
            "route": trajectory,
            "distance": round(total_distance, 1),
            "eta_minutes": round(total_time / 60.0, 2),
            "message": "dynamic multi-path candidate",
            "meta": {
                **base_meta,
                "routing": "dynamic_graph_multi_path",
                "route_edges": edges,
                "num_edges": len(edges),
                "route_choice_candidate_index": candidate_index,
            },
        }
        candidates.append(payload)
        signatures.add(signature)
        used_edges.update(signature)
        counts["alternatives_generated"] += 1

    counts["candidate_sets"] += 1
    counts[f"candidate_count::{len(candidates)}"] += 1
    return candidates, counts


def dynamic_replan_profile(
    vehicle: RoadVehicle,
    profiles: dict[str, dict[str, Any]] | None,
) -> dict[str, float]:
    profiles = profiles or {}
    default = dict(profiles.get("default") or {})
    archetype = dict(profiles.get(str(vehicle.household_archetype_id or "")) or {})
    merged = {**default, **archetype}
    return {
        "information_probability": max(
            0.0,
            min(1.0, safe_float(merged.get("information_probability"), 1.0)),
        ),
        "threshold_multiplier": max(
            0.1,
            safe_float(merged.get("threshold_multiplier"), 1.0),
        ),
        "interval_multiplier": max(
            0.1,
            safe_float(merged.get("interval_multiplier"), 1.0),
        ),
    }


def parse_time(value: str) -> datetime:
    return datetime.strptime(value, DEFAULT_TIME_FORMAT)


def format_time(value: datetime) -> str:
    return value.strftime(DEFAULT_TIME_FORMAT)


def iter_times(start_time: str, end_time: str, step_minutes: int) -> list[str]:
    start = parse_time(start_time)
    end = parse_time(end_time)
    current = start
    out: list[str] = []
    while current <= end:
        out.append(format_time(current))
        current += timedelta(minutes=step_minutes)
    return out


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def safe_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value in (None, ""):
        return default
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y"}:
        return True
    if text in {"false", "0", "no", "n"}:
        return False
    return default


def build_effective_road_config_overrides(
    requested: dict[str, Any] | None,
    *,
    nist_intersection_blocks_enabled: bool,
    fire_road_slowdown_mode: str,
) -> dict[str, Any]:
    mode = str(fire_road_slowdown_mode).strip().lower()
    if mode not in FIRE_ROAD_SLOWDOWN_MODES:
        allowed = ", ".join(sorted(FIRE_ROAD_SLOWDOWN_MODES))
        raise ValueError(f"Unknown fire-road slowdown mode '{mode}'. Expected one of: {allowed}")

    if not nist_intersection_blocks_enabled:
        raise ValueError("The v5 road model requires NIST intersection observations.")
    effective = dict(requested or {})
    if mode == "literature_screening":
        for key, value in FIRE_ROAD_SLOWDOWN_LITERATURE_SCREENING_DEFAULTS.items():
            effective.setdefault(key, value)
        effective.update(NIST_BLOCK_CLOSURE_GUARD_OVERRIDES)
    return effective


def fuse_drive_time_factors(hazard_factor: float, congestion_factor: float, mode: str) -> float:
    hazard = max(float(hazard_factor), 1.0)
    congestion = max(float(congestion_factor), 1.0)
    if str(mode or "").strip().lower() == "max":
        return max(hazard, congestion)
    return hazard * congestion


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def load_road_module(environment_dir: Path):
    environment_dir = environment_dir.resolve()
    if not environment_dir.exists():
        raise FileNotFoundError(f"Environment directory not found: {environment_dir}")

    environment_root = str(environment_dir)
    if environment_root not in sys.path:
        sys.path.insert(0, environment_root)

    module_name = "tools.dynamic_road"
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        missing = exc.name or str(exc)
        raise RuntimeError(
            "The dynamic road engine could not be imported because "
            f"'{missing}' is not installed in this Python environment. "
            "Install the road dependencies first, for example: "
            "python -m pip install networkx shapely scipy"
        ) from exc


def build_road_config(
    road_module: Any,
    vehicle_weight: float,
    road_config_overrides: dict[str, Any] | None = None,
):
    # Fixed road and fire parameters used for the Paradise case.
    config = road_module.DynamicRoadConfig(
        walk_speed_kph=3.0,
        drive_disaster_factor=0.85,
        disaster_speed_cap_kph_by_highway={
            "motorway": 40.5,
            "trunk": 36.0,
            "primary": 31.5,
            "secondary": 27.0,
            "tertiary": 22.5,
            "residential": 13.5,
            "unclassified": 13.5,
            "service": 9.0,
        },
        agent_vehicle_weight=float(vehicle_weight),
        agent_pedestrian_weight=float(vehicle_weight),
        fire_sample_interval_m=20.0,
        active_fire_values=(1,),
        affected_fire_values=(2,),
        close_if_active_fire_on_edge=True,
        close_active_fire_burning_ratio=1.0,
        active_fire_critical_ratio=0.40,
        active_fire_factor=3.5,
        active_fire_critical_factor=6.0,
        close_if_affected_fire_on_edge=False,
        close_affected_fire_ratio=0.90,
        affected_fire_factor=1.2,
        affected_fire_high_ratio=0.60,
        affected_fire_high_factor=1.8,
        nearest_fire_penalties=((50.0, 3.0), (100.0, 2.0), (300.0, 1.3)),
        close_if_burning_building_close_to_edge=False,
        building_close_m=5.0,
        building_high_m=25.0,
        building_medium_m=60.0,
        building_low_m=120.0,
        building_high_factor=3.0,
        building_medium_factor=2.0,
        building_low_factor=1.2,
        building_count_factor_per_building=0.05,
        building_count_factor_max=1.5,
        enable_building_spatial_index=True,
        building_spatial_index_buffer_m=25.0,
        enable_functional_block=True,
        functional_block_hazard_factor=8.0,
        functional_block_nearest_fire_m=75.0,
        functional_block_requires_high_hazard=True,
        functional_block_min_factor_ratio=0.5,
        functional_block_as_closed_for_routing=True,
        functional_block_time_factor=5.0,
        hazard_fusion_mode="multiplicative",
        hazard_interaction_weight=0.5,
        hazard_factor_cap=50.0,
        functional_block_on_steps=4,
        functional_block_off_steps=3,
        functional_spillback_signal_ratio=0.5,
        routing_closed_spillback_signal_ratio=0.8,
        functional_block_exempt_corridors=(),
        bpr_alpha=0.15,
        bpr_beta=4.0,
        max_drive_congestion_factor=8.0,
        vehicle_spacing_m=8.0,
        min_vehicle_capacity=2,
        highway_capacity_factor=dict(BASE_HIGHWAY_CAPACITY_FACTOR),
        pedestrian_thresholds=((5, 1.0), (20, 1.5), (50, 3.0), (10**9, 6.0)),
        mixed_vehicle_threshold=15,
        mixed_ped_threshold=10,
        mixed_traffic_factor=1.3,
        enable_downstream_queue_spillback=True,
        downstream_spillback_depth=2,
        downstream_spillback_threshold=0.85,
        downstream_spillback_strength=1.75,
        downstream_spillback_decay=0.65,
        max_downstream_spillback_factor=8.0,
        closed_edge_spillback_signal=2.0,
        closed_time_s=1e12,
        keep_history_in_memory=True,
    )
    # The engine uses one occupancy/storage denominator for both queue
    # storage and BPR. The adapter replaces that method with separate physical
    # storage and lane discharge-flow fields.
    config.traffic_congestion_model = "flow_bpr_with_storage_queue"
    config.flow_capacity_vph_per_lane = DEFAULT_FLOW_CAPACITY_VPH_PER_LANE
    config.traffic_time_step_minutes = 15
    config.storage_overflow_strength = 4.0
    for key, value in (road_config_overrides or {}).items():
        if value is not None:
            setattr(config, key, value)
    return config


def build_engine(
    environment_dir: Path,
    graph_path: Path,
    poi_path: Path,
    vehicle_weight: float,
    road_config_overrides: dict[str, Any] | None = None,
):
    road_module = load_road_module(environment_dir)
    poi_data = load_json(poi_path)
    poi_manager = road_module.SimplePOIManager(poi_data)
    road_config = build_road_config(road_module, vehicle_weight, road_config_overrides=road_config_overrides)
    engine = road_module.DynamicEvacuationEngine(
        graph_path=str(graph_path),
        poi_manager=poi_manager,
        lat_range=(39.65, 39.90),
        lon_range=(-121.70, -121.40),
        config=road_config,
        allow_unresolved_fallback_to_nearest_exit=True,
    )
    install_road_hazard_fusion_policies(engine)
    install_traffic_flow_capacity_policy(engine)
    return engine


def install_traffic_flow_capacity_policy(engine: Any) -> None:
    manager = getattr(engine, "road_state_manager", None)
    if manager is None:
        return
    config = manager.config
    if str(getattr(config, "traffic_congestion_model", "")).lower() != "flow_bpr_with_storage_queue":
        return

    manager.active_lane_overrides = {}
    manager.active_lane_rule_ids = {}
    manager.recent_edge_entry_counts = {}

    def effective_lanes(self: Any, static: dict[str, Any]) -> float:
        edge_id = str(static.get("edge_id") or "")
        base_lanes = max(
            0.1,
            safe_float(
                getattr(self, "active_lane_overrides", {}).get(edge_id),
                safe_float(static.get("lanes"), 1.0),
            ),
        )
        road_name = normalize_road_name(static.get("road_name") or static.get("name"))
        multiplier = safe_float(
            getattr(self, "local_road_lane_multipliers", {}).get(road_name),
            1.0,
        )
        return max(0.1, base_lanes * multiplier)

    def storage_capacity(self: Any, static: dict[str, Any]) -> int:
        lanes = effective_lanes(self, static)
        spacing_m = max(safe_float(getattr(self.config, "vehicle_spacing_m", 8.0), 8.0), 1.0)
        storage = safe_float(static.get("length_m"), 0.0) / spacing_m * lanes
        minimum = max(1, safe_int(getattr(self.config, "min_vehicle_capacity", 1), 1))
        return int(max(minimum, round(storage)))

    def flow_traffic(self: Any, static: dict[str, Any], counts: dict[str, float]) -> dict[str, Any]:
        veh = max(0.0, safe_float(counts.get("drive"), 0.0))
        ped = max(0.0, safe_float(counts.get("walk"), 0.0))
        veh_agents = safe_int(counts.get("drive_agents"), 0)
        ped_agents = safe_int(counts.get("walk_agents"), 0)
        lanes = effective_lanes(self, static)
        storage = storage_capacity(self, static)
        edge_id = str(static.get("edge_id") or "")
        interval_entries = max(
            0.0,
            safe_float(getattr(self, "recent_edge_entry_counts", {}).get(edge_id), 0.0),
        )
        step_hours = max(
            safe_float(getattr(self.config, "traffic_time_step_minutes", 15.0), 15.0) / 60.0,
            1.0 / 60.0,
        )
        flow_vph = interval_entries / step_hours
        flow_capacity_vph = lanes * max(
            1.0,
            safe_float(
                getattr(self.config, "flow_capacity_vph_per_lane", DEFAULT_FLOW_CAPACITY_VPH_PER_LANE),
                DEFAULT_FLOW_CAPACITY_VPH_PER_LANE,
            ),
        )
        flow_ratio = flow_vph / max(flow_capacity_vph, 1.0)
        storage_ratio = veh / max(storage, 1)
        alpha = max(0.0, safe_float(getattr(self.config, "bpr_alpha", 0.15), 0.15))
        beta = max(0.1, safe_float(getattr(self.config, "bpr_beta", 4.0), 4.0))
        drive_factor = 1.0 + alpha * (flow_ratio ** beta)
        if storage_ratio > 1.0:
            drive_factor = max(
                drive_factor,
                1.0
                + max(0.0, safe_float(getattr(self.config, "storage_overflow_strength", 4.0), 4.0))
                * (storage_ratio - 1.0),
            )
        max_factor = max(1.0, safe_float(getattr(self.config, "max_drive_congestion_factor", 20.0), 20.0))
        drive_factor = min(drive_factor, max_factor)

        walk_factor = 1.0
        for threshold, factor in getattr(self.config, "pedestrian_thresholds", ()):
            if ped <= threshold:
                walk_factor = float(factor)
                break
        if veh >= getattr(self.config, "mixed_vehicle_threshold", 15) and ped >= getattr(
            self.config, "mixed_ped_threshold", 10
        ):
            mixed = max(1.0, safe_float(getattr(self.config, "mixed_traffic_factor", 1.3), 1.3))
            drive_factor = min(drive_factor * mixed, max_factor)
            walk_factor *= mixed

        return {
            "vehicle_agent_count": veh_agents,
            "pedestrian_agent_count": ped_agents,
            "vehicle_count": round(veh, 4),
            "pedestrian_count": round(ped, 4),
            "effective_lanes": round(lanes, 3),
            "vehicle_storage_capacity_count": storage,
            "vehicle_storage_ratio": round(storage_ratio, 4),
            "vehicle_flow_capacity_vph": round(flow_capacity_vph, 3),
            "vehicle_entry_flow_vph": round(flow_vph, 3),
            "vehicle_capacity_count": storage,
            "vehicle_vc_ratio": round(flow_ratio, 4),
            "pedestrian_pc_ratio": round(ped / max(storage, 1), 4),
            "congestion_factor_drive": round(drive_factor, 4),
            "congestion_factor_walk": round(walk_factor, 4),
            "downstream_queue_factor_drive": 1.0,
            "active_lane_rule_id": getattr(self, "active_lane_rule_ids", {}).get(edge_id),
        }

    original_spillback = manager._apply_downstream_queue_spillback

    def storage_based_spillback(self: Any, records: dict[str, dict[str, Any]]) -> None:
        original_flow_ratios = {
            edge_id: rec.get("vehicle_vc_ratio", 0.0) for edge_id, rec in records.items()
        }
        for rec in records.values():
            rec["vehicle_vc_ratio"] = rec.get("vehicle_storage_ratio", 0.0)
        original_spillback(records)
        for edge_id, rec in records.items():
            rec["vehicle_vc_ratio"] = original_flow_ratios[edge_id]

    manager._effective_lanes = MethodType(effective_lanes, manager)
    manager._capacity = MethodType(storage_capacity, manager)
    manager._traffic = MethodType(flow_traffic, manager)
    manager._apply_downstream_queue_spillback = MethodType(storage_based_spillback, manager)


def install_road_hazard_fusion_policies(engine: Any) -> None:
    manager = getattr(engine, "road_state_manager", None)
    if manager is None:
        return
    config = manager.config

    environment_mode = str(
        getattr(config, "environment_hazard_fusion_mode", "multiplicative")
    ).strip().lower()
    if environment_mode == "max":
        def combine_environment_hazards(self: Any, fire_factor: float, building_factor: float) -> float:
            cap = max(safe_float(getattr(self.config, "hazard_factor_cap", 50.0), 50.0), 1.0)
            return min(max(float(fire_factor), float(building_factor), 1.0), cap)

        manager._combine_hazard_factors = MethodType(combine_environment_hazards, manager)

    traffic_mode = str(
        getattr(config, "traffic_hazard_fusion_mode", "multiplicative")
    ).strip().lower()
    if traffic_mode != "max":
        return

    def dynamic_with_independent_speed_limits(
        self: Any,
        static: dict[str, Any],
        hazard: dict[str, Any],
        traffic: dict[str, Any],
    ) -> dict[str, Any]:
        physical_closed = bool(hazard.get("is_closed_by_physical_fire", False))
        functional_blocked = bool(hazard.get("is_functionally_blocked", False))
        functional_is_closed = bool(getattr(self.config, "functional_block_as_closed_for_routing", False))
        closed = physical_closed or (functional_blocked and functional_is_closed)

        if closed:
            routing_factor = float(self.config.closed_time_s)
            combined_drive_factor = routing_factor
            drive_time = walk_time = routing_factor
        else:
            routing_factor = max(
                safe_float(hazard.get("hazard_factor_for_routing", hazard.get("hazard_factor", 1.0)), 1.0),
                1.0,
            )
            combined_drive_factor = fuse_drive_time_factors(
                routing_factor,
                safe_float(traffic.get("congestion_factor_drive"), 1.0),
                "max",
            )
            drive_time = safe_float(static.get("drive_base_time_s"), 0.0) * combined_drive_factor
            # Vehicle smoke experiments do not justify changing pedestrian speed.
            walk_time = safe_float(static.get("walk_base_time_s"), 0.0) * max(
                safe_float(traffic.get("congestion_factor_walk"), 1.0),
                1.0,
            )

        closed_time = float(self.config.closed_time_s)
        drive_speed = 0.0 if drive_time >= closed_time else static["length_m"] / max(drive_time, 1e-9) * 3.6
        walk_speed = 0.0 if walk_time >= closed_time else static["length_m"] / max(walk_time, 1e-9) * 3.6
        return {
            "is_closed": closed,
            "routing_factor_used": routing_factor if routing_factor < closed_time else closed_time,
            "drive_combined_time_factor": (
                round(float(combined_drive_factor), 4)
                if combined_drive_factor < closed_time
                else closed_time
            ),
            "drive_dynamic_time_s": round(float(drive_time), 4),
            "walk_dynamic_time_s": round(float(walk_time), 4),
            "drive_speed_kph_effective": round(float(drive_speed), 4),
            "walk_speed_kph_effective": round(float(walk_speed), 4),
        }

    manager._dynamic = MethodType(dynamic_with_independent_speed_limits, manager)


def apply_road_capacity_multipliers(engine: Any, multipliers: dict[str, float]) -> None:
    if not multipliers:
        return
    manager = getattr(engine, "road_state_manager", None)
    if manager is None or not hasattr(manager, "_capacity"):
        raise ValueError("road engine does not expose road_state_manager._capacity")

    normalized = {normalize_road_name(name): float(value) for name, value in multipliers.items()}
    original_capacity = manager._capacity
    min_capacity = int(getattr(getattr(manager, "config", None), "min_vehicle_capacity", 1) or 1)

    def patched_capacity(self: Any, static: dict[str, Any]) -> int:
        base_capacity = int(original_capacity(static))
        road_name = normalize_road_name(static.get("road_name") or static.get("name"))
        multiplier = normalized.get(road_name)
        if multiplier is None:
            return base_capacity
        return int(max(min_capacity, round(base_capacity * multiplier)))

    manager._capacity = MethodType(patched_capacity, manager)
    manager.local_road_capacity_multipliers = dict(multipliers)


def apply_road_lane_multipliers(engine: Any, multipliers: dict[str, float]) -> None:
    """Apply road-name effective-lane multipliers to storage and flow capacity."""
    if not multipliers:
        return
    manager = getattr(engine, "road_state_manager", None)
    if manager is None or not hasattr(manager, "_effective_lanes"):
        raise ValueError("Road engine does not expose the flow-model effective-lane policy")

    normalized = {normalize_road_name(name): float(value) for name, value in multipliers.items()}
    invalid = {name: value for name, value in normalized.items() if value <= 0.0}
    if invalid:
        raise ValueError(f"Road lane multipliers must be positive: {invalid}")

    matched_edge_counts: Counter[str] = Counter()
    for static in getattr(manager, "edge_static", {}).values():
        road_name = normalize_road_name(static.get("road_name") or static.get("name"))
        if road_name in normalized:
            matched_edge_counts[road_name] += 1
    missing = sorted(name for name in normalized if matched_edge_counts[name] == 0)
    if missing:
        raise ValueError(f"Road lane multiplier names matched no graph edges: {missing}")

    manager.local_road_lane_multipliers = normalized
    manager.local_road_lane_multiplier_audit = {
        "requested": dict(multipliers),
        "normalized": dict(normalized),
        "matched_edge_counts": dict(matched_edge_counts),
    }


def load_road_supply_timeline(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    if not path.exists():
        raise FileNotFoundError(f"Road-supply timeline not found: {path}")
    rules: list[dict[str, Any]] = []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            rules.append(
                {
                    **row,
                    "start_time": parse_time(str(row["start_time"])),
                    "end_time": parse_time(str(row["end_time"])),
                    "lat_min": safe_float(row.get("lat_min"), float("-inf")),
                    "lat_max": safe_float(row.get("lat_max"), float("inf")),
                    "lon_min": safe_float(row.get("lon_min"), float("-inf")),
                    "lon_max": safe_float(row.get("lon_max"), float("inf")),
                    "outbound_lanes": max(0.1, safe_float(row.get("outbound_lanes"), 1.0)),
                }
            )
    return rules


def _graph_node_key(graph: Any, value: Any) -> Any | None:
    if value in graph.nodes:
        return value
    text = str(value)
    if text in graph.nodes:
        return text
    try:
        number = int(text)
    except ValueError:
        return None
    return number if number in graph.nodes else None


def edge_matches_direction(engine: Any, static: dict[str, Any], direction: str) -> bool:
    direction = str(direction or "any").strip().lower()
    if direction in {"", "any", "both"}:
        return True
    u = _graph_node_key(engine.graph, static.get("u"))
    v = _graph_node_key(engine.graph, static.get("v"))
    if u is None or v is None:
        return False
    u_lat = safe_float(engine.graph.nodes[u].get("y"), 0.0)
    u_lon = safe_float(engine.graph.nodes[u].get("x"), 0.0)
    v_lat = safe_float(engine.graph.nodes[v].get("y"), 0.0)
    v_lon = safe_float(engine.graph.nodes[v].get("x"), 0.0)
    if direction == "southbound":
        return v_lat < u_lat
    if direction == "northbound":
        return v_lat > u_lat
    if direction == "westbound":
        return v_lon < u_lon
    if direction == "eastbound":
        return v_lon > u_lon
    raise ValueError(f"Unsupported road-supply direction: {direction}")


def apply_road_supply_timeline(
    engine: Any,
    rules: list[dict[str, Any]],
    current_time: str,
) -> dict[str, Any]:
    manager = engine.road_state_manager
    active_rules = [
        rule
        for rule in rules
        if rule["start_time"] <= parse_time(current_time) <= rule["end_time"]
    ]
    lane_overrides: dict[str, float] = {}
    rule_ids: dict[str, str] = {}
    matched_by_rule: Counter[str] = Counter()
    for edge_id, static in manager.edge_static.items():
        rep_lat, rep_lon = manager.edge_reppt.get(edge_id, (float("nan"), float("nan")))
        road_name = normalize_road_name(static.get("road_name"))
        for rule in active_rules:
            pattern = normalize_road_name(rule.get("road_name_pattern"))
            if pattern and pattern not in road_name:
                continue
            if not (rule["lat_min"] <= rep_lat <= rule["lat_max"]):
                continue
            if not (rule["lon_min"] <= rep_lon <= rule["lon_max"]):
                continue
            if not edge_matches_direction(engine, static, str(rule.get("direction") or "any")):
                continue
            lane_overrides[str(edge_id)] = float(rule["outbound_lanes"])
            rule_id = str(rule.get("rule_id") or "unnamed_supply_rule")
            rule_ids[str(edge_id)] = rule_id
            matched_by_rule[rule_id] += 1
    manager.active_lane_overrides = lane_overrides
    manager.active_lane_rule_ids = rule_ids
    return {
        "active_rule_count": len(active_rules),
        "overridden_edge_count": len(lane_overrides),
        "matched_edges_by_rule": dict(matched_by_rule),
    }


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_m = 6_371_008.8
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * earth_radius_m * math.asin(min(1.0, math.sqrt(a)))


def nist_property_time(base_date: str, key: str) -> str | None:
    parts = str(key).strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{base_date} {hour:02d}:{minute:02d}:00"


def graph_edge_id(u: Any, v: Any, key: Any, data: dict[str, Any]) -> str:
    return str(data.get("edge_id") or f"{u}|{v}|{key}")


def load_nist_intersection_block_overrides(
    intersection_points_path: Path | None,
    engine: Any,
    mapping_tolerance_m: float,
    node_radius_m: float,
    base_date: str = "2018-11-08",
) -> tuple[
    dict[tuple[str, str], int],
    dict[tuple[str, Any], int],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    if intersection_points_path is None:
        return {}, {}, [], []

    payload = load_json(intersection_points_path)
    features = payload.get("features") or []
    graph_nodes: list[tuple[Any, float, float]] = []
    for node_id, data in engine.graph.nodes(data=True):
        lon = safe_float(data.get("x"), float("nan"))
        lat = safe_float(data.get("y"), float("nan"))
        if math.isfinite(lat) and math.isfinite(lon):
            graph_nodes.append((node_id, lat, lon))

    edge_overrides: dict[tuple[str, str], int] = {}
    node_overrides: dict[tuple[str, Any], int] = {}
    mapping_rows: list[dict[str, Any]] = []
    point_state_rows: list[dict[str, Any]] = []
    for feature in features:
        properties = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates") or []
        if len(coordinates) < 2:
            continue
        lon = safe_float(coordinates[0], float("nan"))
        lat = safe_float(coordinates[1], float("nan"))
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue

        node_distances = [
            (haversine_distance_m(lat, lon, node_lat, node_lon), node_id)
            for node_id, node_lat, node_lon in graph_nodes
        ]
        if not node_distances:
            continue
        node_distances.sort(key=lambda item: item[0])
        nearest_distance_m, nearest_node_id = node_distances[0]
        mapped_nodes = [node_id for distance_m, node_id in node_distances if distance_m <= node_radius_m]
        if not mapped_nodes and nearest_distance_m <= mapping_tolerance_m:
            mapped_nodes = [nearest_node_id]

        blocked_cells: list[tuple[str, int]] = []
        for key, value in properties.items():
            time_str = nist_property_time(base_date, str(key))
            if time_str is None:
                continue
            category = int(safe_float(value, 0.0))
            if category >= 6:
                blocked_cells.append((time_str, category))

        inbound_edge_ids: set[str] = set()
        for node_id in mapped_nodes:
            for u, v, key, data in engine.graph.in_edges(node_id, keys=True, data=True):
                inbound_edge_ids.add(graph_edge_id(u, v, key, data))

        for time_str, category in blocked_cells:
            for edge_id in inbound_edge_ids:
                override_key = (time_str, edge_id)
                edge_overrides[override_key] = max(category, edge_overrides.get(override_key, 0))
            for node_id in mapped_nodes:
                override_key = (time_str, node_id)
                node_overrides[override_key] = max(category, node_overrides.get(override_key, 0))
            point_state_rows.append(
                {
                    "time": time_str,
                    "intersection_id": str(properties.get("intersection_id") or ""),
                    "main_road": str(properties.get("main_road") or ""),
                    "cross_street": str(properties.get("cross_street") or ""),
                    "category": category,
                    "mapped_node_ids": ";".join(str(node_id) for node_id in mapped_nodes),
                    "mapped_node_count": len(mapped_nodes),
                    "routing_applied": bool(mapped_nodes),
                }
            )

        mapping_rows.append({
            "intersection_id": str(properties.get("intersection_id") or ""),
            "main_road": str(properties.get("main_road") or ""),
            "cross_street": str(properties.get("cross_street") or ""),
            "longitude": lon,
            "latitude": lat,
            "nearest_node_id": str(nearest_node_id),
            "nearest_node_distance_m": round(nearest_distance_m, 3),
            "mapped_node_ids": ";".join(str(node_id) for node_id in mapped_nodes),
            "mapped_node_count": len(mapped_nodes),
            "inbound_edge_ids": ";".join(sorted(inbound_edge_ids)),
            "inbound_edge_count": len(inbound_edge_ids),
            "blocked_time_cells": len(blocked_cells),
            "mapping_status": "mapped" if mapped_nodes else "outside_tolerance",
        })
    return edge_overrides, node_overrides, mapping_rows, point_state_rows


def apply_nist_node_block_overrides(
    engine: Any,
    node_overrides: dict[tuple[str, Any], int],
    time_str: str,
) -> tuple[dict[str, int], set[str]]:
    """Apply node blocks only to routing weights, without mutating edge road state."""
    closed_time_s = float(getattr(engine.road_state_manager.config, "closed_time_s", 1e12))
    counts = {"class6_nodes": 0, "class7_nodes": 0, "routing_inbound_edges": 0}
    active_nodes: set[str] = set()
    touched_edges: set[str] = set()
    for (event_time, raw_node_id), category in node_overrides.items():
        if event_time != time_str or int(category) < 6:
            continue
        try:
            node_id = resolve_graph_node(engine.graph, raw_node_id)
        except KeyError:
            continue
        active_nodes.add(str(node_id))
        if int(category) >= 7:
            counts["class7_nodes"] += 1
        else:
            counts["class6_nodes"] += 1
        for u, v, key, data in engine.graph.in_edges(node_id, keys=True, data=True):
            edge_id = graph_edge_id(u, v, key, data)
            data["drive_dynamic_time"] = closed_time_s
            data["node_blocked_for_routing"] = True
            data["node_block_category"] = int(category)
            touched_edges.add(edge_id)
    counts["routing_inbound_edges"] = len(touched_edges)
    return counts, active_nodes


def set_graph_edge_state_from_record(engine: Any, edge_id: str, rec: dict[str, Any]) -> None:
    closed_time_s = float(getattr(engine.road_state_manager.config, "closed_time_s", 1e12))
    for u, v, key, data in engine.graph.edges(keys=True, data=True):
        data_edge_id = data.get("edge_id") or f"{u}|{v}|{key}"
        if str(data_edge_id) != str(edge_id):
            continue
        data["is_closed"] = rec.get("is_closed")
        data["is_closed_by_fire"] = rec.get("is_closed_by_fire")
        data["is_closed_by_physical_fire"] = rec.get("is_closed_by_physical_fire")
        data["is_functionally_blocked"] = rec.get("is_functionally_blocked")
        data["is_closed_by_functional_fire_risk"] = rec.get("is_closed_by_functional_fire_risk")
        data["closure_class"] = rec.get("closure_class")
        data["closure_cause"] = rec.get("closure_cause")
        data["hazard_level"] = rec.get("hazard_level")
        data["hazard_factor"] = rec.get("hazard_factor")
        data["hazard_factor_for_routing"] = rec.get("hazard_factor_for_routing", rec.get("hazard_factor"))
        data["drive_dynamic_time"] = rec.get("drive_dynamic_time_s", closed_time_s)
        data["walk_dynamic_time"] = rec.get("walk_dynamic_time_s", closed_time_s)
        return


def apply_nist_block_overrides(
    engine: Any,
    road_state: dict[str, dict[str, Any]],
    block_overrides: dict[tuple[str, str], int],
    time_str: str,
) -> dict[str, int]:
    closed_time_s = float(getattr(engine.road_state_manager.config, "closed_time_s", 1e12))
    counts = {"class6_edges": 0, "class7_edges": 0}
    for edge_id, rec in road_state.items():
        category = int(block_overrides.get((time_str, edge_id), 0))
        if category < 6:
            continue
        if category >= 7:
            rec["is_closed"] = True
            rec["is_closed_by_fire"] = True
            rec["is_closed_by_physical_fire"] = True
            rec["is_functionally_blocked"] = False
            rec["is_closed_by_functional_fire_risk"] = False
            rec["closure_class"] = 7
            rec["closure_cause"] = "nist_observed_fire_block"
            rec["hazard_level"] = "closed"
            rec["hazard_factor"] = max(safe_float(rec.get("hazard_factor"), 1.0), closed_time_s)
            rec["hazard_factor_for_routing"] = closed_time_s
            rec["drive_dynamic_time_s"] = closed_time_s
            counts["class7_edges"] += 1
        else:
            rec["is_closed"] = True
            rec["is_closed_by_fire"] = False
            rec["is_closed_by_physical_fire"] = False
            rec["is_functionally_blocked"] = True
            rec["is_closed_by_functional_fire_risk"] = True
            rec["closure_class"] = 6
            rec["closure_cause"] = "nist_observed_nonfire_block"
            rec["hazard_level"] = "blocked_other"
            rec["hazard_factor"] = max(safe_float(rec.get("hazard_factor"), 1.0), closed_time_s)
            rec["hazard_factor_for_routing"] = closed_time_s
            rec["drive_dynamic_time_s"] = closed_time_s
            counts["class6_edges"] += 1
        set_graph_edge_state_from_record(engine, edge_id, rec)
    return counts


def build_fire_runtime(
    environment_dir: Path,
    simulation_start_time: str,
    activation_time: str,
    time_step_minutes: int,
    fire_spread_data_dir: Path | None = None,
    building_burn_data_path: Path | None = None,
    building_location_data_path: Path | None = None,
):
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
            f"'{missing}' is not installed in this Python environment."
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


def frame_fire_summary(frame: Any | None) -> dict[str, int]:
    if frame is None:
        return {
            "has_fire_frame": 0,
            "active_fire_cells": 0,
            "affected_fire_cells": 0,
            "burning_buildings": 0,
        }

    active_cells = 0
    affected_cells = 0
    grid = getattr(frame, "fire_grid", None)
    if grid is not None:
        # Deliberately avoid importing numpy in this adapter; ndarray supports
        # elementwise comparisons and sum in the runtime environment.
        active_cells = int((grid == 1).sum())
        affected_cells = int((grid == 2).sum())

    building_fire = getattr(frame, "building_fire", None) or []
    burning = 0
    for rec in building_fire:
        if not isinstance(rec, dict):
            continue
        if bool(rec.get("on_fire")) or str(rec.get("state", "")).lower() in {"ignite", "fire"}:
            burning += 1

    return {
        "has_fire_frame": 1,
        "active_fire_cells": active_cells,
        "affected_fire_cells": affected_cells,
        "burning_buildings": burning,
    }


def load_departures(
    path: Path,
    limit_vehicles: int | None = None,
    vehicle_weight_override: float | None = None,
) -> list[RoadVehicle]:
    rows: list[dict[str, str]] = []
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows.extend(reader)

    rows.sort(key=lambda r: (r.get("time") or "", r.get("vehicle_id") or ""))
    if limit_vehicles is not None:
        rows = rows[: max(0, int(limit_vehicles))]

    vehicles: list[RoadVehicle] = []
    for row in rows:
        lat = safe_float(row.get("origin_lat"), default=float("nan"))
        lon = safe_float(row.get("origin_lon"), default=float("nan"))
        if lat != lat or lon != lon:
            continue
        origin = {
            "lat": lat,
            "lon": lon,
            "x": safe_float(row.get("origin_x"), default=0.0),
            "y": safe_float(row.get("origin_y"), default=0.0),
        }
        weight = (
            float(vehicle_weight_override)
            if vehicle_weight_override is not None
            else safe_float(row.get("vehicle_weight"), default=1.0)
        )
        vehicle = RoadVehicle(
            vehicle_id=str(row.get("vehicle_id") or ""),
            household_id=str(row.get("household_id") or ""),
            origin=origin,
            location={"lat": lat, "lon": lon},
            departure_time=str(row.get("time") or ""),
            passenger_count=safe_int(row.get("passenger_count"), default=0),
            onboard_passenger_count=safe_int(
                row.get("onboard_passenger_count"),
                default=safe_int(row.get("passenger_count"), default=0),
            ),
            pickup_passenger_count=safe_int(row.get("pickup_person_count"), default=0),
            vehicle_weight=weight,
            household_archetype_id=row.get("household_archetype_id") or None,
            destination_name=row.get("destination_name") or None,
            destination_type=row.get("destination_type") or None,
            route_risk_aversion=max(0.0, min(1.0, safe_float(row.get("route_risk_aversion"), 0.5))),
            pickup_route_required=safe_bool(row.get("pickup_route_required"), False),
            pickup_service_ready_time=row.get("pickup_service_ready_time") or None,
        )
        vehicle.navigation_state.vehicle_weight = weight
        vehicle.navigation_state.pedestrian_weight = max(1.0, vehicle.onboard_passenger_count * weight)
        pickup_lat = safe_float(row.get("pickup_stop_lat"), float("nan"))
        pickup_lon = safe_float(row.get("pickup_stop_lon"), float("nan"))
        if vehicle.pickup_route_required and pickup_lat == pickup_lat and pickup_lon == pickup_lon:
            vehicle.pickup_stop = {"lat": pickup_lat, "lon": pickup_lon}
            vehicle.trip_phase = "to_pickup"
        else:
            vehicle.pickup_route_required = False
        vehicles.append(vehicle)
    return vehicles


def group_departures(vehicles: list[RoadVehicle]) -> dict[str, list[RoadVehicle]]:
    grouped: dict[str, list[RoadVehicle]] = defaultdict(list)
    for vehicle in vehicles:
        grouped[vehicle.departure_time].append(vehicle)
    return dict(grouped)


def vehicles_due_for_departure(
    vehicles: list[RoadVehicle],
    current_time: str,
) -> list[RoadVehicle]:
    current = parse_time(current_time)
    return [
        vehicle for vehicle in vehicles
        if vehicle.status == "PENDING" and parse_time(vehicle.departure_time) <= current
    ]


def normalize_route_object(route_obj: Any) -> dict[str, Any]:
    route = []
    for point in getattr(route_obj, "route", []) or []:
        if not isinstance(point, dict):
            continue
        lat = point.get("lat")
        lon = point.get("lon", point.get("lng"))
        if lat is None or lon is None:
            continue
        item = dict(point)
        item["lat"] = float(lat)
        item["lon"] = float(lon)
        item["lng"] = float(lon)
        route.append(item)

    return {
        "status": getattr(route_obj, "status", "error"),
        "route": route,
        "distance": getattr(route_obj, "distance", None),
        "eta_minutes": getattr(route_obj, "eta_minutes", None),
        "message": getattr(route_obj, "message", None),
        "destination": getattr(route_obj, "destination", None) or {},
        "meta": getattr(route_obj, "meta", {}) or {},
    }


def candidate_destination_names(engine: Any, location: dict[str, float], fixed_name: str | None) -> list[str | None]:
    if fixed_name:
        names: list[str | None] = [fixed_name]
    else:
        names = []

    try:
        candidates = engine.get_safe_destination_candidates(location)
    except Exception:
        candidates = []

    for candidate in candidates:
        if str(candidate.get("type", "")).lower() not in {"exit", "safe_exit", "evac_exit"}:
            continue
        name = candidate.get("name")
        if name and name not in names:
            names.append(str(name))

    if not names:
        names.append(None)
    return names


def plan_vehicle_route(
    engine: Any,
    vehicle: RoadVehicle,
    current_time: str,
    interval_min: int,
    fixed_destination_name: str | None,
    allow_alternative_exits: bool,
    wait_on_failure: bool = False,
    replan_reason: str | None = None,
    travel_mode: str = "drive",
    destination_location: dict[str, float] | None = None,
    destination_type: str = "exit",
    multi_path_config: dict[str, Any] | None = None,
    multi_path_counts: Counter[str] | None = None,
) -> bool:
    walking = str(travel_mode).lower() in {"walk", "foot", "pedestrian"}
    destinations = candidate_destination_names(engine, vehicle.location, fixed_destination_name)
    if fixed_destination_name and not allow_alternative_exits:
        destinations = [fixed_destination_name]
    if destination_location is not None:
        destinations = [fixed_destination_name or destination_type]

    last_payload: dict[str, Any] | None = None
    for destination_name in destinations:
        if destination_location is not None:
            destination = SimpleNamespace(
                name=str(destination_name or destination_type),
                type=destination_type,
                poi_type=destination_type,
                lat=float(destination_location["lat"]),
                lon=float(destination_location["lon"]),
                resolved_by="explicit_runtime_coordinate",
            )
            route_obj = engine.plan_route(
                current_location={"lat": vehicle.location["lat"], "lon": vehicle.location["lon"]},
                destination=destination,
                interval_min=interval_min,
                travel_mode="walk" if walking else "drive",
                current_edge_id=vehicle.navigation_state.current_edge_id,
            )
        else:
            route_obj = engine.plan_route_by_name(
                current_location={"lat": vehicle.location["lat"], "lon": vehicle.location["lon"]},
                dest_name=destination_name,
                interval_min=interval_min,
                travel_mode="walk" if walking else "drive",
                allow_nearest_exit_fallback=True,
                current_edge_id=vehicle.navigation_state.current_edge_id,
            )
        payload = normalize_route_object(route_obj)
        last_payload = payload
        if payload["status"] in {"success", "already_at_destination"}:
            config = multi_path_config or {}
            multi_path_eligible = (
                payload["status"] == "success"
                and not walking
                and str(destination_type).lower() == "exit"
                and destination_location is None
                and replan_reason is None
                and int(config.get("candidate_count", 1)) > 1
            )
            if multi_path_eligible:
                candidates, generation_counts = build_multi_path_candidates(
                    engine,
                    payload,
                    interval_min=interval_min,
                    travel_mode=travel_mode,
                    candidate_count=int(config.get("candidate_count", 1)),
                    overlap_penalty=safe_float(config.get("overlap_penalty"), 0.35),
                    max_cost_ratio=safe_float(config.get("max_cost_ratio"), 1.35),
                )
                selected_index, diagnostics = select_multi_path_candidate(
                    candidates,
                    vehicle=vehicle,
                    current_time=current_time,
                    logit_scale=safe_float(config.get("logit_scale"), 0.0),
                    familiarity_weight=safe_float(config.get("familiarity_weight"), 0.0),
                    random_seed=safe_int(config.get("random_seed"), 20181108),
                )
                payload = candidates[selected_index]
                selected_diagnostic = diagnostics[selected_index]
                payload["meta"] = {
                    **(payload.get("meta") or {}),
                    "route_choice_mode": "deterministic_gumbel_multi_path",
                    "route_choice_candidate_count": len(candidates),
                    "route_choice_selected_index": selected_index,
                    "route_choice_selected_cost_ratio": selected_diagnostic["cost_ratio"],
                    "route_choice_selected_baseline_overlap": selected_diagnostic["baseline_overlap"],
                }
                if multi_path_counts is not None:
                    multi_path_counts.update(generation_counts)
                    multi_path_counts["eligible_initial_routes"] += 1
                    multi_path_counts[f"selected_index::{selected_index}"] += 1
                    multi_path_counts["selected_alternative"] += int(selected_index > 0)
                    multi_path_counts["selected_cost_ratio_sum"] += selected_diagnostic["cost_ratio"]
                    multi_path_counts["selected_baseline_overlap_sum"] += selected_diagnostic["baseline_overlap"]
            elif multi_path_counts is not None and int(config.get("candidate_count", 1)) > 1:
                multi_path_counts["ineligible_route_calls"] += 1
            apply_route_payload(vehicle, payload, current_time, travel_mode=travel_mode)
            if replan_reason:
                vehicle.navigation_state.last_replan_reason = replan_reason
            return True

    payload = last_payload or {
        "status": "route_not_attempted",
        "message": "No destination candidates were available.",
        "route": [],
        "meta": {},
        "destination": {},
    }
    route_message = str(payload.get("message") or "")
    nav = vehicle.navigation_state
    if wait_on_failure:
        vehicle.status = "WALKING" if walking else "EVACUATING"
        vehicle.route_status = "blocked_waiting"
        vehicle.route_message = route_message
        vehicle.trajectory_queue = []
        nav.active = True
        nav.last_replan_reason = replan_reason or route_message
        vehicle.blocked_since = vehicle.blocked_since or current_time
        return False

    vehicle.status = "ROUTE_FAILED"
    vehicle.route_status = str(payload.get("status"))
    vehicle.route_message = route_message
    nav.active = False
    nav.last_replan_reason = route_message
    return False


def apply_route_payload(
    vehicle: RoadVehicle,
    payload: dict[str, Any],
    current_time: str,
    travel_mode: str = "drive",
) -> None:
    destination = payload.get("destination") or {}
    if payload.get("status") == "already_at_destination":
        nav = vehicle.navigation_state
        nav.destination_name = destination.get("name")
        nav.destination_type = destination.get("type") or "exit"
        nav.travel_mode = "walk" if str(travel_mode).lower() in {"walk", "foot", "pedestrian"} else "drive"
        nav.mode = nav.travel_mode
        mark_escaped(vehicle, current_time)
        vehicle.route_status = "already_at_destination"
        return

    route_edges = (payload.get("meta") or {}).get("route_edges") or []
    trajectory = list(payload.get("route") or [])

    walking = str(travel_mode).lower() in {"walk", "foot", "pedestrian"}
    vehicle.status = "WALKING" if walking else "EVACUATING"
    vehicle.route_status = str(payload.get("status") or "success")
    vehicle.route_message = str(payload.get("message") or "")
    vehicle.trajectory_queue = trajectory
    nav = vehicle.navigation_state
    nav.active = True
    nav.travel_mode = "walk" if walking else "drive"
    nav.mode = nav.travel_mode
    nav.destination_name = destination.get("name")
    nav.destination_type = destination.get("type") or "exit"
    nav.destination_lat = destination.get("lat")
    nav.destination_lon = destination.get("lon")
    nav.planned_at = current_time
    nav.route_distance_m = payload.get("distance")
    nav.route_eta_min = payload.get("eta_minutes")
    nav.route_edges = route_edges
    nav.planned_route_cost_s = sum(safe_float(edge.get("travel_time_s"), 0.0) for edge in route_edges)
    nav.last_replan_time = current_time
    route_meta = payload.get("meta") or {}
    if route_meta.get("route_choice_mode"):
        nav.initial_route_choice_mode = str(route_meta["route_choice_mode"])
        nav.initial_route_candidate_count = safe_int(route_meta.get("route_choice_candidate_count"), 1)
        nav.initial_route_selected_index = safe_int(route_meta.get("route_choice_selected_index"), 0)
        nav.initial_route_selected_cost_ratio = safe_float(
            route_meta.get("route_choice_selected_cost_ratio"),
            1.0,
        )
    nav.current_edge_index = 0
    nav.distance_on_edge_m = 0.0
    if route_edges:
        nav.current_edge_id = route_edges[0].get("edge_id")
        nav.current_road_name = route_edges[0].get("road_name")
    elif trajectory:
        nav.current_edge_id = trajectory[0].get("edge_id")
        nav.current_road_name = trajectory[0].get("road_name")
    vehicle.blocked_since = None


def sync_navigation_edge_from_waypoint(vehicle: RoadVehicle, point: dict[str, Any]) -> None:
    edge_id = point.get("edge_id")
    if not edge_id:
        return

    nav = vehicle.navigation_state
    nav.current_edge_id = edge_id
    nav.current_road_name = point.get("road_name")

    for idx, edge in enumerate(nav.route_edges):
        if edge.get("edge_id") != edge_id:
            continue
        nav.current_edge_index = idx
        cum_distance_m = point.get("cum_distance_m")
        edge_start_m = edge.get("start_cum_distance_m")
        if cum_distance_m is not None and edge_start_m is not None:
            nav.distance_on_edge_m = max(0.0, float(cum_distance_m) - float(edge_start_m))
        return


def mark_escaped(vehicle: RoadVehicle, current_time: str) -> None:
    nav = vehicle.navigation_state
    destination_type = str(nav.destination_type or "exit").lower()
    if destination_type == "pickup" or vehicle.trip_phase == "to_pickup":
        vehicle.status = "AT_PICKUP"
        vehicle.trip_phase = "pickup_service"
        vehicle.pickup_completed_time = current_time
        vehicle.onboard_passenger_count = vehicle.passenger_count
        vehicle.route_status = "arrived_at_pickup"
    elif destination_type == "local_safety":
        vehicle.status = "SAFE_AT_TRA"
        vehicle.escape_time = current_time
        vehicle.trip_phase = "local_safety"
        vehicle.local_safety_name = nav.destination_name
        vehicle.route_status = "reached_local_safety_on_foot"
    elif str(nav.travel_mode or nav.mode).lower() in {"walk", "foot", "pedestrian"}:
        vehicle.status = "ESCAPED_ON_FOOT"
        vehicle.escape_time = current_time
        vehicle.trip_phase = "escaped_on_foot"
        vehicle.route_status = "escaped_on_foot"
    else:
        vehicle.status = "ESCAPED"
        vehicle.escape_time = current_time
        vehicle.trip_phase = "escaped_by_vehicle"
    vehicle.trajectory_queue = []
    nav.active = False
    nav.current_edge_id = None
    nav.current_road_name = None
    nav.distance_on_edge_m = 0.0


def advance_vehicle_one_waypoint(vehicle: RoadVehicle, current_time: str) -> bool:
    if vehicle.status not in {"EVACUATING", "WALKING"}:
        return False
    if vehicle.route_status == "blocked_waiting":
        return False
    if not vehicle.trajectory_queue:
        mark_escaped(vehicle, current_time)
        return True

    while vehicle.trajectory_queue:
        point = vehicle.trajectory_queue.pop(0)
        lat = point.get("lat")
        lon = point.get("lon", point.get("lng"))
        if lat is None or lon is None:
            continue

        lat = float(lat)
        lon = float(lon)
        same_as_current = (
            abs(lat - float(vehicle.location["lat"])) < 1e-9
            and abs(lon - float(vehicle.location["lon"])) < 1e-9
        )
        if same_as_current:
            continue

        previous_edge_index = int(vehicle.navigation_state.current_edge_index or 0)
        previous_edge_id = vehicle.navigation_state.current_edge_id
        vehicle.location["lat"] = lat
        vehicle.location["lon"] = lon
        vehicle.navigation_state.next_waypoint_idx += 1
        sync_navigation_edge_from_waypoint(vehicle, point)
        current_edge_index = int(vehicle.navigation_state.current_edge_index or 0)
        if vehicle.navigation_state.route_edges:
            start = max(0, previous_edge_index)
            end = min(len(vehicle.navigation_state.route_edges) - 1, current_edge_index)
            entered = [
                str(edge.get("edge_id"))
                for edge in vehicle.navigation_state.route_edges[start : end + 1]
                if edge.get("edge_id") and str(edge.get("edge_id")) != str(previous_edge_id or "")
            ]
            vehicle.interval_entered_edge_ids.extend(entered)

        if not vehicle.trajectory_queue:
            mark_escaped(vehicle, current_time)
        return True

    mark_escaped(vehicle, current_time)
    return True


def remaining_closed_route_edges(
    vehicle: RoadVehicle,
    road_state: dict[str, dict[str, Any]],
) -> list[str]:
    nav = vehicle.navigation_state
    start_index = max(0, int(nav.current_edge_index or 0))
    closed: list[str] = []
    walking = str(nav.travel_mode or nav.mode).lower() in {"walk", "foot", "pedestrian"}
    for edge in nav.route_edges[start_index:]:
        edge_id = str(edge.get("edge_id") or "")
        if not edge_id:
            continue
        rec = road_state.get(edge_id) or {}
        if walking:
            closed_time_s = 1e12
            edge_closed = safe_float(rec.get("walk_dynamic_time_s"), 0.0) >= closed_time_s
        else:
            edge_closed = bool(rec.get("is_closed"))
        if edge_closed:
            closed.append(edge_id)
    return closed


def route_edge_target_node(edge: dict[str, Any]) -> str | None:
    for key in ("v", "to_node", "target"):
        value = edge.get(key)
        if value not in (None, ""):
            return str(value)
    edge_id = str(edge.get("edge_id") or "")
    parts = edge_id.split("|")
    return parts[1] if len(parts) >= 2 and parts[1] else None


def remaining_blocked_route_nodes(
    vehicle: RoadVehicle,
    blocked_node_ids: set[str],
) -> list[str]:
    if not blocked_node_ids:
        return []
    nav = vehicle.navigation_state
    start_index = max(0, int(nav.current_edge_index or 0))
    blocked: list[str] = []
    for edge in nav.route_edges[start_index:]:
        target = route_edge_target_node(edge)
        if target is not None and target in blocked_node_ids and target not in blocked:
            blocked.append(target)
    return blocked


def remaining_route_cost_s(
    vehicle: RoadVehicle,
    road_state: dict[str, dict[str, Any]],
) -> float:
    nav = vehicle.navigation_state
    start_index = max(0, int(nav.current_edge_index or 0))
    walking = str(nav.travel_mode or nav.mode).lower() in {"walk", "foot", "pedestrian"}
    field = "walk_dynamic_time_s" if walking else "drive_dynamic_time_s"
    total = 0.0
    for edge in nav.route_edges[start_index:]:
        edge_id = str(edge.get("edge_id") or "")
        rec = road_state.get(edge_id) or {}
        total += safe_float(rec.get(field), safe_float(edge.get("travel_time_s"), 0.0))
    return total


def should_replan_for_cost_change(
    vehicle: RoadVehicle,
    road_state: dict[str, dict[str, Any]],
    current_time: str,
    base_relative_threshold: float,
    minimum_replan_interval_min: float,
    archetype_profiles: dict[str, dict[str, Any]] | None = None,
    deterioration_only: bool = False,
) -> tuple[bool, float]:
    nav = vehicle.navigation_state
    if vehicle.route_status == "blocked_waiting" or not nav.route_edges:
        return False, 1.0
    profile = dynamic_replan_profile(vehicle, archetype_profiles)
    if nav.last_replan_time:
        elapsed = (parse_time(current_time) - parse_time(nav.last_replan_time)).total_seconds() / 60.0
        effective_interval = minimum_replan_interval_min * profile["interval_multiplier"]
        if elapsed < effective_interval:
            return False, 1.0
    start_index = max(0, int(nav.current_edge_index or 0))
    planned = sum(
        safe_float(edge.get("travel_time_s"), 0.0)
        for edge in nav.route_edges[start_index:]
    )
    if planned <= 0.0:
        planned = max(safe_float(nav.planned_route_cost_s), 0.0)
    current = remaining_route_cost_s(vehicle, road_state)
    if planned <= 0.0 or current <= 0.0:
        return False, 1.0
    ratio = current / planned
    risk = max(0.0, min(1.0, vehicle.route_risk_aversion))
    threshold = max(
        0.05,
        base_relative_threshold
        * (1.25 - 0.5 * risk)
        * profile["threshold_multiplier"],
    )
    changed_enough = (
        ratio >= 1.0 + threshold
        if deterioration_only
        else abs(ratio - 1.0) >= threshold
    )
    if not changed_enough:
        return False, ratio
    information_draw = stable_unit_interval(
        "dynamic_replan_information",
        vehicle.vehicle_id,
        current_time,
    )
    return information_draw < profile["information_probability"], ratio


def load_local_safety_points(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    payload = load_json(path)
    points = payload.get("points", payload) if isinstance(payload, dict) else payload
    return [dict(point) for point in points or [] if isinstance(point, dict)]


def nearest_available_local_safety(
    vehicle: RoadVehicle,
    current_time: str,
    points: list[dict[str, Any]],
    max_distance_m: float,
) -> tuple[dict[str, Any] | None, float | None]:
    candidates: list[tuple[float, dict[str, Any]]] = []
    for point in points:
        available_from = point.get("available_from")
        if available_from and parse_time(current_time) < parse_time(str(available_from)):
            continue
        distance = haversine_distance_m(
            float(vehicle.location["lat"]),
            float(vehicle.location["lon"]),
            safe_float(point.get("lat"), float("nan")),
            safe_float(point.get("lon"), float("nan")),
        )
        if distance <= max_distance_m:
            candidates.append((distance, point))
    if not candidates:
        return None, None
    distance, point = min(candidates, key=lambda item: (item[0], str(item[1].get("name") or "")))
    return point, distance


def abandon_vehicle_to_local_safety(
    engine: Any,
    vehicle: RoadVehicle,
    current_time: str,
    interval_min: int,
    safety_points: list[dict[str, Any]],
    max_walk_distance_m: float,
) -> bool:
    point, straight_line_distance = nearest_available_local_safety(
        vehicle,
        current_time,
        safety_points,
        max_walk_distance_m,
    )
    if point is None:
        return False
    success = plan_vehicle_route(
        engine,
        vehicle,
        current_time=current_time,
        interval_min=interval_min,
        fixed_destination_name=str(point.get("name") or "local_safety"),
        allow_alternative_exits=False,
        wait_on_failure=False,
        replan_reason="vehicle abandoned after sustained no-route wait",
        travel_mode="walk",
        destination_location={"lat": float(point["lat"]), "lon": float(point["lon"])},
        destination_type="local_safety",
    )
    if not success:
        return False
    vehicle.abandoned_vehicle = True
    vehicle.abandonment_time = current_time
    vehicle.abandonment_reason = "blocked_wait_threshold_and_local_safety_within_range"
    vehicle.trip_phase = "walking_to_local_safety"
    vehicle.local_safety_name = str(point.get("name") or "local_safety")
    vehicle.route_status = "walking_after_vehicle_abandonment"
    onboard_count = (
        vehicle.onboard_passenger_count
        if vehicle.onboard_passenger_count > 0
        else vehicle.passenger_count
    )
    vehicle.navigation_state.pedestrian_weight = max(
        1.0,
        float(max(1, onboard_count)) * vehicle.vehicle_weight,
    )
    vehicle.navigation_state.last_replan_reason = (
        f"abandoned vehicle; local safety {vehicle.local_safety_name}; "
        f"straight-line distance {round(float(straight_line_distance or 0.0), 1)} m"
    )
    return True


def active_traffic_agents(vehicles: list[RoadVehicle]) -> list[RoadVehicle]:
    return [
        vehicle
        for vehicle in vehicles
        if vehicle.status in {"EVACUATING", "WALKING"} and vehicle.navigation_state.current_edge_id
    ]


def is_escaped_status(status: str) -> bool:
    return str(status) in {"ESCAPED", "ESCAPED_ON_FOOT"}


def is_life_safe_status(status: str) -> bool:
    return is_escaped_status(status) or str(status) == "SAFE_AT_TRA"


def road_state_summary(road_state: dict[str, dict[str, Any]]) -> dict[str, int]:
    return {
        "edges": len(road_state),
        "closed_edges": sum(1 for rec in road_state.values() if rec.get("is_closed")),
        "functional_blocked_edges": sum(1 for rec in road_state.values() if rec.get("is_functionally_blocked")),
        "high_or_worse_edges": sum(
            1
            for rec in road_state.values()
            if rec.get("hazard_level") in {"high", "extreme", "closed"}
        ),
    }


def nonzero_edge_rows(time_str: str, road_state: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for edge_id, rec in road_state.items():
        vehicle_count = safe_float(rec.get("vehicle_count"), default=0.0)
        pedestrian_count = safe_float(rec.get("pedestrian_count"), default=0.0)
        if vehicle_count <= 0 and pedestrian_count <= 0:
            continue
        rows.append({
            "time": time_str,
            "edge_id": edge_id,
            "road_name": rec.get("road_name"),
            "vehicle_count": vehicle_count,
            "vehicle_agent_count": rec.get("vehicle_agent_count"),
            "vehicle_capacity_count": rec.get("vehicle_capacity_count"),
            "vehicle_vc_ratio": rec.get("vehicle_vc_ratio"),
            "effective_lanes": rec.get("effective_lanes"),
            "vehicle_storage_capacity_count": rec.get("vehicle_storage_capacity_count"),
            "vehicle_storage_ratio": rec.get("vehicle_storage_ratio"),
            "vehicle_flow_capacity_vph": rec.get("vehicle_flow_capacity_vph"),
            "vehicle_entry_flow_vph": rec.get("vehicle_entry_flow_vph"),
            "active_lane_rule_id": rec.get("active_lane_rule_id"),
            "pedestrian_agent_count": rec.get("pedestrian_agent_count"),
            "pedestrian_count": pedestrian_count,
            "drive_dynamic_time_s": rec.get("drive_dynamic_time_s"),
            "walk_dynamic_time_s": rec.get("walk_dynamic_time_s"),
            "congestion_factor_drive": rec.get("congestion_factor_drive"),
            "congestion_factor_walk": rec.get("congestion_factor_walk"),
            "downstream_queue_factor_drive": rec.get("downstream_queue_factor_drive"),
            "fire_grid_hazard_factor": rec.get("fire_grid_hazard_factor"),
            "building_hazard_factor": rec.get("building_hazard_factor"),
            "hazard_factor": rec.get("hazard_factor"),
            "routing_factor_used": rec.get("routing_factor_used"),
            "drive_combined_time_factor": rec.get("drive_combined_time_factor"),
            "is_closed": rec.get("is_closed"),
            "hazard_level": rec.get("hazard_level"),
        })
    return rows


def full_road_state_rows(time_str: str, road_state: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for edge_id, rec in road_state.items():
        rows.append({
            "time": time_str,
            "edge_id": edge_id,
            "road_name": rec.get("road_name"),
            "vehicle_count": safe_float(rec.get("vehicle_count"), default=0.0),
            "vehicle_agent_count": rec.get("vehicle_agent_count"),
            "vehicle_capacity_count": rec.get("vehicle_capacity_count"),
            "vehicle_vc_ratio": rec.get("vehicle_vc_ratio"),
            "effective_lanes": rec.get("effective_lanes"),
            "vehicle_storage_capacity_count": rec.get("vehicle_storage_capacity_count"),
            "vehicle_storage_ratio": rec.get("vehicle_storage_ratio"),
            "vehicle_flow_capacity_vph": rec.get("vehicle_flow_capacity_vph"),
            "vehicle_entry_flow_vph": rec.get("vehicle_entry_flow_vph"),
            "active_lane_rule_id": rec.get("active_lane_rule_id"),
            "pedestrian_agent_count": rec.get("pedestrian_agent_count"),
            "pedestrian_count": rec.get("pedestrian_count"),
            "drive_dynamic_time_s": rec.get("drive_dynamic_time_s"),
            "walk_dynamic_time_s": rec.get("walk_dynamic_time_s"),
            "congestion_factor_drive": rec.get("congestion_factor_drive"),
            "congestion_factor_walk": rec.get("congestion_factor_walk"),
            "downstream_queue_factor_drive": rec.get("downstream_queue_factor_drive"),
            "is_closed": rec.get("is_closed"),
            "is_closed_by_physical_fire": rec.get("is_closed_by_physical_fire"),
            "is_functionally_blocked": rec.get("is_functionally_blocked"),
            "is_closed_by_functional_fire_risk": rec.get("is_closed_by_functional_fire_risk"),
            "closure_class": rec.get("closure_class"),
            "closure_cause": rec.get("closure_cause"),
            "functional_block_candidate": rec.get("functional_block_candidate"),
            "functional_block_on_counter": rec.get("functional_block_on_counter"),
            "functional_block_off_counter": rec.get("functional_block_off_counter"),
            "hazard_level": rec.get("hazard_level"),
            "hazard_factor": rec.get("hazard_factor"),
            "hazard_factor_before_functional_block": rec.get("hazard_factor_before_functional_block"),
            "fire_grid_hazard_factor": rec.get("fire_grid_hazard_factor"),
            "building_hazard_factor": rec.get("building_hazard_factor"),
            "routing_factor_used": rec.get("routing_factor_used"),
            "drive_combined_time_factor": rec.get("drive_combined_time_factor"),
            "drive_speed_kph_effective": rec.get("drive_speed_kph_effective"),
            "burning_ratio": rec.get("burning_ratio"),
            "affected_ratio": rec.get("affected_ratio"),
            "nearest_fire_m": rec.get("nearest_fire_m"),
            "nearest_burning_building_m": rec.get("nearest_burning_building_m"),
            "nearby_burning_building_count": rec.get("nearby_burning_building_count"),
        })
    return rows


def vehicle_position_row(time_str: str, vehicle: RoadVehicle) -> dict[str, Any]:
    nav = vehicle.navigation_state
    return {
        "time": time_str,
        "vehicle_id": vehicle.vehicle_id,
        "household_id": vehicle.household_id,
        "status": vehicle.status,
        "lat": round(float(vehicle.location["lat"]), 6),
        "lon": round(float(vehicle.location["lon"]), 6),
        "current_edge_id": nav.current_edge_id,
        "current_edge_index": nav.current_edge_index,
        "current_road_name": nav.current_road_name,
        "distance_on_edge_m": round(float(nav.distance_on_edge_m), 3),
        "destination_name": nav.destination_name,
        "route_eta_min": nav.route_eta_min,
        "travel_mode": nav.travel_mode,
        "trip_phase": vehicle.trip_phase,
        "abandoned_vehicle": vehicle.abandoned_vehicle,
    }


def vehicle_trip_row(vehicle: RoadVehicle) -> dict[str, Any]:
    nav = vehicle.navigation_state
    return {
        "vehicle_id": vehicle.vehicle_id,
        "household_id": vehicle.household_id,
        "status": vehicle.status,
        "route_status": vehicle.route_status,
        "route_message": vehicle.route_message,
        "departure_time": vehicle.departure_time,
        "escape_time": vehicle.escape_time,
        "origin_lat": vehicle.origin.get("lat"),
        "origin_lon": vehicle.origin.get("lon"),
        "last_lat": round(float(vehicle.location["lat"]), 6),
        "last_lon": round(float(vehicle.location["lon"]), 6),
        "passenger_count": vehicle.passenger_count,
        "onboard_passenger_count": vehicle.onboard_passenger_count,
        "pickup_passenger_count": vehicle.pickup_passenger_count,
        "vehicle_weight": vehicle.vehicle_weight,
        "household_archetype_id": vehicle.household_archetype_id,
        "destination_name": nav.destination_name,
        "destination_type": nav.destination_type,
        "route_distance_m": nav.route_distance_m,
        "route_eta_min": nav.route_eta_min,
        "route_edge_count": len(nav.route_edges),
        "initial_route_choice_mode": nav.initial_route_choice_mode,
        "initial_route_candidate_count": nav.initial_route_candidate_count,
        "initial_route_selected_index": nav.initial_route_selected_index,
        "initial_route_selected_cost_ratio": nav.initial_route_selected_cost_ratio,
        "replan_count": nav.replan_count,
        "last_replan_reason": nav.last_replan_reason,
        "route_risk_aversion": vehicle.route_risk_aversion,
        "trip_phase": vehicle.trip_phase,
        "pickup_route_required": vehicle.pickup_route_required,
        "pickup_completed_time": vehicle.pickup_completed_time,
        "blocked_since": vehicle.blocked_since,
        "abandoned_vehicle": vehicle.abandoned_vehicle,
        "abandonment_time": vehicle.abandonment_time,
        "abandonment_reason": vehicle.abandonment_reason,
        "local_safety_name": vehicle.local_safety_name,
    }


def run_road_adapter(
    departures_path: Path,
    output_dir: Path,
    environment_dir: Path,
    graph_path: Path,
    poi_path: Path,
    start_time: str | None = None,
    end_time: str | None = None,
    time_step_minutes: int = 15,
    limit_vehicles: int | None = None,
    destination_name: str | None = None,
    allow_alternative_exits: bool = True,
    vehicle_weight: float = 1.0,
    use_fire_runtime: bool = True,
    simulation_start_time: str = "2018-11-08 06:30:00",
    activation_time: str = "2018-11-08 06:30:00",
    fire_spread_data_dir: Path | None = None,
    building_burn_data_path: Path | None = None,
    building_location_data_path: Path | None = None,
    write_position_timeseries: bool = False,
    write_edge_occupancy: bool = True,
    write_road_state: bool = True,
    fire_road_slowdown_mode: str = "literature_screening",
    road_config_overrides: dict[str, Any] | None = None,
    road_capacity_multipliers: dict[str, float] | None = None,
    road_lane_multipliers: dict[str, float] | None = None,
    nist_intersection_points_path: Path | None = None,
    nist_intersection_mapping_tolerance_m: float = 80.0,
    nist_intersection_node_radius_m: float = 30.0,
    nist_intersection_block_mode: str = "node_only",
    road_supply_timeline_path: Path | None = None,
    local_safety_points_path: Path | None = None,
    enable_vehicle_abandonment: bool = True,
    abandonment_wait_threshold_min: float = 30.0,
    abandonment_max_walk_distance_m: float = 1000.0,
    dynamic_cost_replan: bool = True,
    dynamic_cost_replan_relative_threshold: float = 0.15,
    minimum_replan_interval_min: float = 15.0,
    dynamic_cost_replan_deterioration_only: bool = False,
    dynamic_replan_archetype_profiles: dict[str, dict[str, Any]] | None = None,
    multi_path_candidate_count: int = 1,
    multi_path_overlap_penalty: float = 0.35,
    multi_path_max_cost_ratio: float = 1.35,
    multi_path_logit_scale: float = 0.0,
    multi_path_familiarity_weight: float = 0.0,
    multi_path_random_seed: int = 20181108,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    if not use_fire_runtime:
        raise ValueError("The v5 road model needs the native fire runtime")
    fire_road_slowdown_mode = str(fire_road_slowdown_mode).strip().lower()
    nist_intersection_block_mode = str(nist_intersection_block_mode).strip().lower()
    if nist_intersection_block_mode not in NIST_INTERSECTION_BLOCK_MODES:
        allowed = ", ".join(sorted(NIST_INTERSECTION_BLOCK_MODES))
        raise ValueError(
            f"Unknown NIST intersection block mode '{nist_intersection_block_mode}'. "
            f"Expected one of: {allowed}"
        )
    vehicles = load_departures(
        departures_path,
        limit_vehicles=limit_vehicles,
        vehicle_weight_override=vehicle_weight,
    )
    if not vehicles:
        raise ValueError(f"No vehicle departures loaded from {departures_path}")

    departures_by_time = group_departures(vehicles)
    all_departure_times = sorted(departures_by_time)
    if start_time is None:
        start_time = all_departure_times[0]
    if end_time is None:
        last_departure = parse_time(all_departure_times[-1])
        end_time = format_time(last_departure + timedelta(minutes=180))

    effective_road_config_overrides = build_effective_road_config_overrides(
        road_config_overrides,
        nist_intersection_blocks_enabled=nist_intersection_points_path is not None,
        fire_road_slowdown_mode=fire_road_slowdown_mode,
    )
    effective_road_config_overrides.setdefault("traffic_time_step_minutes", time_step_minutes)

    engine = build_engine(
        environment_dir,
        graph_path,
        poi_path,
        vehicle_weight,
        road_config_overrides=effective_road_config_overrides,
    )
    apply_road_capacity_multipliers(engine, road_capacity_multipliers or {})
    apply_road_lane_multipliers(engine, road_lane_multipliers or {})
    road_supply_rules = load_road_supply_timeline(road_supply_timeline_path)
    local_safety_points = load_local_safety_points(local_safety_points_path)
    nist_node_block_overrides: dict[tuple[str, Any], int] = {}
    nist_intersection_block_state_rows: list[dict[str, Any]] = []
    nist_block_source = "direct_intersection_observations"
    (
        nist_block_overrides,
        nist_node_block_overrides,
        nist_block_mapping_rows,
        nist_intersection_block_state_rows,
    ) = load_nist_intersection_block_overrides(
        nist_intersection_points_path,
        engine=engine,
        mapping_tolerance_m=nist_intersection_mapping_tolerance_m,
        node_radius_m=nist_intersection_node_radius_m,
    )
    fire_runtime = None
    if use_fire_runtime:
        fire_runtime = build_fire_runtime(
            environment_dir=environment_dir,
            simulation_start_time=simulation_start_time,
            activation_time=activation_time,
            time_step_minutes=time_step_minutes,
            fire_spread_data_dir=fire_spread_data_dir,
            building_burn_data_path=building_burn_data_path,
            building_location_data_path=building_location_data_path,
        )
        from core.fire_georeference import bind_road_fire_geometry
        bind_road_fire_geometry(engine, fire_runtime.geometry)

    step_rows: list[dict[str, Any]] = []
    edge_rows: list[dict[str, Any]] = []
    road_state_rows: list[dict[str, Any]] = []
    position_rows: list[dict[str, Any]] = []
    planned_vehicles: list[RoadVehicle] = []
    route_status_counts: Counter[str] = Counter()
    nist_block_overlay_counts: Counter[str] = Counter()
    block_replan_counts: Counter[str] = Counter()
    pickup_route_counts: Counter[str] = Counter()
    abandonment_counts: Counter[str] = Counter()
    dynamic_cost_replan_counts: Counter[str] = Counter()
    multi_path_counts: Counter[str] = Counter()
    road_supply_counts: Counter[str] = Counter()
    interval_edge_entry_counts: Counter[str] = Counter()

    all_times = iter_times(start_time, end_time, time_step_minutes)
    for step_idx, time_str in enumerate(all_times):
        current_frame = None
        if fire_runtime is not None:
            fire_runtime.env.set_time(parse_time(time_str))
            current_frame = fire_runtime.current_frame
        fire_counts = frame_fire_summary(current_frame)

        supply_update = apply_road_supply_timeline(engine, road_supply_rules, time_str)
        road_supply_counts["active_rule_time_cells"] += supply_update["active_rule_count"]
        road_supply_counts["overridden_edge_time_cells"] += supply_update["overridden_edge_count"]
        engine.road_state_manager.recent_edge_entry_counts = dict(interval_edge_entry_counts)
        interval_edge_entry_counts = Counter()

        road_state = engine.update_road_state(
            current_frame=current_frame,
            agents=active_traffic_agents(planned_vehicles),
            current_time=parse_time(time_str),
            step_count=step_idx,
        )
        active_nist_blocked_nodes: set[str] = set()
        if (
            nist_intersection_points_path is not None
            and nist_intersection_block_mode == "node_only"
            and nist_node_block_overrides
        ):
            node_counts, active_nist_blocked_nodes = apply_nist_node_block_overrides(
                engine,
                nist_node_block_overrides,
                time_str,
            )
            for key, value in node_counts.items():
                nist_block_overlay_counts[key] += value
        elif nist_block_overrides:
            overlay_counts = apply_nist_block_overrides(engine, road_state, nist_block_overrides, time_str)
            nist_block_overlay_counts["class6_edges"] += overlay_counts["class6_edges"]
            nist_block_overlay_counts["class7_edges"] += overlay_counts["class7_edges"]
        road_counts = road_state_summary(road_state)
        if write_edge_occupancy:
            edge_rows.extend(nonzero_edge_rows(time_str, road_state))
        if write_road_state:
            road_state_rows.extend(full_road_state_rows(time_str, road_state))

        newly_pickup_leg_completed = 0
        for vehicle in planned_vehicles:
            if vehicle.status != "AT_PICKUP":
                continue
            ready_time = parse_time(vehicle.pickup_service_ready_time) if vehicle.pickup_service_ready_time else parse_time(time_str)
            if parse_time(time_str) < ready_time:
                continue
            routed = plan_vehicle_route(
                engine,
                vehicle,
                current_time=time_str,
                interval_min=time_step_minutes,
                fixed_destination_name=vehicle.destination_name or destination_name,
                allow_alternative_exits=allow_alternative_exits,
                wait_on_failure=True,
                replan_reason="pickup service completed; route to final exit",
                travel_mode="drive",
            )
            vehicle.trip_phase = "to_exit"
            if routed:
                newly_pickup_leg_completed += 1
                pickup_route_counts["final_legs_started"] += 1
                first_edge = vehicle.navigation_state.current_edge_id
                if first_edge:
                    interval_edge_entry_counts[str(first_edge)] += vehicle.vehicle_weight
            else:
                pickup_route_counts["final_leg_blocked"] += 1

        newly_rerouted = 0
        newly_cost_rerouted = 0
        newly_blocked_waiting = 0
        newly_abandoned = 0
        for vehicle in planned_vehicles:
            if vehicle.status != "EVACUATING":
                continue
            closed_route_edges = remaining_closed_route_edges(vehicle, road_state)
            blocked_route_nodes = remaining_blocked_route_nodes(
                vehicle,
                active_nist_blocked_nodes,
            )
            cost_replan, cost_ratio = (False, 1.0)
            if dynamic_cost_replan and not closed_route_edges and not blocked_route_nodes:
                cost_replan, cost_ratio = should_replan_for_cost_change(
                    vehicle,
                    road_state,
                    time_str,
                    dynamic_cost_replan_relative_threshold,
                    minimum_replan_interval_min,
                    archetype_profiles=dynamic_replan_archetype_profiles,
                    deterioration_only=dynamic_cost_replan_deterioration_only,
                )
            if (
                vehicle.route_status != "blocked_waiting"
                and not closed_route_edges
                and not blocked_route_nodes
                and not cost_replan
            ):
                continue

            if closed_route_edges:
                reason = "remaining route intersects closed edge(s): " + ",".join(closed_route_edges[:5])
            elif blocked_route_nodes:
                reason = "remaining route intersects NIST blocked node(s): " + ",".join(blocked_route_nodes[:5])
            elif cost_replan:
                reason = f"remaining route cost changed; current/planned ratio={cost_ratio:.4f}"
            else:
                reason = "retry after blocked-route wait"
            vehicle.navigation_state.replan_count += 1
            block_replan_counts["attempts"] += 1
            replan_to_pickup = vehicle.trip_phase == "to_pickup" and vehicle.pickup_stop is not None
            replanned = plan_vehicle_route(
                engine,
                vehicle,
                current_time=time_str,
                interval_min=time_step_minutes,
                fixed_destination_name=(
                    f"pickup_{vehicle.vehicle_id}"
                    if replan_to_pickup
                    else vehicle.navigation_state.destination_name or vehicle.destination_name or destination_name
                ),
                allow_alternative_exits=False if replan_to_pickup else allow_alternative_exits,
                wait_on_failure=True,
                replan_reason=reason,
                travel_mode="drive",
                destination_location=vehicle.pickup_stop if replan_to_pickup else None,
                destination_type="pickup" if replan_to_pickup else "exit",
            )
            if replanned:
                newly_rerouted += 1
                block_replan_counts["successful_reroutes"] += 1
                if cost_replan:
                    newly_cost_rerouted += 1
                    dynamic_cost_replan_counts["successful_replans"] += 1
                    archetype_key = str(vehicle.household_archetype_id or "UNKNOWN")
                    dynamic_cost_replan_counts[f"successful_replans::{archetype_key}"] += 1
            else:
                newly_blocked_waiting += 1
                block_replan_counts["waiting_results"] += 1
                wait_min = (
                    (parse_time(time_str) - parse_time(vehicle.blocked_since)).total_seconds() / 60.0
                    if vehicle.blocked_since
                    else 0.0
                )
                if enable_vehicle_abandonment and wait_min >= abandonment_wait_threshold_min:
                    abandonment_counts["eligible_wait_events"] += 1
                    if abandon_vehicle_to_local_safety(
                        engine,
                        vehicle,
                        current_time=time_str,
                        interval_min=time_step_minutes,
                        safety_points=local_safety_points,
                        max_walk_distance_m=abandonment_max_walk_distance_m,
                    ):
                        newly_abandoned += 1
                        abandonment_counts["vehicles_abandoned"] += 1
                    else:
                        abandonment_counts["no_available_safety_within_range"] += 1

        newly_departed = 0
        newly_route_failed = 0
        for vehicle in vehicles_due_for_departure(vehicles, time_str):
            vehicle_destination_name = vehicle.destination_name or destination_name
            if vehicle.pickup_route_required and vehicle.pickup_stop:
                routed = plan_vehicle_route(
                    engine,
                    vehicle,
                    current_time=time_str,
                    interval_min=time_step_minutes,
                    fixed_destination_name=f"pickup_{vehicle.vehicle_id}",
                    allow_alternative_exits=False,
                    wait_on_failure=True,
                    replan_reason="explicit private pickup detour",
                    travel_mode="drive",
                    destination_location=vehicle.pickup_stop,
                    destination_type="pickup",
                )
                vehicle.trip_phase = "to_pickup"
                pickup_route_counts["pickup_legs_started"] += int(routed)
                pickup_route_counts["pickup_leg_blocked"] += int(not routed)
            else:
                routed = plan_vehicle_route(
                    engine,
                    vehicle,
                    current_time=time_str,
                    interval_min=time_step_minutes,
                    fixed_destination_name=vehicle_destination_name,
                    allow_alternative_exits=allow_alternative_exits,
                    wait_on_failure=True,
                    travel_mode="drive",
                    multi_path_config={
                        "candidate_count": multi_path_candidate_count,
                        "overlap_penalty": multi_path_overlap_penalty,
                        "max_cost_ratio": multi_path_max_cost_ratio,
                        "logit_scale": multi_path_logit_scale,
                        "familiarity_weight": multi_path_familiarity_weight,
                        "random_seed": multi_path_random_seed,
                    },
                    multi_path_counts=multi_path_counts,
                )
            planned_vehicles.append(vehicle)
            route_status_counts[str(vehicle.route_status or "unknown")] += 1
            if not routed:
                newly_route_failed += 1
            else:
                newly_departed += 1
                first_edge = vehicle.navigation_state.current_edge_id
                if first_edge:
                    interval_edge_entry_counts[str(first_edge)] += vehicle.vehicle_weight

        newly_escaped = 0
        newly_safe_at_tra = 0
        for vehicle in list(planned_vehicles):
            before = vehicle.status
            advance_vehicle_one_waypoint(vehicle, time_str)
            if not is_escaped_status(before) and is_escaped_status(vehicle.status):
                newly_escaped += 1
            if before != "SAFE_AT_TRA" and vehicle.status == "SAFE_AT_TRA":
                newly_safe_at_tra += 1
            if str(vehicle.navigation_state.travel_mode).lower() == "drive":
                for edge_id in vehicle.interval_entered_edge_ids:
                    interval_edge_entry_counts[str(edge_id)] += vehicle.vehicle_weight
            vehicle.interval_entered_edge_ids = []
            if write_position_timeseries and vehicle.status != "PENDING":
                position_rows.append(vehicle_position_row(time_str, vehicle))

        status_counts = Counter(vehicle.status for vehicle in vehicles)
        active_count = status_counts.get("EVACUATING", 0) + status_counts.get("WALKING", 0)
        blocked_waiting_count = sum(
            1 for vehicle in vehicles if vehicle.status == "EVACUATING" and vehicle.route_status == "blocked_waiting"
        )
        escaped_count = status_counts.get("ESCAPED", 0) + status_counts.get("ESCAPED_ON_FOOT", 0)
        safe_at_tra_count = status_counts.get("SAFE_AT_TRA", 0)
        failed_count = status_counts.get("ROUTE_FAILED", 0)
        pending_count = status_counts.get("PENDING", 0)
        edge_vehicle_count = sum(safe_float(rec.get("vehicle_count"), 0.0) for rec in road_state.values())
        step_rows.append({
            "step": step_idx,
            "time": time_str,
            "new_departures": newly_departed,
            "new_route_failed": newly_route_failed,
            "new_rerouted": newly_rerouted,
            "new_cost_rerouted": newly_cost_rerouted,
            "new_blocked_waiting": newly_blocked_waiting,
            "new_pickup_leg_completed": newly_pickup_leg_completed,
            "new_abandoned_to_walk": newly_abandoned,
            "new_escaped": newly_escaped,
            "new_safe_at_tra": newly_safe_at_tra,
            "active_vehicles": active_count,
            "active_driving": status_counts.get("EVACUATING", 0),
            "active_walking": status_counts.get("WALKING", 0),
            "blocked_waiting_vehicles": blocked_waiting_count,
            "escaped_vehicles": escaped_count,
            "safe_at_tra": safe_at_tra_count,
            "abandoned_vehicles": sum(1 for vehicle in vehicles if vehicle.abandoned_vehicle),
            "route_failed_vehicles": failed_count,
            "pending_vehicles": pending_count,
            "road_edges": road_counts["edges"],
            "closed_edges": road_counts["closed_edges"],
            "functional_blocked_edges": road_counts["functional_blocked_edges"],
            "high_or_worse_edges": road_counts["high_or_worse_edges"],
            "road_vehicle_count": round(edge_vehicle_count, 3),
            **fire_counts,
        })

    trip_rows = [vehicle_trip_row(vehicle) for vehicle in vehicles]
    final_status_counts = Counter(vehicle.status for vehicle in vehicles)
    escaped_times = [
        vehicle.escape_time
        for vehicle in vehicles
        if vehicle.escape_time and is_escaped_status(vehicle.status)
    ]
    note = "Fire and building exposure limit speed. NIST codes 6 and 7 constrain node entry."
    summary = {
        "adapter_version": ROAD_ADAPTER_VERSION,
        "environment_dir": str(environment_dir),
        "graph_path": str(graph_path),
        "poi_path": str(poi_path),
        "departures_path": str(departures_path),
        "start_time": start_time,
        "end_time": end_time,
        "time_step_minutes": time_step_minutes,
        "vehicles_loaded": len(vehicles),
        "vehicle_weight": vehicle_weight,
        "vehicle_weight_application": "forced_from_cli_when_provided; full-scale rule ABM normally uses 1.0",
        "use_fire_runtime": use_fire_runtime,
        "fire_mapping": fire_runtime.debug_summary()["fire_mapping"] if fire_runtime is not None else None,
        "simulation_start_time": simulation_start_time,
        "activation_time": activation_time,
        "destination_name": destination_name,
        "allow_alternative_exits": allow_alternative_exits,
        "fire_road_slowdown_mode": fire_road_slowdown_mode,
        "fire_road_slowdown_evidence": (
            "Rohaert et al. (2025) observed smoke/free-flow speed ratios; mapping from "
            "fire-grid and building categories to smoke levels is a screening assumption"
            if fire_road_slowdown_mode == "literature_screening"
            else None
        ),
        "fire_road_slowdown_runtime_scope": (
            "active routes are cost-checked each step and resampled when their remaining cost "
            "changes beyond the route-risk-adjusted threshold"
            if fire_road_slowdown_mode == "literature_screening"
            else None
        ),
        "requested_road_config_overrides": dict(road_config_overrides or {}),
        "road_config_overrides": effective_road_config_overrides,
        "closure_topology_source": "nist_intersection_categories_6_7_node_only",
        "road_hazard_source": "traffic_congestion_plus_fire_building_slowdown_plus_nist_categories_6_7",
        "road_capacity_multipliers": dict(road_capacity_multipliers or {}),
        "road_lane_multipliers": dict(road_lane_multipliers or {}),
        "road_lane_multiplier_audit": getattr(
            engine.road_state_manager,
            "local_road_lane_multiplier_audit",
            None,
        ),
        "traffic_capacity_semantics": (
            {
                "model": "flow_bpr_with_storage_queue",
                "storage": "edge length / vehicle spacing * effective lanes",
                "flow": "observed edge entries per step converted to veh/h and divided by lane discharge capacity",
                "bpr": "flow/capacity only",
                "spillback": "storage occupancy ratio and observed closures",
                "flow_capacity_vph_per_lane": safe_float(
                    getattr(engine.road_state_manager.config, "flow_capacity_vph_per_lane", DEFAULT_FLOW_CAPACITY_VPH_PER_LANE),
                    DEFAULT_FLOW_CAPACITY_VPH_PER_LANE,
                ),
            }
        ),
        "road_supply_timeline_path": str(road_supply_timeline_path) if road_supply_timeline_path else None,
        "road_supply_rule_count": len(road_supply_rules),
        "road_supply_counts": dict(road_supply_counts),
        "nist_block_source": nist_block_source,
        "nist_intersection_points_path": str(nist_intersection_points_path) if nist_intersection_points_path else None,
        "nist_intersection_mapping_tolerance_m": (
            nist_intersection_mapping_tolerance_m if nist_intersection_points_path else None
        ),
        "nist_intersection_node_radius_m": nist_intersection_node_radius_m if nist_intersection_points_path else None,
        "nist_intersection_block_mode": (
            nist_intersection_block_mode if nist_intersection_points_path else None
        ),
        "nist_block_overlay_time_edge_rows": (
            0
            if nist_intersection_points_path is not None and nist_intersection_block_mode == "node_only"
            else len(nist_block_overrides)
        ),
        "nist_block_overlay_mapped_edges": (
            0
            if nist_intersection_points_path is not None and nist_intersection_block_mode == "node_only"
            else len({edge_id for _, edge_id in nist_block_overrides})
        ),
        "nist_block_overlay_time_node_rows": (
            len(nist_node_block_overrides)
            if nist_intersection_points_path is not None and nist_intersection_block_mode == "node_only"
            else 0
        ),
        "nist_block_overlay_mapped_nodes": (
            len({str(node_id) for _, node_id in nist_node_block_overrides})
            if nist_intersection_points_path is not None and nist_intersection_block_mode == "node_only"
            else 0
        ),
        "nist_block_overlay_mapped_segments": (
            len({row["segment_id"] for row in nist_block_mapping_rows if row.get("segment_id")})
            if nist_block_mapping_rows else 0
        ),
        "nist_block_overlay_mapped_intersections": sum(
            1 for row in nist_block_mapping_rows if row.get("mapping_status") == "mapped"
        ),
        "nist_block_overlay_intersections_with_block": sum(
            1
            for row in nist_block_mapping_rows
            if row.get("mapping_status") == "mapped" and safe_int(row.get("blocked_time_cells"), 0) > 0
        ),
        "nist_block_overlay_intersection_time_cells": sum(
            safe_int(row.get("blocked_time_cells"), 0) for row in nist_block_mapping_rows
        ),
        "nist_block_overlay_applied_counts": dict(nist_block_overlay_counts),
        "dynamic_block_replanning": True,
        "dynamic_cost_replanning": dynamic_cost_replan,
        "dynamic_cost_replan_relative_threshold": dynamic_cost_replan_relative_threshold,
        "minimum_replan_interval_min": minimum_replan_interval_min,
        "dynamic_cost_replan_deterioration_only": dynamic_cost_replan_deterioration_only,
        "dynamic_replan_archetype_profiles": dynamic_replan_archetype_profiles or {},
        "initial_multi_path_route_choice": {
            "enabled": multi_path_candidate_count > 1,
            "scope": "initial direct-to-exit routes only; pickup legs and all replans retain shortest feasible routing",
            "candidate_count": max(1, min(5, int(multi_path_candidate_count))),
            "overlap_penalty": multi_path_overlap_penalty,
            "max_cost_ratio": multi_path_max_cost_ratio,
            "logit_scale": multi_path_logit_scale,
            "familiarity_weight": multi_path_familiarity_weight,
            "random_seed": multi_path_random_seed,
            "risk_heterogeneity": "existing route_risk_aversion scales logit dispersion and familiarity preference",
            "counts": dict(multi_path_counts),
        },
        "nist_block_mode_semantics": {
            "drive": "closure classes 6 and 7 are impassable",
            "walk": "closure classes 6 and 7 do not close pedestrian routing",
            "fire_and_building": "Speed penalties only. Road closures follow the NIST chronology.",
            "topology_projection": (
                "blocked intersections constrain route entry transiently; adjacent edge road-state remains open"
                if nist_intersection_block_mode == "node_only"
                else "blocked intersections are persisted as closed inbound edge road-state"
            ),
        },
        "block_replan_counts": dict(block_replan_counts),
        "dynamic_cost_replan_counts": dict(dynamic_cost_replan_counts),
        "pickup_route_counts": dict(pickup_route_counts),
        "vehicle_abandonment": {
            "enabled": enable_vehicle_abandonment,
            "wait_threshold_min": abandonment_wait_threshold_min,
            "max_walk_distance_m": abandonment_max_walk_distance_m,
            "local_safety_points_path": str(local_safety_points_path) if local_safety_points_path else None,
            "local_safety_point_count": len(local_safety_points),
            "counts": dict(abandonment_counts),
            "evidence_limit": "NIST supports abandonment and walking up to about 1 km; the 30-minute trigger is a disclosed sensitivity assumption.",
        },
        "road_config_source": "TRACE v5 flow capacity and storage",
        "final_vehicle_status_counts": dict(final_status_counts),
        "escaped_vehicle_count": sum(count for status, count in final_status_counts.items() if is_escaped_status(status)),
        "life_safe_vehicle_count": sum(count for status, count in final_status_counts.items() if is_life_safe_status(status)),
        "route_status_counts": dict(route_status_counts),
        "first_escape_time": min(escaped_times) if escaped_times else None,
        "last_escape_time": max(escaped_times) if escaped_times else None,
        "note": note,
    }

    write_csv(
        output_dir / "road_step_summary.csv",
        step_rows,
        [
            "step",
            "time",
            "new_departures",
            "new_route_failed",
            "new_rerouted",
            "new_cost_rerouted",
            "new_blocked_waiting",
            "new_pickup_leg_completed",
            "new_abandoned_to_walk",
            "new_escaped",
            "new_safe_at_tra",
            "active_vehicles",
            "active_driving",
            "active_walking",
            "blocked_waiting_vehicles",
            "escaped_vehicles",
            "safe_at_tra",
            "abandoned_vehicles",
            "route_failed_vehicles",
            "pending_vehicles",
            "road_edges",
            "closed_edges",
            "functional_blocked_edges",
            "high_or_worse_edges",
            "road_vehicle_count",
            "has_fire_frame",
            "active_fire_cells",
            "affected_fire_cells",
            "burning_buildings",
        ],
    )
    write_csv(
        output_dir / "vehicle_trip_summary.csv",
        trip_rows,
        [
            "vehicle_id",
            "household_id",
            "status",
            "route_status",
            "route_message",
            "departure_time",
            "escape_time",
            "origin_lat",
            "origin_lon",
            "last_lat",
            "last_lon",
            "passenger_count",
            "onboard_passenger_count",
            "pickup_passenger_count",
            "vehicle_weight",
            "household_archetype_id",
            "destination_name",
            "destination_type",
            "route_distance_m",
            "route_eta_min",
            "route_edge_count",
            "initial_route_choice_mode",
            "initial_route_candidate_count",
            "initial_route_selected_index",
            "initial_route_selected_cost_ratio",
            "replan_count",
            "last_replan_reason",
            "route_risk_aversion",
            "trip_phase",
            "pickup_route_required",
            "pickup_completed_time",
            "blocked_since",
            "abandoned_vehicle",
            "abandonment_time",
            "abandonment_reason",
            "local_safety_name",
        ],
    )
    if nist_intersection_points_path is not None and nist_block_mapping_rows:
        write_csv(
            output_dir / "nist_intersection_block_mapping.csv",
            nist_block_mapping_rows,
            [
                "intersection_id",
                "main_road",
                "cross_street",
                "longitude",
                "latitude",
                "nearest_node_id",
                "nearest_node_distance_m",
                "mapped_node_ids",
                "mapped_node_count",
                "inbound_edge_ids",
                "inbound_edge_count",
                "blocked_time_cells",
                "mapping_status",
            ],
        )
    if nist_intersection_points_path is not None and nist_intersection_block_state_rows:
        write_csv(
            output_dir / "nist_intersection_block_state_by_step.csv",
            nist_intersection_block_state_rows,
            [
                "time",
                "intersection_id",
                "main_road",
                "cross_street",
                "category",
                "mapped_node_ids",
                "mapped_node_count",
                "routing_applied",
            ],
        )
    if write_edge_occupancy:
        write_csv(
            output_dir / "edge_occupancy_by_step.csv",
            edge_rows,
            [
                "time",
                "edge_id",
                "road_name",
                "vehicle_count",
                "vehicle_agent_count",
                "vehicle_capacity_count",
                "vehicle_vc_ratio",
                "effective_lanes",
                "vehicle_storage_capacity_count",
                "vehicle_storage_ratio",
                "vehicle_flow_capacity_vph",
                "vehicle_entry_flow_vph",
                "active_lane_rule_id",
                "pedestrian_agent_count",
                "pedestrian_count",
                "drive_dynamic_time_s",
                "walk_dynamic_time_s",
                "congestion_factor_drive",
                "congestion_factor_walk",
                "downstream_queue_factor_drive",
                "fire_grid_hazard_factor",
                "building_hazard_factor",
                "hazard_factor",
                "routing_factor_used",
                "drive_combined_time_factor",
                "is_closed",
                "hazard_level",
            ],
        )
    if write_road_state:
        write_csv(
            output_dir / "road_state_by_step.csv",
            road_state_rows,
            [
                "time",
                "edge_id",
                "road_name",
                "vehicle_count",
                "vehicle_agent_count",
                "vehicle_capacity_count",
                "vehicle_vc_ratio",
                "effective_lanes",
                "vehicle_storage_capacity_count",
                "vehicle_storage_ratio",
                "vehicle_flow_capacity_vph",
                "vehicle_entry_flow_vph",
                "active_lane_rule_id",
                "pedestrian_agent_count",
                "pedestrian_count",
                "drive_dynamic_time_s",
                "walk_dynamic_time_s",
                "congestion_factor_drive",
                "congestion_factor_walk",
                "downstream_queue_factor_drive",
                "is_closed",
                "is_closed_by_physical_fire",
                "is_functionally_blocked",
                "is_closed_by_functional_fire_risk",
                "closure_class",
                "closure_cause",
                "functional_block_candidate",
                "functional_block_on_counter",
                "functional_block_off_counter",
                "hazard_level",
                "hazard_factor",
                "hazard_factor_before_functional_block",
                "fire_grid_hazard_factor",
                "building_hazard_factor",
                "routing_factor_used",
                "drive_combined_time_factor",
                "drive_speed_kph_effective",
                "burning_ratio",
                "affected_ratio",
                "nearest_fire_m",
                "nearest_burning_building_m",
                "nearby_burning_building_count",
            ],
        )
    if write_position_timeseries:
        write_csv(
            output_dir / "vehicle_position_timeseries.csv",
            position_rows,
            [
                "time",
                "vehicle_id",
                "household_id",
                "status",
                "lat",
                "lon",
                "current_edge_id",
                "current_edge_index",
                "current_road_name",
                "distance_on_edge_m",
                "destination_name",
                "route_eta_min",
                "travel_mode",
                "trip_phase",
                "abandoned_vehicle",
            ],
        )
    save_json(output_dir / "road_adapter_summary.json", summary)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the ABM vehicle departures through the dynamic road engine."
    )
    parser.add_argument(
        "--departures",
        type=Path,
        required=True,
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--environment-dir",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--graph-path",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--poi-path",
        type=Path,
        required=True,
    )
    parser.add_argument("--start-time", default=None)
    parser.add_argument("--end-time", default=None)
    parser.add_argument("--time-step-minutes", type=int, default=15)
    parser.add_argument("--limit-vehicles", type=int, default=None)
    parser.add_argument("--destination-name", default=None)
    parser.add_argument("--vehicle-weight", type=float, default=1.0)
    parser.add_argument("--use-fire-runtime", action="store_true", required=True)
    parser.add_argument(
        "--fire-road-slowdown-mode",
        choices=sorted(FIRE_ROAD_SLOWDOWN_MODES),
        default="literature_screening",
        help="Apply speed penalties without creating additional closures.",
    )
    parser.add_argument("--simulation-start-time", default="2018-11-08 06:30:00")
    parser.add_argument("--activation-time", default="2018-11-08 06:30:00")
    parser.add_argument("--fire-spread-data-dir", type=Path, default=None)
    parser.add_argument("--building-burn-data-path", type=Path, default=None)
    parser.add_argument("--building-location-data-path", type=Path, default=None)
    parser.add_argument("--no-alternative-exits", action="store_true")
    parser.add_argument("--write-position-timeseries", action="store_true")
    parser.add_argument("--no-edge-occupancy", action="store_true")
    parser.add_argument("--no-road-state", action="store_true")
    parser.add_argument("--close-active-fire-burning-ratio", type=float, default=None)
    parser.add_argument("--active-fire-critical-ratio", type=float, default=None)
    parser.add_argument("--active-fire-factor", type=float, default=None)
    parser.add_argument("--active-fire-critical-factor", type=float, default=None)
    parser.add_argument("--close-if-affected-fire-on-edge", action="store_true", default=None)
    parser.add_argument("--close-affected-fire-ratio", type=float, default=None)
    parser.add_argument("--affected-fire-high-ratio", type=float, default=None)
    parser.add_argument("--affected-fire-factor", type=float, default=None)
    parser.add_argument("--affected-fire-high-factor", type=float, default=None)
    parser.add_argument("--close-if-burning-building-close-to-edge", action="store_true", default=None)
    parser.add_argument("--building-close-m", type=float, default=None)
    parser.add_argument("--building-high-m", type=float, default=None)
    parser.add_argument("--building-medium-m", type=float, default=None)
    parser.add_argument("--building-low-m", type=float, default=None)
    parser.add_argument("--building-high-factor", type=float, default=None)
    parser.add_argument("--building-medium-factor", type=float, default=None)
    parser.add_argument("--building-low-factor", type=float, default=None)
    parser.add_argument("--hazard-factor-cap", type=float, default=None)
    parser.add_argument("--functional-block-nearest-fire-m", type=float, default=None)
    parser.add_argument("--functional-block-as-closed-for-routing", action="store_true", default=None)
    parser.add_argument("--functional-block-on-steps", type=int, default=None)
    parser.add_argument("--functional-block-off-steps", type=int, default=None)
    parser.add_argument("--bpr-alpha", type=float, default=None)
    parser.add_argument("--bpr-beta", type=float, default=None)
    parser.add_argument("--max-drive-congestion-factor", type=float, default=None)
    parser.add_argument(
        "--traffic-congestion-model",
        choices=("flow_bpr_with_storage_queue",),
        default="flow_bpr_with_storage_queue",
    )
    parser.add_argument("--vehicle-spacing-m", type=float, default=None)
    parser.add_argument("--flow-capacity-vph-per-lane", type=float, default=DEFAULT_FLOW_CAPACITY_VPH_PER_LANE)
    parser.add_argument("--storage-overflow-strength", type=float, default=4.0)
    parser.add_argument(
        "--road-capacity-multipliers",
        default=None,
        help="Comma list or JSON object of road-name capacity multipliers, e.g. 'Bille Road=1.15,Clark Road=0.95'.",
    )
    parser.add_argument(
        "--road-lane-multipliers",
        default=None,
        help=(
            "Comma list or JSON object of road-name effective-lane multipliers. "
            "These scale both storage and flow capacity in the flow BPR model."
        ),
    )
    parser.add_argument("--downstream-spillback-threshold", type=float, default=None)
    parser.add_argument("--downstream-spillback-strength", type=float, default=None)
    parser.add_argument("--downstream-spillback-depth", type=int, default=None)
    parser.add_argument("--downstream-spillback-decay", type=float, default=None)
    parser.add_argument("--max-downstream-spillback-factor", type=float, default=None)
    parser.add_argument("--closed-edge-spillback-signal", type=float, default=None)
    parser.add_argument(
        "--nist-intersection-points",
        type=Path,
        required=True,
        help=(
            "Optional NIST intersection GeoJSON. Category 6/7 cells close the inbound graph edges of the "
            "mapped intersection; this direct point input takes precedence over segment events."
        ),
    )
    parser.add_argument("--nist-intersection-mapping-tolerance-m", type=float, default=80.0)
    parser.add_argument("--nist-intersection-node-radius-m", type=float, default=30.0)
    parser.add_argument(
        "--nist-intersection-block-mode",
        choices=sorted(NIST_INTERSECTION_BLOCK_MODES),
        default="node_only",
        help="NIST categories 6 and 7 prevent route entry at the mapped intersection.",
    )
    parser.add_argument(
        "--road-supply-timeline",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--local-safety-points",
        type=Path,
        required=True,
    )
    parser.add_argument("--disable-vehicle-abandonment", action="store_true")
    parser.add_argument("--abandonment-wait-threshold-min", type=float, default=30.0)
    parser.add_argument("--abandonment-max-walk-distance-m", type=float, default=1000.0)
    parser.add_argument("--disable-dynamic-cost-replan", action="store_true")
    parser.add_argument("--dynamic-cost-replan-relative-threshold", type=float, default=0.15)
    parser.add_argument("--minimum-replan-interval-min", type=float, default=15.0)
    parser.add_argument(
        "--dynamic-cost-replan-deterioration-only",
        action="store_true",
        help="Only reconsider a route when its remaining cost becomes worse, not when it improves.",
    )
    parser.add_argument(
        "--dynamic-replan-archetype-profiles",
        default=None,
        help=(
            "JSON object keyed by household archetype (plus optional 'default') with "
            "information_probability, threshold_multiplier, and interval_multiplier."
        ),
    )
    parser.add_argument(
        "--multi-path-candidate-count",
        type=int,
        default=1,
        help="Initial direct-to-exit route candidates; 1 preserves shortest-path behavior.",
    )
    parser.add_argument("--multi-path-overlap-penalty", type=float, default=0.35)
    parser.add_argument("--multi-path-max-cost-ratio", type=float, default=1.35)
    parser.add_argument(
        "--multi-path-logit-scale",
        type=float,
        default=0.0,
        help="Dimensionless deterministic-Gumbel dispersion applied to normalized route cost.",
    )
    parser.add_argument("--multi-path-familiarity-weight", type=float, default=0.0)
    parser.add_argument("--multi-path-random-seed", type=int, default=20181108)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    road_config_overrides = {
        "traffic_congestion_model": args.traffic_congestion_model,
        "close_active_fire_burning_ratio": args.close_active_fire_burning_ratio,
        "active_fire_critical_ratio": args.active_fire_critical_ratio,
        "active_fire_factor": args.active_fire_factor,
        "active_fire_critical_factor": args.active_fire_critical_factor,
        "close_if_affected_fire_on_edge": args.close_if_affected_fire_on_edge,
        "close_affected_fire_ratio": args.close_affected_fire_ratio,
        "affected_fire_high_ratio": args.affected_fire_high_ratio,
        "affected_fire_factor": args.affected_fire_factor,
        "affected_fire_high_factor": args.affected_fire_high_factor,
        "close_if_burning_building_close_to_edge": args.close_if_burning_building_close_to_edge,
        "building_close_m": args.building_close_m,
        "building_high_m": args.building_high_m,
        "building_medium_m": args.building_medium_m,
        "building_low_m": args.building_low_m,
        "building_high_factor": args.building_high_factor,
        "building_medium_factor": args.building_medium_factor,
        "building_low_factor": args.building_low_factor,
        "hazard_factor_cap": args.hazard_factor_cap,
        "functional_block_nearest_fire_m": args.functional_block_nearest_fire_m,
        "functional_block_as_closed_for_routing": args.functional_block_as_closed_for_routing,
        "functional_block_on_steps": args.functional_block_on_steps,
        "functional_block_off_steps": args.functional_block_off_steps,
        "bpr_alpha": args.bpr_alpha,
        "bpr_beta": args.bpr_beta,
        "max_drive_congestion_factor": args.max_drive_congestion_factor,
        "vehicle_spacing_m": args.vehicle_spacing_m,
        "flow_capacity_vph_per_lane": args.flow_capacity_vph_per_lane,
        "storage_overflow_strength": args.storage_overflow_strength,
        "downstream_spillback_threshold": args.downstream_spillback_threshold,
        "downstream_spillback_strength": args.downstream_spillback_strength,
        "downstream_spillback_depth": args.downstream_spillback_depth,
        "downstream_spillback_decay": args.downstream_spillback_decay,
        "max_downstream_spillback_factor": args.max_downstream_spillback_factor,
        "closed_edge_spillback_signal": args.closed_edge_spillback_signal,
    }
    road_config_overrides = {key: value for key, value in road_config_overrides.items() if value is not None}
    summary = run_road_adapter(
        departures_path=args.departures,
        output_dir=args.output_dir,
        environment_dir=args.environment_dir,
        graph_path=args.graph_path,
        poi_path=args.poi_path,
        start_time=args.start_time,
        end_time=args.end_time,
        time_step_minutes=args.time_step_minutes,
        limit_vehicles=args.limit_vehicles,
        destination_name=args.destination_name,
        allow_alternative_exits=not args.no_alternative_exits,
        vehicle_weight=args.vehicle_weight,
        use_fire_runtime=args.use_fire_runtime,
        simulation_start_time=args.simulation_start_time,
        activation_time=args.activation_time,
        fire_spread_data_dir=args.fire_spread_data_dir,
        building_burn_data_path=args.building_burn_data_path,
        building_location_data_path=args.building_location_data_path,
        write_position_timeseries=args.write_position_timeseries,
        write_edge_occupancy=not args.no_edge_occupancy,
        write_road_state=not args.no_road_state,
        fire_road_slowdown_mode=args.fire_road_slowdown_mode,
        road_config_overrides=road_config_overrides,
        road_capacity_multipliers=parse_road_capacity_multipliers(args.road_capacity_multipliers),
        road_lane_multipliers=parse_road_lane_multipliers(args.road_lane_multipliers),
        nist_intersection_points_path=args.nist_intersection_points,
        nist_intersection_mapping_tolerance_m=args.nist_intersection_mapping_tolerance_m,
        nist_intersection_node_radius_m=args.nist_intersection_node_radius_m,
        nist_intersection_block_mode=args.nist_intersection_block_mode,
        road_supply_timeline_path=args.road_supply_timeline,
        local_safety_points_path=args.local_safety_points,
        enable_vehicle_abandonment=not args.disable_vehicle_abandonment,
        abandonment_wait_threshold_min=args.abandonment_wait_threshold_min,
        abandonment_max_walk_distance_m=args.abandonment_max_walk_distance_m,
        dynamic_cost_replan=not args.disable_dynamic_cost_replan,
        dynamic_cost_replan_relative_threshold=args.dynamic_cost_replan_relative_threshold,
        minimum_replan_interval_min=args.minimum_replan_interval_min,
        dynamic_cost_replan_deterioration_only=args.dynamic_cost_replan_deterioration_only,
        dynamic_replan_archetype_profiles=parse_dynamic_replan_profiles(
            args.dynamic_replan_archetype_profiles
        ),
        multi_path_candidate_count=args.multi_path_candidate_count,
        multi_path_overlap_penalty=args.multi_path_overlap_penalty,
        multi_path_max_cost_ratio=args.multi_path_max_cost_ratio,
        multi_path_logit_scale=args.multi_path_logit_scale,
        multi_path_familiarity_weight=args.multi_path_familiarity_weight,
        multi_path_random_seed=args.multi_path_random_seed,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
