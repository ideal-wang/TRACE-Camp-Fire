from __future__ import annotations

"""Edge costs and route planning.

The Camp Fire adapter sets the v5 parameters. Fire and building exposure
reduce speed, and NIST categories 6 and 7 prevent entry at observed nodes.
Congestion uses entry flows, link storage and downstream spillback.
"""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
import csv
import json
import math
import os
import re

import networkx as nx

try:
    import numpy as np
except Exception as exc:
    raise ImportError("numpy is required") from exc

try:
    from scipy.spatial import cKDTree
except Exception:
    cKDTree = None

try:
    from shapely.geometry import LineString
    from shapely import wkt as shapely_wkt
except Exception as exc:
    raise ImportError("shapely is required") from exc


# =====================================================================
# Data structures
# =====================================================================

@dataclass
class DestinationSpec:
    name: str
    lat: float
    lon: float
    poi_type: str = "poi"
    resolved_by: str = "unknown"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class EvacuationRouteSchema:
    status: str
    route: list[dict[str, Any]]
    distance: float | None = None
    eta_minutes: float | None = None
    message: str | None = None
    destination: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class DynamicRoadConfig:
    """
    Parameters for edge-level dynamic road state.

    Recommended first calibration:
    - close_if_active_fire_on_edge=False:
      active fire increases cost first, instead of immediately closing roads.
    - close_active_fire_burning_ratio=0.50:
      close road only when at least 50% edge samples fall in active fire cells.
    """

    # ------------------------------
    # Base speed
    # ------------------------------
    walk_speed_kph: float = 3.0

    # Disaster driving is usually much slower than normal free-flow speed.
    # If your simulation already uses observed disaster speeds, set this closer to 1.0.
    drive_disaster_factor: float = 0.55

    # Optional upper bounds for disaster-time driving speed by road class.
    # These caps prevent OSM/default free-flow speeds from making evacuation too optimistic.
    disaster_speed_cap_kph_by_highway: dict[str, float] = field(default_factory=lambda: {
        "motorway": 45.0,
        "trunk": 40.0,
        "primary": 35.0,
        "secondary": 30.0,
        "tertiary": 25.0,
        "residential": 15.0,
        "unclassified": 15.0,
        "service": 10.0,
    })

    # Representative-demand scaling for down-sampled simulations.
    # Example: 200 simulated agents representing ~20,000 evacuees implies each
    # agent may represent roughly 50-100 real evacuees/vehicles depending on
    # household/vehicle assumptions. Set both to 1.0 for one-to-one simulations.
    agent_vehicle_weight: float = 50.0
    agent_pedestrian_weight: float = 50.0

    # ------------------------------
    # Fire-grid mapping
    # ------------------------------
    fire_sample_interval_m: float = 20.0
    active_fire_values: tuple[int, ...] = (1,)
    affected_fire_values: tuple[int, ...] = (2,)

    # Active fire effect based on fraction of edge samples in active fire cells.
    close_if_active_fire_on_edge: bool = False
    close_active_fire_burning_ratio: float = 0.50
    active_fire_critical_ratio: float = 0.25
    active_fire_factor: float = 5.0
    active_fire_critical_factor: float = 10.0

    # Affected/burned area effect based on fraction of edge samples in affected cells.
    close_if_affected_fire_on_edge: bool = False
    close_affected_fire_ratio: float = 0.90
    affected_fire_factor: float = 1.5
    affected_fire_high_ratio: float = 0.50
    affected_fire_high_factor: float = 2.5

    # Nearby active fire distance penalties apply only when the edge does not directly
    # intersect active fire cells. This avoids multiplying too many severe factors.
    nearest_fire_penalties: tuple[tuple[float, float], ...] = (
        (50.0, 6.0),
        (100.0, 4.0),
        (300.0, 2.5),
        (600.0, 1.5),
        (1000.0, 1.2),
    )

    # ------------------------------
    # Building-fire coupling
    # ------------------------------
    close_if_burning_building_close_to_edge: bool = True
    building_close_m: float = 15.0
    building_high_m: float = 50.0
    building_medium_m: float = 100.0
    building_low_m: float = 200.0
    building_high_factor: float = 6.0
    building_medium_factor: float = 3.0
    building_low_factor: float = 1.5
    building_count_factor_per_building: float = 0.05
    building_count_factor_max: float = 1.5

    # Speed-up option for building-fire distance calculation.
    # When enabled, each step builds a KDTree of burning building points and
    # each edge only checks nearby candidate buildings instead of scanning all
    # burning buildings. This is especially important for no-agent calibration
    # runs with thousands of edges and many burning buildings.
    enable_building_spatial_index: bool = True
    building_spatial_index_buffer_m: float = 25.0

    # ------------------------------
    # Functional blockage / road usability degradation
    # ------------------------------
    # Physical closure is triggered by direct fire-grid exposure or explicit
    # building-fire closure. Functional blockage is a softer closure proxy:
    # even when flames do not directly cover the road, accumulated fire-grid,
    # nearest-fire, and building-fire risk can make an edge practically unusable.
    enable_functional_block: bool = False

    # Close an edge functionally when the combined hazard_factor reaches this level.
    # Typical calibration candidates: 5, 6, 8, 10.
    functional_block_hazard_factor: float = 8.0

    # Close an edge functionally when it is very close to active fire, provided
    # the combined hazard is also high enough. Typical candidates: 30, 50, 100 m.
    functional_block_nearest_fire_m: float = 50.0

    # If True, the nearest-fire rule also requires hazard_factor >=
    # functional_block_hazard_factor * functional_block_min_factor_ratio.
    # This avoids closing too many edges just because they are close to fire.
    functional_block_requires_high_hazard: bool = True
    functional_block_min_factor_ratio: float = 0.5

    # Routing treatment for functional blockage.
    # For road-state validation, is_functionally_blocked is still exported and can
    # be counted as simulated blocked. For evacuation routing, however, a
    # functionally blocked road can be treated as an extremely costly but still
    # passable edge, reflecting smoke/heat/low-visibility or perceived danger
    # rather than absolute physical closure.
    functional_block_as_closed_for_routing: bool = False
    functional_block_time_factor: float = 30.0

    # keep functional-block semantics separated from raw hazard and routing.
    # "multiplicative" uses fire_factor * building_factor behavior.
    # "saturated" keeps the fire-building interaction but prevents large jumps
    # from immediately exploding into closure-level hazard.
    hazard_fusion_mode: str = "multiplicative"  # "multiplicative" or "saturated"
    hazard_interaction_weight: float = 0.5
    hazard_factor_cap: float = 50.0

    # Optional road-class sensitivity for functional blockage.
    # Values > 1 make functional block harder to trigger on that road class;
    # values < 1 make it easier. Defaults preserve the old threshold.
    functional_block_highway_threshold_multiplier: dict[str, float] = field(default_factory=lambda: {
        "motorway": 1.0,
        "trunk": 1.0,
        "primary": 1.0,
        "secondary": 1.0,
        "tertiary": 1.0,
        "residential": 1.0,
        "unclassified": 1.0,
        "service": 1.0,
    })

    # Optional temporal hysteresis for functional block.
    # on_steps=1/off_steps=1 uses instant on/off behavior.
    # Example: on_steps=2, off_steps=2 means a candidate must persist for two
    # consecutive updates before becoming functionally blocked, and two
    # consecutive non-candidate updates are needed before release.
    functional_block_on_steps: int = 1
    functional_block_off_steps: int = 1

    # downstream spillback signal can distinguish physical closure,
    # functional block, and routing closure.
    functional_spillback_signal_ratio: float = 0.5
    routing_closed_spillback_signal_ratio: float = 0.8

    # evacuation-corridor exemption from FUNCTIONAL (fire-proximity) block.
    # Models actively-managed contraflow corridors (e.g. Skyway south of the
    # Bille Rd junction toward Chico during the Camp Fire) that were kept open
    # despite nearby fire. Each rule is (road_name_substring, lat_min, lat_max);
    # lat bounds may be None. An edge is exempt iff its (lower-cased) road name
    # contains the substring AND its representative-point latitude lies within
    # [lat_min, lat_max]. These edges are kept FULLY passable: physical fire
    # closure, functional block, and routing closure are ALL suppressed, so
    # agents can always traverse the corridor (modeled as actively kept open).
    functional_block_exempt_corridors: tuple = ()

    # ------------------------------
    # Traffic congestion
    # ------------------------------
    bpr_alpha: float = 0.15
    bpr_beta: float = 4.0
    max_drive_congestion_factor: float = 20.0
    vehicle_spacing_m: float = 12.0
    min_vehicle_capacity: int = 2
    highway_capacity_factor: dict[str, float] = field(default_factory=lambda: {
        "motorway": 2.5,
        "trunk": 2.2,
        "primary": 2.0,
        "secondary": 1.6,
        "tertiary": 1.3,
        "residential": 1.0,
        "unclassified": 0.9,
        "service": 0.7,
    })
    pedestrian_thresholds: tuple[tuple[int, float], ...] = (
        (5, 1.0),
        (20, 1.5),
        (50, 3.0),
        (10**9, 6.0),
    )
    mixed_vehicle_threshold: int = 15
    mixed_ped_threshold: int = 10
    mixed_traffic_factor: float = 1.3

    # Downstream queue spillback.
    # BPR only slows an edge based on agents currently on that edge. In evacuation,
    # a congested/closed downstream bottleneck should also slow upstream edges.
    enable_downstream_queue_spillback: bool = True
    downstream_spillback_depth: int = 2
    downstream_spillback_threshold: float = 0.85
    downstream_spillback_strength: float = 1.75
    downstream_spillback_decay: float = 0.65
    max_downstream_spillback_factor: float = 5.0
    closed_edge_spillback_signal: float = 2.0

    # ------------------------------
    # General
    # ------------------------------
    closed_time_s: float = 1e12
    keep_history_in_memory: bool = True


