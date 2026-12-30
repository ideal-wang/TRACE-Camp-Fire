from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def stable_unit(*parts: object) -> float:
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(2**64 - 1)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                fields.append(key)
                seen.add(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def adult_drivers_by_household(persons: list[dict[str, Any]], minimum_driver_age: int) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for person in persons:
        try:
            age = int(person.get("age"))
        except (TypeError, ValueError):
            continue
        if age >= minimum_driver_age:
            out[str(person.get("household_id"))].append(str(person.get("person_id")))
    return {key: sorted(values) for key, values in out.items()}


def expand_departures(
    departures: list[dict[str, str]],
    households: list[dict[str, Any]],
    persons: list[dict[str, Any]],
    participation_rate: float,
    minimum_driver_age: int,
    random_seed: int,
    occupancy_mode: str = "transfer",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if occupancy_mode != "transfer":
        raise ValueError(f"Unknown occupancy mode: {occupancy_mode}")
    household_by_id = {str(row.get("household_id")): row for row in households}
    drivers_by_household = adult_drivers_by_household(persons, minimum_driver_age)
    out: list[dict[str, Any]] = []
    extra_counts: Counter[str] = Counter()
    service_vehicle_departures = 0

    for source in departures:
        household_id = str(source.get("household_id"))
        household = household_by_id.get(household_id)
        pickup_assignment_type = str(source.get("pickup_assignment_type") or "")
        vehicle_id = str(source.get("vehicle_id") or "")
        is_official_service_vehicle = (
            pickup_assignment_type == "official_pickup"
            or vehicle_id.startswith("official_pickup")
        )
        if is_official_service_vehicle:
            # Official pickup rows use the served household_id for provenance;
            # they are not household-owned source vehicles and must not inherit
            # that passenger household's ACS vehicle count.
            available_vehicles = 0
            service_vehicle_departures += 1
        else:
            available_vehicles = (
                max(0, safe_int(household.get("num_vehicles"))) if household is not None else 0
            )

        original_driver = str(source.get("driver_person_id") or "")
        additional_drivers = [
            person_id for person_id in drivers_by_household.get(household_id, []) if person_id != original_driver
        ]
        max_extra = min(max(0, available_vehicles - 1), len(additional_drivers))
        selected_extra_drivers: list[tuple[int, str]] = []
        for extra_index in range(1, max_extra + 1):
            if stable_unit(random_seed, household_id, extra_index, "extra_vehicle") >= participation_rate:
                continue
            selected_extra_drivers.append(
                (extra_index, additional_drivers[extra_index - 1])
            )

        source_passenger_count = safe_int(source.get("passenger_count"))
        source_onboard_count = safe_int(
            source.get("onboard_passenger_count"),
            source_passenger_count,
        )
        if len(selected_extra_drivers) > max(0, source_passenger_count - 1):
            raise ValueError(
                f"{household_id} selects {len(selected_extra_drivers)} extra drivers "
                f"from only {source_passenger_count} source occupants"
            )

        row: dict[str, Any] = dict(source)
        row["passenger_count"] = source_passenger_count - len(selected_extra_drivers)
        row["onboard_passenger_count"] = source_onboard_count - len(selected_extra_drivers)
        original_capacity = max(row["passenger_count"], safe_int(source.get("effective_capacity"), 5))
        row["effective_capacity"] = original_capacity
        row["remaining_capacity"] = original_capacity - row["passenger_count"]
        row["synthetic_extra_vehicle"] = False
        row["extra_vehicle_sequence"] = 0
        row["extra_vehicle_participation_rate"] = participation_rate
        out.append(row)

        for extra_index, extra_driver in selected_extra_drivers:
            clone = dict(source)
            clone["vehicle_id"] = f"{household_id}_veh{extra_index + 1:02d}"
            clone["driver_person_id"] = extra_driver
            clone["passenger_count"] = 1
            clone["onboard_passenger_count"] = 1
            clone["passenger_person_ids"] = extra_driver
            clone["pickup_adjusted"] = False
            clone["pickup_household_count"] = 0
            clone["pickup_person_count"] = 0
            clone["pickup_household_ids"] = ""
            clone["pickup_distance_m_max"] = ""
            clone["pickup_departure_delay_min"] = 0
            clone["pickup_assignment_type"] = ""
            clone["pickup_route_required"] = False
            clone["pickup_service_ready_time"] = ""
            clone["pickup_stop_lat"] = ""
            clone["pickup_stop_lon"] = ""
            clone["pickup_stop_x"] = ""
            clone["pickup_stop_y"] = ""
            clone["effective_capacity"] = source.get("effective_capacity") or 5
            clone["remaining_capacity"] = max(
                0,
                safe_int(clone["effective_capacity"], 5) - clone["passenger_count"],
            )
            clone["synthetic_extra_vehicle"] = True
            clone["extra_vehicle_sequence"] = extra_index
            clone["extra_vehicle_participation_rate"] = participation_rate
            out.append(clone)
            extra_counts[household_id] += 1

    out.sort(key=lambda row: (str(row.get("time")), str(row.get("vehicle_id"))))
    summary = {
        "input_departures": len(departures),
        "output_departures": len(out),
        "extra_departures": len(out) - len(departures),
        "households_with_extra_departures": len(extra_counts),
        "extra_vehicle_participation_rate": participation_rate,
        "minimum_driver_age": minimum_driver_age,
        "random_seed": random_seed,
        "official_service_vehicle_departures_not_expanded": service_vehicle_departures,
        "interpretation": (
            "Each additional ACS-reported household vehicle is eligible only when a distinct household member "
            "is old enough to drive. The participation rate is the probability that an eligible extra vehicle "
            "is used during evacuation. Each selected extra driver is transferred from the source vehicle to "
            "the extra vehicle, so both household-level passenger_count and onboard_passenger_count are conserved."
        ),
        "occupancy_conservation_mode": "transfer_extra_driver_from_source_vehicle",
    }
    return out, summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Expand one-vehicle-per-household departures using ACS vehicle availability.")
    parser.add_argument("--departures", type=Path, required=True)
    parser.add_argument("--households", type=Path, required=True)
    parser.add_argument("--persons", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--extra-vehicle-participation-rate", type=float, required=True)
    parser.add_argument("--minimum-driver-age", type=int, default=16)
    parser.add_argument("--random-seed", type=int, required=True)
    parser.add_argument("--occupancy-mode", choices=("transfer",), default="transfer")
    args = parser.parse_args()

    if not 0.0 <= args.extra_vehicle_participation_rate <= 1.0:
        raise ValueError("--extra-vehicle-participation-rate must be in [0, 1]")
    expanded, expansion_summary = expand_departures(
        read_csv(args.departures),
        load_json(args.households),
        load_json(args.persons),
        args.extra_vehicle_participation_rate,
        args.minimum_driver_age,
        args.random_seed,
        args.occupancy_mode,
    )
    write_csv(args.output, expanded)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    with args.summary.open("w", encoding="utf-8") as handle:
        json.dump({**expansion_summary, "output_path": str(args.output)}, handle, indent=2)
    print(json.dumps({**expansion_summary}, indent=2))


if __name__ == "__main__":
    main()
