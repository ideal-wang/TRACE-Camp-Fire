from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


PICKUP_MODEL_VERSION = "pickup_interaction_model_v5"
DEFAULT_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        fieldnames = union_fieldnames(rows)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def union_fieldnames(rows: list[dict[str, Any]]) -> list[str]:
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    return fields


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(str(value), DEFAULT_TIME_FORMAT)


def format_time(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.strftime(DEFAULT_TIME_FORMAT)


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


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def stable_unit_float(seed: int, key: str) -> float:
    digest = hashlib.sha256(f"{seed}:{key}".encode("utf-8")).hexdigest()
    return int(digest[:16], 16) / float(0xFFFFFFFFFFFFFFFF)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def euclidean_distance_m(a: dict[str, Any], b: dict[str, Any]) -> float:
    ax = a.get("x")
    ay = a.get("y")
    bx = b.get("x")
    by = b.get("y")
    if ax is not None and ay is not None and bx is not None and by is not None:
        return math.hypot(float(ax) - float(bx), float(ay) - float(by))
    return haversine_distance_m(
        safe_float(a.get("lat")),
        safe_float(a.get("lon")),
        safe_float(b.get("lat")),
        safe_float(b.get("lon")),
    )


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    return radius_m * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def ceil_to_time_step(value: datetime, step_minutes: int) -> datetime:
    minute = value.minute
    remainder = minute % step_minutes
    snapped = value.replace(second=0, microsecond=0)
    if remainder:
        snapped += timedelta(minutes=step_minutes - remainder)
    return snapped


def minutes_between(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds() / 60.0


def load_first_pickup_requests(decision_timeseries_path: Path) -> dict[str, dict[str, Any]]:
    requests: dict[str, dict[str, Any]] = {}
    if not decision_timeseries_path.exists():
        return requests
    for row in read_csv(decision_timeseries_path):
        household_id = str(row.get("household_id") or "")
        if not household_id or household_id in requests:
            continue
        if str(row.get("status_after") or "") != "WAITING_FOR_PICKUP":
            continue
        requests[household_id] = {
            "request_time": row.get("time"),
            "step": safe_int(row.get("step")),
            "hazard_level": row.get("hazard_level"),
            "pressure": safe_float(row.get("pressure")),
            "adjusted_pressure": safe_float(row.get("adjusted_pressure")),
            "semantic_area_id": row.get("semantic_area_id"),
            "reasons": row.get("reasons"),
        }
    return requests


def helper_participation_probability(
    household: dict[str, Any],
    base_probability: float,
    smartphone_bonus: float,
    vulnerable_penalty: float,
) -> float:
    probability = base_probability
    if as_bool(household.get("has_smartphone")):
        probability += smartphone_bonus
    if (
        as_bool(household.get("has_disabled_member"))
        or as_bool(household.get("has_elderly_member"))
        or as_bool(household.get("has_child_member"))
        or as_bool(household.get("needs_assistance"))
    ):
        probability -= vulnerable_penalty
    return clamp(probability, 0.0, 1.0)


def effective_vehicle_capacity(vehicle: dict[str, Any], departure_row: dict[str, Any], default_vehicle_capacity: int) -> int:
    passenger_count = safe_int(departure_row.get("passenger_count"), safe_int(vehicle.get("passenger_count"), 0))
    stated_capacity = safe_int(vehicle.get("capacity"), 0)
    return max(int(default_vehicle_capacity), stated_capacity, passenger_count)


def first_nonempty(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def assign_persons_to_pickup_vehicle(
    persons_by_household: dict[str, list[dict[str, Any]]],
    household_id: str,
    vehicle_id: str,
    driver_person_id: str,
    departure_time: str,
    assignment_type: str,
) -> list[str]:
    assigned_ids: list[str] = []
    for person in persons_by_household.get(household_id, []):
        coordination = person.setdefault("coordination", {})
        if str(coordination.get("status", "HOME")) in {"DEPARTED", "ARRIVED"}:
            continue
        person_id = str(person.get("person_id"))
        assigned_ids.append(person_id)
        coordination["status"] = "DEPARTED"
        coordination["assigned_vehicle_id"] = vehicle_id
        coordination["assigned_driver_person_id"] = driver_person_id
        coordination["boarded_time"] = departure_time
        coordination["departure_time"] = departure_time
        coordination["pickup_assignment_type"] = assignment_type
        person["assigned_vehicle_id"] = vehicle_id
        person["passenger_status"] = "departed"
        person["status"] = "DEPARTED"
    return assigned_ids


def build_departure_curve(departure_rows: list[dict[str, Any]], step_minutes: int) -> list[dict[str, Any]]:
    times = [parse_time(str(row.get("time") or "")) for row in departure_rows]
    times = [time for time in times if time is not None]
    if not times:
        return []
    current = min(times)
    end = max(times)
    by_time = Counter(format_time(time) for time in times)
    cumulative = 0
    rows: list[dict[str, Any]] = []
    while current <= end:
        time_str = format_time(current)
        count = int(by_time.get(time_str, 0))
        cumulative += count
        rows.append(
            {
                "time": time_str,
                "departed_vehicles": count,
                "cumulative_departed_vehicles": cumulative,
            }
        )
        current += timedelta(minutes=step_minutes)
    return rows


def run_pickup_interaction_model(
    behavior_output_dir: Path,
    output_dir: Path,
    step_minutes: int = 15,
    default_vehicle_capacity: int = 5,
    max_pickup_distance_m: float = 1500.0,
    max_pickup_delay_min: float = 45.0,
    pickup_speed_kph: float = 25.0,
    response_overhead_min: float = 5.0,
    helper_participation_rate: float = 0.55,
    helper_smartphone_bonus: float = 0.15,
    helper_vulnerable_penalty: float = 0.10,
    max_pickup_households_per_vehicle: int = 1,
    enable_official_pickup: bool = False,
    official_response_delay_min: float = 45.0,
    official_vehicle_capacity: int = 12,
    official_vehicle_weight: float = 1.0,
    official_vehicle_id_prefix: str = "official_pickup",
    random_seed: int = 20181108,
    official_id_mode: str = "sequential",
) -> dict[str, Any]:
    households_path = behavior_output_dir / "household_states_after_behavior.json"
    vehicles_path = behavior_output_dir / "vehicle_states_after_behavior.json"
    persons_path = behavior_output_dir / "person_states_after_behavior.json"
    departures_path = behavior_output_dir / "vehicle_departures.csv"
    decisions_path = behavior_output_dir / "household_decision_timeseries.csv"

    households = load_json(households_path)
    vehicles = load_json(vehicles_path)
    persons = load_json(persons_path) if persons_path.exists() else []
    departure_rows = read_csv(departures_path)
    first_requests = load_first_pickup_requests(decisions_path)

    household_by_id = {str(row["household_id"]): row for row in households}
    vehicle_by_id = {str(row["vehicle_id"]): row for row in vehicles}
    persons_by_household: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for person in persons:
        persons_by_household[str(person.get("household_id"))].append(person)
    departure_by_vehicle = {str(row["vehicle_id"]): row for row in departure_rows}

    waiting_households = [
        household
        for household in households
        if str(household.get("status") or "") == "WAITING_FOR_PICKUP"
    ]
    waiting_households.sort(
        key=lambda household: (
            first_nonempty(first_requests.get(str(household.get("household_id")), {}).get("request_time"), "9999"),
            -float(first_requests.get(str(household.get("household_id")), {}).get("adjusted_pressure") or 0.0),
            str(household.get("household_id")),
        )
    )

    helper_state: dict[str, dict[str, Any]] = {}
    for vehicle_id, departure in departure_by_vehicle.items():
        vehicle = vehicle_by_id.get(vehicle_id, {})
        helper_household = household_by_id.get(str(departure.get("household_id") or vehicle.get("household_id")), {})
        original_departure = parse_time(str(departure.get("time") or ""))
        if original_departure is None:
            continue
        capacity = effective_vehicle_capacity(vehicle, departure, default_vehicle_capacity)
        passenger_count = safe_int(departure.get("passenger_count"), safe_int(vehicle.get("passenger_count"), 0))
        spare_capacity = capacity - passenger_count
        if spare_capacity <= 0:
            continue

        probability = helper_participation_probability(
            helper_household,
            base_probability=helper_participation_rate,
            smartphone_bonus=helper_smartphone_bonus,
            vulnerable_penalty=helper_vulnerable_penalty,
        )
        score = stable_unit_float(random_seed, vehicle_id)
        if score > probability:
            continue

        helper_state[vehicle_id] = {
            "vehicle_id": vehicle_id,
            "household_id": str(departure.get("household_id") or vehicle.get("household_id") or ""),
            "departure": departure,
            "vehicle": vehicle,
            "household": helper_household,
            "origin": vehicle.get("origin") or {
                "x": departure.get("origin_x"),
                "y": departure.get("origin_y"),
                "lat": departure.get("origin_lat"),
                "lon": departure.get("origin_lon"),
            },
            "original_departure_time": original_departure,
            "adjusted_departure_time": original_departure,
            "capacity": capacity,
            "passenger_count": passenger_count,
            "remaining_capacity": spare_capacity,
            "pickup_count": 0,
            "pickup_person_count": 0,
            "assignments": [],
            "participation_probability": round(probability, 4),
            "participation_score": round(score, 4),
        }

    assignments: list[dict[str, Any]] = []
    unassigned_rows: list[dict[str, Any]] = []

    for target in waiting_households:
        target_id = str(target.get("household_id"))
        request = first_requests.get(target_id, {})
        request_time = parse_time(first_nonempty(request.get("request_time"), target.get("evacuation_decision_time"), target.get("first_warning_time")))
        if request_time is None:
            unassigned_rows.append(unassigned_pickup_row(target, request, "missing_request_time"))
            continue

        target_person_ids = [
            str(person.get("person_id"))
            for person in persons_by_household.get(target_id, [])
            if str((person.get("coordination") or {}).get("status", "HOME")) not in {"DEPARTED", "ARRIVED"}
        ]
        target_size = len(target_person_ids) if target_person_ids else safe_int(target.get("household_size"), 1)
        target_location = target.get("home_location") or {}
        best: tuple[float, str, dict[str, Any], float, datetime] | None = None
        nearest_distance = None
        nearest_vehicle_id = None
        capacity_candidate_count = 0
        time_candidate_count = 0

        for vehicle_id, helper in helper_state.items():
            if helper["remaining_capacity"] < target_size:
                continue
            if helper["pickup_count"] >= max_pickup_households_per_vehicle:
                continue
            capacity_candidate_count += 1
            original_departure = helper["original_departure_time"]
            if original_departure < request_time:
                continue
            distance_m = euclidean_distance_m(target_location, helper["origin"])
            if nearest_distance is None or distance_m < nearest_distance:
                nearest_distance = distance_m
                nearest_vehicle_id = vehicle_id
            if distance_m > max_pickup_distance_m:
                continue

            travel_delay_min = response_overhead_min + (distance_m / 1000.0) / max(pickup_speed_kph, 1.0) * 60.0
            pickup_ready_time = request_time + timedelta(minutes=travel_delay_min)
            adjusted_departure = ceil_to_time_step(max(original_departure, pickup_ready_time), step_minutes)
            delay_after_request = minutes_between(adjusted_departure, request_time)
            if delay_after_request > max_pickup_delay_min:
                continue
            time_candidate_count += 1

            original_delay = minutes_between(adjusted_departure, original_departure)
            score = distance_m + delay_after_request * 30.0 + original_delay * 20.0
            if best is None or score < best[0]:
                best = (score, vehicle_id, helper, distance_m, adjusted_departure)

        if best is None:
            reason = "no_capacity_candidate"
            if capacity_candidate_count > 0:
                reason = "no_candidate_within_distance_time_window"
            unassigned_rows.append(
                unassigned_pickup_row(
                    target,
                    request,
                    reason,
                    nearest_vehicle_id=nearest_vehicle_id,
                    nearest_candidate_distance_m=nearest_distance,
                    capacity_candidate_count=capacity_candidate_count,
                    time_candidate_count=time_candidate_count,
                )
            )
            continue

        _, vehicle_id, helper, distance_m, adjusted_departure = best
        passenger_count_before = helper["passenger_count"]
        passenger_count_after = passenger_count_before + target_size
        helper["passenger_count"] = passenger_count_after
        helper["remaining_capacity"] -= target_size
        helper["pickup_count"] += 1
        helper["pickup_person_count"] += target_size
        helper["adjusted_departure_time"] = max(helper["adjusted_departure_time"], adjusted_departure)

        assignment = {
            "assignment_type": "private_helper",
            "target_household_id": target_id,
            "helper_household_id": helper["household_id"],
            "helper_vehicle_id": vehicle_id,
            "request_time": format_time(request_time),
            "helper_original_departure_time": format_time(helper["original_departure_time"]),
            "adjusted_departure_time": format_time(helper["adjusted_departure_time"]),
            "distance_m": round(distance_m, 2),
            "pickup_lat": target_location.get("lat"),
            "pickup_lon": target_location.get("lon"),
            "pickup_x": target_location.get("x"),
            "pickup_y": target_location.get("y"),
            "pickup_delay_min": round(minutes_between(helper["adjusted_departure_time"], request_time), 2),
            "departure_delay_min": round(minutes_between(helper["adjusted_departure_time"], helper["original_departure_time"]), 2),
            "target_household_size": target_size,
            "target_person_ids": ";".join(target_person_ids),
            "passenger_count_before": passenger_count_before,
            "passenger_count_after": passenger_count_after,
            "effective_capacity": helper["capacity"],
            "remaining_capacity_after": helper["remaining_capacity"],
            "target_archetype_id": target.get("archetype_id"),
            "target_has_smartphone": target.get("has_smartphone"),
            "target_has_disabled_member": target.get("has_disabled_member"),
            "target_has_elderly_member": target.get("has_elderly_member"),
            "target_has_child_member": target.get("has_child_member"),
            "target_needs_assistance": target.get("needs_assistance"),
            "target_semantic_area_id": request.get("semantic_area_id"),
            "target_pressure": request.get("pressure"),
            "target_adjusted_pressure": request.get("adjusted_pressure"),
            "helper_participation_probability": helper["participation_probability"],
            "helper_participation_score": helper["participation_score"],
        }
        assignments.append(assignment)
        helper["assignments"].append(assignment)

        target["status"] = "PICKED_UP"
        target["assigned_helper_household_id"] = helper["household_id"]
        target["assigned_pickup_vehicle_id"] = vehicle_id
        target["departure_time"] = assignment["adjusted_departure_time"]
        target["action_state"] = dict(target.get("action_state") or {})
        target["action_state"]["current_physical_action"] = "EVACUATE_AS_PASSENGER"
        target["action_state"]["current_coordination_mode"] = "pickup"
        target["action_state"]["current_leader_household_id"] = helper["household_id"]
        target["action_state"]["current_leader_vehicle_id"] = vehicle_id
        target["action_state"]["current_action_phase"] = "moving"
        target["extra"] = dict(target.get("extra") or {})
        target["extra"]["pickup_assignment"] = assignment
        assigned_person_ids = assign_persons_to_pickup_vehicle(
            persons_by_household=persons_by_household,
            household_id=target_id,
            vehicle_id=vehicle_id,
            driver_person_id=str((helper.get("vehicle") or {}).get("driver_person_id") or ""),
            departure_time=assignment["adjusted_departure_time"],
            assignment_type="private_helper",
        )
        assignment["target_person_ids"] = ";".join(assigned_person_ids or target_person_ids)

    official_departure_rows: list[dict[str, Any]] = []
    official_vehicle_states: list[dict[str, Any]] = []
    if enable_official_pickup and unassigned_rows:
        unassigned_rows, official_assignments, official_departure_rows, official_vehicle_states = assign_official_pickups(
            unassigned_rows=unassigned_rows,
            household_by_id=household_by_id,
            step_minutes=step_minutes,
            official_response_delay_min=official_response_delay_min,
            official_vehicle_capacity=official_vehicle_capacity,
            official_vehicle_weight=official_vehicle_weight,
            official_vehicle_id_prefix=official_vehicle_id_prefix,
            official_id_mode=official_id_mode,
            persons_by_household=persons_by_household,
        )
        assignments.extend(official_assignments)

    for row in unassigned_rows:
        household = household_by_id.get(str(row.get("target_household_id") or ""))
        if household is not None:
            household["extra"] = dict(household.get("extra") or {})
            household["extra"]["pickup_unassigned_reason"] = row.get("reason")

    adjusted_departure_rows: list[dict[str, Any]] = []
    for row in departure_rows:
        vehicle_id = str(row.get("vehicle_id") or "")
        helper = helper_state.get(vehicle_id)
        adjusted = dict(row)
        adjusted["original_time"] = row.get("time")
        adjusted["pickup_adjusted"] = False
        adjusted["pickup_household_count"] = 0
        adjusted["pickup_person_count"] = 0
        adjusted["onboard_passenger_count"] = safe_int(row.get("passenger_count"))
        adjusted["effective_capacity"] = effective_vehicle_capacity(vehicle_by_id.get(vehicle_id, {}), row, default_vehicle_capacity)
        adjusted["remaining_capacity"] = int(adjusted["effective_capacity"]) - safe_int(row.get("passenger_count"))
        adjusted["pickup_household_ids"] = ""
        adjusted["pickup_distance_m_max"] = ""
        adjusted["pickup_departure_delay_min"] = 0
        adjusted["pickup_route_required"] = False
        adjusted["pickup_service_ready_time"] = ""
        adjusted["pickup_stop_lat"] = ""
        adjusted["pickup_stop_lon"] = ""
        adjusted["pickup_stop_x"] = ""
        adjusted["pickup_stop_y"] = ""
        if helper is not None and helper["assignments"]:
            adjusted_time = helper["adjusted_departure_time"]
            # The helper leaves at its original departure time, travels to the
            # pickup household, and may wait there until service is ready.
            adjusted["time"] = format_time(helper["original_departure_time"])
            adjusted["passenger_count"] = helper["passenger_count"]
            adjusted["onboard_passenger_count"] = helper["passenger_count"] - helper["pickup_person_count"]
            adjusted["pickup_adjusted"] = True
            adjusted["pickup_household_count"] = helper["pickup_count"]
            adjusted["pickup_person_count"] = helper["pickup_person_count"]
            adjusted["effective_capacity"] = helper["capacity"]
            adjusted["remaining_capacity"] = helper["remaining_capacity"]
            adjusted["pickup_household_ids"] = ";".join(str(a["target_household_id"]) for a in helper["assignments"])
            existing_person_ids = [item for item in str(adjusted.get("passenger_person_ids") or "").split(";") if item]
            pickup_person_ids = [
                person_id
                for assignment in helper["assignments"]
                for person_id in str(assignment.get("target_person_ids") or "").split(";")
                if person_id
            ]
            adjusted["passenger_person_ids"] = ";".join(dict.fromkeys(existing_person_ids + pickup_person_ids))
            adjusted["pickup_distance_m_max"] = round(max(float(a["distance_m"]) for a in helper["assignments"]), 2)
            adjusted["pickup_departure_delay_min"] = round(minutes_between(adjusted_time, helper["original_departure_time"]), 2)
            first_assignment = helper["assignments"][0]
            adjusted["pickup_route_required"] = True
            adjusted["pickup_service_ready_time"] = format_time(adjusted_time)
            adjusted["pickup_stop_lat"] = first_assignment.get("pickup_lat")
            adjusted["pickup_stop_lon"] = first_assignment.get("pickup_lon")
            adjusted["pickup_stop_x"] = first_assignment.get("pickup_x")
            adjusted["pickup_stop_y"] = first_assignment.get("pickup_y")
        adjusted_departure_rows.append(adjusted)

    adjusted_departure_rows.extend(official_departure_rows)
    # S8 changes the identity used by the destination draw after matching; the
    # departure table keeps the same time/assignment-order sort as the base run.
    assignment_order = {row["vehicle_id"]: f"{official_vehicle_id_prefix}_{i:05d}"
                        for i, row in enumerate(official_departure_rows, 1)}
    adjusted_departure_rows.sort(key=lambda row: (row["time"], assignment_order.get(row["vehicle_id"], row["vehicle_id"])))

    for vehicle_id, helper in helper_state.items():
        if not helper["assignments"]:
            continue
        vehicle = vehicle_by_id.get(vehicle_id)
        if vehicle is None:
            continue
        vehicle["passenger_count"] = helper["passenger_count"]
        vehicle["capacity"] = helper["capacity"]
        existing_person_ids = [str(item) for item in vehicle.get("passenger_person_ids") or []]
        pickup_person_ids = [
            person_id
            for assignment in helper["assignments"]
            for person_id in str(assignment.get("target_person_ids") or "").split(";")
            if person_id
        ]
        vehicle["passenger_person_ids"] = list(dict.fromkeys(existing_person_ids + pickup_person_ids))
        vehicle["departure_time"] = format_time(helper["original_departure_time"])
        vehicle["extra"] = dict(vehicle.get("extra") or {})
        vehicle["extra"]["pickup_assignments"] = helper["assignments"]
        vehicle["extra"]["pickup_service_ready_time"] = format_time(helper["adjusted_departure_time"])
    vehicles.extend(official_vehicle_states)

    status_counts_after = Counter(str(h.get("status", "UNKNOWN")) for h in households)
    assigned_by_area = Counter(str(row.get("target_semantic_area_id") or "UNKNOWN") for row in assignments)
    assigned_by_type = Counter(str(row.get("assignment_type") or "private_helper") for row in assignments)
    unassigned_by_reason = Counter(str(row.get("reason") or "UNKNOWN") for row in unassigned_rows)
    helper_pickup_counts = Counter(int(helper["pickup_count"]) for helper in helper_state.values())
    assigned_sizes = [safe_int(row.get("target_household_size"), 0) for row in assignments]
    delay_values = [safe_float(row.get("pickup_delay_min"), 0.0) for row in assignments]
    distance_values = [safe_float(row.get("distance_m"), 0.0) for row in assignments]

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "vehicle_departures_with_pickups.csv", adjusted_departure_rows)
    write_csv(output_dir / "departure_curve_with_pickups.csv", build_departure_curve(adjusted_departure_rows, step_minutes))
    write_csv(output_dir / "pickup_assignments.csv", assignments)
    write_csv(output_dir / "pickup_unassigned_households.csv", unassigned_rows)
    save_json(output_dir / "household_states_after_pickup.json", households)
    save_json(output_dir / "vehicle_states_after_pickup.json", vehicles)
    if persons:
        save_json(output_dir / "person_states_after_pickup.json", persons)

    summary = {
        "pickup_model_version": PICKUP_MODEL_VERSION,
        "behavior_output_dir": str(behavior_output_dir),
        "step_minutes": step_minutes,
        "parameters": {
            "default_vehicle_capacity": default_vehicle_capacity,
            "max_pickup_distance_m": max_pickup_distance_m,
            "max_pickup_delay_min": max_pickup_delay_min,
            "pickup_speed_kph": pickup_speed_kph,
            "response_overhead_min": response_overhead_min,
            "helper_participation_rate": helper_participation_rate,
            "helper_smartphone_bonus": helper_smartphone_bonus,
            "helper_vulnerable_penalty": helper_vulnerable_penalty,
            "max_pickup_households_per_vehicle": max_pickup_households_per_vehicle,
            "enable_official_pickup": enable_official_pickup,
            "official_response_delay_min": official_response_delay_min,
            "official_vehicle_capacity": official_vehicle_capacity,
            "official_vehicle_weight": official_vehicle_weight,
            "official_vehicle_id_prefix": official_vehicle_id_prefix,
            "official_id_mode": official_id_mode,
            "random_seed": random_seed,
        },
        "households": len(households),
        "vehicles": len(vehicles),
        "persons": len(persons) if persons else None,
        "departures_in": len(departure_rows),
        "departures_out": len(adjusted_departure_rows),
        "waiting_households_in": len(waiting_households),
        "pickup_assigned_households": len(assignments),
        "pickup_assigned_persons": int(sum(assigned_sizes)),
        "private_pickup_assigned_households": int(assigned_by_type.get("private_helper", 0)),
        "official_pickup_assigned_households": int(assigned_by_type.get("official_pickup", 0)),
        "official_pickup_vehicles_added": len(official_departure_rows),
        "pickup_unassigned_households": len(unassigned_rows),
        "eligible_helper_vehicles": len(helper_state),
        "helper_vehicles_used": sum(1 for helper in helper_state.values() if helper["pickup_count"] > 0),
        "household_status_counts_after_pickup": dict(status_counts_after.most_common()),
        "assigned_pickups_by_area": dict(assigned_by_area.most_common()),
        "assigned_pickups_by_type": dict(assigned_by_type.most_common()),
        "unassigned_by_reason": dict(unassigned_by_reason.most_common()),
        "helper_pickup_count_distribution": {str(k): v for k, v in sorted(helper_pickup_counts.items())},
        "pickup_distance_m": summarize_numeric(distance_values),
        "pickup_delay_min": summarize_numeric(delay_values),
        "assumption_note": (
            "Private helpers retain their original departure time and carry an explicit pickup stop plus "
            "a service-ready time. The road adapter routes the helper to that household before the final exit. "
            "Official pickup vehicles remain an on-scene response-time scenario because station origins are unknown."
        ),
    }
    save_json(output_dir / "pickup_summary.json", summary)
    return summary


def assign_official_pickups(
    unassigned_rows: list[dict[str, Any]],
    household_by_id: dict[str, dict[str, Any]],
    step_minutes: int,
    official_response_delay_min: float,
    official_vehicle_capacity: int,
    official_vehicle_weight: float,
    official_vehicle_id_prefix: str,
    persons_by_household: dict[str, list[dict[str, Any]]],
    official_id_mode: str = "sequential",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    remaining_unassigned: list[dict[str, Any]] = []
    assignments: list[dict[str, Any]] = []
    departures: list[dict[str, Any]] = []
    vehicles: list[dict[str, Any]] = []

    for row in unassigned_rows:
        target_id = str(row.get("target_household_id") or "")
        target = household_by_id.get(target_id)
        if target is None:
            row["reason"] = "missing_household_state"
            remaining_unassigned.append(row)
            continue
        target_person_ids = [
            str(person.get("person_id"))
            for person in persons_by_household.get(target_id, [])
            if str((person.get("coordination") or {}).get("status", "HOME")) not in {"DEPARTED", "ARRIVED"}
        ]
        target_size = len(target_person_ids) if target_person_ids else safe_int(
            target.get("household_size"), safe_int(row.get("target_household_size"), 1)
        )
        if target_size > official_vehicle_capacity:
            row["reason"] = "official_capacity_exceeded"
            remaining_unassigned.append(row)
            continue

        request_time = parse_time(str(row.get("request_time") or ""))
        if request_time is None:
            request_time = parse_time(first_nonempty(target.get("evacuation_decision_time"), target.get("first_warning_time")))
        if request_time is None:
            row["reason"] = "missing_request_time"
            remaining_unassigned.append(row)
            continue

        vehicle_index = len(assignments) + 1
        vehicle_id = f"{official_vehicle_id_prefix}_{vehicle_index:05d}"
        if official_id_mode == "household":
            vehicle_id = f"{official_vehicle_id_prefix}_hh_{target_id}"
        departure_time = ceil_to_time_step(
            request_time + timedelta(minutes=official_response_delay_min),
            step_minutes,
        )
        departure_time_str = format_time(departure_time)
        loc = target.get("home_location") or {}
        behavior_params = target.get("behavior_params") or {}
        readiness = target.get("readiness") or {}

        assignment = {
            "assignment_type": "official_pickup",
            "target_household_id": target_id,
            "helper_household_id": "official_transport",
            "helper_vehicle_id": vehicle_id,
            "request_time": format_time(request_time),
            "helper_original_departure_time": "",
            "adjusted_departure_time": departure_time_str,
            "distance_m": 0.0,
            "pickup_delay_min": round(minutes_between(departure_time, request_time), 2),
            "departure_delay_min": round(minutes_between(departure_time, request_time), 2),
            "target_household_size": target_size,
            "target_person_ids": ";".join(target_person_ids),
            "passenger_count_before": 0,
            "passenger_count_after": target_size,
            "effective_capacity": official_vehicle_capacity,
            "remaining_capacity_after": official_vehicle_capacity - target_size,
            "target_archetype_id": target.get("archetype_id"),
            "target_has_smartphone": target.get("has_smartphone"),
            "target_has_disabled_member": target.get("has_disabled_member"),
            "target_has_elderly_member": target.get("has_elderly_member"),
            "target_has_child_member": target.get("has_child_member"),
            "target_needs_assistance": target.get("needs_assistance"),
            "target_semantic_area_id": row.get("target_semantic_area_id"),
            "target_pressure": row.get("target_pressure"),
            "target_adjusted_pressure": row.get("target_adjusted_pressure"),
            "helper_participation_probability": "",
            "helper_participation_score": "",
        }
        assignments.append(assignment)

        target["status"] = "PICKED_UP_OFFICIAL"
        target["assigned_helper_household_id"] = "official_transport"
        target["assigned_pickup_vehicle_id"] = vehicle_id
        target["departure_time"] = departure_time_str
        target["action_state"] = dict(target.get("action_state") or {})
        target["action_state"]["current_physical_action"] = "PASSENGER_EVACUATE_DRIVE"
        target["action_state"]["current_coordination_mode"] = "official_pickup"
        target["action_state"]["current_leader_household_id"] = "official_transport"
        target["action_state"]["current_leader_vehicle_id"] = vehicle_id
        target["action_state"]["current_action_phase"] = "moving"
        target["extra"] = dict(target.get("extra") or {})
        target["extra"]["pickup_assignment"] = assignment
        assigned_person_ids = assign_persons_to_pickup_vehicle(
            persons_by_household=persons_by_household,
            household_id=target_id,
            vehicle_id=vehicle_id,
            driver_person_id="official_driver",
            departure_time=departure_time_str,
            assignment_type="official_pickup",
        )
        assignment["target_person_ids"] = ";".join(assigned_person_ids or target_person_ids)

        departures.append(
            {
                "time": departure_time_str,
                "vehicle_id": vehicle_id,
                "household_id": target_id,
                "origin_lat": loc.get("lat"),
                "origin_lon": loc.get("lon"),
                "origin_x": loc.get("x"),
                "origin_y": loc.get("y"),
                "driver_person_id": "official_driver",
                "passenger_person_ids": assignment["target_person_ids"],
                "passenger_count": target_size,
                "onboard_passenger_count": target_size,
                "vehicle_weight": official_vehicle_weight,
                "household_archetype_id": target.get("archetype_id"),
                "household_size": target_size,
                "needs_mobility_support": behavior_params.get("needs_mobility_support"),
                "readiness_score": readiness.get("readiness_score"),
                "evacuation_threshold": readiness.get("evacuation_threshold"),
                "original_time": "",
                "pickup_adjusted": True,
                "pickup_household_count": 1,
                "pickup_person_count": target_size,
                "effective_capacity": official_vehicle_capacity,
                "remaining_capacity": official_vehicle_capacity - target_size,
                "pickup_household_ids": target_id,
                "pickup_distance_m_max": 0.0,
                "pickup_departure_delay_min": round(minutes_between(departure_time, request_time), 2),
                "pickup_assignment_type": "official_pickup",
            }
        )
        vehicles.append(build_official_vehicle_state(target, vehicle_id, loc, departure_time_str, official_vehicle_capacity, official_vehicle_weight))

    return remaining_unassigned, assignments, departures, vehicles


def build_official_vehicle_state(
    target: dict[str, Any],
    vehicle_id: str,
    loc: dict[str, Any],
    departure_time: str,
    capacity: int,
    vehicle_weight: float,
) -> dict[str, Any]:
    return {
        "vehicle_id": vehicle_id,
        "household_id": target.get("household_id"),
        "origin": loc,
        "current_location": loc,
        "driver_person_id": "official_driver",
        "passenger_person_ids": list(target.get("person_ids") or []),
        "passenger_count": safe_int(target.get("household_size"), len(target.get("person_ids") or [])),
        "capacity": capacity,
        "status": "DEPARTED",
        "route_preference": "time_risk_balanced",
        "destination_preference": None,
        "destination_name": None,
        "destination_type": "exit",
        "departure_time": departure_time,
        "arrival_time": None,
        "vehicle_weight": vehicle_weight,
        "navigation_state": {
            "active": False,
            "mode": "drive",
            "destination_name": None,
            "destination_type": "exit",
            "destination_lat": None,
            "destination_lon": None,
            "planned_at": None,
            "last_replan_reason": None,
            "replan_count": 0,
            "next_waypoint_idx": 0,
            "route_distance_m": None,
            "route_eta_min": None,
            "route_edges": [],
            "current_edge_id": None,
            "current_edge_index": 0,
            "current_road_name": None,
            "distance_on_edge_m": 0.0,
        },
        "extra": {
            "source_state": "official_pickup",
            "expected_vehicle_weight": vehicle_weight,
        },
    }


def summarize_numeric(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "mean": None, "max": None}
    return {
        "min": round(min(values), 4),
        "mean": round(sum(values) / len(values), 4),
        "max": round(max(values), 4),
    }


def unassigned_pickup_row(
    target: dict[str, Any],
    request: dict[str, Any],
    reason: str,
    nearest_vehicle_id: str | None = None,
    nearest_candidate_distance_m: float | None = None,
    capacity_candidate_count: int = 0,
    time_candidate_count: int = 0,
) -> dict[str, Any]:
    return {
        "target_household_id": target.get("household_id"),
        "reason": reason,
        "request_time": request.get("request_time"),
        "target_household_size": target.get("household_size"),
        "target_archetype_id": target.get("archetype_id"),
        "target_has_smartphone": target.get("has_smartphone"),
        "target_has_disabled_member": target.get("has_disabled_member"),
        "target_has_elderly_member": target.get("has_elderly_member"),
        "target_has_child_member": target.get("has_child_member"),
        "target_needs_assistance": target.get("needs_assistance"),
        "target_semantic_area_id": request.get("semantic_area_id"),
        "target_pressure": request.get("pressure"),
        "target_adjusted_pressure": request.get("adjusted_pressure"),
        "nearest_vehicle_id": nearest_vehicle_id,
        "nearest_candidate_distance_m": None if nearest_candidate_distance_m is None else round(nearest_candidate_distance_m, 2),
        "capacity_candidate_count": capacity_candidate_count,
        "time_candidate_count": time_candidate_count,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Assign no-vehicle households to nearby helper vehicles after the behavior layer."
    )
    parser.add_argument("--behavior-output-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--step-minutes", type=int, default=15)
    parser.add_argument("--default-vehicle-capacity", type=int, default=5)
    parser.add_argument("--max-pickup-distance-m", type=float, default=1500.0)
    parser.add_argument("--max-pickup-delay-min", type=float, default=45.0)
    parser.add_argument("--pickup-speed-kph", type=float, default=25.0)
    parser.add_argument("--response-overhead-min", type=float, default=5.0)
    parser.add_argument("--helper-participation-rate", type=float, default=0.55)
    parser.add_argument("--helper-smartphone-bonus", type=float, default=0.15)
    parser.add_argument("--helper-vulnerable-penalty", type=float, default=0.10)
    parser.add_argument("--max-pickup-households-per-vehicle", type=int, default=1)
    parser.add_argument("--enable-official-pickup", action="store_true")
    parser.add_argument("--official-response-delay-min", type=float, default=45.0)
    parser.add_argument("--official-vehicle-capacity", type=int, default=12)
    parser.add_argument("--official-vehicle-weight", type=float, default=1.0)
    parser.add_argument("--official-vehicle-id-prefix", default="official_pickup")
    parser.add_argument("--official-id-mode", choices=("sequential", "household"), default="sequential")
    parser.add_argument("--random-seed", type=int, default=20181108)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = run_pickup_interaction_model(
        behavior_output_dir=args.behavior_output_dir,
        output_dir=args.output_dir,
        step_minutes=args.step_minutes,
        default_vehicle_capacity=args.default_vehicle_capacity,
        max_pickup_distance_m=args.max_pickup_distance_m,
        max_pickup_delay_min=args.max_pickup_delay_min,
        pickup_speed_kph=args.pickup_speed_kph,
        response_overhead_min=args.response_overhead_min,
        helper_participation_rate=args.helper_participation_rate,
        helper_smartphone_bonus=args.helper_smartphone_bonus,
        helper_vulnerable_penalty=args.helper_vulnerable_penalty,
        max_pickup_households_per_vehicle=args.max_pickup_households_per_vehicle,
        enable_official_pickup=args.enable_official_pickup,
        official_response_delay_min=args.official_response_delay_min,
        official_vehicle_capacity=args.official_vehicle_capacity,
        official_vehicle_weight=args.official_vehicle_weight,
        official_vehicle_id_prefix=args.official_vehicle_id_prefix,
        official_id_mode=args.official_id_mode,
        random_seed=args.random_seed,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
