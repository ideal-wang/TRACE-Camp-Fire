from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from road_validation import (
    CLOSED_THRESHOLD,
    DEFAULT_BASE_DATE,
    ROAD_VALIDATION_VERSION,
    SEVERE_THRESHOLD,
    THRESHOLD_CANDIDATES,
    build_edge_to_segment_map,
    load_sim_segment_features,
    metrics_by_field,
    metrics_for_rows,
    parse_time,
    read_csv,
    safe_int,
    save_json,
    sim_category_from_features,
    union_fieldnames,
    write_csv,
)


INTERSECTION_VALIDATION_VERSION = "intersection_validation_v5"


def include_flag(value: Any, default: bool = True) -> bool:
    text = str(value or "").strip().lower()
    if not text:
        return default
    return text in {"true", "1", "yes", "y", "include"}


def load_real_intersection_categories(
    real_intersections_path: Path,
    base_date: str = DEFAULT_BASE_DATE,
) -> tuple[dict[tuple[str, str], int], dict[str, dict[str, Any]]]:
    payload = json.loads(real_intersections_path.read_text(encoding="utf-8"))
    categories: dict[tuple[str, str], int] = {}
    info: dict[str, dict[str, Any]] = {}

    for feature in payload.get("features", []):
        props = feature.get("properties") or {}
        if not include_flag(props.get("include_for_visualization"), default=True):
            continue
        intersection_id = str(props.get("intersection_id") or props.get("point_id") or "").strip()
        if not intersection_id:
            continue
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates") or [None, None]
        info[intersection_id] = {
            "intersection_id": intersection_id,
            "main_road": str(props.get("main_road") or ""),
            "cross_street": str(props.get("cross_street") or ""),
            "longitude": coordinates[0],
            "latitude": coordinates[1],
            "row_order": safe_int(props.get("_row_order"), 0),
        }
        for key, value in props.items():
            if ":" not in str(key):
                continue
            time_str = parse_time(key, base_date=base_date)
            if not time_str:
                continue
            category = safe_int(value, default=0)
            if category <= 0:
                continue
            categories[(time_str, intersection_id)] = max(categories.get((time_str, intersection_id), 0), category)

    return categories, info


