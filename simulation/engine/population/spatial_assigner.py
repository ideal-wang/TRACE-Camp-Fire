from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path
from typing import Any


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in ("", None):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value in ("", None):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def load_buildings(building_csv: Path, min_area: float = 0.0) -> list[dict[str, Any]]:
    buildings: list[dict[str, Any]] = []
    with building_csv.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            lon = _to_float(row.get("lon"), default=999.0)
            lat = _to_float(row.get("lat"), default=999.0)
            x_center = _to_float(row.get("x_center"), default=0.0)
            y_center = _to_float(row.get("y_center"), default=0.0)
            area = _to_float(row.get("area"), default=0.0)
            build_id = row.get("build_id")
            if build_id in ("", None):
                continue
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                continue
            if x_center == 0.0 or y_center == 0.0:
                continue
            if area < min_area:
                continue
            buildings.append(
                {
                    "building_id": str(_to_int(build_id)),
                    "lon": lon,
                    "lat": lat,
                    "area": area,
                    "x_center": x_center,
                    "y_center": y_center,
                }
            )
    if not buildings:
        raise ValueError(f"No usable buildings loaded from {building_csv}")
    return buildings


def weighted_sample_without_replacement(
    items: list[dict[str, Any]],
    weights: list[float],
    n: int,
    rng: random.Random,
) -> list[dict[str, Any]]:
    if n > len(items):
        raise ValueError("Cannot sample more items than available without replacement.")

    remaining_items = list(items)
    remaining_weights = [max(1e-9, float(w)) for w in weights]
    selected: list[dict[str, Any]] = []

    for _ in range(n):
        idx = rng.choices(range(len(remaining_items)), weights=remaining_weights, k=1)[0]
        selected.append(remaining_items.pop(idx))
        remaining_weights.pop(idx)
    return selected


def assign_buildings(
    households: list[dict[str, Any]],
    buildings: list[dict[str, Any]],
    seed: int = 42,
    weight_by_area: bool = True,
    allow_replacement: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(seed)
    weights = [max(1.0, b["area"]) if weight_by_area else 1.0 for b in buildings]

    if allow_replacement or len(households) > len(buildings):
        selected = rng.choices(buildings, weights=weights, k=len(households))
        replacement_used = True
    else:
        selected = weighted_sample_without_replacement(buildings, weights, len(households), rng)
        replacement_used = False

    updated_households: list[dict[str, Any]] = []
    mapping_rows: list[dict[str, Any]] = []

    for household, building in zip(households, selected):
        item = dict(household)
        item["home_building_id"] = building["building_id"]
        item["home_location"] = {
            "x": building["x_center"],
            "y": building["y_center"],
            "lat": building["lat"],
            "lon": building["lon"],
            "coordinate_source": "building_x_center_y_center",
        }
        extra = dict(item.get("extra") or {})
        extra["home_building_area"] = building["area"]
        extra["home_assignment_method"] = "area_weighted_sample_with_replacement" if replacement_used else "area_weighted_sample_without_replacement"
        extra["home_coordinate_source"] = "building_x_center_y_center"
        item["extra"] = extra
        updated_households.append(item)

        mapping_rows.append(
            {
                "household_id": item.get("household_id"),
                "building_id": building["building_id"],
                "home_x": building["x_center"],
                "home_y": building["y_center"],
                "home_lon": building["lon"],
                "home_lat": building["lat"],
                "building_area": building["area"],
                "household_size": item.get("household_size"),
                "archetype_id": item.get("archetype_id"),
            }
        )

    return updated_households, mapping_rows


def update_vehicle_origins(
    vehicles: list[dict[str, Any]],
    households: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    home_by_household = {
        household["household_id"]: household.get("home_location")
        for household in households
        if household.get("household_id")
    }

    updated: list[dict[str, Any]] = []
    for vehicle in vehicles:
        item = dict(vehicle)
        home = home_by_household.get(item.get("household_id"))
        if home:
            item["origin"] = dict(home)
        updated.append(item)
    return updated


def write_mapping_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "household_id",
        "building_id",
        "home_x",
        "home_y",
        "home_lon",
        "home_lat",
        "building_area",
        "household_size",
        "archetype_id",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def summarize(
    households: list[dict[str, Any]],
    vehicles: list[dict[str, Any]],
    buildings: list[dict[str, Any]],
    mapping_rows: list[dict[str, Any]],
    seed: int,
    weight_by_area: bool,
) -> dict[str, Any]:
    assigned_buildings = {row["building_id"] for row in mapping_rows}
    xs = [float(row["home_x"]) for row in mapping_rows]
    ys = [float(row["home_y"]) for row in mapping_rows]
    lats = [float(row["home_lat"]) for row in mapping_rows]
    lons = [float(row["home_lon"]) for row in mapping_rows]
    return {
        "households": len(households),
        "vehicles": len(vehicles),
        "candidate_buildings": len(buildings),
        "assigned_buildings": len(assigned_buildings),
        "building_reuse_count": len(mapping_rows) - len(assigned_buildings),
        "seed": seed,
        "weight_by_area": weight_by_area,
        "coordinate_source": "building_x_center_y_center",
        "x_range": [min(xs), max(xs)] if xs else None,
        "y_range": [min(ys), max(ys)] if ys else None,
        "lat_range": [min(lats), max(lats)] if lats else None,
        "lon_range": [min(lons), max(lons)] if lons else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Assign synthetic households to Camp Fire building locations.")
    parser.add_argument("--input-dir", type=Path, required=True, help="Directory containing synthetic_households/persons/vehicles JSON.")
    parser.add_argument("--building-csv", type=Path, required=True, help="building_location_data.csv path.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory for spatially assigned population.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-building-area", type=float, default=0.0)
    parser.add_argument("--uniform", action="store_true", help="Use uniform building sampling instead of area-weighted sampling.")
    parser.add_argument("--allow-replacement", action="store_true", help="Allow assigning multiple households to one building.")
    args = parser.parse_args()

    households = load_json(args.input_dir / "synthetic_households.json")
    persons = load_json(args.input_dir / "synthetic_persons.json")
    vehicles = load_json(args.input_dir / "synthetic_vehicles.json")
    buildings = load_buildings(args.building_csv, min_area=args.min_building_area)

    updated_households, mapping_rows = assign_buildings(
        households=households,
        buildings=buildings,
        seed=args.seed,
        weight_by_area=not args.uniform,
        allow_replacement=args.allow_replacement,
    )
    updated_vehicles = update_vehicle_origins(vehicles, updated_households)

    save_json(args.output_dir / "synthetic_households.json", updated_households)
    save_json(args.output_dir / "synthetic_persons.json", persons)
    save_json(args.output_dir / "synthetic_vehicles.json", updated_vehicles)
    write_mapping_csv(args.output_dir / "household_building_assignment.csv", mapping_rows)
    save_json(
        args.output_dir / "spatial_assignment_summary.json",
        summarize(updated_households, updated_vehicles, buildings, mapping_rows, args.seed, not args.uniform),
    )

    for maybe in ("summary.json", "acs_targets.json", "calibration_diagnostics.csv"):
        source = args.input_dir / maybe
        if source.exists():
            target = args.output_dir / maybe
            if source.suffix == ".json":
                save_json(target, load_json(source))
            else:
                target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")


if __name__ == "__main__":
    main()
