from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


class FireEnvironment:
    """
    只负责：
    1. 管理仿真时间
    2. 根据当前时间从 fire_source 取 current_frame
    3. 保留 prev_frame

    不负责：
    - 火场生成
    - 火情分级
    - 感知解释
    """

    def __init__(
        self,
        fire_source: Any,
        start_time: str | datetime,
        activation_time: str | datetime,
        time_step_minutes: int,
        lat_range: tuple[float, float],
        lon_range: tuple[float, float],
    ):
        self.fire_source = fire_source
        self.start_time = (
            start_time
            if isinstance(start_time, datetime)
            else datetime.strptime(start_time, "%Y-%m-%d %H:%M:%S")
        )
        self.activation_time = (
            activation_time
            if isinstance(activation_time, datetime)
            else datetime.strptime(activation_time, "%Y-%m-%d %H:%M:%S")
        )
        self.time_step_minutes = int(time_step_minutes)
        self.time_delta = timedelta(minutes=self.time_step_minutes)

        self.lat_range = lat_range
        self.lon_range = lon_range

        self.current_time = self.start_time
        self.step_count = 0
        self.fire_active = False

        self.current_frame = None
        self.prev_frame = None

        self._refresh_frames()

    # =========================================================
    # 时间推进
    # =========================================================
    def _refresh_frames(self) -> None:
        if self.current_time < self.activation_time:
            self.fire_active = False
            self.prev_frame = self.current_frame
            self.current_frame = None
            return

        self.fire_active = True
        self.prev_frame = self.current_frame
        self.current_frame = self.fire_source.get_frame_at(self.current_time)

    def update_world(self) -> None:
        self.current_time += self.time_delta
        self.step_count += 1
        self._refresh_frames()

    def reset(self) -> None:
        self.current_time = self.start_time
        self.step_count = 0
        self.fire_active = False
        self.current_frame = None
        self.prev_frame = None
        self._refresh_frames()

    def set_time(self, current_time: str | datetime) -> None:
        self.current_time = (
            current_time
            if isinstance(current_time, datetime)
            else datetime.strptime(current_time, "%Y-%m-%d %H:%M:%S")
        )
        self._refresh_frames()

    # =========================================================
    # 便捷属性
    # =========================================================
    @property
    def fire_grid(self):
        if self.current_frame is None:
            return None
        return self.current_frame.fire_grid

    @property
    def prev_fire_grid(self):
        if self.prev_frame is None:
            return None
        return self.prev_frame.fire_grid

    @property
    def building_fire(self):
        if self.current_frame is None:
            return None
        return self.current_frame.building_fire

    def debug_state(self) -> dict[str, Any]:
        return {
            "current_time": self.current_time.strftime("%Y-%m-%d %H:%M:%S"),
            "activation_time": self.activation_time.strftime("%Y-%m-%d %H:%M:%S"),
            "time_step_minutes": self.time_step_minutes,
            "step_count": self.step_count,
            "fire_active": self.fire_active,
            "has_current_frame": self.current_frame is not None,
            "has_prev_frame": self.prev_frame is not None,
            "lat_range": self.lat_range,
            "lon_range": self.lon_range,
        }



    