def load_segment_endpoint_map(segment_map_path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in read_csv(segment_map_path):
        if not include_flag(row.get("final_include"), default=True):
            continue
        segment_id = str(row.get("segment_id") or "").strip()
        if not segment_id:
            continue
        endpoints = [
            str(row.get("start_intersection_id") or "").strip(),
            str(row.get("end_intersection_id") or "").strip(),
        ]
        endpoints = [endpoint for endpoint in endpoints if endpoint and endpoint.lower() not in {"nan", "none"}]
        if not endpoints:
            continue
        out[segment_id] = {
            "segment_id": segment_id,
            "main_road": str(row.get("main_road") or ""),
            "endpoints": endpoints,
        }
    return out


def load_node_block_categories(path: Path | None) -> dict[tuple[str, str], int]:
    if path is None:
        return {}
    categories: dict[tuple[str, str], int] = {}
    for row in read_csv(path):
        if not include_flag(row.get("routing_applied"), default=True):
            continue
        time_str = str(row.get("time") or "").strip()
        intersection_id = str(row.get("intersection_id") or "").strip()
        category = safe_int(row.get("category"), 0)
        if not time_str or not intersection_id or category < CLOSED_THRESHOLD:
            continue
        key = (time_str, intersection_id)
        categories[key] = max(category, categories.get(key, 0))
    return categories


def aggregate_sim_segment_features_to_intersections(
    sim_segment_features: dict[tuple[str, str], dict[str, Any]],
    segment_endpoint_map: dict[str, dict[str, Any]],
) -> dict[tuple[str, str], dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for (time_str, segment_id), features in sim_segment_features.items():
        mapped = segment_endpoint_map.get(str(segment_id))
        if not mapped:
            continue
        count = float(features.get("sum_vehicle_count") or 0.0)
        closed = int(features.get("closed_edges") or 0)
        class7_closed = int(features.get("class7_closed_edges") or 0)
        class6_closed = int(features.get("class6_closed_edges") or 0)
        functional_blocked = int(features.get("functional_blocked_edges") or 0)
        max_hazard_rank = int(features.get("max_hazard_rank") or 0)
        for intersection_id in mapped["endpoints"]:
            key = (time_str, str(intersection_id))
            item = grouped.setdefault(
                key,
                {
                    "time": time_str,
                    "intersection_id": str(intersection_id),
                    "sum_vehicle_count": 0.0,
                    "max_segment_vehicle_count": 0.0,
                    "closed_segments": 0,
                    "class7_closed_segments": 0,
                    "class6_closed_segments": 0,
                    "functional_blocked_segments": 0,
                    "max_hazard_rank": 0,
                    "segment_rows": 0,
                },
            )
            item["sum_vehicle_count"] += count
            item["max_segment_vehicle_count"] = max(float(item["max_segment_vehicle_count"]), count)
            item["closed_segments"] += 1 if closed > 0 else 0
            item["class7_closed_segments"] += 1 if class7_closed > 0 else 0
            item["class6_closed_segments"] += 1 if class6_closed > 0 else 0
            item["functional_blocked_segments"] += 1 if functional_blocked > 0 else 0
            item["max_hazard_rank"] = max(int(item["max_hazard_rank"]), max_hazard_rank)
            item["segment_rows"] += 1
    return grouped


def sim_intersection_category_from_features(
    features: dict[str, Any] | None,
    thresholds: dict[str, Any],
    node_block_category: int = 0,
) -> int:
    if int(node_block_category) >= CLOSED_THRESHOLD:
        return int(node_block_category)
    if not features:
        return 1
    if int(features.get("class7_closed_segments") or 0) > 0:
        return 7
    if int(features.get("class6_closed_segments") or 0) > 0:
        return 6
    if int(features.get("closed_segments") or 0) > 0:
        return 7
    if int(features.get("functional_blocked_segments") or 0) > 0:
        return 6
    proxy = {
        "sum_vehicle_count": features.get("sum_vehicle_count", 0.0),
        "max_vehicle_count": features.get("sum_vehicle_count", 0.0),
        "closed_edges": 0,
        "functional_blocked_edges": 0,
        "max_hazard_rank": 0,
    }
    return sim_category_from_features(proxy, thresholds, count_metric="sum_vehicle_count")


def build_intersection_comparison_rows(
    real_categories: dict[tuple[str, str], int],
    sim_features: dict[tuple[str, str], dict[str, Any]],
    intersection_info: dict[str, dict[str, Any]],
    thresholds: dict[str, Any],
    node_block_categories: dict[tuple[str, str], int] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (time_str, intersection_id), real_category in sorted(real_categories.items()):
        features = sim_features.get((time_str, intersection_id))
        info = intersection_info.get(intersection_id, {})
        node_block_category = int((node_block_categories or {}).get((time_str, intersection_id), 0))
        sim_category = sim_intersection_category_from_features(
            features,
            thresholds,
            node_block_category=node_block_category,
        )
        error = sim_category - real_category
        rows.append(
            {
                "time": time_str,
                "intersection_id": intersection_id,
                "main_road": info.get("main_road", ""),
                "cross_street": info.get("cross_street", ""),
                "longitude": info.get("longitude", ""),
                "latitude": info.get("latitude", ""),
                "real_category": real_category,
                "sim_category": sim_category,
                "error": error,
                "abs_error": abs(error),
                "within_one": abs(error) <= 1,
                "real_severe": real_category >= SEVERE_THRESHOLD,
                "sim_severe": sim_category >= SEVERE_THRESHOLD,
                "real_closed": real_category >= CLOSED_THRESHOLD,
                "sim_closed": sim_category >= CLOSED_THRESHOLD,
                "sim_node_block_category": node_block_category,
                "sim_sum_vehicle_count": 0.0 if not features else round(float(features.get("sum_vehicle_count") or 0.0), 4),
                "sim_max_segment_vehicle_count": 0.0
                if not features
                else round(float(features.get("max_segment_vehicle_count") or 0.0), 4),
                "sim_closed_segments": 0 if not features else int(features.get("closed_segments") or 0),
                "sim_functional_blocked_segments": 0
                if not features
                else int(features.get("functional_blocked_segments") or 0),
                "sim_segment_rows": 0 if not features else int(features.get("segment_rows") or 0),
            }
        )
    return rows


def select_best_intersection_threshold(
    real_categories: dict[tuple[str, str], int],
    sim_features: dict[tuple[str, str], dict[str, Any]],
    intersection_info: dict[str, dict[str, Any]],
    node_block_categories: dict[tuple[str, str], int] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    candidate_metrics: list[dict[str, Any]] = []
    candidate_rows: dict[str, list[dict[str, Any]]] = {}
    for candidate in THRESHOLD_CANDIDATES:
        rows = build_intersection_comparison_rows(
            real_categories,
            sim_features,
            intersection_info,
            candidate,
            node_block_categories=node_block_categories,
        )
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


def wide_intersection_category_rows(rows: list[dict[str, Any]], value_key: str) -> list[dict[str, Any]]:
    times = sorted({str(row["time"]) for row in rows})
    intersection_ids = sorted({str(row["intersection_id"]) for row in rows})
    by_key = {(str(row["time"]), str(row["intersection_id"])): row.get(value_key) for row in rows}
    return [
        {"time": time_str} | {intersection_id: by_key.get((time_str, intersection_id), "") for intersection_id in intersection_ids}
        for time_str in times
    ]


def count_rows_from_features(sim_features: dict[tuple[str, str], dict[str, Any]]) -> list[dict[str, Any]]:
    times = sorted({time_str for time_str, _ in sim_features})
    intersection_ids = sorted({intersection_id for _, intersection_id in sim_features})
    by_key = {
        (time_str, intersection_id): round(float(features.get("sum_vehicle_count") or 0.0), 4)
        for (time_str, intersection_id), features in sim_features.items()
    }
    return [
        {"time": time_str} | {intersection_id: by_key.get((time_str, intersection_id), 0.0) for intersection_id in intersection_ids}
        for time_str in times
    ]


def build_all_sim_intersection_rows(
    sim_features: dict[tuple[str, str], dict[str, Any]],
    intersection_info: dict[str, dict[str, Any]],
    thresholds: dict[str, Any],
    node_block_categories: dict[tuple[str, str], int] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    keys = set(sim_features) | set(node_block_categories or {})
    for time_str, intersection_id in sorted(keys):
        features = sim_features.get((time_str, intersection_id), {})
        info = intersection_info.get(intersection_id, {})
        node_block_category = int((node_block_categories or {}).get((time_str, intersection_id), 0))
        rows.append(
            {
                "time": time_str,
                "intersection_id": intersection_id,
                "main_road": info.get("main_road", ""),
                "cross_street": info.get("cross_street", ""),
                "longitude": info.get("longitude", ""),
                "latitude": info.get("latitude", ""),
                "sim_category": sim_intersection_category_from_features(
                    features,
                    thresholds,
                    node_block_category=node_block_category,
                ),
                "sim_node_block_category": node_block_category,
                "sim_sum_vehicle_count": round(float(features.get("sum_vehicle_count") or 0.0), 4),
                "sim_max_segment_vehicle_count": round(float(features.get("max_segment_vehicle_count") or 0.0), 4),
                "sim_closed_segments": int(features.get("closed_segments") or 0),
                "sim_functional_blocked_segments": int(features.get("functional_blocked_segments") or 0),
                "sim_segment_rows": int(features.get("segment_rows") or 0),
            }
        )
    return rows


def wide_all_sim_intersection_category_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    times = sorted({str(row["time"]) for row in rows})
    intersection_ids = sorted({str(row["intersection_id"]) for row in rows})
    by_key = {(str(row["time"]), str(row["intersection_id"])): row.get("sim_category") for row in rows}
    return [
        {"time": time_str} | {intersection_id: by_key.get((time_str, intersection_id), "") for intersection_id in intersection_ids}
        for time_str in times
    ]


def run_intersection_validation(
    edge_occupancy_path: Path,
    real_intersections_path: Path,
    graph_path: Path,
    final_segments_path: Path,
    segment_map_path: Path,
    output_dir: Path,
    base_date: str = DEFAULT_BASE_DATE,
    segment_mapping_tolerance_m: float = 80.0,
    projected_crs: str = "EPSG:26910",
    explicit_thresholds: dict[str, Any] | None = None,
    node_block_state_path: Path | None = None,
) -> dict[str, Any]:
    real_categories, intersection_info = load_real_intersection_categories(real_intersections_path, base_date=base_date)
    node_block_categories = load_node_block_categories(node_block_state_path)
    segment_endpoint_map = load_segment_endpoint_map(segment_map_path)
    edge_to_segment, mapping_rows = build_edge_to_segment_map(
        graph_path=graph_path,
        final_segments_path=final_segments_path,
        tolerance_m=segment_mapping_tolerance_m,
        projected_crs=projected_crs,
    )
    sim_segment_features = load_sim_segment_features(edge_occupancy_path, edge_to_segment)
    sim_intersection_features = aggregate_sim_segment_features_to_intersections(sim_segment_features, segment_endpoint_map)
    if explicit_thresholds is None:
        best, candidate_metrics, rows = select_best_intersection_threshold(
            real_categories,
            sim_intersection_features,
            intersection_info,
            node_block_categories=node_block_categories,
        )
    else:
        best = dict(explicit_thresholds)
        best["threshold_name"] = best.get("threshold_name", best.get("name", "explicit"))
        rows = build_intersection_comparison_rows(
            real_categories,
            sim_intersection_features,
            intersection_info,
            best,
            node_block_categories=node_block_categories,
        )
        candidate_metrics = [{"threshold_name": best["name"], **best, **metrics_for_rows(rows)}]
    all_sim_rows = build_all_sim_intersection_rows(
        sim_intersection_features,
        intersection_info,
        best,
        node_block_categories=node_block_categories,
    )

    per_intersection = metrics_by_field(rows, "intersection_id")
    per_main_road = metrics_by_field(rows, "main_road")

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "edge_to_segment_map.csv", mapping_rows)
    write_csv(
        output_dir / "intersection_comparison_cells.csv",
        rows,
        fieldnames=union_fieldnames(rows),
    )
    write_csv(output_dir / "metrics_by_intersection.csv", per_intersection)
    write_csv(output_dir / "metrics_by_main_road.csv", per_main_road)
    write_csv(output_dir / "threshold_candidate_metrics.csv", candidate_metrics)
    write_csv(output_dir / "intersection_real_category_by_time.csv", wide_intersection_category_rows(rows, "real_category"))
    write_csv(output_dir / "intersection_sim_category_by_time.csv", wide_intersection_category_rows(rows, "sim_category"))
    write_csv(output_dir / "intersection_sim_all_cells.csv", all_sim_rows)
    write_csv(output_dir / "intersection_sim_category_by_time_all.csv", wide_all_sim_intersection_category_rows(all_sim_rows))
    write_csv(output_dir / "intersection_count_by_time.csv", count_rows_from_features(sim_intersection_features))

    summary = {
        "intersection_validation_version": INTERSECTION_VALIDATION_VERSION,
        "road_validation_version": ROAD_VALIDATION_VERSION,
        "validation_level": "intersection_final_nist",
        "edge_occupancy_path": str(edge_occupancy_path),
        "real_intersections_path": str(real_intersections_path),
        "graph_path": str(graph_path),
        "final_segments_path": str(final_segments_path),
        "segment_map_path": str(segment_map_path),
        "node_block_state_path": str(node_block_state_path) if node_block_state_path else None,
        "node_block_time_cells": len(node_block_categories),
        "base_date": base_date,
        "segment_mapping_tolerance_m": segment_mapping_tolerance_m,
        "projected_crs": projected_crs,
        "real_cells": len(real_categories),
        "real_intersections": len(intersection_info),
        "mapped_graph_edges": len(mapping_rows),
        "mapped_segments": len({row["segment_id"] for row in mapping_rows}),
        "sim_intersection_time_cells_with_edges": len(sim_intersection_features),
        "sim_all_cells": len(all_sim_rows),
        "best_threshold": {
            "name": best["threshold_name"],
            "cat2_min": best["cat2_min"],
            "cat3_min": best["cat3_min"],
            "cat4_min": best["cat4_min"],
            "cat5_min": best["cat5_min"],
            "count_metric": "sum_vehicle_count_from_adjacent_segments",
        },
        "overall_metrics": metrics_for_rows(rows),
        "per_main_road_metrics": per_main_road,
        "note": (
            "Intersection validation aggregates simulated segment traffic to each segment endpoint, then compares "
            "against NIST intersection observations from nist_real_intersection_points.geojson. When a node-block "
            "state file is supplied, category 6/7 is joined directly by time and intersection ID rather than being "
            "propagated from adjacent segment state. Closure classes 6 and 7 remain distinct validation categories."
        ),
    }
    save_json(output_dir / "intersection_validation_summary.json", summary)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate simulated traffic against NIST intersection observations.")
    parser.add_argument("--edge-occupancy", type=Path, required=True)
    parser.add_argument(
        "--real-intersections",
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
    parser.add_argument(
        "--segment-map",
        type=Path,
        required=True,
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--base-date", default=DEFAULT_BASE_DATE)
    parser.add_argument("--segment-mapping-tolerance-m", type=float, default=80.0)
    parser.add_argument("--projected-crs", default="EPSG:26910")
    parser.add_argument(
        "--node-block-state",
        type=Path,
        default=None,
        help="Optional node-only NIST block state emitted by road_network_adapter.py.",
    )
    parser.add_argument("--cat2-min", type=int, default=None)
    parser.add_argument("--cat3-min", type=int, default=None)
    parser.add_argument("--cat4-min", type=int, default=None)
    parser.add_argument("--cat5-min", type=int, default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    threshold_values = (args.cat2_min, args.cat3_min, args.cat4_min, args.cat5_min)
    explicit_thresholds = None
    if any(value is not None for value in threshold_values):
        if any(value is None for value in threshold_values):
            raise ValueError("--cat2-min, --cat3-min, --cat4-min, and --cat5-min must be provided together")
        cat2_min, cat3_min, cat4_min, cat5_min = (int(value) for value in threshold_values)
        if not (1 <= cat2_min < cat3_min < cat4_min < cat5_min):
            raise ValueError("Explicit category thresholds must satisfy 1 <= cat2 < cat3 < cat4 < cat5")
        explicit_thresholds = {
            "name": f"explicit_{cat2_min}_{cat3_min}_{cat4_min}_{cat5_min}",
            "cat2_min": cat2_min,
            "cat3_min": cat3_min,
            "cat4_min": cat4_min,
            "cat5_min": cat5_min,
        }
    summary = run_intersection_validation(
        edge_occupancy_path=args.edge_occupancy,
        real_intersections_path=args.real_intersections,
        graph_path=args.graph_path,
        final_segments_path=args.final_segments,
        segment_map_path=args.segment_map,
        output_dir=args.output_dir,
        base_date=args.base_date,
        segment_mapping_tolerance_m=args.segment_mapping_tolerance_m,
        projected_crs=args.projected_crs,
        explicit_thresholds=explicit_thresholds,
        node_block_state_path=args.node_block_state,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
