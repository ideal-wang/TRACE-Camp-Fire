from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


STAGE_ORDER = (
    "behavior",
    "pickup",
    "destination",
    "demand",
    "road",
    "validation_corridor",
    "validation_segment",
    "validation_intersection",
)


@dataclass(frozen=True)
class StageCommand:
    stage: str
    command: list[str]
    marker: Path


def as_path(value: str | Path) -> Path:
    return Path(str(value))


def append_flag(cmd: list[str], flag: str, value: Any = True) -> None:
    if value is None or value is False:
        return
    if value is True:
        cmd.append(flag)
    else:
        cmd.extend([flag, str(value)])


def build_stage_commands(
    context: dict[str, Any],
    python_executable: str,
) -> list[StageCommand]:
    src_dir = Path(__file__).resolve().parent
    scenario = context["scenario"]
    outputs = scenario["outputs"]
    environment_dir: Path = context["environment_dir"]
    initial_state_dir = as_path(
        scenario.get("behavior", {}).get("initial_state_dir", context["initial_state_dir"])
    )

    behavior_out = as_path(outputs["behavior"])
    pickup_out = as_path(outputs["pickup"])
    destination_out = as_path(outputs["destination"])
    road_out = as_path(outputs["road"])
    validation_corridor_out = as_path(outputs["validation_corridor"])
    validation_segment_out = as_path(outputs["validation_segment"])
    validation_intersection_out = as_path(outputs["validation_intersection"])

    behavior = dict(scenario.get("behavior") or {})
    pickup = dict(scenario.get("pickup") or {})
    destination = dict(scenario.get("destination") or {})
    road = dict(scenario.get("road") or {})
    validation = dict(scenario.get("validation") or {})

    behavior_cmd = [
        python_executable,
        str(src_dir / "rule_based_evacuation_engine.py"),
        "--initial-state-dir",
        str(initial_state_dir),
        "--rule-profiles",
        str(context["evacuation_rule_profiles"]),
        "--output-dir",
        str(behavior_out),
        "--environment-dir",
        str(environment_dir),
    ]
    append_flag(behavior_cmd, "--use-fire-runtime", behavior.get("use_fire_runtime", False))
    append_flag(behavior_cmd, "--fire-observation-mode", behavior.get("fire_observation_mode"))
    append_flag(behavior_cmd, "--start-time", behavior.get("start_time"))
    append_flag(behavior_cmd, "--end-time", behavior.get("end_time"))
    append_flag(behavior_cmd, "--time-step-minutes", behavior.get("time_step_minutes"))
    append_flag(behavior_cmd, "--fire-cache-precision", behavior.get("fire_cache_precision"))
    append_flag(behavior_cmd, "--disable-social-interaction", behavior.get("disable_social_interaction", False))
    append_flag(behavior_cmd, "--social-neighbor-radius-m", behavior.get("social_neighbor_radius_m"))
    append_flag(behavior_cmd, "--limit-households", behavior.get("limit_households"))
    append_flag(behavior_cmd, "--threshold-shift", behavior.get("threshold_shift"))
    append_flag(behavior_cmd, "--fire-pressure-scale", behavior.get("fire_pressure_scale"))
    append_flag(behavior_cmd, "--neighbor-warning-weight", behavior.get("neighbor_warning_weight"))
    append_flag(behavior_cmd, "--general-info-weight", behavior.get("general_info_weight"))
    append_flag(behavior_cmd, "--preparation-time-scale", behavior.get("preparation_time_scale"))
    append_flag(behavior_cmd, "--preparation-time-offset-min", behavior.get("preparation_time_offset_min"))
    append_flag(behavior_cmd, "--preparation-time-max-min", behavior.get("preparation_time_max_min"))
    append_flag(behavior_cmd, "--awareness-receptivity-scale", behavior.get("awareness_receptivity_scale"))
    append_flag(behavior_cmd, "--awareness-receptivity-offset-min", behavior.get("awareness_receptivity_offset_min"))
    append_flag(behavior_cmd, "--general-alert-delay-scale", behavior.get("general_alert_delay_scale"))
    append_flag(behavior_cmd, "--general-alert-delay-offset-min", behavior.get("general_alert_delay_offset_min"))
    append_flag(behavior_cmd, "--order-alert-delay-scale", behavior.get("order_alert_delay_scale"))
    append_flag(behavior_cmd, "--order-alert-delay-offset-min", behavior.get("order_alert_delay_offset_min"))

    pickup_cmd = [
        python_executable,
        str(src_dir / "pickup_interaction_model.py"),
        "--behavior-output-dir",
        str(behavior_out),
        "--output-dir",
        str(pickup_out),
    ]
    append_flag(pickup_cmd, "--enable-official-pickup", pickup.get("enable_official_pickup", False))
    append_flag(pickup_cmd, "--max-pickup-distance-m", pickup.get("max_pickup_distance_m"))
    append_flag(pickup_cmd, "--max-pickup-delay-min", pickup.get("max_pickup_delay_min"))
    append_flag(pickup_cmd, "--official-response-delay-min", pickup.get("official_response_delay_min"))
    append_flag(pickup_cmd, "--official-id-mode", pickup.get("official_id_mode"))
    append_flag(pickup_cmd, "--official-vehicle-capacity", pickup.get("official_vehicle_capacity"))

    destination_cmd = [
        python_executable,
        str(src_dir / "destination_choice_model.py"),
        "--departures",
        str(pickup_out / "vehicle_departures_with_pickups.csv"),
        "--output-dir",
        str(destination_out),
        "--poi-path",
        str(environment_dir / "data" / "poi_location.json"),
        "--decision-timeseries",
        str(behavior_out / "household_decision_timeseries.csv"),
        "--profile-path",
        str(as_path(destination.get("profile_path")) if destination.get("profile_path") else context["destination_choice_profiles"]),
        "--graph-path",
        str(environment_dir / "data" / "paradise_2018_drive.graphml"),
    ]
    append_flag(destination_cmd, "--choice-impedance", destination.get("choice_impedance"))

    road_departures = destination_out / "vehicle_departures_with_destinations.csv"
    demand_cmd: list[str] | None = None
    demand_marker: Path | None = None
    extra_vehicle_rate = float(road.get("extra_vehicle_participation_rate") or 0.0)
    if extra_vehicle_rate > 0.0:
        demand_out = as_path(road.get("demand_output_dir") or (road_out / "vehicle_demand"))
        road_departures = demand_out / "vehicle_departures_expanded.csv"
        demand_marker = demand_out / "demand_summary.json"
        demand_cmd = [
            python_executable,
            str(src_dir / "expand_household_vehicle_demand.py"),
            "--departures",
            str(destination_out / "vehicle_departures_with_destinations.csv"),
            "--households",
            str(initial_state_dir / "household_states.json"),
            "--persons",
            str(initial_state_dir / "person_states.json"),
            "--output",
            str(road_departures),
            "--summary",
            str(demand_marker),
            "--extra-vehicle-participation-rate",
            str(extra_vehicle_rate),
        ]
        append_flag(demand_cmd, "--random-seed", road["demand_random_seed"])
        append_flag(demand_cmd, "--minimum-driver-age", road["minimum_driver_age"])
        append_flag(demand_cmd, "--occupancy-mode", road.get("occupancy_mode"))

    road_cmd = [
        python_executable,
        str(src_dir / "road_network_adapter.py"),
        "--departures",
        str(road_departures),
        "--output-dir",
        str(road_out),
        "--environment-dir",
        str(environment_dir),
        "--graph-path",
        str(environment_dir / "data" / "paradise_2018_drive.graphml"),
        "--poi-path",
        str(environment_dir / "data" / "poi_location.json"),
    ]
    append_flag(road_cmd, "--use-fire-runtime", road.get("use_fire_runtime", False))
    append_flag(road_cmd, "--fire-road-slowdown-mode", road.get("fire_road_slowdown_mode"))
    append_flag(road_cmd, "--vehicle-weight", road.get("vehicle_weight"))
    append_flag(road_cmd, "--start-time", road.get("start_time"))
    append_flag(road_cmd, "--end-time", road.get("end_time"))
    append_flag(road_cmd, "--time-step-minutes", road.get("time_step_minutes"))
    append_flag(road_cmd, "--limit-vehicles", road.get("limit_vehicles"))
    append_flag(road_cmd, "--bpr-alpha", road.get("bpr_alpha"))
    append_flag(road_cmd, "--bpr-beta", road.get("bpr_beta"))
    append_flag(road_cmd, "--max-drive-congestion-factor", road.get("max_drive_congestion_factor"))
    append_flag(road_cmd, "--traffic-congestion-model", road.get("traffic_congestion_model"))
    append_flag(road_cmd, "--vehicle-spacing-m", road.get("vehicle_spacing_m"))
    append_flag(road_cmd, "--flow-capacity-vph-per-lane", road.get("flow_capacity_vph_per_lane"))
    append_flag(road_cmd, "--storage-overflow-strength", road.get("storage_overflow_strength"))
    append_flag(road_cmd, "--road-supply-timeline", road.get("road_supply_timeline_path"))
    append_flag(road_cmd, "--local-safety-points", road.get("local_safety_points_path"))
    append_flag(road_cmd, "--abandonment-wait-threshold-min", road.get("abandonment_wait_threshold_min"))
    append_flag(road_cmd, "--abandonment-max-walk-distance-m", road.get("abandonment_max_walk_distance_m"))
    append_flag(road_cmd, "--dynamic-cost-replan-relative-threshold", road.get("dynamic_cost_replan_relative_threshold"))
    append_flag(road_cmd, "--minimum-replan-interval-min", road.get("minimum_replan_interval_min"))
    append_flag(road_cmd, "--multi-path-candidate-count", road.get("multi_path_candidate_count"))
    append_flag(road_cmd, "--multi-path-overlap-penalty", road.get("multi_path_overlap_penalty"))
    append_flag(road_cmd, "--multi-path-max-cost-ratio", road.get("multi_path_max_cost_ratio"))
    append_flag(road_cmd, "--multi-path-logit-scale", road.get("multi_path_logit_scale"))
    append_flag(road_cmd, "--multi-path-familiarity-weight", road.get("multi_path_familiarity_weight"))
    append_flag(road_cmd, "--multi-path-random-seed", road.get("multi_path_random_seed"))
    if road.get("dynamic_cost_replan_deterioration_only") is True:
        road_cmd.append("--dynamic-cost-replan-deterioration-only")
    if road.get("dynamic_replan_archetype_profiles"):
        road_cmd.extend(
            [
                "--dynamic-replan-archetype-profiles",
                json.dumps(road.get("dynamic_replan_archetype_profiles"), sort_keys=True),
            ]
        )
    if road.get("enable_vehicle_abandonment") is False:
        road_cmd.append("--disable-vehicle-abandonment")
    if road.get("dynamic_cost_replan") is False:
        road_cmd.append("--disable-dynamic-cost-replan")
    append_flag(road_cmd, "--active-fire-critical-ratio", road.get("active_fire_critical_ratio"))
    append_flag(road_cmd, "--active-fire-factor", road.get("active_fire_factor"))
    append_flag(road_cmd, "--active-fire-critical-factor", road.get("active_fire_critical_factor"))
    append_flag(road_cmd, "--affected-fire-high-ratio", road.get("affected_fire_high_ratio"))
    append_flag(road_cmd, "--affected-fire-factor", road.get("affected_fire_factor"))
    append_flag(road_cmd, "--affected-fire-high-factor", road.get("affected_fire_high_factor"))
    append_flag(road_cmd, "--building-high-m", road.get("building_high_m"))
    append_flag(road_cmd, "--building-medium-m", road.get("building_medium_m"))
    append_flag(road_cmd, "--building-low-m", road.get("building_low_m"))
    append_flag(road_cmd, "--building-high-factor", road.get("building_high_factor"))
    append_flag(road_cmd, "--building-medium-factor", road.get("building_medium_factor"))
    append_flag(road_cmd, "--building-low-factor", road.get("building_low_factor"))
    append_flag(road_cmd, "--hazard-factor-cap", road.get("hazard_factor_cap"))
    if road.get("road_capacity_multipliers"):
        road_cmd.extend(["--road-capacity-multipliers", json.dumps(road.get("road_capacity_multipliers"), ensure_ascii=False)])
    if road.get("road_lane_multipliers"):
        road_cmd.extend(["--road-lane-multipliers", json.dumps(road.get("road_lane_multipliers"), ensure_ascii=False)])
    append_flag(road_cmd, "--downstream-spillback-threshold", road.get("downstream_spillback_threshold"))
    append_flag(road_cmd, "--downstream-spillback-strength", road.get("downstream_spillback_strength"))
    append_flag(road_cmd, "--downstream-spillback-depth", road.get("downstream_spillback_depth"))
    append_flag(road_cmd, "--downstream-spillback-decay", road.get("downstream_spillback_decay"))
    append_flag(road_cmd, "--max-downstream-spillback-factor", road.get("max_downstream_spillback_factor"))
    append_flag(road_cmd, "--closed-edge-spillback-signal", road.get("closed_edge_spillback_signal"))
    if road.get("write_edge_occupancy") is False:
        road_cmd.append("--no-edge-occupancy")
    if road.get("write_road_state") is False:
        road_cmd.append("--no-road-state")
    nist_intersection_points = as_path(
        road.get("nist_intersection_points_path")
        or (environment_dir / "data" / "nist_real_intersection_points.geojson")
    )
    road_cmd.extend([
        "--nist-intersection-points",
        str(nist_intersection_points),
    ])
    append_flag(
        road_cmd,
        "--nist-intersection-mapping-tolerance-m",
        road.get("nist_intersection_mapping_tolerance_m"),
    )
    append_flag(
        road_cmd,
        "--nist-intersection-node-radius-m",
        road.get("nist_intersection_node_radius_m"),
    )
    append_flag(
        road_cmd,
        "--nist-intersection-block-mode",
        road.get("nist_intersection_block_mode"),
    )


    validation_base = [
        python_executable,
        str(src_dir / "road_validation.py"),
        "--edge-occupancy",
        str(road_out / "road_state_by_step.csv"),
        "--real-events",
        str(environment_dir / "data" / "final_nist_road_segment_events.csv"),
        "--graph-path",
        str(environment_dir / "data" / "paradise_2018_drive.graphml"),
        "--final-segments",
        str(environment_dir / "data" / "final_nist_road_segments.geojson"),
    ]
    corridor_cmd = validation_base + [
        "--validation-level",
        "corridor",
        "--output-dir",
        str(validation_corridor_out),
    ]
    segment_cmd = validation_base + [
        "--validation-level",
        "segment",
        "--output-dir",
        str(validation_segment_out),
    ]
    intersection_cmd = [
        python_executable,
        str(src_dir / "intersection_validation.py"),
        "--edge-occupancy",
        str(road_out / "road_state_by_step.csv"),
        "--real-intersections",
        str(environment_dir / "data" / "nist_real_intersection_points.geojson"),
        "--graph-path",
        str(environment_dir / "data" / "paradise_2018_drive.graphml"),
        "--final-segments",
        str(environment_dir / "data" / "final_nist_road_segments.geojson"),
        "--segment-map",
        str(environment_dir / "data" / "segment_corridor_map.csv"),
        "--output-dir",
        str(validation_intersection_out),
    ]
    append_flag(intersection_cmd, "--cat2-min", validation.get("intersection_cat2_min"))
    append_flag(intersection_cmd, "--cat3-min", validation.get("intersection_cat3_min"))
    append_flag(intersection_cmd, "--cat4-min", validation.get("intersection_cat4_min"))
    append_flag(intersection_cmd, "--cat5-min", validation.get("intersection_cat5_min"))
    if str(road.get("nist_intersection_block_mode") or "inbound_edges").lower() == "node_only":
        intersection_cmd.extend(
            [
                "--node-block-state",
                str(road_out / "nist_intersection_block_state_by_step.csv"),
            ]
        )

    commands = [
        StageCommand("behavior", behavior_cmd, behavior_out / "evacuation_behavior_summary.json"),
        StageCommand("pickup", pickup_cmd, pickup_out / "pickup_summary.json"),
        StageCommand("destination", destination_cmd, destination_out / "destination_choice_summary.json"),
    ]
    if demand_cmd is not None and demand_marker is not None:
        commands.append(StageCommand("demand", demand_cmd, demand_marker))
    commands.extend([
        StageCommand("road", road_cmd, road_out / "road_adapter_summary.json"),
        StageCommand("validation_corridor", corridor_cmd, validation_corridor_out / "road_validation_summary.json"),
        StageCommand("validation_segment", segment_cmd, validation_segment_out / "road_validation_summary.json"),
        StageCommand(
            "validation_intersection",
            intersection_cmd,
            validation_intersection_out / "intersection_validation_summary.json",
        ),
    ])
    return commands


