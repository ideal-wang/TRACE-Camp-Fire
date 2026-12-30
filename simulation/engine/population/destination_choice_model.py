from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import networkx as nx
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable


DESTINATION_CHOICE_MODEL_VERSION = "destination_choice_model_v5"


DEFAULT_PROFILES: dict[str, Any] = {
    "exit_names": [
        "Skyway_West_to_Chico",
        "Neal_Rd_South",
        "Clark_Rd_South",
        "Pentz_Rd_South",
        "Pentz_Rd_North",
    ],
    "profile_distance_exponents": {
        "distance_oriented": 1.2,
        "balanced": 0.6,
        "time_risk_oriented": 0.35,
    },
    "profile_time_exponents": {
        "distance_oriented": 1.2,
        "balanced": 0.6,
        "time_risk_oriented": 0.35,
    },
    "route_risk_exponent_multiplier": {
        "minimum": 0.5,
        "maximum": 1.5,
    },
    "default_profile": "balanced",
    "archetype_profile_rules": [
        {"contains": "elderly", "profile": "time_risk_oriented"},
        {"contains": "disabled", "profile": "time_risk_oriented"},
        {"contains": "vulnerable", "profile": "time_risk_oriented"},
        {"contains": "family", "profile": "balanced"},
        {"contains": "no_vehicle", "profile": "time_risk_oriented"},
        {"contains": "no_phone", "profile": "distance_oriented"},
    ],
    "area_exit_priors": {
        "western_paradise_skyway": {
            "Skyway_West_to_Chico": 0.65,
            "Neal_Rd_South": 0.20,
            "Clark_Rd_South": 0.10,
            "Pentz_Rd_South": 0.03,
            "Pentz_Rd_North": 0.02,
        },
        "central_paradise": {
            "Skyway_West_to_Chico": 0.30,
            "Neal_Rd_South": 0.25,
            "Clark_Rd_South": 0.25,
            "Pentz_Rd_South": 0.15,
            "Pentz_Rd_North": 0.05,
        },
        "southern_paradise_clark": {
            "Skyway_West_to_Chico": 0.15,
            "Neal_Rd_South": 0.25,
            "Clark_Rd_South": 0.45,
            "Pentz_Rd_South": 0.12,
            "Pentz_Rd_North": 0.03,
        },
        "eastern_paradise_pentz": {
            "Skyway_West_to_Chico": 0.10,
            "Neal_Rd_South": 0.05,
            "Clark_Rd_South": 0.25,
            "Pentz_Rd_South": 0.45,
            "Pentz_Rd_North": 0.15,
        },
        "UNKNOWN": {
            "Skyway_West_to_Chico": 0.25,
            "Neal_Rd_South": 0.20,
            "Clark_Rd_South": 0.25,
            "Pentz_Rd_South": 0.20,
            "Pentz_Rd_North": 0.10,
        },
    },
}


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


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def stable_unit_float(seed: int, key: str) -> float:
    digest = hashlib.sha256(f"{seed}:{key}".encode("utf-8")).hexdigest()
    return int(digest[:16], 16) / float(0xFFFFFFFFFFFFFFFF)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    return radius_km * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def edge_travel_time_seconds(data: dict[str, Any]) -> float:
    explicit = safe_float(data.get("travel_time"), default=0.0)
    if explicit > 0:
        return explicit
    length_m = safe_float(data.get("length"), default=0.0)
    speed_kph = safe_float(data.get("speed_kph"), default=40.0)
    if length_m <= 0 or speed_kph <= 0:
        return 1.0
    return length_m / (speed_kph * 1000.0 / 3600.0)


