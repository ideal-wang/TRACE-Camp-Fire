from __future__ import annotations
from typing import Any
from datetime import datetime, timedelta


class FireObservationTransfer:
    """
    把底层 sensors 转成：
    1. LLM-friendly 的结构化 observation payload
    2. 给 prompt 用的自然语言 observation text

    重要设计：
    - 把 active_fire_bearing 视为“当前可感知火线方位”
    - 把 arrival_direction / spread_toward_direction / arrival_step_at_agent 视为
      “历史或未来分析层信息”
    - 默认不向 LLM 暴露未来信息，除非满足显式条件
    """

    def __init__(
        self,
        simulation_start_time: str | datetime | None = None,
        expose_future_arrival_when_within_km: float = 2.0,
        expose_future_arrival_when_adjacent_fire: bool = True,
        expose_future_arrival_after_arrival: bool = True,
    ):
        self.simulation_start_time = self._normalize_datetime(simulation_start_time)
        self.expose_future_arrival_when_within_km = float(expose_future_arrival_when_within_km)
        self.expose_future_arrival_when_adjacent_fire = bool(expose_future_arrival_when_adjacent_fire)
        self.expose_future_arrival_after_arrival = bool(expose_future_arrival_after_arrival)

    # =========================================================
    # 基础工具
    # =========================================================
    def _normalize_datetime(self, value: str | datetime | None) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        value = str(value).strip()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%H:%M:%S", "%H:%M"):
            try:
                dt = datetime.strptime(value, fmt)
                # 纯时间格式时，用一个占位日期；后续只取时分秒差值
                return dt
            except ValueError:
                continue
        return None

    def _cell_state_to_text(self, state: int | None) -> str:
        mapping = {
            0: "safe_area",
            1: "actively_burning_area",
            2: "burned_area",
        }
        return mapping.get(state, "unknown_area")

    def _extract_current_ca_step(self, sensors: dict[str, Any]) -> int | None:
        """
        尽量从传入数据中恢复“当前 CA step”。
        优先级：
        1. sensors['ca_step'] / sensors['frame_metadata']['ca_step'] / sensors['ca_replay']['ca_step']
        2. 根据 simulation_start_time + sensors['time'] 估计
        """
        # 1) 直接读取显式字段
        if isinstance(sensors.get("ca_step"), (int, float)):
            return int(sensors["ca_step"])

        frame_metadata = sensors.get("frame_metadata") or {}
        if isinstance(frame_metadata.get("ca_step"), (int, float)):
            return int(frame_metadata["ca_step"])

        ca_replay = sensors.get("ca_replay") or {}
        if isinstance(ca_replay.get("ca_step"), (int, float)):
            return int(ca_replay["ca_step"])

        local_fire = sensors.get("local_fire") or {}
        if isinstance(local_fire.get("current_ca_step"), (int, float)):
            return int(local_fire["current_ca_step"])

        # 2) 用当前时间字符串估算
        if self.simulation_start_time is None:
            return None

        time_str = sensors.get("time")
        if not time_str:
            return None

        current_dt = self._normalize_datetime(time_str)
        if current_dt is None:
            return None

        # 如果 current_dt 只有时分秒，占位日期可能不同；这里只比较“日内秒数”
        start_seconds = (
            self.simulation_start_time.hour * 3600
            + self.simulation_start_time.minute * 60
            + self.simulation_start_time.second
        )
        current_seconds = current_dt.hour * 3600 + current_dt.minute * 60 + current_dt.second
        elapsed = current_seconds - start_seconds
        if elapsed < 0:
            return 0
        return int(elapsed)

    def _should_expose_arrival_info(self, sensors: dict[str, Any]) -> tuple[bool, str]:
        """
        决定 arrival_direction / spread_toward_direction 是否可以暴露给 LLM。

        原则：
        - 如果只是未来才会烧到这里，则默认不暴露，避免未来信息泄漏
        - 只有当火已经到达、或当前已很近、或邻接明火时，才允许暴露
        """
        local_fire = sensors.get("local_fire", {}) or {}
        physical = sensors.get("physical", {}) or {}

        arrival_step = local_fire.get("arrival_step_at_agent")
        if arrival_step is None:
            return False, "missing_arrival_step"

        try:
            arrival_step = int(arrival_step)
        except Exception:
            return False, "invalid_arrival_step"

        current_ca_step = self._extract_current_ca_step(sensors)
        dist_fire_km = float(physical.get("dist_fire_km", 999.0) or 999.0)
        adjacent_fire = bool(local_fire.get("adjacent_fire", False))
        cell_state = int(local_fire.get("cell_state_at_agent", 0) or 0)

        # 火已经到达或当前位置已经烧过/正在烧
        if self.expose_future_arrival_after_arrival:
            if current_ca_step is not None and current_ca_step >= arrival_step:
                return True, "already_arrived"
            if cell_state in {1, 2}:
                return True, "agent_cell_already_affected"

        # 火已足够接近，可以作为“短期来向”提示
        if dist_fire_km <= self.expose_future_arrival_when_within_km:
            return True, "near_active_fire"

        # 邻接明火，也可暴露
        if self.expose_future_arrival_when_adjacent_fire and adjacent_fire:
            return True, "adjacent_fire"

        return False, "future_information_hidden"

    def _resolve_direction_fields(self, sensors: dict[str, Any]) -> dict[str, Any]:
        local_fire = sensors.get("local_fire", {}) or {}

        active_fire_bearing = local_fire.get("active_fire_bearing")
        if active_fire_bearing is None:
            # 向后兼容旧字段
            active_fire_bearing = local_fire.get("dominant_direction", "NONE")
        if not active_fire_bearing:
            active_fire_bearing = "NONE"

        raw_arrival_direction = local_fire.get("arrival_direction", "UNKNOWN")
        raw_spread_toward_direction = local_fire.get("spread_toward_direction", "UNKNOWN")
        arrival_step_at_agent = local_fire.get("arrival_step_at_agent")

        expose, reason = self._should_expose_arrival_info(sensors)

        arrival_direction_for_agent = raw_arrival_direction if expose else "UNKNOWN"
        spread_toward_for_agent = raw_spread_toward_direction if expose else "UNKNOWN"

        return {
            "active_fire_bearing": active_fire_bearing,
            "raw_arrival_direction": raw_arrival_direction,
            "raw_spread_toward_direction": raw_spread_toward_direction,
            "arrival_direction_for_agent": arrival_direction_for_agent,
            "spread_toward_direction_for_agent": spread_toward_for_agent,
            "arrival_step_at_agent": arrival_step_at_agent,
            "arrival_info_exposed": expose,
            "arrival_info_exposure_reason": reason,
        }

    # =========================================================
    # 主体构建
    # =========================================================
    def build_observation_payload(self, sensors: dict[str, Any]) -> dict[str, Any]:
        time_str = sensors.get("time")
        fire_active = bool(sensors.get("fire_active", False))

        physical = sensors.get("physical", {}) or {}
        local_fire = sensors.get("local_fire", {}) or {}
        trend = sensors.get("trend", {}) or {}
        building_fire = sensors.get("building_fire", {}) or {}

        cell_state = local_fire.get("cell_state_at_agent")
        area_state = self._cell_state_to_text(cell_state)

        nearest_fire_km = float(physical.get("dist_fire_km", 999.0) or 999.0)
        nearest_burned_km = float(physical.get("dist_burned_km", 999.0) or 999.0)
        burned_density = float(local_fire.get("burned_density", 0.0) or 0.0)
        burning_density = float(local_fire.get("burning_density", 0.0) or 0.0)
        adjacent_fire = bool(local_fire.get("adjacent_fire", False))

        nearby_burning_buildings = int(building_fire.get("nearby_burning_building_count", 0) or 0)
        nearest_burning_building_km = building_fire.get("nearest_burning_building_km")
        if nearest_burning_building_km is not None:
            nearest_burning_building_km = float(nearest_burning_building_km)

        # home_building_on_fire = building_fire.get("home_building_on_fire")
        distance_change_km = float(trend.get("distance_change_km", 0.0) or 0.0)
        current_ca_step = self._extract_current_ca_step(sensors)

        direction_info = self._resolve_direction_fields(sensors)

        payload = {
            "time": time_str,
            "fire_status": {
                "fire_active": fire_active,
                "nearest_active_fire_km": nearest_fire_km,
                "nearest_burned_area_km": nearest_burned_km,
                "active_fire_bearing": direction_info["active_fire_bearing"],
                # 仅当允许时暴露给 agent
                "arrival_direction": direction_info["arrival_direction_for_agent"],
                "spread_toward_direction": direction_info["spread_toward_direction_for_agent"],
                # 原始值保留在 analysis 字段，不直接给自然语言
                "arrival_info_exposed": direction_info["arrival_info_exposed"],
                "arrival_info_exposure_reason": direction_info["arrival_info_exposure_reason"],
                "fire_is_approaching": bool(trend.get("is_approaching", False)),
                "distance_change_km": distance_change_km,
            },
            "local_area_status": {
                "current_area_state": area_state,
                "local_area_fully_burned": burned_density >= 0.95,
                "local_burning_density": burning_density,
                "local_burned_density": burned_density,
                "adjacent_fire": adjacent_fire,
            },
            "building_risk": {
                # "home_building_on_fire": home_building_on_fire,
                "nearby_burning_buildings": nearby_burning_buildings,
                "nearest_burning_building_km": nearest_burning_building_km,
            },
            "situation_summary": {
                "immediate_flame_contact": adjacent_fire or area_state == "actively_burning_area",
                "current_position_not_fully_safe": (
                    nearest_fire_km <= 2.0
                    or nearby_burning_buildings > 0
                    or area_state in {"actively_burning_area", "burned_area"}
                ),
                "nearby_structural_fire_risk": nearby_burning_buildings > 0,
            },
            # 专门放分析层信息，供程序或日志使用，不建议直接拼 prompt
            "analysis": {
                "current_ca_step": current_ca_step,
                "arrival_step_at_agent": direction_info["arrival_step_at_agent"],
                "raw_arrival_direction": direction_info["raw_arrival_direction"],
                "raw_spread_toward_direction": direction_info["raw_spread_toward_direction"],
            },
        }

        return payload

    def build_observation_text(self, sensors: dict[str, Any]) -> str:
        payload = self.build_observation_payload(sensors)

        time_str = payload["time"]
        fire_status = payload["fire_status"]
        local_area = payload["local_area_status"]
        building_risk = payload["building_risk"]
        summary = payload["situation_summary"]

        parts: list[str] = [f"Time: {time_str}."]

        if not fire_status["fire_active"]:
            parts.append("There is currently no active wildfire impact detected near the agent.")
            return " ".join(parts)

        # 1. 当前所在区域状态
        area_state = local_area["current_area_state"]
        if area_state == "actively_burning_area":
            parts.append("The agent is currently inside an actively burning area.")
        elif area_state == "burned_area":
            parts.append("The agent is currently in an area that has already burned.")
        elif area_state == "safe_area":
            parts.append("The agent is currently not in a burned or actively burning grid cell.")
        else:
            parts.append("The exact fire state of the current grid cell is unclear.")

        # 2. 当前可感知的活动火线方位（仅当火在感知范围内）
        nearest_fire_km = fire_status["nearest_active_fire_km"]
        fire_visible = nearest_fire_km < 900.0
        active_bearing = fire_status.get("active_fire_bearing", "NONE")

        if fire_visible:
            if active_bearing and active_bearing != "NONE":
                parts.append(
                    f"The nearest active fire is about {nearest_fire_km:.2f} km away, "
                    f"and the currently active fire front is mainly to the {active_bearing} of the agent."
                )
            else:
                parts.append(
                    f"The nearest active fire is about {nearest_fire_km:.2f} km away, "
                    "but there is no single clear dominant direction for the active fire front near the agent."
                )
        else:
            parts.append(
                "The agent does not directly see signs of active fire (smoke, flames, or burning smell) at this time."
            )

        # 3. 仅在允许时暴露历史/短期来向信息
        arrival_direction = fire_status.get("arrival_direction", "UNKNOWN")
        spread_toward_direction = fire_status.get("spread_toward_direction", "UNKNOWN")
        if fire_status.get("arrival_info_exposed", False) and arrival_direction != "UNKNOWN":
            if spread_toward_direction != "UNKNOWN":
                parts.append(
                    f"Based on the current short-range fire progression pattern, the fire has been moving from the {arrival_direction} toward the {spread_toward_direction}."
                )
            else:
                parts.append(
                    f"Based on the current short-range fire progression pattern, the fire has been arriving from the {arrival_direction}."
                )

        # 4. 趋势信息（仅在火可见时有意义）
        if fire_visible:
            delta = float(fire_status["distance_change_km"])
            if fire_status["fire_is_approaching"]:
                if abs(delta) < 1e-6:
                    parts.append("Based on the latest change, the fire appears to be moving closer.")
                else:
                    parts.append(
                        f"Based on the latest change, the fire appears to be moving closer, by about {abs(delta):.2f} km since the last step."
                    )
            else:
                if abs(delta) < 1e-6:
                    parts.append(
                        "Based on the latest change, the fire does not appear to be moving closer at this moment."
                    )
                elif delta < 0:
                    parts.append(
                        f"Based on the latest change, the fire does not appear to be moving closer at this moment; it is about {abs(delta):.2f} km farther away than in the last step."
                    )
                else:
                    parts.append(
                        f"Based on the latest change, the fire does not appear to be moving closer at this moment; its distance changed by about {delta:.2f} km since the last step."
                    )

        # 5. 局部周边状态
        if local_area["local_area_fully_burned"]:
            parts.append("The immediate surroundings are almost entirely burned.")
        elif local_area["adjacent_fire"]:
            parts.append("There is active fire in the immediately adjacent area.")
        else:
            parts.append("There is no active fire in the immediately adjacent area.")

        # 6. 建筑火情
        nearby_buildings = building_risk["nearby_burning_buildings"]
        nearest_building_km = building_risk["nearest_burning_building_km"]

        if nearby_buildings > 0 and nearest_building_km is not None:
            parts.append(
                f"There are {nearby_buildings} burning buildings nearby, "
                f"and the closest one is about {nearest_building_km:.3f} km away."
            )
        elif nearby_buildings > 0:
            parts.append(f"There are {nearby_buildings} burning buildings nearby.")
        else:
            parts.append("No burning buildings are detected nearby.")

        # # 7. 住宅状态
        # if building_risk["home_building_on_fire"] is True:
        #     parts.append("The agent's home building is on fire.")
        # elif building_risk["home_building_on_fire"] is False:
        #     parts.append("The agent's home building is currently not on fire.")

        # 8. 风险总结
        if summary["immediate_flame_contact"]:
            parts.append("This is an extremely dangerous location with immediate fire exposure.")
        elif summary["current_position_not_fully_safe"]:
            parts.append(
                "Although there may be no active flame at the exact current position, the area remains hazardous and should not be considered a safe place to stay."
            )
        else:
            parts.append(
                "The current location appears relatively safer at this moment, but the broader fire situation should still be monitored."
            )

        return " ".join(parts)

    def build_llm_observation(self, sensors: dict[str, Any]) -> dict[str, Any]:
        """
        一次性返回给 agent 的观测包：
        - raw_sensors: 原始结构化数据
        - observation_payload: 转译后的中层语义结构
        - observation_text: 给 prompt 的自然语言描述
        """
        payload = self.build_observation_payload(sensors)
        text = self.build_observation_text(sensors)

        return {
            "raw_sensors": sensors,
            "observation_payload": payload,
            "observation_text": text,
        }