# =====================================================================
# Basic helpers
# =====================================================================

def make_edge_id(u: Any, v: Any, key: Any) -> str:
    return f"{str(u)}|{str(v)}|{str(key)}"


def safe_float(x: Any, default: float = 0.0) -> float:
    if x is None:
        return default
    try:
        if isinstance(x, str):
            m = re.search(r"-?\d+(?:\.\d+)?", x)
            return float(m.group(0)) if m else default
        return float(x)
    except Exception:
        return default


def norm_highway(x: Any) -> str:
    if x is None:
        return "unclassified"
    s = str(x).lower()
    for t in ["motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "service"]:
        if t in s:
            return t
    return s.strip() or "unclassified"


def norm_name(x: Any) -> str | None:
    if x is None:
        return None
    if isinstance(x, (list, tuple)) and x:
        x = x[0]
    s = str(x).strip()
    if not s:
        return None
    if s.startswith("[") and s.endswith("]"):
        s = s.strip("[]").split(",")[0].strip().strip("'\"")
    return s


def norm_dest_name(x: Any) -> str:
    s = str(x or "").lower().strip()
    for a, b in {
        " road": " rd", " avenue": " ave", " drive": " dr", " lane": " ln",
        " boulevard": " blvd", " highway": " hwy", " street": " st",
    }.items():
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_lanes(x: Any, default: float = 1.0) -> float:
    if x is None:
        return default
    nums = re.findall(r"\d+(?:\.\d+)?", str(x))
    return max(float(nums[0]), 1.0) if nums else default


def approx_dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    mean_lat = math.radians((lat1 + lat2) / 2.0)
    dx = (lon2 - lon1) * 111_320.0 * math.cos(mean_lat)
    dy = (lat2 - lat1) * 110_540.0
    return math.hypot(dx, dy)


def local_xy_m(lon: float, lat: float, ref_lat: float) -> tuple[float, float]:
    return lon * 111_320.0 * math.cos(math.radians(ref_lat)), lat * 110_540.0


def point_to_line_distance_m(lat: float, lon: float, line: LineString) -> float:
    coords = list(line.coords)
    if not coords:
        return 999999.0

    ref_lat = lat
    px, py = local_xy_m(lon, lat, ref_lat)
    best = 999999.0

    for (x1_lon, y1_lat), (x2_lon, y2_lat) in zip(coords[:-1], coords[1:]):
        x1, y1 = local_xy_m(x1_lon, y1_lat, ref_lat)
        x2, y2 = local_xy_m(x2_lon, y2_lat, ref_lat)
        vx, vy = x2 - x1, y2 - y1
        wx, wy = px - x1, py - y1
        denom = vx * vx + vy * vy
        t = 0.0 if denom <= 1e-12 else max(0.0, min(1.0, (wx * vx + wy * vy) / denom))
        qx, qy = x1 + t * vx, y1 + t * vy
        best = min(best, math.hypot(px - qx, py - qy))

    return best


def coord_to_grid_index(
    lat: float,
    lon: float,
    lat_range: tuple[float, float],
    lon_range: tuple[float, float],
    shape: tuple[int, int],
) -> tuple[int, int]:
    rows, cols = shape
    r = int((lat - lat_range[0]) / max(lat_range[1] - lat_range[0], 1e-12) * (rows - 1))
    c = int((lon - lon_range[0]) / max(lon_range[1] - lon_range[0], 1e-12) * (cols - 1))
    return max(0, min(rows - 1, r)), max(0, min(cols - 1, c))


def grid_index_to_coord(
    r: int,
    c: int,
    lat_range: tuple[float, float],
    lon_range: tuple[float, float],
    shape: tuple[int, int],
) -> tuple[float, float]:
    rows, cols = shape
    lat = lat_range[0] + r / max(rows - 1, 1) * (lat_range[1] - lat_range[0])
    lon = lon_range[0] + c / max(cols - 1, 1) * (lon_range[1] - lon_range[0])
    return lat, lon


def get_edge_geometry(G: nx.MultiDiGraph, u: Any, v: Any, data: dict[str, Any]) -> LineString:
    geom = data.get("geometry")
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, str) and geom.strip():
        try:
            obj = shapely_wkt.loads(geom)
            if isinstance(obj, LineString):
                return obj
        except Exception:
            pass
    n1, n2 = G.nodes[u], G.nodes[v]
    return LineString([
        (safe_float(n1.get("x")), safe_float(n1.get("y"))),
        (safe_float(n2.get("x")), safe_float(n2.get("y"))),
    ])


def sample_line_latlon(line: LineString, length_m: float, interval_m: float) -> list[tuple[float, float]]:
    if line.is_empty:
        return []
    if line.length <= 0:
        lon, lat = line.coords[0]
        return [(float(lat), float(lon))]

    n = max(2, int(math.ceil(max(length_m, 1.0) / max(interval_m, 1.0))) + 1)
    out = []
    for i in range(n):
        p = line.interpolate((i / (n - 1)) * line.length)
        out.append((float(p.y), float(p.x)))
    return out


def interpolate_line_latlon(line: LineString, frac: float) -> tuple[float, float]:
    frac = max(0.0, min(1.0, frac))
    if line.length <= 0:
        lon, lat = line.coords[0]
        return float(lat), float(lon)
    p = line.interpolate(frac * line.length)
    return float(p.y), float(p.x)


def infer_on_fire(rec: dict[str, Any]) -> bool:
    if "on_fire" in rec:
        return bool(rec["on_fire"])
    if "burning" in rec:
        return bool(rec["burning"])
    if "is_burning" in rec:
        return bool(rec["is_burning"])
    state = str(rec.get("state", rec.get("status", ""))).lower()
    return state in {"ignite", "fire", "burning", "on_fire", "active"}


def obj_get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


# =====================================================================
# Dynamic road state manager
# =====================================================================