def build_nearest_node_lookup(graph: nx.MultiDiGraph) -> Callable[[float, float], str]:
    nodes: list[tuple[str, float, float]] = []
    for node_id, data in graph.nodes(data=True):
        lat = safe_float(data.get("y"), default=float("nan"))
        lon = safe_float(data.get("x"), default=float("nan"))
        if math.isnan(lat) or math.isnan(lon):
            continue
        nodes.append((str(node_id), lat, lon))
    if not nodes:
        raise ValueError("Graph has no nodes with x/y coordinates")

    mean_lat = math.radians(sum(lat for _, lat, _ in nodes) / len(nodes))
    scale = max(0.1, math.cos(mean_lat))
    coords = [(lon * scale, lat) for _, lat, lon in nodes]

    try:
        from scipy.spatial import cKDTree

        tree = cKDTree(coords)

        def nearest(lat: float, lon: float) -> str:
            _, idx = tree.query((lon * scale, lat), k=1)
            return nodes[int(idx)][0]

        return nearest
    except Exception:

        def nearest(lat: float, lon: float) -> str:
            x = lon * scale
            best_id = nodes[0][0]
            best_dist = float("inf")
            for node_id, node_lat, node_lon in nodes:
                dist = (node_lon * scale - x) ** 2 + (node_lat - lat) ** 2
                if dist < best_dist:
                    best_id = node_id
                    best_dist = dist
            return best_id

        return nearest


def build_travel_time_lookup(
    graph_path: Path | None,
    exits: dict[str, dict[str, Any]],
) -> Callable[[float, float, str], float | None] | None:
    if graph_path is None or not graph_path.exists():
        return None

    graph = nx.read_graphml(graph_path)
    for _, _, _, data in graph.edges(keys=True, data=True):
        data["destination_choice_time_s"] = edge_travel_time_seconds(data)

    nearest_node = build_nearest_node_lookup(graph)
    reversed_graph = graph.reverse(copy=False)
    exit_node_by_name: dict[str, str] = {}
    travel_seconds_to_exit: dict[str, dict[str, float]] = {}
    for name, exit_poi in exits.items():
        exit_node = nearest_node(float(exit_poi["lat"]), float(exit_poi["lon"]))
        exit_node_by_name[name] = exit_node
        travel_seconds_to_exit[name] = nx.single_source_dijkstra_path_length(
            reversed_graph,
            exit_node,
            weight="destination_choice_time_s",
        )

    origin_node_cache: dict[tuple[float, float], str] = {}

    def lookup(origin_lat: float, origin_lon: float, exit_name: str) -> float | None:
        key = (round(origin_lat, 7), round(origin_lon, 7))
        origin_node = origin_node_cache.get(key)
        if origin_node is None:
            origin_node = nearest_node(origin_lat, origin_lon)
            origin_node_cache[key] = origin_node
        seconds = travel_seconds_to_exit.get(exit_name, {}).get(origin_node)
        if seconds is None:
            return None
        return max(0.01, float(seconds) / 60.0)

    return lookup


def load_profiles(path: Path | None) -> dict[str, Any]:
    if path is None:
        return dict(DEFAULT_PROFILES)
    if not path.exists():
        return dict(DEFAULT_PROFILES)
    payload = load_json(path)
    merged = dict(DEFAULT_PROFILES)
    for key, value in dict(payload or {}).items():
        merged[key] = value
    return merged


def load_exit_pois(poi_path: Path, exit_names: list[str]) -> dict[str, dict[str, Any]]:
    poi_data = load_json(poi_path)
    exits: dict[str, dict[str, Any]] = {}
    for name, payload in dict(poi_data).items():
        if exit_names and name not in exit_names:
            continue
        if str(payload.get("type", "")).lower() not in {"exit", "safe_exit", "evac_exit"}:
            continue
        exits[str(name)] = {
            "name": str(name),
            "type": payload.get("type") or "exit",
            "lat": float(payload["lat"]),
            "lon": float(payload["lon"]),
        }
    missing = [name for name in exit_names if name not in exits]
    if missing:
        raise ValueError(f"Exit names missing from POI file: {missing}")
    return exits


def load_first_area_by_household(decision_timeseries_path: Path | None) -> dict[str, str]:
    if decision_timeseries_path is None or not decision_timeseries_path.exists():
        return {}
    area_by_household: dict[str, str] = {}
    for row in read_csv(decision_timeseries_path):
        household_id = str(row.get("household_id") or "")
        area = str(row.get("semantic_area_id") or "")
        if household_id and area and household_id not in area_by_household:
            area_by_household[household_id] = area
    return area_by_household


def choose_profile(archetype_id: str, profiles: dict[str, Any]) -> str:
    archetype = str(archetype_id or "").lower()
    for rule in profiles.get("archetype_profile_rules") or []:
        if str(rule.get("contains") or "").lower() in archetype:
            return str(rule.get("profile") or profiles.get("default_profile") or "balanced")
    return str(profiles.get("default_profile") or "balanced")


