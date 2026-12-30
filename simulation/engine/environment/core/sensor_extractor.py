from __future__ import annotations

from typing import Any, Iterable
import math

import numpy as np


class FireSensorExtractor:
    """
    基于：
    - current_frame.fire_grid
    - prev_frame.fire_grid
    - current_frame.building_fire
    - current_frame.first_arrival_step_grid
    - agent_location

    提取围绕 agent 的火场指标。

    方向字段说明：
    - active_fire_bearing:
        当前时刻，相对 agent，活动火线主要位于哪个方向
    - arrival_direction:
        火最初是从哪个方向传播到 agent 所在位置附近的
    - dominant_direction:
        为兼容旧代码，等同于 active_fire_bearing
    """

    def __init__(
        self,
        lat_range: tuple[float, float],
        lon_range: tuple[float, float],
        local_radius_cells: int = 3,
        direction_search_radius_km: float = 6.0,
        nearby_building_search_radius_km: float = 0.5,
        approach_threshold_km: float = 0.15,
        arrival_search_radius_cells: int = 20,
        # Maximum distance at which an agent can directly perceive fire
        # (smoke, flames, smell). Beyond this, fire is "not visible" and
        # agents must rely on official broadcasts / word-of-mouth.
        max_fire_perception_km: float = 5.0,
        geometry=None,
    ):
        self.geometry = geometry
        self.lat_range = lat_range
        self.lon_range = lon_range
        self.local_radius_cells = int(local_radius_cells)
        self.direction_search_radius_km = float(direction_search_radius_km)
        self.nearby_building_search_radius_km = float(nearby_building_search_radius_km)
        self.approach_threshold_km = float(approach_threshold_km)
        self.arrival_search_radius_cells = int(arrival_search_radius_cells)
        self.max_fire_perception_km = float(max_fire_perception_km)

    # =========================================================
    # 基础几何
    # =========================================================
    def _coord_to_index(
        self,
        lat: float,
        lon: float,
        grid_shape: tuple[int, int],
    ) -> tuple[int, int]:
        if self.geometry is not None:
            return self.geometry.index(lat, lon, grid_shape, clip=True)
        rows, cols = grid_shape
        r = int((lat - self.lat_range[0]) / (self.lat_range[1] - self.lat_range[0]) * (rows - 1))
        c = int((lon - self.lon_range[0]) / (self.lon_range[1] - self.lon_range[0]) * (cols - 1))
        return (
            int(np.clip(r, 0, rows - 1)),
            int(np.clip(c, 0, cols - 1)),
        )

    def _index_to_coord(
        self,
        r: int,
        c: int,
        grid_shape: tuple[int, int],
    ) -> tuple[float, float]:
        if self.geometry is not None:
            lat, lon = self.geometry.coordinates(r, c, grid_shape)
            return float(lat), float(lon)
        rows, cols = grid_shape
        lat = self.lat_range[0] + (r / max(1, rows - 1)) * (self.lat_range[1] - self.lat_range[0])
        lon = self.lon_range[0] + (c / max(1, cols - 1)) * (self.lon_range[1] - self.lon_range[0])
        return lat, lon

    def _distance_km(
        self,
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
    ) -> float:
        # 简化近似：1° ≈ 111 km
        return math.sqrt((lat1 - lat2) ** 2 + (lon1 - lon2) ** 2) * 111.0

    def _angle_to_8dir(self, angle_deg: float) -> str:
        """
        atan2(dy, dx):
        0° = E, 90° = N, 180°/-180° = W, -90° = S
        """
        bins = [
            ("E",  -22.5,   22.5),
            ("NE",  22.5,   67.5),
            ("N",   67.5,  112.5),
            ("NW", 112.5,  157.5),
            ("W",  157.5,  180.0),
            ("W", -180.0, -157.5),
            ("SW",-157.5, -112.5),
            ("S", -112.5,  -67.5),
            ("SE", -67.5,  -22.5),
        ]
        for name, lo, hi in bins:
            if lo <= angle_deg < hi:
                return name
        return "NONE"

    def _opposite_direction(self, d: str) -> str:
        mapping = {
            "N": "S",
            "NE": "SW",
            "E": "W",
            "SE": "NW",
            "S": "N",
            "SW": "NE",
            "W": "E",
            "NW": "SE",
            "HERE": "HERE",
            "NONE": "NONE",
        }
        return mapping.get(d, "NONE")

    # =========================================================
    # 网格查询
    # =========================================================
    def _get_cells_by_state(
        self,
        grid: np.ndarray,
        states: Iterable[int] = (1,),
    ) -> np.ndarray:
        return np.argwhere(np.isin(grid, list(states)))

    def _min_distance_to_cells(
        self,
        grid: np.ndarray,
        agent_location: dict[str, float],
        states: Iterable[int] = (1,),
    ) -> float:
        cells = self._get_cells_by_state(grid, states=states)
        if len(cells) == 0:
            return 999.0

        rows, cols = grid.shape
        cell_lats = self.lat_range[0] + (cells[:, 0] / max(1, rows - 1)) * (self.lat_range[1] - self.lat_range[0])
        cell_lons = self.lon_range[0] + (cells[:, 1] / max(1, cols - 1)) * (self.lon_range[1] - self.lon_range[0])
        if self.geometry is not None:
            cell_lats, cell_lons = self.geometry.coordinates(cells[:, 0], cells[:, 1], grid.shape)

        agent_lat = float(agent_location["lat"])
        agent_lon = float(agent_location["lon"])

        distances = np.sqrt((cell_lats - agent_lat) ** 2 + (cell_lons - agent_lon) ** 2) * 111.0
        return float(np.min(distances))

    def _local_fire_statistics(
        self,
        grid: np.ndarray,
        agent_location: dict[str, float],
        radius_cells: int | None = None,
    ) -> dict[str, Any]:
        radius_cells = self.local_radius_cells if radius_cells is None else int(radius_cells)
        if self.geometry is not None and not self.geometry.contains(agent_location["lat"], agent_location["lon"]):
            return {"window_shape": (0, 0), "agent_grid_index": {"row": None, "col": None},
                    "cell_state_at_agent": 0, "burning_count": 0, "burned_count": 0,
                    "safe_count": 0, "burning_density": 0.0, "burned_density": 0.0,
                    "adjacent_fire": False, "outside_fire_grid": True}
        r, c = self._coord_to_index(
            float(agent_location["lat"]),
            float(agent_location["lon"]),
            grid.shape,
        )

        r0 = max(0, r - radius_cells)
        r1 = min(grid.shape[0], r + radius_cells + 1)
        c0 = max(0, c - radius_cells)
        c1 = min(grid.shape[1], c + radius_cells + 1)

        local = grid[r0:r1, c0:c1]
        total = int(local.size) if local.size > 0 else 1

        burning_count = int(np.sum(local == 1))
        burned_count = int(np.sum(local == 2))
        safe_count = int(np.sum(local == 0))

        return {
            "window_shape": local.shape,
            "agent_grid_index": {"row": r, "col": c},
            "cell_state_at_agent": int(grid[r, c]),
            "burning_count": burning_count,
            "burned_count": burned_count,
            "safe_count": safe_count,
            "burning_density": round(float(burning_count / total), 3),
            "burned_density": round(float(burned_count / total), 3),
            "adjacent_fire": bool(np.any(local == 1)),
        }

    def _active_fire_bearing(
        self,
        grid: np.ndarray,
        agent_location: dict[str, float],
        search_radius_km: float | None = None,
        states: tuple[int, ...] = (1,),
    ) -> str:
        """
        当前时刻、相对 agent，活动火线主要位于哪个方向。
        这不是“传播来向”，只是“当前火线方位”。
        """
        search_radius_km = (
            self.direction_search_radius_km
            if search_radius_km is None
            else float(search_radius_km)
        )

        cells = self._get_cells_by_state(grid, states=states)
        if len(cells) == 0:
            return "NONE"

        agent_lat = float(agent_location["lat"])
        agent_lon = float(agent_location["lon"])

        vec_x = 0.0
        vec_y = 0.0
        used = 0

        for r, c in cells:
            lat, lon = self._index_to_coord(int(r), int(c), grid.shape)
            dy = lat - agent_lat
            dx = lon - agent_lon
            d = self._distance_km(agent_lat, agent_lon, lat, lon)

            if d > search_radius_km:
                continue

            if abs(dy) < 1e-9 and abs(dx) < 1e-9:
                return "HERE"

            weight = 1.0 / (d + 1e-3)
            norm = math.sqrt(dx * dx + dy * dy)
            if norm < 1e-12:
                continue

            vec_x += weight * (dx / norm)
            vec_y += weight * (dy / norm)
            used += 1

        if used == 0:
            return "NONE"

        if abs(vec_x) < 1e-9 and abs(vec_y) < 1e-9:
            return "NONE"

        angle_deg = math.degrees(math.atan2(vec_y, vec_x))
        return self._angle_to_8dir(angle_deg)

    def _arrival_direction(
        self,
        first_arrival_step_grid: np.ndarray | None,
        agent_location: dict[str, float],
        search_radius_cells: int | None = None,
    ) -> str:
        """
        火传播到 agent 当前位置的历史来向。

        基于周围“比 agent 更早着火”的格子来判断。
        若 agent 所在格子从未着火，则返回 NONE。
        """
        if first_arrival_step_grid is None:
            return "NONE"
        if self.geometry is not None and not self.geometry.contains(agent_location["lat"], agent_location["lon"]):
            return "NONE"

        search_radius_cells = (
            self.arrival_search_radius_cells
            if search_radius_cells is None
            else int(search_radius_cells)
        )

        r, c = self._coord_to_index(
            float(agent_location["lat"]),
            float(agent_location["lon"]),
            first_arrival_step_grid.shape,
        )

        t_agent = int(first_arrival_step_grid[r, c])
        if t_agent < 0:
            return "NONE"

        r0 = max(0, r - search_radius_cells)
        r1 = min(first_arrival_step_grid.shape[0], r + search_radius_cells + 1)
        c0 = max(0, c - search_radius_cells)
        c1 = min(first_arrival_step_grid.shape[1], c + search_radius_cells + 1)

        agent_lat = float(agent_location["lat"])
        agent_lon = float(agent_location["lon"])

        vec_x = 0.0
        vec_y = 0.0
        used = 0

        for rr in range(r0, r1):
            for cc in range(c0, c1):
                t_cell = int(first_arrival_step_grid[rr, cc])
                if t_cell < 0:
                    continue

                # 只看比 agent 更早着火的格子
                if t_cell >= t_agent:
                    continue

                lat, lon = self._index_to_coord(rr, cc, first_arrival_step_grid.shape)
                dy = lat - agent_lat
                dx = lon - agent_lon

                norm = math.sqrt(dx * dx + dy * dy)
                if norm < 1e-12:
                    continue

                # 越靠近 agent 的、且时间上越接近 agent 首次着火时刻的格子，权重越大
                weight_space = 1.0 / (norm + 1e-3)
                weight_time = 1.0 / ((t_agent - t_cell) + 1e-3)
                weight = weight_space * weight_time

                vec_x += weight * (dx / norm)
                vec_y += weight * (dy / norm)
                used += 1

        if used == 0:
            return "NONE"

        if abs(vec_x) < 1e-9 and abs(vec_y) < 1e-9:
            return "NONE"

        angle_deg = math.degrees(math.atan2(vec_y, vec_x))
        return self._angle_to_8dir(angle_deg)

    def _approach_trend(
        self,
        current_grid: np.ndarray,
        prev_grid: np.ndarray | None,
        agent_location: dict[str, float],
    ) -> dict[str, Any]:
        current_dist = self._min_distance_to_cells(current_grid, agent_location, states=(1,))

        if prev_grid is None:
            return {
                "is_approaching": False,
                "distance_change_km": 0.0,
            }

        prev_dist = self._min_distance_to_cells(prev_grid, agent_location, states=(1,))
        if prev_dist >= 999.0 and current_dist >= 999.0:
            delta = 0.0
        elif prev_dist >= 999.0:
            delta = 0.0
        else:
            delta = float(prev_dist - current_dist)

        return {
            "is_approaching": bool(delta > self.approach_threshold_km),
            "distance_change_km": round(delta, 2),
        }

    # =========================================================
    # 建筑着火信息
    # =========================================================
    def _normalize_building_fire(self, building_fire: Any) -> list[dict[str, Any]]:
        """
        支持：
        1. list[dict]
        2. dict[building_id] = bool
        3. dict[building_id] = {lat, lon, on_fire, ...}
        4. 单个 dict = {"id":..., "lat":..., "lon":..., "on_fire":...}
        """
        if building_fire is None:
            return []

        if isinstance(building_fire, list):
            result = []
            for item in building_fire:
                if isinstance(item, dict):
                    result.append(item)
            return result

        if isinstance(building_fire, dict):
            if any(k in building_fire for k in ("id", "lat", "lon", "on_fire", "burning", "is_burning", "status")):
                return [building_fire]

            result = []
            for bid, value in building_fire.items():
                if isinstance(value, dict):
                    merged = {"id": bid, **value}
                    result.append(merged)
                else:
                    result.append({"id": bid, "on_fire": bool(value)})
            return result

        return []

    def _infer_on_fire(self, record: dict[str, Any]) -> bool:
        if "on_fire" in record:
            return bool(record["on_fire"])
        if "burning" in record:
            return bool(record["burning"])
        if "is_burning" in record:
            return bool(record["is_burning"])
        if "status" in record:
            status = str(record["status"]).lower()
            return status in {"burning", "on_fire", "fire", "active"}
        if "state" in record:
            state = str(record["state"]).lower()
            return state in {"ignite", "fire", "burning", "on_fire", "active"}
        return False

    def _building_fire_features(
        self,
        building_fire: Any,
        agent_location: dict[str, float],
        # home_building_id: str | int | None = None,
        search_radius_km: float | None = None,
    ) -> dict[str, Any]:
        search_radius_km = (
            self.nearby_building_search_radius_km
            if search_radius_km is None
            else float(search_radius_km)
        )

        records = self._normalize_building_fire(building_fire)
        if not records:
            return {
                # "home_building_on_fire": None,
                "nearby_burning_building_count": 0,
                "nearest_burning_building_km": None,
                "nearest_burning_building_id": None,
            }

        # home_building_on_fire = None
        nearby_burning_count = 0
        nearest_dist = None
        nearest_id = None

        agent_lat = float(agent_location["lat"])
        agent_lon = float(agent_location["lon"])

        for rec in records:
            bid = rec.get("id")
            on_fire = self._infer_on_fire(rec)

            # if home_building_id is not None and bid == home_building_id:
            #     home_building_on_fire = on_fire

            lat = rec.get("lat")
            lon = rec.get("lon")
            if lat is None or lon is None or not on_fire:
                continue

            d = self._distance_km(agent_lat, agent_lon, float(lat), float(lon))
            if d <= search_radius_km:
                nearby_burning_count += 1

            if nearest_dist is None or d < nearest_dist:
                nearest_dist = d
                nearest_id = bid

        return {
            # "home_building_on_fire": home_building_on_fire,
            "nearby_burning_building_count": int(nearby_burning_count),
            "nearest_burning_building_km": round(float(nearest_dist), 3) if nearest_dist is not None else None,
            "nearest_burning_building_id": nearest_id,
        }

    # =========================================================
    # 对外主接口
    # =========================================================
    def extract(
        self,
        current_frame,
        prev_frame,
        agent_location: dict[str, float],
        current_time=None,
        # home_building_id: str | int | None = None,
    ) -> dict[str, Any]:
        """
        返回围绕 agent 的局部火场指标。
        """
        time_str = None
        if current_time is not None:
            try:
                time_str = current_time.strftime("%H:%M")
            except Exception:
                time_str = str(current_time)

        if current_frame is None:
            return {
                "time": time_str,
                "fire_active": False,
                "physical": {
                    "dist_fire_km": 999.0,
                    "dist_burned_km": 999.0,
                },
                "local_fire": {
                    "window_shape": None,
                    "agent_grid_index": None,
                    "cell_state_at_agent": 0,
                    "burning_count": 0,
                    "burned_count": 0,
                    "safe_count": 0,
                    "burning_density": 0.0,
                    "burned_density": 0.0,
                    "adjacent_fire": False,
                    "active_fire_bearing": "NONE",
                    "arrival_direction": "NONE",
                    "spread_toward_direction": "NONE",
                    "dominant_direction": "NONE",
                    "arrival_step_at_agent": None,
                },
                "trend": {
                    "is_approaching": False,
                    "distance_change_km": 0.0,
                },
                "building_fire": {
                    # "home_building_on_fire": None,
                    "nearby_burning_building_count": 0,
                    "nearest_burning_building_km": None,
                    "nearest_burning_building_id": None,
                },
            }

        grid = current_frame.fire_grid
        prev_grid = None if prev_frame is None else prev_frame.fire_grid
        first_arrival_step_grid = getattr(current_frame, "first_arrival_step_grid", None)

        local_stats = self._local_fire_statistics(grid, agent_location)
        active_fire_bearing = self._active_fire_bearing(grid, agent_location)
        arrival_direction = self._arrival_direction(first_arrival_step_grid, agent_location)
        spread_toward_direction = self._opposite_direction(arrival_direction)
        trend = self._approach_trend(grid, prev_grid, agent_location)
        building_fire = self._building_fire_features(
            current_frame.building_fire,
            agent_location=agent_location,
            # home_building_id=home_building_id,
        )

        arrival_step_at_agent = None
        if first_arrival_step_grid is not None and (self.geometry is None or self.geometry.contains(agent_location["lat"], agent_location["lon"])):
            r, c = self._coord_to_index(
                float(agent_location["lat"]),
                float(agent_location["lon"]),
                first_arrival_step_grid.shape,
            )
            step_value = int(first_arrival_step_grid[r, c])
            arrival_step_at_agent = None if step_value < 0 else step_value

        raw_fire_dist = self._min_distance_to_cells(grid, agent_location, states=(1,))
        raw_burned_dist = self._min_distance_to_cells(grid, agent_location, states=(2,))
        # Cap at perception limit: fire beyond this range is not directly visible
        cap = self.max_fire_perception_km
        dist_fire_km = round(raw_fire_dist, 2) if raw_fire_dist <= cap else 999.0
        dist_burned_km = round(raw_burned_dist, 2) if raw_burned_dist <= cap else 999.0

        return {
            "time": time_str,
            "fire_active": True,
            "physical": {
                "dist_fire_km": dist_fire_km,
                "dist_burned_km": dist_burned_km,
            },
            "local_fire": {
                **local_stats,
                "active_fire_bearing": active_fire_bearing,
                "arrival_direction": arrival_direction,
                "spread_toward_direction": spread_toward_direction,
                "dominant_direction": active_fire_bearing,
                "arrival_step_at_agent": arrival_step_at_agent,
            },
            "trend": trend,
            "building_fire": building_fire,
        }