class DynamicRoadStateManager:
    def __init__(
        self,
        graph: nx.MultiDiGraph,
        lat_range: tuple[float, float],
        lon_range: tuple[float, float],
        config: DynamicRoadConfig | None = None,
    ):
        self.graph = graph
        self.lat_range = lat_range
        self.lon_range = lon_range
        self.fire_geometry = None
        self.config = config or DynamicRoadConfig()

        self.edge_static: dict[str, dict[str, Any]] = {}
        self.edge_geometries: dict[str, LineString] = {}
        self.edge_samples: dict[str, list[tuple[float, float]]] = {}
        self.edge_sample_xy: dict[str, np.ndarray] = {}
        self.current_state: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []

        self._ref_lat = (self.lat_range[0] + self.lat_range[1]) / 2

        self._active_tree = None
        self._active_cache_id = None
        self._active_points_exist = False

        self._burning_building_tree = None
        self._burning_building_records: list[dict[str, Any]] = []
        self._burning_building_points_exist = False

        # temporal hysteresis memory for functional blockage.
        # Values are updated per edge in _apply_functional_block_hysteresis().
        self._functional_block_on_counter: dict[str, int] = {}
        self._functional_block_off_counter: dict[str, int] = {}
        self._functional_block_state: dict[str, bool] = {}

        # edge representative points and the set of edges exempt from the
        # functional (fire-proximity) block. Populated in _init_edges().
        self.edge_reppt: dict[str, tuple[float, float]] = {}
        self._functional_block_exempt_edges: set[str] = set()

        self._init_edges()

    # ------------------------------
    # Initialization
    # ------------------------------
    def _init_edges(self) -> None:
        for u, v, key, data in self.graph.edges(keys=True, data=True):
            edge_id = make_edge_id(u, v, key)
            data["edge_id"] = edge_id

            length_m = safe_float(data.get("length"), 0.0)
            if length_m <= 0:
                n1, n2 = self.graph.nodes[u], self.graph.nodes[v]
                length_m = approx_dist_m(
                    safe_float(n1.get("y")),
                    safe_float(n1.get("x")),
                    safe_float(n2.get("y")),
                    safe_float(n2.get("x")),
                )

            hwy = norm_highway(data.get("highway"))
            raw_speed = safe_float(data.get("speed_kph"), self._default_speed(hwy))
            drive_speed = max(raw_speed * self.config.drive_disaster_factor, 1.0)
            speed_cap = self.config.disaster_speed_cap_kph_by_highway.get(hwy)
            if speed_cap is not None:
                drive_speed = min(drive_speed, float(speed_cap))
            walk_speed = max(self.config.walk_speed_kph, 0.5)

            drive_base = length_m / max(drive_speed * 1000 / 3600, 0.1)
            walk_base = length_m / max(walk_speed * 1000 / 3600, 0.1)

            geom = get_edge_geometry(self.graph, u, v, data)
            samples = sample_line_latlon(geom, length_m, self.config.fire_sample_interval_m)

            rep_lat = (safe_float(self.graph.nodes[u].get("y")) + safe_float(self.graph.nodes[v].get("y"))) / 2.0
            rep_lon = (safe_float(self.graph.nodes[u].get("x")) + safe_float(self.graph.nodes[v].get("x"))) / 2.0
            self.edge_reppt[edge_id] = (rep_lat, rep_lon)

            static = {
                "edge_id": edge_id,
                "u": str(u),
                "v": str(v),
                "key": str(key),
                "road_name": norm_name(data.get("name")),
                "highway": hwy,
                "lanes": parse_lanes(data.get("lanes"), 1.0),
                "length_m": float(length_m),
                "speed_kph_raw": raw_speed,
                "drive_speed_kph_base": drive_speed,
                "walk_speed_kph_base": walk_speed,
                "drive_base_time_s": drive_base,
                "walk_base_time_s": walk_base,
            }

            self.edge_static[edge_id] = static
            self.edge_geometries[edge_id] = geom
            self.edge_samples[edge_id] = samples
            if samples:
                self.edge_sample_xy[edge_id] = np.asarray(
                    [local_xy_m(lon, lat, self._ref_lat) for lat, lon in samples],
                    dtype=float,
                )
            else:
                self.edge_sample_xy[edge_id] = np.empty((0, 2), dtype=float)
            self.current_state[edge_id] = self._empty_record(static)

            data.update({
                "length_m": length_m,
                "road_name": static["road_name"] or "",
                "highway_norm": hwy,
                "drive_base_time": drive_base,
                "walk_base_time": walk_base,
                "drive_dynamic_time": drive_base,
                "walk_dynamic_time": walk_base,
                "is_closed": False,
                "hazard_factor": 1.0,
                "vehicle_count": 0,
                "pedestrian_count": 0,
            })

        self._functional_block_exempt_edges = self._compute_functional_block_exempt_edges()

    def _compute_functional_block_exempt_edges(self) -> set[str]:
        """Edges exempt from the functional (fire-proximity) block.

        Driven by config.functional_block_exempt_corridors, a tuple of
        (road_name_substring, lat_min, lat_max) rules. An edge matches when its
        lower-cased road name contains the substring and its representative-point
        latitude is within [lat_min, lat_max] (None bounds are unbounded).
        """
        rules = getattr(self.config, "functional_block_exempt_corridors", ()) or ()
        if not rules:
            return set()

        exempt: set[str] = set()
        for edge_id, static in self.edge_static.items():
            name = str(static.get("road_name") or "").lower()
            if not name:
                continue
            rep_lat, _rep_lon = self.edge_reppt.get(edge_id, (None, None))
            for rule in rules:
                substr = str(rule[0]).lower()
                lat_min = rule[1] if len(rule) > 1 else None
                lat_max = rule[2] if len(rule) > 2 else None
                if not substr or substr not in name:
                    continue
                if rep_lat is not None:
                    if lat_min is not None and rep_lat < float(lat_min):
                        continue
                    if lat_max is not None and rep_lat > float(lat_max):
                        continue
                exempt.add(edge_id)
                break

        if exempt:
            print(f"[RoadConfig] functional-block exempt corridor edges: "
                  f"{len(exempt)} (rules={list(rules)})")
        return exempt

    def _default_speed(self, hwy: str) -> float:
        return {
            "motorway": 65,
            "trunk": 55,
            "primary": 45,
            "secondary": 40,
            "tertiary": 35,
            "residential": 25,
            "unclassified": 20,
            "service": 15,
        }.get(hwy, 25)

    def _capacity(self, static: dict[str, Any]) -> int:
        factor = self.config.highway_capacity_factor.get(static["highway"], 1.0)
        cap = static["length_m"] / self.config.vehicle_spacing_m * max(static["lanes"], 1.0) * factor
        return int(max(self.config.min_vehicle_capacity, round(cap)))

    def _empty_record(self, s: dict[str, Any]) -> dict[str, Any]:
        return {
            **s,
            "time": None,
            "step": None,

            "is_closed": False,
            "is_closed_by_fire": False,
            "is_closed_by_fire_grid": False,
            "is_closed_by_building_fire": False,
            "is_closed_by_physical_fire": False,
            "is_functionally_blocked": False,
            "is_closed_by_functional_fire_risk": False,

            # semantic fields.
            "closure_class": 0,
            "closure_cause": "passable",
            "functional_block_candidate": False,
            "functional_block_on_counter": 0,
            "functional_block_off_counter": 0,
            "spillback_signal": 0.0,

            "hazard_level": "normal",
            "hazard_factor": 1.0,
            "hazard_factor_raw": 1.0,
            "hazard_factor_for_routing": 1.0,
            "hazard_factor_before_functional_block": 1.0,
            "fire_grid_hazard_factor": 1.0,
            "building_hazard_factor": 1.0,

            "sample_count": 0,
            "burning_cell_count": 0,
            "affected_cell_count": 0,
            "burning_ratio": 0.0,
            "affected_ratio": 0.0,
            "nearest_fire_m": None,

            "nearest_burning_building_m": None,
            "nearby_burning_building_count": 0,

            "vehicle_agent_count": 0,
            "pedestrian_agent_count": 0,
            "vehicle_count": 0.0,       # effective representative vehicle demand
            "pedestrian_count": 0.0,    # effective representative pedestrian demand
            "vehicle_capacity_count": self._capacity(s),
            "vehicle_vc_ratio": 0.0,
            "pedestrian_pc_ratio": 0.0,
            "congestion_factor_drive": 1.0,
            "congestion_factor_walk": 1.0,
            "downstream_queue_factor_drive": 1.0,

            "drive_dynamic_time_s": s["drive_base_time_s"],
            "walk_dynamic_time_s": s["walk_base_time_s"],
            "drive_speed_kph_effective": s["drive_speed_kph_base"],
            "walk_speed_kph_effective": s["walk_speed_kph_base"],
        }

    # ------------------------------
    # Main update
    # ------------------------------
    def update(
        self,
        current_frame: Any | None,
        agents: Iterable[Any] | None = None,
        current_time: datetime | str | None = None,
        step_count: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        time_str = current_time.strftime("%Y-%m-%d %H:%M:%S") if hasattr(current_time, "strftime") else (
            str(current_time) if current_time is not None else None
        )

        fire_grid = getattr(current_frame, "fire_grid", None) if current_frame is not None else None
        building_fire = getattr(current_frame, "building_fire", None) if current_frame is not None else None

        self._build_active_fire_tree(fire_grid)
        burning_buildings = self._extract_burning_buildings(building_fire)
        self._build_burning_building_tree(burning_buildings)
        traffic = self._count_agents(agents or [])

        base: dict[str, dict[str, Any]] = {}

        for edge_id, s in self.edge_static.items():
            hz = self._hazard(edge_id, fire_grid, burning_buildings)
            tr = self._traffic(
                s,
                traffic.get(edge_id, {
                    "drive": 0.0,
                    "walk": 0.0,
                    "drive_agents": 0,
                    "walk_agents": 0,
                }),
            )
            base[edge_id] = {
                **s,
                "time": time_str,
                "step": step_count,
                **hz,
                **tr,
            }

        if self.config.enable_downstream_queue_spillback:
            self._apply_downstream_queue_spillback(base)

        out: dict[str, dict[str, Any]] = {}
        for edge_id, rec in base.items():
            dy = self._dynamic(self.edge_static[edge_id], rec, rec)
            out[edge_id] = {**rec, **dy}

        self.current_state = out
        self._write_to_graph()

        if self.config.keep_history_in_memory:
            self.history.extend(out.values())

        return out

    # ------------------------------
    # Fire-grid hazard
    # ------------------------------
    def _build_active_fire_tree(self, fire_grid: Any | None) -> None:
        if fire_grid is None:
            self._active_tree = None
            self._active_cache_id = None
            self._active_points_exist = False
            return

        if id(fire_grid) == self._active_cache_id:
            return

        grid = np.asarray(fire_grid)
        active = np.argwhere(np.isin(grid, list(self.config.active_fire_values)))
        self._active_points_exist = len(active) > 0

        if cKDTree is None or len(active) == 0:
            self._active_tree = None
            self._active_cache_id = id(fire_grid)
            return

        xy = []
        for r, c in active:
            lat, lon = grid_index_to_coord(int(r), int(c), self.lat_range, self.lon_range, grid.shape)
            if self.fire_geometry is not None:
                lat, lon = self.fire_geometry.coordinates(int(r), int(c), grid.shape)
            xy.append(local_xy_m(lon, lat, self._ref_lat))

        self._active_tree = cKDTree(xy)
        self._active_cache_id = id(fire_grid)

    def _nearest_fire_m(self, samples: list[tuple[float, float]]) -> float | None:
        if not samples or not self._active_points_exist or self._active_tree is None:
            return None
        xy = [local_xy_m(lon, lat, self._ref_lat) for lat, lon in samples]
        dist, _ = self._active_tree.query(xy, k=1)
        return float(np.min(dist))

    def _fire_grid_hazard(
        self,
        samples: list[tuple[float, float]],
        fire_grid: Any | None,
    ) -> dict[str, Any]:
        sample_count = len(samples)
        burning = 0
        affected = 0
        nearest_fire = None

        if fire_grid is not None and sample_count > 0:
            grid = np.asarray(fire_grid)
            for lat, lon in samples:
                if self.fire_geometry is not None:
                    if not self.fire_geometry.contains(lat, lon):
                        continue
                    r, c = self.fire_geometry.index(lat, lon, grid.shape)
                else:
                    r, c = coord_to_grid_index(lat, lon, self.lat_range, self.lon_range, grid.shape)
                val = int(grid[r, c])
                if val in self.config.active_fire_values:
                    burning += 1
                if val in self.config.affected_fire_values:
                    affected += 1
            nearest_fire = self._nearest_fire_m(samples)

        burning_ratio = burning / max(sample_count, 1)
        affected_ratio = affected / max(sample_count, 1)

        closed_grid = False
        factor = 1.0

        if burning_ratio > 0:
            if self.config.close_if_active_fire_on_edge and burning_ratio >= self.config.close_active_fire_burning_ratio:
                closed_grid = True
            else:
                if burning_ratio >= self.config.active_fire_critical_ratio:
                    factor *= self.config.active_fire_critical_factor
                else:
                    factor *= self.config.active_fire_factor

        if affected_ratio > 0:
            if self.config.close_if_affected_fire_on_edge and affected_ratio >= self.config.close_affected_fire_ratio:
                closed_grid = True
            elif affected_ratio >= self.config.affected_fire_high_ratio:
                factor *= self.config.affected_fire_high_factor
            else:
                factor *= self.config.affected_fire_factor

        # Apply nearby-fire penalties only when the edge does not directly intersect active fire.
        if nearest_fire is not None and burning_ratio == 0 and not closed_grid:
            for dist_m, f in self.config.nearest_fire_penalties:
                if nearest_fire <= dist_m:
                    factor *= f
                    break

        return {
            "sample_count": int(sample_count),
            "burning_cell_count": int(burning),
            "affected_cell_count": int(affected),
            "burning_ratio": round(float(burning_ratio), 4),
            "affected_ratio": round(float(affected_ratio), 4),
            "nearest_fire_m": None if nearest_fire is None else round(float(nearest_fire), 2),
            "is_closed_by_fire_grid": bool(closed_grid),
            "fire_grid_hazard_factor": self.config.closed_time_s if closed_grid else round(float(factor), 4),
        }

    # ------------------------------
    # Building-fire hazard
    # ------------------------------
    def _building_lat_lon_from_record(self, rec: dict[str, Any]) -> tuple[float, float] | None:
        """Return building center as (lat, lon), preferring high-precision xcenter/ycenter.

        Preferred:
            lon <- xcenter / x_center / center_x
            lat <- ycenter / y_center / center_y

        Fallback:
            lat/lon, latitude/longitude, or plausible y/x.

        If x/y look like projected coordinates rather than lon/lat, they are
        ignored here to avoid mixing coordinate systems.
        """
        def _first_number(keys: tuple[str, ...]):
            for k in keys:
                if k in rec and rec.get(k) is not None:
                    try:
                        return float(rec.get(k))
                    except Exception:
                        pass
            return None

        x_center = _first_number((
            "xcenter", "x_center", "center_x", "x_centroid",
            "XCenter", "X_CENTER", "CENTER_X",
        ))
        y_center = _first_number((
            "ycenter", "y_center", "center_y", "y_centroid",
            "YCenter", "Y_CENTER", "CENTER_Y",
        ))

        if x_center is not None and y_center is not None:
            if -180.0 <= x_center <= 180.0 and -90.0 <= y_center <= 90.0:
                return float(y_center), float(x_center)

        lat = _first_number(("lat", "latitude", "LAT", "Latitude"))
        lon = _first_number(("lon", "lng", "longitude", "LON", "Longitude"))

        if lat is None or lon is None:
            x = _first_number(("x", "X"))
            y = _first_number(("y", "Y"))
            if x is not None and y is not None and -180.0 <= x <= 180.0 and -90.0 <= y <= 90.0:
                return float(y), float(x)

        if lat is None or lon is None:
            return None

        return float(lat), float(lon)


    def _extract_burning_buildings(self, data: Any) -> list[dict[str, Any]]:
        if data is None:
            return []

        if isinstance(data, list):
            records = data
        elif isinstance(data, dict):
            # Either {building_id: record} or one single record.
            if any(k in data for k in ("id", "building_id", "lat", "lon", "on_fire", "state", "status")):
                records = [data]
            else:
                records = []
                for bid, val in data.items():
                    if isinstance(val, dict):
                        records.append({"id": bid, **val})
                    else:
                        records.append({"id": bid, "on_fire": bool(val)})
        else:
            records = []

        out = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            if not infer_on_fire(rec):
                continue
            latlon = self._building_lat_lon_from_record(rec)
            if latlon is None:
                continue
            lat, lon = latlon
            has_xycenter = (
                any(k in rec for k in ("xcenter", "x_center", "center_x", "XCenter", "X_CENTER", "CENTER_X"))
                and any(k in rec for k in ("ycenter", "y_center", "center_y", "YCenter", "Y_CENTER", "CENTER_Y"))
            )
            out.append({
                **rec,
                "lat": float(lat),
                "lon": float(lon),
                "building_coord_source": "xcenter_ycenter" if has_xycenter else "lat_lon_fallback",
            })
        return out

    def _build_burning_building_tree(self, burning_buildings: list[dict[str, Any]]) -> None:
        """Build a per-step spatial index for burning buildings.

        The previous implementation scanned every burning building for every
        edge. During later fire steps this becomes very expensive and can make
        Windows/GEOS-based runs unstable. A KDTree is enough here because the
        building-fire inputs are points and the final exact distance is still
        computed with point_to_line_distance_m for candidate points only.
        """
        self._burning_building_records = burning_buildings or []
        self._burning_building_points_exist = len(self._burning_building_records) > 0

        if (
            not self._burning_building_points_exist
            or cKDTree is None
            or not self.config.enable_building_spatial_index
        ):
            self._burning_building_tree = None
            return

        xy = []
        valid_records = []
        for rec in self._burning_building_records:
            try:
                lat = float(rec["lat"])
                lon = float(rec["lon"])
            except Exception:
                continue
            xy.append(local_xy_m(lon, lat, self._ref_lat))
            valid_records.append(rec)

        self._burning_building_records = valid_records
        self._burning_building_points_exist = len(valid_records) > 0
        if not valid_records:
            self._burning_building_tree = None
            return

        self._burning_building_tree = cKDTree(np.asarray(xy, dtype=float))

    def _building_candidate_indices(self, edge_id: str) -> list[int]:
        """Return nearby burning-building candidates for one edge.

        Candidate search radius is chosen from the largest building-fire
        threshold that can affect the edge. A small buffer is added to avoid
        missing buildings between sampled points on long edges.
        """
        if not self._burning_building_points_exist:
            return []

        # Fallback: if scipy is unavailable or spatial index is disabled,
        # preserve the original all-buildings behavior.
        if self._burning_building_tree is None:
            return list(range(len(self._burning_building_records)))

        cfg = self.config
        max_effect_m = max(
            0.0,
            float(cfg.building_low_m),
            float(cfg.building_medium_m),
            float(cfg.building_high_m),
            float(cfg.building_close_m) if cfg.close_if_burning_building_close_to_edge else 0.0,
        )
        if max_effect_m <= 0:
            return []

        radius = max_effect_m + max(float(cfg.building_spatial_index_buffer_m), float(cfg.fire_sample_interval_m))
        pts = self.edge_sample_xy.get(edge_id)
        if pts is None or len(pts) == 0:
            return []

        hits = self._burning_building_tree.query_ball_point(pts, r=radius)

        # scipy.cKDTree.query_ball_point returns a Python list for one query
        # point, but returns a numpy object array/list-of-lists for multiple
        # query points. Never use ``if not hits`` here: for numpy arrays this
        # raises ``ValueError: truth value of an array is ambiguous``.
        if hits is None:
            return []
        try:
            if len(hits) == 0:
                return []
        except TypeError:
            return []

        cand: set[int] = set()
        for item in hits:
            if item is None:
                continue
            if isinstance(item, np.ndarray):
                if item.size == 0:
                    continue
                cand.update(int(i) for i in item.tolist())
            elif isinstance(item, (list, tuple, set)):
                if len(item) == 0:
                    continue
                cand.update(int(i) for i in item)
            else:
                cand.add(int(item))
        return list(cand)

    def _building_hazard(self, edge_id: str, burning_buildings: list[dict[str, Any]]) -> dict[str, Any]:
        nearest_bldg = None
        bldg_count = 0

        # Fast path: no building-fire influence is enabled in this config.
        # This avoids unnecessary spatial queries during fire-only calibration.
        max_effect_m = max(
            0.0,
            float(self.config.building_low_m),
            float(self.config.building_medium_m),
            float(self.config.building_high_m),
            float(self.config.building_close_m) if self.config.close_if_burning_building_close_to_edge else 0.0,
        )

        if burning_buildings and max_effect_m > 0:
            geom = self.edge_geometries[edge_id]
            candidate_indices = self._building_candidate_indices(edge_id)
            for idx in candidate_indices:
                rec = self._burning_building_records[idx]
                d = point_to_line_distance_m(float(rec["lat"]), float(rec["lon"]), geom)
                nearest_bldg = d if nearest_bldg is None else min(nearest_bldg, d)
                if d <= self.config.building_low_m:
                    bldg_count += 1

        closed_building = False
        factor = 1.0

        if nearest_bldg is not None:
            if (
                self.config.close_if_burning_building_close_to_edge
                and nearest_bldg <= self.config.building_close_m
            ):
                closed_building = True
            elif nearest_bldg <= self.config.building_high_m:
                factor *= self.config.building_high_factor
            elif nearest_bldg <= self.config.building_medium_m:
                factor *= self.config.building_medium_factor
            elif nearest_bldg <= self.config.building_low_m:
                factor *= self.config.building_low_factor

        if bldg_count > 1 and not closed_building:
            count_factor = 1.0 + min(
                self.config.building_count_factor_max,
                bldg_count * self.config.building_count_factor_per_building,
            )
            factor *= count_factor

        return {
            "nearest_burning_building_m": None if nearest_bldg is None else round(float(nearest_bldg), 2),
            "nearby_burning_building_count": int(bldg_count),
            "is_closed_by_building_fire": bool(closed_building),
            "building_hazard_factor": self.config.closed_time_s if closed_building else round(float(factor), 4),
        }

    # ------------------------------
    # Total hazard
    # ------------------------------
    def _combine_hazard_factors(self, fire_factor: float, building_factor: float) -> float:
        """Combine fire-grid and building-fire risk into one raw hazard factor.

        """
        ff = max(float(fire_factor), 1.0)
        bf = max(float(building_factor), 1.0)

        if str(self.config.hazard_fusion_mode).lower() == "saturated":
            fire_extra = ff - 1.0
            building_extra = bf - 1.0
            interaction = (
                float(self.config.hazard_interaction_weight)
                * fire_extra
                * building_extra
            )
            total = 1.0 + fire_extra + building_extra + interaction
            return min(float(total), float(self.config.hazard_factor_cap))

        # Multiply the two hazard factors before applying the cap.
        return min(ff * bf, float(self.config.hazard_factor_cap))

    def _functional_block_threshold(self, static: dict[str, Any]) -> float:
        """Road-class adjusted functional-block threshold."""
        hwy = str(static.get("highway", "unclassified"))
        mult = self.config.functional_block_highway_threshold_multiplier.get(hwy, 1.0)
        return float(self.config.functional_block_hazard_factor) * max(float(mult), 1e-6)

    def _apply_functional_block_hysteresis(self, edge_id: str, candidate: bool) -> bool:
        """Convert an instantaneous functional-block candidate into a stable state."""
        on_steps = max(1, int(self.config.functional_block_on_steps))
        off_steps = max(1, int(self.config.functional_block_off_steps))

        prev_state = bool(self._functional_block_state.get(edge_id, False))

        if candidate:
            self._functional_block_on_counter[edge_id] = self._functional_block_on_counter.get(edge_id, 0) + 1
            self._functional_block_off_counter[edge_id] = 0
        else:
            self._functional_block_off_counter[edge_id] = self._functional_block_off_counter.get(edge_id, 0) + 1
            self._functional_block_on_counter[edge_id] = 0

        if prev_state:
            new_state = not (self._functional_block_off_counter.get(edge_id, 0) >= off_steps)
        else:
            new_state = self._functional_block_on_counter.get(edge_id, 0) >= on_steps

        self._functional_block_state[edge_id] = bool(new_state)
        return bool(new_state)

    def _hazard(
        self,
        edge_id: str,
        fire_grid: Any | None,
        burning_buildings: list[dict[str, Any]],
    ) -> dict[str, Any]:
        fire_hz = self._fire_grid_hazard(self.edge_samples[edge_id], fire_grid)
        building_hz = self._building_hazard(edge_id, burning_buildings)

        closed_by_fire_grid = bool(fire_hz["is_closed_by_fire_grid"])
        closed_by_building = bool(building_hz["is_closed_by_building_fire"])
        closed_by_physical_fire = closed_by_fire_grid or closed_by_building

        # Always-open corridor (e.g. a managed contraflow evacuation route): these
        # edges never close for ANY fire reason — physical, functional, or routing —
        # so agents can always traverse them. This deliberately OVERRIDES physical
        # fire closure: the corridor is modeled as actively kept open.
        corridor_always_open = edge_id in self._functional_block_exempt_edges
        if corridor_always_open:
            # No block of ANY kind on a kept-open corridor: also clear the raw
            # fire-grid / building closure flags so the edge reads as fully
            # passable in every downstream view (routing, road-state export, and
            # the block validation, which counts is_closed_by_fire_grid as
            # physical block). Raw hazard magnitude is left intact (near-fire but
            # open), so the edge is passable rather than fast.
            closed_by_physical_fire = False
            fire_hz["is_closed_by_fire_grid"] = False
            building_hz["is_closed_by_building_fire"] = False

        static = self.edge_static[edge_id]
        functional_threshold = self._functional_block_threshold(static)

        functional_candidate = False
        is_functionally_blocked = False

        if closed_by_physical_fire:
            # Direct physical closure. This is category-7-like and is an
            # absolute routing closure.
            raw_factor = self.config.closed_time_s
            routing_factor = self.config.closed_time_s
            is_functionally_blocked = False
            self._functional_block_state[edge_id] = False
            self._functional_block_on_counter[edge_id] = 0
            self._functional_block_off_counter[edge_id] = 0
        else:
            # preserve the raw risk score. Do not overwrite it with
            # closed_time_s just because a functional block is triggered.
            raw_factor = self._combine_hazard_factors(
                safe_float(fire_hz["fire_grid_hazard_factor"], 1.0),
                safe_float(building_hz["building_hazard_factor"], 1.0),
            )
            routing_factor = raw_factor

            if self.config.enable_functional_block:
                nearest_fire_m = fire_hz.get("nearest_fire_m", None)

                # Rule 1: combined raw risk is already very high.
                if raw_factor >= functional_threshold:
                    functional_candidate = True

                # Rule 2: edge is close to active fire and the raw risk is
                # at least moderately high.
                if nearest_fire_m is not None and nearest_fire_m <= self.config.functional_block_nearest_fire_m:
                    if not self.config.functional_block_requires_high_hazard:
                        functional_candidate = True
                    else:
                        min_factor = functional_threshold * self.config.functional_block_min_factor_ratio
                        if raw_factor >= min_factor:
                            functional_candidate = True

                # Always-open corridor: also suppress the functional block
                # (physical closure was already overridden above), so these edges
                # stay fully passable.
                if edge_id in self._functional_block_exempt_edges:
                    functional_candidate = False
                    self._functional_block_state[edge_id] = False
                    self._functional_block_on_counter[edge_id] = 0
                    self._functional_block_off_counter[edge_id] = 0

                is_functionally_blocked = self._apply_functional_block_hysteresis(edge_id, functional_candidate)

            if is_functionally_blocked:
                if self.config.functional_block_as_closed_for_routing:
                    routing_factor = self.config.closed_time_s
                else:
                    routing_factor = max(
                        float(self.config.functional_block_time_factor),
                        float(raw_factor),
                        1.0,
                    )

        # Aggregate closure flag: is_closed_by_fire remains true for both direct
        # physical fire closure and functional fire-risk blockage. New scripts
        # should prefer the split fields below.
        closed_by_any_fire_effect = closed_by_physical_fire or is_functionally_blocked

        if closed_by_physical_fire:
            level = "closed"
            closure_class = 7
            closure_cause = "physical_fire"
        elif is_functionally_blocked:
            level = "functional_blocked"
            closure_class = 6
            closure_cause = "functional_fire_risk"
        elif raw_factor >= 10:
            level = "extreme"
            closure_class = 0
            closure_cause = "passable_extreme_hazard"
        elif raw_factor >= 5:
            level = "high"
            closure_class = 0
            closure_cause = "passable_high_hazard"
        elif raw_factor >= 2:
            level = "medium"
            closure_class = 0
            closure_cause = "passable_medium_hazard"
        elif raw_factor > 1:
            level = "low"
            closure_class = 0
            closure_cause = "passable_low_hazard"
        else:
            level = "normal"
            closure_class = 0
            closure_cause = "passable"

        return {
            **fire_hz,
            **building_hz,

            # Aggregate and split closure fields.
            "is_closed_by_fire": bool(closed_by_any_fire_effect),
            "is_closed_by_physical_fire": bool(closed_by_physical_fire),
            "is_functionally_blocked": bool(is_functionally_blocked),
            "is_closed_by_functional_fire_risk": bool(is_functionally_blocked),

            # semantic diagnostics.
            "closure_class": int(closure_class),
            "closure_cause": closure_cause,
            "functional_block_candidate": bool(functional_candidate),
            "functional_block_exempt": bool(edge_id in self._functional_block_exempt_edges),
            "functional_block_on_counter": int(self._functional_block_on_counter.get(edge_id, 0)),
            "functional_block_off_counter": int(self._functional_block_off_counter.get(edge_id, 0)),
            "functional_block_threshold_effective": round(float(functional_threshold), 4),

            "hazard_level": level,
            "hazard_factor_before_functional_block": (
                round(float(raw_factor), 4)
                if raw_factor < self.config.closed_time_s
                else self.config.closed_time_s
            ),
            "hazard_factor_raw": (
                round(float(raw_factor), 4)
                if raw_factor < self.config.closed_time_s
                else self.config.closed_time_s
            ),
            "hazard_factor_for_routing": (
                round(float(routing_factor), 4)
                if routing_factor < self.config.closed_time_s
                else self.config.closed_time_s
            ),
            # Keep hazard_factor as the raw physical/environmental hazard for
            # diagnostics. Routing uses hazard_factor_for_routing.
            "hazard_factor": (
                round(float(raw_factor), 4)
                if raw_factor < self.config.closed_time_s
                else self.config.closed_time_s
            ),
        }

    # ------------------------------
    # Traffic hazard
    # ------------------------------
    def _agent_weight(self, agent: Any, nav: Any, mode_key: str) -> float:
        """Return effective demand represented by one simulated agent.

        Priority:
        1. agent/navigation-specific weights if provided;
        2. config default representative weights.

        This keeps one-to-one simulations possible while allowing small agent
        samples to represent a realistic evacuation demand.
        """
        if mode_key == "drive":
            candidates = (
                "vehicle_weight",
                "car_weight",
                "demand_weight",
                "population_weight",
                "weight",
            )
            default = self.config.agent_vehicle_weight
        else:
            candidates = (
                "pedestrian_weight",
                "walk_weight",
                "demand_weight",
                "population_weight",
                "weight",
            )
            default = self.config.agent_pedestrian_weight

        for name in candidates:
            val = obj_get(nav, name, None)
            if val is None:
                val = obj_get(agent, name, None)
            if val is not None:
                return max(0.0, safe_float(val, default))
        return max(0.0, float(default))

    def _count_agents(self, agents: Iterable[Any]) -> dict[str, dict[str, float]]:
        counts: dict[str, dict[str, float]] = {}
        for a in agents:
            nav = obj_get(a, "navigation_state", None)
            if not nav:
                continue
            edge_id = obj_get(nav, "current_edge_id", None)
            if not edge_id or edge_id not in self.edge_static:
                continue
            mode = str(obj_get(nav, "travel_mode", obj_get(a, "travel_mode", "drive"))).lower()
            key = "walk" if mode in {"walk", "foot", "pedestrian"} else "drive"
            rec = counts.setdefault(edge_id, {
                "drive": 0.0,
                "walk": 0.0,
                "drive_agents": 0,
                "walk_agents": 0,
            })
            rec[key] += self._agent_weight(a, nav, key)
            rec[f"{key}_agents"] += 1
        return counts

    def _traffic(self, s: dict[str, Any], c: dict[str, float]) -> dict[str, Any]:
        veh = float(c.get("drive", 0.0))
        ped = float(c.get("walk", 0.0))
        veh_agents = int(c.get("drive_agents", 0))
        ped_agents = int(c.get("walk_agents", 0))
        cap = self._capacity(s)

        x = veh / max(cap, 1)
        drive_fac = min(
            1.0 + self.config.bpr_alpha * (x ** self.config.bpr_beta),
            self.config.max_drive_congestion_factor,
        )

        walk_fac = 1.0
        for th, fac in self.config.pedestrian_thresholds:
            if ped <= th:
                walk_fac = fac
                break

        if veh >= self.config.mixed_vehicle_threshold and ped >= self.config.mixed_ped_threshold:
            drive_fac *= self.config.mixed_traffic_factor
            walk_fac *= self.config.mixed_traffic_factor

        drive_fac = min(drive_fac, self.config.max_drive_congestion_factor)

        return {
            "vehicle_agent_count": veh_agents,
            "pedestrian_agent_count": ped_agents,
            "vehicle_count": round(float(veh), 4),
            "pedestrian_count": round(float(ped), 4),
            "vehicle_capacity_count": cap,
            "vehicle_vc_ratio": round(float(x), 4),
            "pedestrian_pc_ratio": round(float(ped / max(cap, 1)), 4),
            "congestion_factor_drive": round(float(drive_fac), 4),
            "congestion_factor_walk": round(float(walk_fac), 4),
            "downstream_queue_factor_drive": 1.0,
        }

    def _apply_downstream_queue_spillback(self, records: dict[str, dict[str, Any]]) -> None:
        """Propagate downstream bottleneck pressure to upstream edges.

        Separate spillback signals:
          - physical fire closure: strongest signal;
          - functional block: weaker signal unless configured otherwise;
          - routing closure: intermediate signal;
          - pure traffic congestion: V/C-based signal.
        """
        cfg = self.config
        if cfg.downstream_spillback_depth <= 0:
            return

        # Initialize diagnostic factors.
        for rec in records.values():
            rec["downstream_queue_factor_drive"] = 1.0
            rec["spillback_signal"] = 0.0

        congested_edges: list[tuple[Any, float]] = []

        for u, v, key, data in self.graph.edges(keys=True, data=True):
            eid = data.get("edge_id", make_edge_id(u, v, key))
            rec = records.get(eid)
            if rec is None:
                continue

            if rec.get("is_closed_by_physical_fire", False):
                signal = float(cfg.closed_edge_spillback_signal)
            elif rec.get("is_functionally_blocked", False):
                signal = float(cfg.closed_edge_spillback_signal) * float(cfg.functional_spillback_signal_ratio)
            elif rec.get("is_closed", False):
                signal = float(cfg.closed_edge_spillback_signal) * float(cfg.routing_closed_spillback_signal_ratio)
            else:
                vc = safe_float(rec.get("vehicle_vc_ratio"), 0.0)
                signal = max(0.0, vc - cfg.downstream_spillback_threshold)

            rec["spillback_signal"] = round(float(signal), 4)

            if signal > 0:
                congested_edges.append((u, signal))

        for start_node, signal in congested_edges:
            frontier = [start_node]
            visited_edges: set[str] = set()

            for depth in range(1, cfg.downstream_spillback_depth + 1):
                if not frontier:
                    break

                decay = cfg.downstream_spillback_decay ** (depth - 1)
                factor = 1.0 + cfg.downstream_spillback_strength * signal * decay
                factor = min(float(factor), float(cfg.max_downstream_spillback_factor))

                next_frontier = []
                for node in frontier:
                    for pu, pv, pk, pdata in self.graph.in_edges(node, keys=True, data=True):
                        peid = pdata.get("edge_id", make_edge_id(pu, pv, pk))
                        if peid in visited_edges or peid not in records:
                            continue
                        visited_edges.add(peid)

                        old = safe_float(records[peid].get("downstream_queue_factor_drive"), 1.0)
                        records[peid]["downstream_queue_factor_drive"] = round(max(old, factor), 4)
                        next_frontier.append(pu)

                frontier = next_frontier

        for rec in records.values():
            qf = safe_float(rec.get("downstream_queue_factor_drive"), 1.0)
            if qf > 1.0:
                rec["congestion_factor_drive"] = round(
                    min(
                        safe_float(rec.get("congestion_factor_drive"), 1.0) * qf,
                        self.config.max_drive_congestion_factor,
                    ),
                    4,
                )

    def _dynamic(self, s: dict[str, Any], hz: dict[str, Any], tr: dict[str, Any]) -> dict[str, Any]:
        physical_closed = bool(hz.get("is_closed_by_physical_fire", False))
        functional_blocked = bool(hz.get("is_functionally_blocked", False))

        # Physical closure is an absolute closure. Functional blockage can be
        # either an absolute closure or a high-cost passable state, depending on
        # the routing configuration.
        if physical_closed:
            closed = True
            dt_drive = dt_walk = self.config.closed_time_s
            routing_factor_used = self.config.closed_time_s
        elif functional_blocked and self.config.functional_block_as_closed_for_routing:
            closed = True
            dt_drive = dt_walk = self.config.closed_time_s
            routing_factor_used = self.config.closed_time_s
        else:
            closed = False
            routing_factor_used = max(float(hz.get("hazard_factor_for_routing", hz.get("hazard_factor", 1.0))), 1.0)
            dt_drive = s["drive_base_time_s"] * routing_factor_used * tr["congestion_factor_drive"]
            dt_walk = s["walk_base_time_s"] * routing_factor_used * tr["congestion_factor_walk"]

        drive_speed = 0.0 if dt_drive >= self.config.closed_time_s else s["length_m"] / max(dt_drive, 1e-9) * 3.6
        walk_speed = 0.0 if dt_walk >= self.config.closed_time_s else s["length_m"] / max(dt_walk, 1e-9) * 3.6

        return {
            "is_closed": closed,
            "routing_factor_used": (
                round(float(routing_factor_used), 4)
                if routing_factor_used < self.config.closed_time_s
                else self.config.closed_time_s
            ),
            "drive_dynamic_time_s": round(float(dt_drive), 4),
            "walk_dynamic_time_s": round(float(dt_walk), 4),
            "drive_speed_kph_effective": round(float(drive_speed), 4),
            "walk_speed_kph_effective": round(float(walk_speed), 4),
        }

    # ------------------------------
    # Graph update and utility
    # ------------------------------
    def _write_to_graph(self) -> None:
        for u, v, key, data in self.graph.edges(keys=True, data=True):
            edge_id = data.get("edge_id", make_edge_id(u, v, key))
            st = self.current_state[edge_id]

            data["is_closed"] = st["is_closed"]
            data["is_closed_by_fire"] = st["is_closed_by_fire"]
            data["is_closed_by_fire_grid"] = st["is_closed_by_fire_grid"]
            data["is_closed_by_building_fire"] = st["is_closed_by_building_fire"]
            data["is_closed_by_physical_fire"] = st.get("is_closed_by_physical_fire", False)
            data["is_functionally_blocked"] = st.get("is_functionally_blocked", False)
            data["is_closed_by_functional_fire_risk"] = st.get("is_closed_by_functional_fire_risk", False)
            data["closure_class"] = st.get("closure_class", 0)
            data["closure_cause"] = st.get("closure_cause", "passable")

            data["drive_dynamic_time"] = st["drive_dynamic_time_s"]
            data["walk_dynamic_time"] = st["walk_dynamic_time_s"]

            data["hazard_factor"] = st["hazard_factor"]
            data["hazard_factor_raw"] = st.get("hazard_factor_raw", st["hazard_factor"])
            data["hazard_factor_for_routing"] = st.get("hazard_factor_for_routing", st["hazard_factor"])
            data["hazard_factor_before_functional_block"] = st.get("hazard_factor_before_functional_block", st["hazard_factor"])
            data["hazard_level"] = st["hazard_level"]
            data["fire_grid_hazard_factor"] = st["fire_grid_hazard_factor"]
            data["building_hazard_factor"] = st["building_hazard_factor"]

            data["vehicle_count"] = st["vehicle_count"]
            data["pedestrian_count"] = st["pedestrian_count"]
            data["vehicle_agent_count"] = st.get("vehicle_agent_count", 0)
            data["pedestrian_agent_count"] = st.get("pedestrian_agent_count", 0)
            data["vehicle_vc_ratio"] = st.get("vehicle_vc_ratio", 0.0)
            data["downstream_queue_factor_drive"] = st.get("downstream_queue_factor_drive", 1.0)
            data["spillback_signal"] = st.get("spillback_signal", 0.0)
            data["routing_factor_used"] = st.get("routing_factor_used", st.get("hazard_factor_for_routing", 1.0))

    def nearest_node(self, lat: float, lon: float) -> Any:
        best = None
        best_d = None
        for n, d in self.graph.nodes(data=True):
            nd = approx_dist_m(lat, lon, safe_float(d.get("y")), safe_float(d.get("x")))
            if best_d is None or nd < best_d:
                best, best_d = n, nd
        return best

    def best_edge_between(self, u: Any, v: Any, weight: str) -> tuple[str, dict[str, Any]]:
        bundle = self.graph.get_edge_data(u, v)
        if not bundle:
            raise RuntimeError(f"no edge between {u} and {v}")

        best_key, best_data, best_w = None, None, None

        for k, d in bundle.items():
            w = safe_float(d.get(weight), self.config.closed_time_s)
            if best_w is None or w < best_w:
                best_key, best_data, best_w = str(k), d, w

        if best_data is None:
            raise RuntimeError(f"no valid edge between {u} and {v}")

        return best_key, best_data

    def save_current_state(self, path: str | os.PathLike[str]) -> None:
        self._save(list(self.current_state.values()), path)

    def save_history(self, path: str | os.PathLike[str]) -> None:
        self._save(self.history, path)

    def export_static_edges_geojson(self, path: str | os.PathLike[str]) -> None:
        features = []
        for eid, s in self.edge_static.items():
            geom = self.edge_geometries[eid]
            features.append({
                "type": "Feature",
                "properties": s,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[float(x), float(y)] for x, y in geom.coords],
                },
            })
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(
            json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _save(self, rows: list[dict[str, Any]], path: str | os.PathLike[str]) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        if path.suffix.lower() == ".json":
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            return

        fields = sorted({k for r in rows for k in r.keys()}) if rows else []
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)