def normalized_area_priors(area_id: str, profiles: dict[str, Any], exit_names: list[str], archetype_id: str = "") -> dict[str, float]:
    conditional = profiles.get("archetype_area_exit_priors") or {}
    area_priors = conditional.get(archetype_id) or profiles.get("area_exit_priors") or {}
    raw = dict(area_priors.get(area_id) or area_priors.get("UNKNOWN") or {})
    if not raw:
        raw = {name: 1.0 for name in exit_names}
    total = sum(max(0.0, safe_float(raw.get(name), 0.0)) for name in exit_names)
    if total <= 0:
        return {name: 1.0 / len(exit_names) for name in exit_names}
    return {name: max(0.0, safe_float(raw.get(name), 0.0)) / total for name in exit_names}


def blended_profile_exponent(
    archetype_id: str,
    selected_profile: str,
    profiles: dict[str, Any],
    exponent_table_name: str,
    area_id: str | None = None,
) -> dict[str, Any]:
    exponent_table = dict(profiles.get(exponent_table_name) or {})
    baseline_exponent = safe_float(exponent_table.get(selected_profile), 0.6)
    mixture = dict((profiles.get("archetype_profile_mixtures") or {}).get(archetype_id) or {})
    if not mixture:
        return {
            "exponent": baseline_exponent,
            "baseline_profile": selected_profile,
            "llm_profile": selected_profile,
            "llm_weight": 0.0,
            "descriptor": selected_profile,
        }
    baseline_profile = str(mixture.get("baseline_profile") or selected_profile)
    llm_profile = str(mixture.get("llm_profile") or baseline_profile)
    area_weights = dict(mixture.get("area_llm_weights") or {})
    llm_weight = max(
        0.0,
        min(
            1.0,
            safe_float(
                area_weights.get(str(area_id)),
                safe_float(mixture.get("llm_weight"), 0.0),
            ),
        ),
    )
    baseline_value = safe_float(exponent_table.get(baseline_profile), baseline_exponent)
    llm_value = safe_float(exponent_table.get(llm_profile), baseline_value)
    exponent = (1.0 - llm_weight) * baseline_value + llm_weight * llm_value
    return {
        "exponent": exponent,
        "baseline_profile": baseline_profile,
        "llm_profile": llm_profile,
        "llm_weight": llm_weight,
        "descriptor": f"{baseline_profile}->{llm_profile}@{llm_weight:.3f}",
    }


