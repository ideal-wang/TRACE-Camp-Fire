from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROAD_VALIDATION_VERSION = "road_validation_v5"
DEFAULT_BASE_DATE = "2018-11-08"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
SEVERE_THRESHOLD = 4
CLOSED_THRESHOLD = 6


THRESHOLD_CANDIDATES = [
    {"name": "sensitive_1_2_4_7", "cat2_min": 1, "cat3_min": 2, "cat4_min": 4, "cat5_min": 7},
    {"name": "medium_1_3_6_10", "cat2_min": 1, "cat3_min": 3, "cat4_min": 6, "cat5_min": 10},
    {"name": "sparse_1_4_9_16", "cat2_min": 1, "cat3_min": 4, "cat4_min": 9, "cat5_min": 16},
    {"name": "full_scale_2_5_10_18", "cat2_min": 2, "cat3_min": 5, "cat4_min": 10, "cat5_min": 18},
    {"name": "full_scale_4_9_16_32", "cat2_min": 4, "cat3_min": 9, "cat4_min": 16, "cat5_min": 32},
    {"name": "calibrated_balanced_1_2_3_216", "cat2_min": 1, "cat3_min": 2, "cat4_min": 3, "cat5_min": 216},
]


ROAD_CANONICAL_NAMES = {
    "pentz": "Pentz Rd",
    "clark": "Clark Rd",
    "skyway": "Skyway",
    "pearson": "Pearson Rd",
    "bille": "Bille Rd",
    "wagstaff": "Wagstaff Rd",
    "elliott": "Elliott Rd",
    "neal": "Neal Rd",
    "foster": "Foster Rd",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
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


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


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


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in {"true", "1", "yes", "y"}


def parse_time(value: Any, base_date: str = DEFAULT_BASE_DATE) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        second = int(match.group(3) or 0)
        return f"{base_date} {hour:02d}:{minute:02d}:{second:02d}"
    try:
        return datetime.fromisoformat(text).strftime(TIME_FORMAT)
    except ValueError:
        parsed = datetime.strptime(text, TIME_FORMAT)
        return parsed.strftime(TIME_FORMAT)


def normalize_road_name(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if not text:
        return None
    text = text.replace("road", "rd")
    text = re.sub(r"\brd\b", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    if not text:
        return None
    first = text.split()[0]
    return ROAD_CANONICAL_NAMES.get(first)


def load_real_corridor_categories(real_events_path: Path, base_date: str) -> dict[tuple[str, str], int]:
    categories: dict[tuple[str, str], int] = {}
    for row in read_csv(real_events_path):
        road = normalize_road_name(row.get("main_road"))
        time_str = parse_time(row.get("time"), base_date=base_date)
        if not road or not time_str:
            continue
        category = safe_int(row.get("category"), default=0)
        if category <= 0:
            continue
        key = (time_str, road)
        categories[key] = max(categories.get(key, 0), category)
    return categories


def load_sim_corridor_features(edge_occupancy_path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in read_csv(edge_occupancy_path):
        road = normalize_road_name(row.get("road_name"))
        time_str = parse_time(row.get("time"))
        if not road or not time_str:
            continue
        key = (time_str, road)
        item = grouped.setdefault(
            key,
            {
                "time": time_str,
                "road": road,
                "edge_rows": 0,
                "sum_vehicle_count": 0.0,
                "max_vehicle_count": 0.0,
                "max_vc_ratio": 0.0,
                "closed_edges": 0,
                "class7_closed_edges": 0,
                "class6_closed_edges": 0,
                "functional_blocked_edges": 0,
                "max_hazard_rank": 0,
            },
        )
        count = safe_float(row.get("vehicle_agent_count"), safe_float(row.get("vehicle_count"), 0.0))
        item["edge_rows"] += 1
        item["sum_vehicle_count"] += count
        item["max_vehicle_count"] = max(float(item["max_vehicle_count"]), count)
        item["max_vc_ratio"] = max(float(item["max_vc_ratio"]), safe_float(row.get("vehicle_vc_ratio"), 0.0))
        closure_class = safe_int(row.get("closure_class"), 0)
        if truthy(row.get("is_closed")) or closure_class >= 7:
            item["closed_edges"] += 1
        if closure_class >= 7:
            item["class7_closed_edges"] += 1
        elif closure_class == 6:
            item["class6_closed_edges"] += 1
        if (
            truthy(row.get("is_functionally_blocked"))
            or str(row.get("hazard_level") or "").strip().lower() == "functional_blocked"
            or closure_class == 6
        ):
            item["functional_blocked_edges"] += 1
        item["max_hazard_rank"] = max(int(item["max_hazard_rank"]), hazard_rank(row.get("hazard_level")))
    return grouped


def hazard_rank(value: Any) -> int:
    text = str(value or "").strip().lower()
    return {
        "normal": 0,
        "low": 1,
        "medium": 2,
        "high": 3,
        "extreme": 4,
        "closed": 5,
        "functional_blocked": 5,
    }.get(text, 0)


def sim_category_from_features(
    features: dict[str, Any] | None,
    thresholds: dict[str, Any],
    count_metric: str = "max_vehicle_count",
) -> int:
    if not features:
        return 1
    if int(features.get("class7_closed_edges") or 0) > 0:
        return 7
    if int(features.get("class6_closed_edges") or 0) > 0:
        return 6
    if int(features.get("closed_edges") or 0) > 0:
        return 7 if int(features.get("max_hazard_rank") or 0) >= 3 else 6
    if int(features.get("functional_blocked_edges") or 0) > 0:
        return 6
    count = float(features.get(count_metric) or 0.0)
    if count < float(thresholds.get("cat2_min", 1)):
        return 1
    if count < float(thresholds["cat3_min"]):
        return 2
    if count < float(thresholds["cat4_min"]):
        return 3
    if count < float(thresholds["cat5_min"]):
        return 4
    return 5


def build_comparison_rows(
    real_categories: dict[tuple[str, str], int],
    sim_features: dict[tuple[str, str], dict[str, Any]],
    thresholds: dict[str, Any],
    count_metric: str = "max_vehicle_count",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (time_str, road), real_category in sorted(real_categories.items()):
        features = sim_features.get((time_str, road))
        sim_category = sim_category_from_features(features, thresholds, count_metric=count_metric)
        error = sim_category - real_category
        rows.append(
            {
                "time": time_str,
                "corridor": road,
                "real_category": real_category,
                "sim_category": sim_category,
                "error": error,
                "abs_error": abs(error),
                "within_one": abs(error) <= 1,
                "real_severe": real_category >= SEVERE_THRESHOLD,
                "sim_severe": sim_category >= SEVERE_THRESHOLD,
                "real_closed": real_category >= CLOSED_THRESHOLD,
                "sim_closed": sim_category >= CLOSED_THRESHOLD,
                "sim_max_vehicle_count": 0.0 if not features else round(float(features.get("max_vehicle_count") or 0.0), 4),
                "sim_sum_vehicle_count": 0.0 if not features else round(float(features.get("sum_vehicle_count") or 0.0), 4),
                "sim_max_vc_ratio": 0.0 if not features else round(float(features.get("max_vc_ratio") or 0.0), 4),
                "sim_closed_edges": 0 if not features else int(features.get("closed_edges") or 0),
                "sim_functional_blocked_edges": 0 if not features else int(features.get("functional_blocked_edges") or 0),
                "sim_edge_rows": 0 if not features else int(features.get("edge_rows") or 0),
            }
        )
    return rows


def metrics_for_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {
            "cells": 0,
            "mae": None,
            "rmse": None,
            "exact_accuracy": None,
            "within_one_accuracy": None,
            "nonblock_cells": 0,
            "nonblock_mae": None,
            "nonblock_rmse": None,
            "nonblock_exact_accuracy": None,
            "nonblock_within_one_accuracy": None,
            "mutually_open_cells": 0,
            "mutually_open_mae": None,
            "mutually_open_rmse": None,
            "mutually_open_exact_accuracy": None,
            "mutually_open_within_one_accuracy": None,
            "simulated_closure_false_positive_cells": 0,
            "simulated_closure_false_positive_mae": None,
        }
    errors = [float(row["error"]) for row in rows]
    abs_errors = [abs(error) for error in errors]
    nonblock_rows = [row for row in rows if not bool(row.get("real_closed"))]
    nonblock_errors = [float(row["error"]) for row in nonblock_rows]
    nonblock_abs_errors = [abs(error) for error in nonblock_errors]
    mutually_open_rows = [
        row
        for row in rows
        if not bool(row.get("real_closed")) and not bool(row.get("sim_closed"))
    ]
    mutually_open_errors = [float(row["error"]) for row in mutually_open_rows]
    mutually_open_abs_errors = [abs(error) for error in mutually_open_errors]
    simulated_closure_false_positive_rows = [
        row
        for row in rows
        if not bool(row.get("real_closed")) and bool(row.get("sim_closed"))
    ]
    simulated_closure_false_positive_abs_errors = [
        abs(float(row["error"])) for row in simulated_closure_false_positive_rows
    ]
    severe = binary_metrics(rows, "real_severe", "sim_severe")
    closed = binary_metrics(rows, "real_closed", "sim_closed")
    under = sum(1 for error in errors if error < 0)
    over = sum(1 for error in errors if error > 0)
    nonblock_under = sum(1 for error in nonblock_errors if error < 0)
    nonblock_over = sum(1 for error in nonblock_errors if error > 0)
    return {
        "cells": len(rows),
        "mae": round(sum(abs_errors) / len(rows), 4),
        "rmse": round(math.sqrt(sum(error * error for error in errors) / len(rows)), 4),
        "exact_accuracy": round(sum(1 for error in errors if error == 0) / len(rows), 4),
        "within_one_accuracy": round(sum(1 for error in errors if abs(error) <= 1) / len(rows), 4),
        "underestimate_rate": round(under / len(rows), 4),
        "overestimate_rate": round(over / len(rows), 4),
        "nonblock_cells": len(nonblock_rows),
        "nonblock_mae": None if not nonblock_rows else round(sum(nonblock_abs_errors) / len(nonblock_rows), 4),
        "nonblock_rmse": None
        if not nonblock_rows
        else round(math.sqrt(sum(error * error for error in nonblock_errors) / len(nonblock_rows)), 4),
        "nonblock_exact_accuracy": None
        if not nonblock_rows
        else round(sum(1 for error in nonblock_errors if error == 0) / len(nonblock_rows), 4),
        "nonblock_within_one_accuracy": None
        if not nonblock_rows
        else round(sum(1 for error in nonblock_errors if abs(error) <= 1) / len(nonblock_rows), 4),
        "nonblock_underestimate_rate": None if not nonblock_rows else round(nonblock_under / len(nonblock_rows), 4),
        "nonblock_overestimate_rate": None if not nonblock_rows else round(nonblock_over / len(nonblock_rows), 4),
        "mutually_open_cells": len(mutually_open_rows),
        "mutually_open_mae": None
        if not mutually_open_rows
        else round(sum(mutually_open_abs_errors) / len(mutually_open_rows), 4),
        "mutually_open_rmse": None
        if not mutually_open_rows
        else round(
            math.sqrt(sum(error * error for error in mutually_open_errors) / len(mutually_open_errors)),
            4,
        ),
        "mutually_open_exact_accuracy": None
        if not mutually_open_rows
        else round(sum(1 for error in mutually_open_errors if error == 0) / len(mutually_open_rows), 4),
        "mutually_open_within_one_accuracy": None
        if not mutually_open_rows
        else round(sum(1 for error in mutually_open_errors if abs(error) <= 1) / len(mutually_open_rows), 4),
        "simulated_closure_false_positive_cells": len(simulated_closure_false_positive_rows),
        "simulated_closure_false_positive_mae": None
        if not simulated_closure_false_positive_rows
        else round(
            sum(simulated_closure_false_positive_abs_errors)
            / len(simulated_closure_false_positive_abs_errors),
            4,
        ),
        "severe": severe,
        "closed": closed,
    }


def binary_metrics(rows: list[dict[str, Any]], real_key: str, sim_key: str) -> dict[str, Any]:
    tp = sum(1 for row in rows if bool(row[real_key]) and bool(row[sim_key]))
    fp = sum(1 for row in rows if not bool(row[real_key]) and bool(row[sim_key]))
    fn = sum(1 for row in rows if bool(row[real_key]) and not bool(row[sim_key]))
    tn = sum(1 for row in rows if not bool(row[real_key]) and not bool(row[sim_key]))
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    if precision is None or recall is None or precision + recall == 0:
        f1 = None
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": None if precision is None else round(precision, 4),
        "recall": None if recall is None else round(recall, 4),
        "f1": None if f1 is None else round(f1, 4),
    }


def select_best_threshold(
    real_categories: dict[tuple[str, str], int],
    sim_features: dict[tuple[str, str], dict[str, Any]],
    count_metric: str = "max_vehicle_count",
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    candidate_metrics: list[dict[str, Any]] = []
    candidate_rows: dict[str, list[dict[str, Any]]] = {}
    for candidate in THRESHOLD_CANDIDATES:
        rows = build_comparison_rows(real_categories, sim_features, candidate, count_metric=count_metric)
        metrics = metrics_for_rows(rows)
        record = {"threshold_name": candidate["name"], **candidate, **metrics}
        candidate_metrics.append(record)
        candidate_rows[candidate["name"]] = rows
    best = sorted(
        candidate_metrics,
        key=lambda item: (
            float("inf") if item.get("nonblock_mae") is None else float(item["nonblock_mae"]),
            float("inf") if item["mae"] is None else float(item["mae"]),
            -float(item.get("nonblock_within_one_accuracy") or 0.0),
            -float((item.get("severe") or {}).get("f1") or 0.0),
        ),
    )[0]
    return best, candidate_metrics, candidate_rows[str(best["threshold_name"])]


def metrics_by_corridor(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["corridor"])].append(row)
    out: list[dict[str, Any]] = []
    for corridor, corridor_rows in sorted(grouped.items()):
        out.append({"corridor": corridor, **metrics_for_rows(corridor_rows)})
    return out


def confusion_matrix_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: Counter[tuple[int, int]] = Counter((int(row["real_category"]), int(row["sim_category"])) for row in rows)
    return [
        {"real_category": real, "sim_category": sim, "cells": count}
        for (real, sim), count in sorted(counts.items())
    ]


def wide_category_rows(rows: list[dict[str, Any]], value_key: str) -> list[dict[str, Any]]:
    times = sorted({str(row["time"]) for row in rows})
    corridors = sorted({str(row["corridor"]) for row in rows})
    by_key = {(str(row["time"]), str(row["corridor"])): row.get(value_key) for row in rows}
    return [
        {"time": time_str} | {corridor: by_key.get((time_str, corridor), "") for corridor in corridors}
        for time_str in times
    ]


def load_real_segment_categories(real_events_path: Path, base_date: str) -> tuple[dict[tuple[str, str], int], dict[str, str]]:
    categories: dict[tuple[str, str], int] = {}
    segment_to_road: dict[str, str] = {}
    for row in read_csv(real_events_path):
        segment_id = str(row.get("segment_id") or "").strip()
        if not segment_id:
            continue
        main_road = str(row.get("main_road") or normalize_road_name(segment_id) or "").strip()
        if main_road:
            segment_to_road[segment_id] = main_road
        time_str = parse_time(row.get("time"), base_date=base_date)
        if not time_str:
            continue
        category = safe_int(row.get("category"), default=0)
        if category <= 0:
            continue
        key = (time_str, segment_id)
        categories[key] = max(categories.get(key, 0), category)
    return categories, segment_to_road


def ensure_edge_geometries(edges: Any, nodes: Any) -> Any:
    out = edges.copy()
    if "geometry" not in out.columns:
        out["geometry"] = None
    node_geometries = nodes.geometry.to_dict()
    geometries = []
    for idx, row in out.iterrows():
        geom = row.get("geometry")
        if geom is not None and not getattr(geom, "is_empty", True):
            geometries.append(geom)
            continue
        try:
            u = idx[0]
            v = idx[1]
            from shapely.geometry import LineString

            geometries.append(LineString([node_geometries[u], node_geometries[v]]))
        except Exception:
            geometries.append(None)
    out["geometry"] = geometries
    out = out.dropna(subset=["geometry"]).copy()
    out = out[~out.geometry.is_empty].copy()
    return out


def build_edge_to_segment_map(
    graph_path: Path,
    final_segments_path: Path,
    tolerance_m: float = 80.0,
    projected_crs: str = "EPSG:26910",
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    import geopandas as gpd
    import osmnx as ox

    graph = ox.load_graphml(str(graph_path))
    nodes, edges = ox.graph_to_gdfs(graph)
    if nodes.crs is None:
        nodes = nodes.set_crs(epsg=4326)
    else:
        nodes = nodes.to_crs(epsg=4326)
    if edges.crs is None:
        edges = edges.set_crs(epsg=4326)
    else:
        edges = edges.to_crs(epsg=4326)
    edges = ensure_edge_geometries(edges, nodes)

    segments = gpd.read_file(final_segments_path)
    if segments.crs is None:
        segments = segments.set_crs(epsg=4326)
    else:
        segments = segments.to_crs(epsg=4326)
    segments = segments[segments["segment_id"].notna()].copy()
    if "final_include" in segments.columns:
        segments = segments[segments["final_include"].astype(str).str.lower().isin({"true", "1", "yes"})].copy()

    edges_p = edges.to_crs(projected_crs)
    segments_p = segments.to_crs(projected_crs)
    segments_p["segment_id"] = segments_p["segment_id"].astype(str)
    segments_p["canonical_road"] = segments_p.get("main_road", "").apply(normalize_road_name)

    segments_by_road: dict[str, Any] = {}
    for road, group in segments_p.groupby("canonical_road"):
        if road:
            segments_by_road[str(road)] = group

    mapping: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    for idx, edge in edges_p.iterrows():
        edge_id = f"{idx[0]}|{idx[1]}|{idx[2]}"
        edge_road = normalize_road_name(edge.get("name"))
        if not edge_road or str(edge_road) not in segments_by_road:
            continue
        candidates = segments_by_road[str(edge_road)]
        if candidates.empty:
            continue
        distances = candidates.geometry.distance(edge.geometry)
        min_pos = distances.idxmin()
        min_distance = float(distances.loc[min_pos])
        if min_distance > float(tolerance_m):
            continue
        segment = candidates.loc[min_pos]
        segment_id = str(segment["segment_id"])
        main_road = str(segment.get("main_road") or "")
        row = {
            "edge_id": edge_id,
            "segment_id": segment_id,
            "main_road": main_road,
            "edge_road_name": edge.get("name"),
            "edge_canonical_road": edge_road,
            "distance_m": round(min_distance, 3),
            "edge_length_m": round(float(edge.get("length") or edge.geometry.length), 3),
        }
        mapping[edge_id] = row
        rows.append(row)
    return mapping, rows


def load_sim_segment_features(
    edge_occupancy_path: Path,
    edge_to_segment: dict[str, dict[str, Any]],
) -> dict[tuple[str, str], dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in read_csv(edge_occupancy_path):
        edge_id = str(row.get("edge_id") or "")
        mapped = edge_to_segment.get(edge_id)
        if not mapped:
            continue
        time_str = parse_time(row.get("time"))
        if not time_str:
            continue
        segment_id = str(mapped["segment_id"])
        key = (time_str, segment_id)
        item = grouped.setdefault(
            key,
            {
                "time": time_str,
                "segment_id": segment_id,
                "main_road": mapped.get("main_road"),
                "edge_rows": 0,
                "sum_vehicle_count": 0.0,
                "max_vehicle_count": 0.0,
                "max_vc_ratio": 0.0,
                "closed_edges": 0,
                "class7_closed_edges": 0,
                "class6_closed_edges": 0,
                "functional_blocked_edges": 0,
                "max_hazard_rank": 0,
            },
        )
        count = safe_float(row.get("vehicle_agent_count"), safe_float(row.get("vehicle_count"), 0.0))
        item["edge_rows"] += 1
        item["sum_vehicle_count"] += count
        item["max_vehicle_count"] = max(float(item["max_vehicle_count"]), count)
        item["max_vc_ratio"] = max(float(item["max_vc_ratio"]), safe_float(row.get("vehicle_vc_ratio"), 0.0))
        closure_class = safe_int(row.get("closure_class"), 0)
        if truthy(row.get("is_closed")) or closure_class >= 7:
            item["closed_edges"] += 1
        if closure_class >= 7:
            item["class7_closed_edges"] += 1
        elif closure_class == 6:
            item["class6_closed_edges"] += 1
        if (
            truthy(row.get("is_functionally_blocked"))
            or str(row.get("hazard_level") or "").strip().lower() == "functional_blocked"
            or closure_class == 6
        ):
            item["functional_blocked_edges"] += 1
        item["max_hazard_rank"] = max(int(item["max_hazard_rank"]), hazard_rank(row.get("hazard_level")))
    return grouped


def build_segment_comparison_rows(
    real_categories: dict[tuple[str, str], int],
    sim_features: dict[tuple[str, str], dict[str, Any]],
    segment_to_road: dict[str, str],
    thresholds: dict[str, Any],
    count_metric: str = "sum_vehicle_count",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (time_str, segment_id), real_category in sorted(real_categories.items()):
        features = sim_features.get((time_str, segment_id))
        sim_category = sim_category_from_features(features, thresholds, count_metric=count_metric)
        error = sim_category - real_category
        rows.append(
            {
                "time": time_str,
                "segment_id": segment_id,
                "main_road": segment_to_road.get(segment_id, ""),
                "real_category": real_category,
                "sim_category": sim_category,
                "error": error,
                "abs_error": abs(error),
                "within_one": abs(error) <= 1,
                "real_severe": real_category >= SEVERE_THRESHOLD,
                "sim_severe": sim_category >= SEVERE_THRESHOLD,
                "real_closed": real_category >= CLOSED_THRESHOLD,
                "sim_closed": sim_category >= CLOSED_THRESHOLD,
                "sim_max_vehicle_count": 0.0 if not features else round(float(features.get("max_vehicle_count") or 0.0), 4),
                "sim_sum_vehicle_count": 0.0 if not features else round(float(features.get("sum_vehicle_count") or 0.0), 4),
                "sim_max_vc_ratio": 0.0 if not features else round(float(features.get("max_vc_ratio") or 0.0), 4),
                "sim_closed_edges": 0 if not features else int(features.get("closed_edges") or 0),
                "sim_functional_blocked_edges": 0 if not features else int(features.get("functional_blocked_edges") or 0),
                "sim_edge_rows": 0 if not features else int(features.get("edge_rows") or 0),
            }
        )
    return rows


def select_best_segment_threshold(
    real_categories: dict[tuple[str, str], int],
    sim_features: dict[tuple[str, str], dict[str, Any]],
    segment_to_road: dict[str, str],
    count_metric: str = "sum_vehicle_count",
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    candidate_metrics: list[dict[str, Any]] = []
    candidate_rows: dict[str, list[dict[str, Any]]] = {}
    for candidate in THRESHOLD_CANDIDATES:
        rows = build_segment_comparison_rows(real_categories, sim_features, segment_to_road, candidate, count_metric=count_metric)
        metrics = metrics_for_rows(rows)
        record = {"threshold_name": candidate["name"], **candidate, **metrics}
        candidate_metrics.append(record)
        candidate_rows[candidate["name"]] = rows
    best = sorted(
        candidate_metrics,
        key=lambda item: (
            float("inf") if item.get("nonblock_mae") is None else float(item["nonblock_mae"]),
            float("inf") if item["mae"] is None else float(item["mae"]),
            -float(item.get("nonblock_within_one_accuracy") or 0.0),
            -float((item.get("severe") or {}).get("f1") or 0.0),
        ),
    )[0]
    return best, candidate_metrics, candidate_rows[str(best["threshold_name"])]


def metrics_by_field(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(field) or "UNKNOWN")].append(row)
    out: list[dict[str, Any]] = []
    for value, value_rows in sorted(grouped.items()):
        out.append({field: value, **metrics_for_rows(value_rows)})
    return out


def wide_segment_category_rows(rows: list[dict[str, Any]], value_key: str) -> list[dict[str, Any]]:
    times = sorted({str(row["time"]) for row in rows})
    segment_ids = sorted({str(row["segment_id"]) for row in rows})
    by_key = {(str(row["time"]), str(row["segment_id"])): row.get(value_key) for row in rows}
    return [
        {"time": time_str} | {segment_id: by_key.get((time_str, segment_id), "") for segment_id in segment_ids}
        for time_str in times
    ]


def run_road_validation(
    edge_occupancy_path: Path,
    real_events_path: Path,
    output_dir: Path,
    base_date: str = DEFAULT_BASE_DATE,
) -> dict[str, Any]:
    real_categories = load_real_corridor_categories(real_events_path, base_date=base_date)
    sim_features = load_sim_corridor_features(edge_occupancy_path)
    best, candidate_metrics, rows = select_best_threshold(real_categories, sim_features)
    summary_metrics = metrics_for_rows(rows)
    per_corridor = metrics_by_corridor(rows)

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "corridor_comparison_cells.csv", rows)
    write_csv(output_dir / "threshold_candidate_metrics.csv", candidate_metrics)
    write_csv(output_dir / "metrics_by_corridor.csv", per_corridor)
    write_csv(output_dir / "confusion_matrix.csv", confusion_matrix_rows(rows))
    write_csv(output_dir / "corridor_real_category_by_time.csv", wide_category_rows(rows, "real_category"))
    write_csv(output_dir / "corridor_sim_category_by_time.csv", wide_category_rows(rows, "sim_category"))

    summary = {
        "road_validation_version": ROAD_VALIDATION_VERSION,
        "validation_level": "corridor_main_road",
        "edge_occupancy_path": str(edge_occupancy_path),
        "real_events_path": str(real_events_path),
        "base_date": base_date,
        "real_cells": len(real_categories),
        "sim_corridor_time_cells_with_edges": len(sim_features),
        "best_threshold": {
            "name": best["threshold_name"],
            "cat2_min": best["cat2_min"],
            "cat3_min": best["cat3_min"],
            "cat4_min": best["cat4_min"],
            "cat5_min": best["cat5_min"],
        },
        "overall_metrics": summary_metrics,
        "per_corridor_metrics": per_corridor,
        "note": (
            "This validator compares NIST final road-segment observations aggregated to main-road "
            "corridors against simulated edge occupancy aggregated to the same corridors. It is a calibration "
            "screening metric, not a replacement for future segment-level geometry snapping."
        ),
    }
    save_json(output_dir / "road_validation_summary.json", summary)
    return summary


def run_segment_road_validation(
    edge_occupancy_path: Path,
    real_events_path: Path,
    graph_path: Path,
    final_segments_path: Path,
    output_dir: Path,
    base_date: str = DEFAULT_BASE_DATE,
    segment_mapping_tolerance_m: float = 80.0,
    projected_crs: str = "EPSG:26910",
) -> dict[str, Any]:
    real_categories, segment_to_road = load_real_segment_categories(real_events_path, base_date=base_date)
    edge_to_segment, mapping_rows = build_edge_to_segment_map(
        graph_path=graph_path,
        final_segments_path=final_segments_path,
        tolerance_m=segment_mapping_tolerance_m,
        projected_crs=projected_crs,
    )
    sim_features = load_sim_segment_features(edge_occupancy_path, edge_to_segment)
    best, candidate_metrics, rows = select_best_segment_threshold(
        real_categories,
        sim_features,
        segment_to_road,
        count_metric="sum_vehicle_count",
    )
    summary_metrics = metrics_for_rows(rows)
    per_segment = metrics_by_field(rows, "segment_id")
    per_main_road = metrics_by_field(rows, "main_road")

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "edge_to_segment_map.csv", mapping_rows)
    write_csv(output_dir / "segment_comparison_cells.csv", rows)
    write_csv(output_dir / "threshold_candidate_metrics.csv", candidate_metrics)
    write_csv(output_dir / "metrics_by_segment.csv", per_segment)
    write_csv(output_dir / "metrics_by_main_road.csv", per_main_road)
    write_csv(output_dir / "confusion_matrix.csv", confusion_matrix_rows(rows))
    write_csv(output_dir / "segment_real_category_by_time.csv", wide_segment_category_rows(rows, "real_category"))
    write_csv(output_dir / "segment_sim_category_by_time.csv", wide_segment_category_rows(rows, "sim_category"))

    mapped_segments = {str(row["segment_id"]) for row in mapping_rows}
    real_segments = {segment_id for _, segment_id in real_categories}
    summary = {
        "road_validation_version": ROAD_VALIDATION_VERSION,
        "validation_level": "segment_final_nist",
        "edge_occupancy_path": str(edge_occupancy_path),
        "real_events_path": str(real_events_path),
        "graph_path": str(graph_path),
        "final_segments_path": str(final_segments_path),
        "base_date": base_date,
        "segment_mapping_tolerance_m": segment_mapping_tolerance_m,
        "projected_crs": projected_crs,
        "real_cells": len(real_categories),
        "real_segments": len(real_segments),
        "mapped_graph_edges": len(mapping_rows),
        "mapped_segments": len(mapped_segments),
        "real_segments_without_mapped_edge": sorted(real_segments - mapped_segments),
        "sim_segment_time_cells_with_edges": len(sim_features),
        "best_threshold": {
            "name": best["threshold_name"],
            "cat2_min": best["cat2_min"],
            "cat3_min": best["cat3_min"],
            "cat4_min": best["cat4_min"],
            "cat5_min": best["cat5_min"],
            "count_metric": "sum_vehicle_count",
        },
        "overall_metrics": summary_metrics,
        "per_main_road_metrics": per_main_road,
        "note": (
            "This validator maps OSM graph edges to final NIST road segments by same-road geometry "
            "distance, aggregates simulated edge occupancy to segment/time cells, and compares directly "
            "against final_nist_road_segment_events.csv. It is stricter than corridor validation but still "
            "depends on the edge-to-segment mapping tolerance and graph naming consistency."
        ),
    }
    save_json(output_dir / "road_validation_summary.json", summary)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate ABM road output against NIST traffic categories.")
    parser.add_argument("--validation-level", choices=("corridor", "segment"), default="corridor")
    parser.add_argument("--edge-occupancy", type=Path, required=True)
    parser.add_argument(
        "--real-events",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--graph-path",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--final-segments",
        type=Path,
        required=True,
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--base-date", default=DEFAULT_BASE_DATE)
    parser.add_argument("--segment-mapping-tolerance-m", type=float, default=80.0)
    parser.add_argument("--projected-crs", default="EPSG:26910")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.validation_level == "segment":
        summary = run_segment_road_validation(
            edge_occupancy_path=args.edge_occupancy,
            real_events_path=args.real_events,
            graph_path=args.graph_path,
            final_segments_path=args.final_segments,
            output_dir=args.output_dir,
            base_date=args.base_date,
            segment_mapping_tolerance_m=args.segment_mapping_tolerance_m,
            projected_crs=args.projected_crs,
        )
    else:
        summary = run_road_validation(
            edge_occupancy_path=args.edge_occupancy,
            real_events_path=args.real_events,
            output_dir=args.output_dir,
            base_date=args.base_date,
        )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