# =====================================================================
# Dynamic routing engine
# =====================================================================

class DynamicEvacuationEngine:
    EXIT_TYPES = {"exit", "safe_exit", "evac_exit"}
    SAFE_TYPES = {"exit", "safe_exit", "evac_exit", "shelter", "assembly_point", "poi"}

    def __init__(
        self,
        graph_path: str | os.PathLike[str] | None = None,
        poi_manager: Any | None = None,
        road_state_manager: DynamicRoadStateManager | None = None,
        lat_range: tuple[float, float] | None = None,
        lon_range: tuple[float, float] | None = None,
        config: DynamicRoadConfig | None = None,
        allow_unresolved_fallback_to_nearest_exit: bool = False,
    ):
        self.poi_manager = poi_manager
        self.allow_unresolved_fallback_to_nearest_exit = allow_unresolved_fallback_to_nearest_exit
        self.config = config or DynamicRoadConfig()

        if road_state_manager is not None:
            self.road_state_manager = road_state_manager
            self.graph = road_state_manager.graph
        else:
            if graph_path is None:
                raise ValueError("graph_path or road_state_manager is required")

            G = nx.read_graphml(graph_path)
            if not isinstance(G, nx.MultiDiGraph):
                G = nx.MultiDiGraph(G)

            if lat_range is None or lon_range is None:
                lat_range, lon_range = self.infer_graph_range(G)

            self.road_state_manager = DynamicRoadStateManager(G, lat_range, lon_range, self.config)
            self.graph = G

    @staticmethod
    def infer_graph_range(
        G: nx.MultiDiGraph,
        buffer: float = 0.01,
    ) -> tuple[tuple[float, float], tuple[float, float]]:
        lats = [safe_float(d.get("y")) for _, d in G.nodes(data=True)]
        lons = [safe_float(d.get("x")) for _, d in G.nodes(data=True)]
        return (min(lats) - buffer, max(lats) + buffer), (min(lons) - buffer, max(lons) + buffer)

    def update_road_state(
        self,
        current_frame: Any | None,
        agents: Iterable[Any] | None = None,
        current_time: datetime | str | None = None,
        step_count: int | None = None,
    ):
        return self.road_state_manager.update(current_frame, agents, current_time, step_count)

    # ------------------------------
    # Destination resolution
    # ------------------------------
    def _iter_pois(self):
        data = getattr(self.poi_manager, "poi_data", None)
        if not isinstance(data, dict):
            return
        for name, rec in data.items():
            if not isinstance(rec, dict):
                continue
            lat = rec.get("lat")
            lon = rec.get("lon", rec.get("lng"))
            if lat is None or lon is None:
                continue
            yield DestinationSpec(
                str(name),
                float(lat),
                float(lon),
                str(rec.get("type", "poi")),
                "poi_scan",
                rec,
            )

    def resolve_destination(
        self,
        dest_name: str | None,
        current_location: dict[str, float] | None = None,
        allow_nearest_exit_fallback: bool | None = None,
    ) -> DestinationSpec | None:
        if self.poi_manager is None:
            return None

        if dest_name:
            target = norm_dest_name(dest_name)
            fuzzy = []
            for p in self._iter_pois():
                pn = norm_dest_name(p.name)
                if pn == target:
                    p.resolved_by = "exact_name_match"
                    return p
                if target in pn or pn in target:
                    fuzzy.append(p)

            if fuzzy:
                fuzzy.sort(key=lambda p: abs(len(norm_dest_name(p.name)) - len(target)))
                fuzzy[0].resolved_by = "fuzzy_name_match"
                return fuzzy[0]

        allow = self.allow_unresolved_fallback_to_nearest_exit if allow_nearest_exit_fallback is None else allow_nearest_exit_fallback
        if allow and current_location is not None:
            return self._nearest_exit(current_location)

        return None

    def _nearest_exit(self, loc: dict[str, float]) -> DestinationSpec | None:
        best = None
        best_d = None
        for p in self._iter_pois():
            if p.poi_type.lower() not in self.EXIT_TYPES:
                continue
            d = approx_dist_m(
                float(loc["lat"]),
                float(loc.get("lon", loc.get("lng"))),
                p.lat,
                p.lon,
            )
            if best_d is None or d < best_d:
                best, best_d = p, d
        if best:
            best.resolved_by = f"nearest_exit_{best_d:.1f}m"
        return best

    # ------------------------------
    # Route planning
    # ------------------------------
    def plan_route_by_name(
        self,
        current_location: dict[str, float],
        dest_name: str | None,
        interval_min: int = 3,
        travel_mode: str = "drive",
        allow_nearest_exit_fallback: bool | None = None,
        current_edge_id: str | None = None,
    ) -> EvacuationRouteSchema:
        dest = self.resolve_destination(dest_name, current_location, allow_nearest_exit_fallback)
        if dest is None:
            return EvacuationRouteSchema(
                "unresolved_destination",
                [],
                message=f"Unable to resolve destination: {dest_name}",
                meta={"dest_name": dest_name, "current_location": current_location},
            )
        return self.plan_route(current_location, dest, interval_min, travel_mode, current_edge_id)

    def plan_route(
        self,
        current_location: dict[str, float],
        destination: DestinationSpec,
        interval_min: int = 3,
        travel_mode: str = "drive",
        current_edge_id: str | None = None,
    ) -> EvacuationRouteSchema:
        mode = "walk" if str(travel_mode).lower() in {"walk", "foot", "pedestrian"} else "drive"
        weight = "walk_dynamic_time" if mode == "walk" else "drive_dynamic_time"

        try:
            origin_node = self.road_state_manager.nearest_node(
                float(current_location["lat"]),
                float(current_location.get("lon", current_location.get("lng"))),
            )
            dest_node = self.road_state_manager.nearest_node(destination.lat, destination.lon)

            nodes = nx.shortest_path(self.graph, origin_node, dest_node, weight=weight)
            edges = self._nodes_to_edges(nodes, weight, mode)

            if not edges:
                return EvacuationRouteSchema(
                    "already_at_destination",
                    [],
                    0.0,
                    0.0,
                    "origin and destination map to same node",
                    self._dest_payload(destination),
                )

            total_t = sum(e["travel_time_s"] for e in edges)
            total_d = sum(e["length_m"] for e in edges)

            if total_t >= self.config.closed_time_s:
                # Try escape: if agent is on a blocked edge, route to the nearest
                # endpoint first, then re-plan from there to the destination.
                escaped = self._try_escape_blocked_edge(
                    current_location, current_edge_id, destination,
                    interval_min, mode, weight,
                )
                if escaped is not None:
                    return escaped

                return EvacuationRouteSchema(
                    "no_feasible_route",
                    [],
                    message="route contains closed edges",
                    destination=self._dest_payload(destination),
                    meta={"weight": weight},
                )

            route = self._sample_edges(edges, interval_min, mode)

            for e in edges:
                e.pop("_geometry", None)

            return EvacuationRouteSchema(
                "success",
                route,
                round(total_d, 1),
                round(total_t / 60, 2),
                "dynamic edge-level route",
                self._dest_payload(destination),
                {
                    "routing": "dynamic_graph",
                    "travel_mode": mode,
                    "weight": weight,
                    "origin_node": str(origin_node),
                    "dest_node": str(dest_node),
                    "route_edges": edges,
                    "num_edges": len(edges),
                },
            )

        except nx.NetworkXNoPath:
            return EvacuationRouteSchema(
                "no_path",
                [],
                message="No path under current graph topology",
                destination=self._dest_payload(destination),
                meta={"weight": weight},
            )
        except Exception as exc:
            return EvacuationRouteSchema(
                "routing_error",
                [],
                message=f"Dynamic routing failed: {exc}",
                destination=self._dest_payload(destination),
                meta={"error": repr(exc), "weight": weight},
            )

    def _try_escape_blocked_edge(
        self,
        current_location: dict[str, float],
        current_edge_id: str | None,
        destination: DestinationSpec,
        interval_min: int,
        mode: str,
        weight: str,
    ) -> EvacuationRouteSchema | None:
        """If the agent is stuck on a blocked edge, generate an escape trajectory
        to the nearest endpoint, then a normal route from there to the exit."""
        rsm = self.road_state_manager
        if not current_edge_id or current_edge_id not in rsm.edge_static:
            return None

        static = rsm.edge_static[current_edge_id]
        u = int(static["u"])
        v = int(static["v"])

        # Determine which endpoint is closer to the agent
        u_lat = safe_float(self.graph.nodes[u].get("y"))
        u_lon = safe_float(self.graph.nodes[u].get("x"))
        v_lat = safe_float(self.graph.nodes[v].get("y"))
        v_lon = safe_float(self.graph.nodes[v].get("x"))

        agent_lat = float(current_location["lat"])
        agent_lon = float(current_location.get("lon", current_location.get("lng")))

        def _dist_km(lat1, lon1, lat2, lon2):
            return ((lat1 - lat2) ** 2 + (lon1 - lon2) ** 2) ** 0.5 * 111.0

        dist_u = _dist_km(agent_lat, agent_lon, u_lat, u_lon)
        dist_v = _dist_km(agent_lat, agent_lon, v_lat, v_lon)
        nearest_node = u if dist_u <= dist_v else v
        nearest_lat = u_lat if dist_u <= dist_v else v_lat
        nearest_lon = u_lon if dist_u <= dist_v else v_lon

        # Build escape waypoints: from agent position to nearest endpoint
        samples = rsm.edge_samples.get(current_edge_id) or []
        if samples:
            # Find the subset of samples from agent position to nearest endpoint
            escape_waypoints = self._escape_waypoints(
                agent_lat, agent_lon, nearest_node, samples, u, v, nearest_node
            )
        else:
            escape_waypoints = [
                {"lat": agent_lat, "lon": agent_lon, "lng": agent_lon},
                {"lat": nearest_lat, "lon": nearest_lon, "lng": nearest_lon},
            ]

        # Now route from the escape endpoint to the destination
        try:
            dest_node = self.road_state_manager.nearest_node(destination.lat, destination.lon)
            nodes = nx.shortest_path(self.graph, nearest_node, dest_node, weight=weight)
            edges = self._nodes_to_edges(nodes, weight, mode)

            total_t = sum(e["travel_time_s"] for e in edges)
            total_d = sum(e["length_m"] for e in edges)

            if total_t >= self.config.closed_time_s:
                return None  # even after escape, no feasible route

            # Sample edges for the onward route
            onward = self._sample_edges(edges, interval_min, mode)
            for e in edges:
                e.pop("_geometry", None)

            # Combine escape + onward into one trajectory
            route = escape_waypoints + onward

            # Estimate escape distance
            escape_d = sum(
                _dist_km(
                    escape_waypoints[i]["lat"], escape_waypoints[i]["lon"],
                    escape_waypoints[i + 1]["lat"], escape_waypoints[i + 1]["lon"],
                )
                for i in range(len(escape_waypoints) - 1)
            ) * 1000 if len(escape_waypoints) > 1 else 100.0

            return EvacuationRouteSchema(
                "success",
                route,
                round(total_d + escape_d, 1),
                round(total_t / 60, 2),
                "escaped blocked edge via nearest intersection",
                self._dest_payload(destination),
                {
                    "routing": "dynamic_graph",
                    "travel_mode": mode,
                    "weight": weight,
                    "origin_node": str(nearest_node),
                    "dest_node": str(dest_node),
                    "route_edges": edges,
                    "num_edges": len(edges),
                    "escaped_from_edge": current_edge_id,
                },
            )
        except nx.NetworkXNoPath:
            return None
        except Exception:
            return None

    def _escape_waypoints(
        self,
        agent_lat: float, agent_lon: float,
        nearest_node: int,
        samples: list[tuple[float, float]],
        u: int, v: int, target_node: int,
    ) -> list[dict[str, float]]:
        """Return waypoints from agent position to nearest endpoint along the edge."""
        # Find which end of the samples list is closer to the target node
        # samples are ordered from u to v
        target_is_v = (target_node == v)
        waypoints = []

        # Always start from agent position
        waypoints.append({"lat": agent_lat, "lon": agent_lon, "lng": agent_lon})

        # Find agent's closest sample
        best_i = 0
        best_d = float("inf")
        for i, (slat, slon) in enumerate(samples):
            d = (agent_lat - slat) ** 2 + (agent_lon - slon) ** 2
            if d < best_d:
                best_d = d
                best_i = i

        # Take samples from agent's position toward the target endpoint
        if target_is_v:
            sample_subset = samples[best_i:]  # toward v (end of list)
        else:
            sample_subset = list(reversed(samples[:best_i + 1]))  # toward u (start of list)

        for slat, slon in sample_subset:
            waypoints.append({"lat": slat, "lon": slon, "lng": slon})

        return waypoints

    def estimate_eta_to_destination(
        self,
        current_location: dict[str, float],
        dest_name: str | None = None,
        travel_mode: str = "drive",
    ) -> dict[str, Any]:
        dest = self.resolve_destination(dest_name, current_location)
        if dest is None:
            return {
                "status": "unresolved_destination",
                "dest_name": dest_name,
                "eta_minutes": None,
                "distance_m": None,
                "num_edges": 0,
                "travel_mode": travel_mode,
                "message": f"Unable to resolve destination: {dest_name}",
            }

        mode = "walk" if str(travel_mode).lower() in {"walk", "foot", "pedestrian"} else "drive"
        weight = "walk_dynamic_time" if mode == "walk" else "drive_dynamic_time"

        try:
            origin_node = self.road_state_manager.nearest_node(
                float(current_location["lat"]),
                float(current_location.get("lon", current_location.get("lng"))),
            )
            dest_node = self.road_state_manager.nearest_node(dest.lat, dest.lon)
            nodes = nx.shortest_path(self.graph, origin_node, dest_node, weight=weight)
            edges = self._nodes_to_edges(nodes, weight, mode)

            total_t = sum(e["travel_time_s"] for e in edges)
            total_d = sum(e["length_m"] for e in edges)

            if total_t >= self.config.closed_time_s:
                return {
                    "status": "no_feasible_route",
                    "dest_name": dest.name,
                    "eta_minutes": None,
                    "distance_m": round(total_d, 1),
                    "num_edges": len(edges),
                    "travel_mode": mode,
                    "weight": weight,
                    "message": "Route contains closed or near-closed edges.",
                }

            return {
                "status": "success",
                "dest_name": dest.name,
                "destination": self._dest_payload(dest),
                "eta_minutes": round(total_t / 60, 2),
                "distance_m": round(total_d, 1),
                "num_edges": len(edges),
                "travel_mode": mode,
                "weight": weight,
                "message": "ETA estimated from current dynamic road state.",
            }

        except nx.NetworkXNoPath:
            return {
                "status": "no_path",
                "dest_name": dest.name,
                "eta_minutes": None,
                "distance_m": None,
                "num_edges": 0,
                "travel_mode": mode,
                "weight": weight,
                "message": "No path under current graph topology.",
            }
        except Exception as exc:
            return {
                "status": "error",
                "dest_name": dest.name,
                "eta_minutes": None,
                "distance_m": None,
                "num_edges": 0,
                "travel_mode": mode,
                "weight": weight,
                "message": str(exc),
            }

    def rank_destinations_by_eta(
        self,
        current_location: dict[str, float],
        dest_names: list[str] | None = None,
        travel_mode: str = "drive",
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        if dest_names is None:
            candidates = self.get_safe_destination_candidates(current_location)
            dest_names = [c["name"] for c in candidates]

        results = [
            self.estimate_eta_to_destination(current_location, name, travel_mode)
            for name in dest_names
        ]

        def sort_key(x: dict[str, Any]):
            if x.get("status") != "success" or x.get("eta_minutes") is None:
                return (1, float("inf"))
            return (0, float(x["eta_minutes"]))

        results.sort(key=sort_key)
        return results[:top_k] if top_k is not None else results

    # ------------------------------
    # Route internals
    # ------------------------------
    def _nodes_to_edges(self, nodes: list[Any], weight: str, mode: str) -> list[dict[str, Any]]:
        out = []
        ct = 0.0
        cd = 0.0

        for u, v in zip(nodes[:-1], nodes[1:]):
            key, data = self.road_state_manager.best_edge_between(u, v, weight)
            eid = data["edge_id"]
            geom = self.road_state_manager.edge_geometries[eid]
            length = safe_float(data.get("length_m", data.get("length")), 0.0)
            tt = safe_float(data.get(weight), self.config.closed_time_s)

            out.append({
                "edge_id": eid,
                "u": str(u),
                "v": str(v),
                "key": str(key),
                "road_name": data.get("road_name") or norm_name(data.get("name")),
                "highway": data.get("highway_norm") or norm_highway(data.get("highway")),
                "length_m": length,
                "travel_time_s": tt,
                "start_cum_time_s": ct,
                "end_cum_time_s": ct + tt,
                "start_cum_distance_m": cd,
                "end_cum_distance_m": cd + length,
                "travel_mode": mode,
                "_geometry": geom,
            })
            ct += tt
            cd += length

        return out

    def _sample_edges(self, edges: list[dict[str, Any]], interval_min: int, mode: str) -> list[dict[str, Any]]:
        total_t = edges[-1]["end_cum_time_s"]
        dt = max(interval_min * 60.0, 1.0)

        times = [0.0]
        t = dt
        while t < total_t:
            times.append(t)
            t += dt
        times.append(total_t)

        res = []
        idx = 0

        for t in times:
            while idx < len(edges) - 1 and t > edges[idx]["end_cum_time_s"]:
                idx += 1

            e = edges[idx]
            frac = (t - e["start_cum_time_s"]) / max(e["travel_time_s"], 1e-9)
            lat, lon = interpolate_line_latlon(e["_geometry"], frac)

            res.append({
                "time_min": round(t / 60, 3),
                "cum_time_s": round(t, 3),
                "cum_distance_m": round(e["start_cum_distance_m"] + frac * e["length_m"], 3),
                "lat": lat,
                "lon": lon,
                "lng": lon,
                "edge_id": e["edge_id"],
                "u": e["u"],
                "v": e["v"],
                "key": e["key"],
                "road_name": e.get("road_name"),
                "highway": e.get("highway"),
                "travel_mode": mode,
            })

        return res

    def _dest_payload(self, d: DestinationSpec) -> dict[str, Any]:
        return {
            "name": d.name,
            "lat": d.lat,
            "lon": d.lon,
            "type": d.poi_type,
            "resolved_by": d.resolved_by,
        }

    def get_safe_destination_candidates(self, current_location: dict[str, float]) -> list[dict[str, Any]]:
        out = []
        for p in self._iter_pois():
            if p.poi_type.lower() not in self.SAFE_TYPES:
                continue
            d = approx_dist_m(
                float(current_location["lat"]),
                float(current_location.get("lon", current_location.get("lng"))),
                p.lat,
                p.lon,
            )
            out.append({
                "name": p.name,
                "lat": p.lat,
                "lon": p.lon,
                "type": p.poi_type,
                "distance_km": round(d / 1000, 3),
            })
        return sorted(out, key=lambda r: r["distance_km"])


EvacuationEngine = DynamicEvacuationEngine


class SimplePOIManager:
    def __init__(self, poi_data: dict[str, dict[str, Any]]):
        self.poi_data = poi_data


class SimpleFrame:
    def __init__(self, fire_grid=None, building_fire=None):
        self.fire_grid = fire_grid
        self.building_fire = building_fire