def exit_choice_distribution(
    row: dict[str, Any],
    exits: dict[str, dict[str, Any]],
    area_id: str,
    profile: str,
    profiles: dict[str, Any],
    travel_time_lookup: Callable[[float, float, str], float | None] | None = None,
    choice_impedance: str = "time",
) -> list[dict[str, Any]]:
    exit_names = list(exits)
    archetype_id = str(row.get("household_archetype_id") or "")
    priors = normalized_area_priors(area_id, profiles, exit_names, archetype_id=archetype_id)
    exponent_table_name = (
        "profile_time_exponents"
        if choice_impedance == "time" and travel_time_lookup is not None
        else "profile_distance_exponents"
    )
    profile_blend = blended_profile_exponent(
        archetype_id,
        profile,
        profiles,
        exponent_table_name,
        area_id=area_id,
    )
    base_exponent = float(profile_blend["exponent"])
    route_risk_aversion = max(0.0, min(1.0, safe_float(row.get("route_risk_aversion"), 0.5)))
    risk_multiplier = dict(profiles.get("route_risk_exponent_multiplier") or {})
    multiplier_min = safe_float(risk_multiplier.get("minimum"), 0.5)
    multiplier_max = safe_float(risk_multiplier.get("maximum"), 1.5)
    exponent_multiplier = multiplier_min + route_risk_aversion * (multiplier_max - multiplier_min)
    exponent = max(0.01, base_exponent * exponent_multiplier)
    origin_lat = safe_float(row.get("origin_lat"), default=float("nan"))
    origin_lon = safe_float(row.get("origin_lon"), default=float("nan"))

    distances: dict[str, float] = {}
    travel_times: dict[str, float | None] = {}
    for name, exit_poi in exits.items():
        distances[name] = haversine_km(origin_lat, origin_lon, float(exit_poi["lat"]), float(exit_poi["lon"]))
        travel_times[name] = (
            travel_time_lookup(origin_lat, origin_lon, name)
            if choice_impedance == "time" and travel_time_lookup is not None
            else None
        )
    finite_times = [time for time in travel_times.values() if time is not None and time > 0]
    use_time = bool(choice_impedance == "time" and finite_times)
    min_impedance = max(0.1, min(finite_times if use_time else distances.values()))

    weighted: list[dict[str, Any]] = []
    for name in exit_names:
        distance = max(0.1, distances[name])
        travel_time_min = travel_times.get(name)
        impedance = max(0.1, float(travel_time_min)) if use_time and travel_time_min is not None else distance
        impedance_factor = (min_impedance / impedance) ** exponent
        weight = max(0.000001, priors.get(name, 0.0) * impedance_factor)
        weighted.append(
            {
                "destination_name": name,
                "destination_type": exits[name]["type"],
                "distance_km": distance,
                "travel_time_min": travel_time_min,
                "choice_impedance": "time" if use_time else "distance",
                "impedance_value": impedance,
                "area_prior": priors.get(name, 0.0),
                "base_impedance_exponent": base_exponent,
                "baseline_profile": profile_blend["baseline_profile"],
                "llm_profile": profile_blend["llm_profile"],
                "profile_llm_weight": profile_blend["llm_weight"],
                "profile_blend_descriptor": profile_blend["descriptor"],
                "route_risk_aversion": route_risk_aversion,
                "effective_impedance_exponent": exponent,
                "weight": weight,
            }
        )

    total = sum(item["weight"] for item in weighted)
    cumulative = 0.0
    weighted.sort(key=lambda item: (-item["weight"], item["destination_name"]))
    for rank, item in enumerate(weighted, start=1):
        item["probability"] = item["weight"] / total if total > 0 else 1.0 / len(weighted)
        item["rank"] = rank
    weighted_for_choice = sorted(weighted, key=lambda item: item["destination_name"])
    for item in weighted_for_choice:
        cumulative += item["probability"]
        item["cumulative_probability"] = cumulative
    return weighted_for_choice


def sample_choice(distribution: list[dict[str, Any]], unit: float) -> dict[str, Any]:
    ordered = sorted(distribution, key=lambda item: item["cumulative_probability"])
    for item in ordered:
        if unit <= float(item["cumulative_probability"]):
            return item
    return ordered[-1]


def select_choice(
    distribution: list[dict[str, Any]],
    unit: float,
    selection_mode: str = "probabilistic",
) -> dict[str, Any]:
    """Select a destination using either the project model or a published-rule baseline.

    The default remains the existing probabilistic utility choice.  The deterministic
    mode is intentionally explicit so published models that specify the nearest
    shelter can be ported without approximating that rule with an arbitrarily large
    utility exponent.
    """

    mode = str(selection_mode or "probabilistic").strip().lower()
    if mode == "probabilistic":
        return sample_choice(distribution, unit)
    if mode == "nearest_impedance":
        if not distribution:
            raise ValueError("Cannot select a destination from an empty distribution")
        return min(
            distribution,
            key=lambda item: (
                safe_float(item.get("impedance_value"), float("inf")),
                safe_float(item.get("distance_km"), float("inf")),
                str(item.get("destination_name") or ""),
            ),
        )
    raise ValueError(f"Unsupported destination selection_mode: {selection_mode}")


def summarize_counts(rows: list[dict[str, Any]], keys: list[str]) -> list[dict[str, Any]]:
    counts: Counter[tuple[str, ...]] = Counter()
    for row in rows:
        counts[tuple(str(row.get(key) or "UNKNOWN") for key in keys)] += 1
    out: list[dict[str, Any]] = []
    for key_values, count in sorted(counts.items(), key=lambda item: (*item[0], item[1])):
        out.append({key: value for key, value in zip(keys, key_values)} | {"vehicles": count})
    return out


def run_destination_choice_model(
    departures_path: Path,
    output_dir: Path,
    poi_path: Path,
    decision_timeseries_path: Path | None = None,
    profile_path: Path | None = None,
    graph_path: Path | None = None,
    choice_impedance: str = "time",
    random_seed: int = 20181108,
    preserve_existing_destination: bool = False,
) -> dict[str, Any]:
    profiles = load_profiles(profile_path)
    exit_names = [str(name) for name in profiles.get("exit_names") or []]
    exits = load_exit_pois(poi_path, exit_names)
    travel_time_lookup = build_travel_time_lookup(graph_path, exits) if choice_impedance == "time" else None
    area_by_household = load_first_area_by_household(decision_timeseries_path)

    rows = read_csv(departures_path)
    assigned_rows: list[dict[str, Any]] = []
    choice_rows: list[dict[str, Any]] = []
    for row in rows:
        out = dict(row)
        existing = str(out.get("destination_name") or "")
        household_id = str(out.get("household_id") or "")
        area_id = area_by_household.get(household_id) or "UNKNOWN"
        archetype = str(out.get("household_archetype_id") or "")
        profile = choose_profile(archetype, profiles)

        if preserve_existing_destination and existing:
            destination = exits.get(existing)
            if destination is None:
                raise ValueError(f"Existing destination_name is not an exit in POI file: {existing}")
            selected = {
                "destination_name": existing,
                "destination_type": destination["type"],
                "distance_km": haversine_km(
                    safe_float(out.get("origin_lat")),
                    safe_float(out.get("origin_lon")),
                    float(destination["lat"]),
                    float(destination["lon"]),
                ),
                "travel_time_min": None,
                "choice_impedance": "preserved",
                "probability": 1.0,
                "rank": 1,
            }
            distribution = [selected]
        else:
            distribution = exit_choice_distribution(
                out,
                exits,
                area_id,
                profile,
                profiles,
                travel_time_lookup=travel_time_lookup,
                choice_impedance=choice_impedance,
            )
            unit = stable_unit_float(random_seed, str(out.get("vehicle_id") or out.get("household_id") or len(assigned_rows)))
            selected = select_choice(
                distribution,
                unit,
                selection_mode=str(profiles.get("selection_mode") or "probabilistic"),
            )

        out["destination_name"] = selected["destination_name"]
        out["destination_type"] = selected.get("destination_type") or "exit"
        out["destination_choice_model"] = DESTINATION_CHOICE_MODEL_VERSION
        out["destination_choice_profile"] = profile
        out["destination_profile_blend"] = selected.get("profile_blend_descriptor") or profile
        out["destination_profile_llm_weight"] = round(float(selected.get("profile_llm_weight") or 0.0), 6)
        out["destination_area_id"] = area_id
        out["destination_distance_km"] = round(float(selected.get("distance_km") or 0.0), 4)
        out["destination_travel_time_min"] = (
            "" if selected.get("travel_time_min") is None else round(float(selected.get("travel_time_min") or 0.0), 4)
        )
        out["destination_choice_impedance"] = selected.get("choice_impedance") or choice_impedance
        out["destination_choice_probability"] = round(float(selected.get("probability") or 0.0), 6)
        out["destination_choice_rank"] = selected.get("rank")
        out["destination_base_impedance_exponent"] = round(float(selected.get("base_impedance_exponent") or 0.0), 6)
        out["destination_effective_impedance_exponent"] = round(float(selected.get("effective_impedance_exponent") or 0.0), 6)
        assigned_rows.append(out)

        for item in distribution:
            choice_rows.append(
                {
                    "vehicle_id": out.get("vehicle_id"),
                    "household_id": household_id,
                    "area_id": area_id,
                    "archetype_id": archetype,
                    "profile": profile,
                    "profile_blend": item.get("profile_blend_descriptor") or profile,
                    "profile_llm_weight": round(float(item.get("profile_llm_weight") or 0.0), 6),
                    "destination_name": item["destination_name"],
                    "destination_type": item.get("destination_type") or "exit",
                    "distance_km": round(float(item.get("distance_km") or 0.0), 4),
                    "travel_time_min": "" if item.get("travel_time_min") is None else round(float(item.get("travel_time_min") or 0.0), 4),
                    "choice_impedance": item.get("choice_impedance") or choice_impedance,
                    "impedance_value": round(float(item.get("impedance_value") or 0.0), 4),
                    "area_prior": round(float(item.get("area_prior") or 0.0), 6),
                    "route_risk_aversion": round(float(item.get("route_risk_aversion") or 0.0), 6),
                    "base_impedance_exponent": round(float(item.get("base_impedance_exponent") or 0.0), 6),
                    "effective_impedance_exponent": round(float(item.get("effective_impedance_exponent") or 0.0), 6),
                    "choice_probability": round(float(item.get("probability") or 0.0), 6),
                    "rank": item.get("rank"),
                    "selected": item["destination_name"] == selected["destination_name"],
                }
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    assigned_path = output_dir / "vehicle_departures_with_destinations.csv"
    write_csv(assigned_path, assigned_rows)
    write_csv(output_dir / "destination_choice_long.csv", choice_rows)
    write_csv(output_dir / "destination_counts.csv", summarize_counts(assigned_rows, ["destination_name"]))
    write_csv(output_dir / "destination_counts_by_area.csv", summarize_counts(assigned_rows, ["destination_area_id", "destination_name"]))
    write_csv(output_dir / "destination_counts_by_profile.csv", summarize_counts(assigned_rows, ["destination_choice_profile", "destination_name"]))

    destination_counts = Counter(str(row.get("destination_name") or "UNKNOWN") for row in assigned_rows)
    area_counts: dict[str, dict[str, int]] = defaultdict(dict)
    for row in summarize_counts(assigned_rows, ["destination_area_id", "destination_name"]):
        area_counts[str(row["destination_area_id"])][str(row["destination_name"])] = int(row["vehicles"])

    summary = {
        "destination_choice_model_version": DESTINATION_CHOICE_MODEL_VERSION,
        "departures_path": str(departures_path),
        "output_departures_path": str(assigned_path),
        "poi_path": str(poi_path),
        "profile_path": str(profile_path) if profile_path else None,
        "graph_path": str(graph_path) if graph_path else None,
        "choice_impedance": "time" if travel_time_lookup is not None and choice_impedance == "time" else "distance",
        "decision_timeseries_path": str(decision_timeseries_path) if decision_timeseries_path else None,
        "random_seed": random_seed,
        "selection_mode": str(profiles.get("selection_mode") or "probabilistic"),
        "preserve_existing_destination": preserve_existing_destination,
        "vehicles": len(assigned_rows),
        "exit_names": list(exits),
        "destination_counts": dict(destination_counts.most_common()),
        "destination_counts_by_area": dict(area_counts),
        "profile_counts": dict(Counter(str(row.get("destination_choice_profile") or "UNKNOWN") for row in assigned_rows).most_common()),
        "profile_blend_counts": dict(Counter(str(row.get("destination_profile_blend") or "UNKNOWN") for row in assigned_rows).most_common()),
        "note": (
            "Destination choice assigns one exit per vehicle from area-level priors blended with "
            "explicit road-network travel-time impedance when a graph is available, otherwise distance impedance. "
            "Household route-risk aversion changes sensitivity to impedance within declared bounds; optional "
            "LLM archetype-profile evidence linearly interpolates the calibrated impedance exponent. "
            "It is designed for calibration against observed road congestion and exit-use evidence."
        ),
    }
    save_json(output_dir / "destination_choice_summary.json", summary)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Assign calibrated exit/destination names to ABM vehicle departures.")
    parser.add_argument("--departures", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--poi-path",
        type=Path,
        required=True,
    )
    parser.add_argument("--decision-timeseries", type=Path, default=None)
    parser.add_argument("--profile-path", type=Path, default=None)
    parser.add_argument(
        "--graph-path",
        type=Path,
        required=True,
    )
    parser.add_argument("--choice-impedance", choices=("time", "distance"), default="time")
    parser.add_argument("--random-seed", type=int, default=20181108)
    parser.add_argument("--preserve-existing-destination", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = run_destination_choice_model(
        departures_path=args.departures,
        output_dir=args.output_dir,
        poi_path=args.poi_path,
        decision_timeseries_path=args.decision_timeseries,
        profile_path=args.profile_path,
        graph_path=args.graph_path,
        choice_impedance=args.choice_impedance,
        random_seed=args.random_seed,
        preserve_existing_destination=args.preserve_existing_destination,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
