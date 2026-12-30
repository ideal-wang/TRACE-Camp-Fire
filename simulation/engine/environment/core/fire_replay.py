from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from bisect import bisect_right
from typing import Any
import os
import re

import numpy as np
import pandas as pd


@dataclass
class FireFrame:
    """
    单个时刻的统一火场快照。
    """
    time: datetime
    fire_grid: np.ndarray
    building_fire: list[dict[str, Any]] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    first_arrival_step_grid: np.ndarray | None = None


class CoupledFireReplay:
    """
    统一回放：
    - CA 格网火场：ca_output_step_*.npz
    - SMC 建筑火情：smc_results.csv + building_lonlat.csv

    输出统一 FireFrame：
    - fire_grid: 栅格火场
    - building_fire: 当前时刻建筑火情记录列表
    - first_arrival_step_grid: 每个格子首次被火到达的时间步
    """

    def __init__(
        self,
        fire_spread_data_dir: str | Path,
        simulation_start_time: str | datetime,
        snapshot_pattern: str = "ca_output_step_*.npz",
        fire_grid_key: str = "grid_state",
        grid_value_mode: str = "binary_accumulated",
        building_burn_data_path: str | Path | None = None,
        building_location_data_path: str | Path | None = None,
        smc_time_step_seconds: int = 300,
    ):
        self.fire_spread_data_dir = Path(fire_spread_data_dir)
        self.simulation_start_time = (
            simulation_start_time
            if isinstance(simulation_start_time, datetime)
            else datetime.strptime(simulation_start_time, "%Y-%m-%d %H:%M:%S")
        )

        self.snapshot_pattern = snapshot_pattern
        self.fire_grid_key = fire_grid_key
        self.grid_value_mode = grid_value_mode
        self.smc_time_step_seconds = int(smc_time_step_seconds)

        if self.grid_value_mode not in {"as_is", "binary_accumulated"}:
            raise ValueError("grid_value_mode must be 'as_is' or 'binary_accumulated'")

        self.building_burn_data_path = Path(building_burn_data_path) if building_burn_data_path else None
        self.building_location_data_path = (
            Path(building_location_data_path) if building_location_data_path else None
        )
        # ===== 建筑火情属性先初始化 =====
        self._building_records_by_timestep: dict[int, list[dict[str, Any]]] = {}
        self.available_smc_timesteps: list[int] = []

        if self.building_burn_data_path:
            self._load_building_fire_index()

        # ===== CA 快照索引 =====
        self.step_to_file = self._index_snapshot_files()
        if not self.step_to_file:
            raise FileNotFoundError(
                f"No snapshot files matching {self.snapshot_pattern!r} found under {self.fire_spread_data_dir}"
            )

        self.available_ca_steps = sorted(self.step_to_file.keys())
        self._raw_grid_cache: dict[int, np.ndarray] = {}
        self._converted_grid_cache: dict[int, np.ndarray] = {}

        # 先拿到首帧 shape
        first_raw = self._load_raw_grid(self.available_ca_steps[0])
        self.grid_shape = tuple(first_raw.shape)
        self.grid_rows, self.grid_cols = self.grid_shape

        # ===== 预计算首次到达时间栅格 =====
        self.first_arrival_step_grid = self._compute_first_arrival_step_grid()

    # =========================================================
    # CA 快照部分
    # =========================================================
    def _index_snapshot_files(self) -> dict[int, Path]:
        mapping: dict[int, Path] = {}
        for fp in sorted(self.fire_spread_data_dir.glob(self.snapshot_pattern)):
            match = re.search(r"(\d+)\.npz$", fp.name)
            if not match:
                continue
            ca_step = int(match.group(1))
            mapping[ca_step] = fp
        return mapping

    def _elapsed_seconds(self, current_time: datetime) -> int:
        return int((current_time - self.simulation_start_time).total_seconds())

    def _nearest_ca_step_le(self, elapsed_seconds: int) -> int:
        idx = bisect_right(self.available_ca_steps, elapsed_seconds) - 1
        if idx < 0:
            return self.available_ca_steps[0]
        return self.available_ca_steps[idx]

    def _prev_ca_step_lt(self, elapsed_seconds: int) -> int | None:
        idx = bisect_right(self.available_ca_steps, elapsed_seconds) - 1
        if idx <= 0:
            return None
        return self.available_ca_steps[idx - 1]

    def _prev_ca_step_of(self, ca_step: int) -> int | None:
        idx = bisect_right(self.available_ca_steps, ca_step) - 1
        if idx <= 0:
            return None
        return self.available_ca_steps[idx - 1]

    def _load_raw_grid(self, ca_step: int) -> np.ndarray:
        if ca_step in self._raw_grid_cache:
            return self._raw_grid_cache[ca_step]

        fp = self.step_to_file[ca_step]
        data = np.load(fp, allow_pickle=True)
        if self.fire_grid_key not in data:
            raise KeyError(f"Key {self.fire_grid_key!r} not found in {fp}")

        raw = np.asarray(data[self.fire_grid_key])
        if raw.ndim != 2:
            raise ValueError(f"fire grid must be 2D, got shape={raw.shape}")

        raw = np.flipud(raw) # 南北翻转

        self._raw_grid_cache[ca_step] = raw
        return raw

    def _convert_grid(self, ca_step: int) -> np.ndarray:
        raw = self._load_raw_grid(ca_step)

        if self.grid_value_mode == "as_is":
            return np.asarray(raw, dtype=np.int8)

        current_positive = (raw > 0).astype(np.uint8)
        prev_step = self._prev_ca_step_of(ca_step)

        if prev_step is None:
            prev_positive = np.zeros_like(current_positive, dtype=np.uint8)
        else:
            prev_raw = self._load_raw_grid(prev_step)
            prev_positive = (prev_raw > 0).astype(np.uint8)

        converted = np.zeros_like(current_positive, dtype=np.int8)
        newly_ignited = (current_positive == 1) & (prev_positive == 0)
        persistent_positive = (current_positive == 1) & (prev_positive == 1)

        converted[newly_ignited] = 1
        converted[persistent_positive] = 2
        return converted

    def _compute_first_arrival_step_grid(self) -> np.ndarray:
        """
        预计算每个格子首次被火到达的 CA step。
        -1 表示在所有快照中都未被点燃。
        这里直接基于原始 raw grid (>0) 计算，而不是基于转换后的 1/2 状态。
        """
        arrival = np.full(self.grid_shape, -1, dtype=np.int32)

        for ca_step in self.available_ca_steps:
            raw = self._load_raw_grid(ca_step)
            positive = raw > 0
            newly_reached = positive & (arrival < 0)
            arrival[newly_reached] = int(ca_step)

        return arrival

    # =========================================================
    # 建筑火情部分
    # =========================================================
    def _load_building_fire_index(self) -> None:
        smc_df = pd.read_csv(self.building_burn_data_path)

        required_cols = {"timestep", "building_id", "state"}
        missing = required_cols - set(smc_df.columns)
        if missing:
            raise KeyError(f"smc_results.csv missing required columns: {sorted(missing)}")

        if self.building_location_data_path:
            coord_df = pd.read_csv(self.building_location_data_path)
            coord_df = self._normalize_coord_df(coord_df)
            smc_df = smc_df.merge(
                coord_df,
                how="left",
                left_on="building_id",
                right_on="building_id",
            )

        smc_df = self._normalize_building_state_df(smc_df)
        self._building_records_by_timestep = self._build_building_timestep_index(smc_df)
        self.available_smc_timesteps = sorted(self._building_records_by_timestep.keys())

    def _normalize_coord_df(self, coord_df: pd.DataFrame) -> pd.DataFrame:
        id_candidates = ["building_id", "build_id", "id", "bldg_id"]
        lat_candidates = ["lat", "latitude", "y"]
        lon_candidates = ["lon", "lng", "longitude", "x"]

        id_col = next((c for c in id_candidates if c in coord_df.columns), None)
        lat_col = next((c for c in lat_candidates if c in coord_df.columns), None)
        lon_col = next((c for c in lon_candidates if c in coord_df.columns), None)

        if id_col is None or lat_col is None or lon_col is None:
            raise KeyError(
                f"building_lonlat.csv missing identifiable id/lat/lon columns: {list(coord_df.columns)}"
            )

        return coord_df.rename(
            columns={id_col: "building_id", lat_col: "lat", lon_col: "lon"}
        )[["building_id", "lat", "lon"]].copy()

    def _normalize_building_state_df(self, df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        out["state"] = out["state"].astype(str).str.strip()

        def normalize_state(v: str) -> str:
            lower = v.lower()
            if lower == "safe":
                return "Safe"
            if lower == "ignite":
                return "Ignite"
            if lower == "fire":
                return "Fire"
            if lower == "burned":
                return "Burned"
            return v

        out["state"] = out["state"].map(normalize_state)
        out["on_fire"] = out["state"].isin(["Ignite", "Fire"])
        out["is_burned"] = out["state"].eq("Burned")
        out["is_affected"] = out["state"].isin(["Ignite", "Fire", "Burned"])

        for c in ["risk_level", "p_safe", "p_ignite", "p_fire", "p_burned"]:
            if c in out.columns:
                out[c] = out[c].astype(float)

        return out

    def _build_building_timestep_index(
        self,
        df: pd.DataFrame,
    ) -> dict[int, list[dict[str, Any]]]:
        keep_cols = [
            "timestep",
            "building_id",
            "state",
            "on_fire",
            "is_burned",
            "is_affected",
        ]

        for c in ["risk_level", "p_safe", "p_ignite", "p_fire", "p_burned", "lat", "lon"]:
            if c in df.columns:
                keep_cols.append(c)

        df = df[keep_cols].copy()

        records_by_timestep: dict[int, list[dict[str, Any]]] = {}

        for timestep, group in df.groupby("timestep", sort=True):
            records = []
            for row in group.to_dict(orient="records"):
                rec = {
                    "id": row["building_id"],
                    "state": row["state"],
                    "on_fire": bool(row["on_fire"]),
                    "is_burned": bool(row["is_burned"]),
                    "is_affected": bool(row["is_affected"]),
                }

                for c in ["risk_level", "p_safe", "p_ignite", "p_fire", "p_burned", "lat", "lon"]:
                    if c in row and pd.notna(row[c]):
                        rec[c] = float(row[c]) if c not in {"id"} else row[c]

                records.append(rec)

            records_by_timestep[int(timestep)] = records

        return records_by_timestep

    def get_frame_at(self, current_time: datetime) -> FireFrame:
        elapsed = (current_time - self.simulation_start_time).total_seconds()
        ca_step = self._nearest_ca_step_le(elapsed)
        if ca_step not in self._converted_grid_cache:
            self._converted_grid_cache[ca_step] = self._convert_grid(ca_step)

        metadata = {"ca_step": ca_step, "source_file": str(self.step_to_file[ca_step])}
        building_fire = None
        # The S3 vehicle replay holds both fields at the last landscape frame.
        # Main simulations continue to use the independent building clock.
        if os.environ.get("TRACE_BUILDING_END") == "12:00":
            elapsed = ca_step
        requested_step = int(elapsed // self.smc_time_step_seconds)
        index = bisect_right(self.available_smc_timesteps, requested_step) - 1
        if index >= 0:
            smc_step = self.available_smc_timesteps[index]
            building_fire = self._building_records_by_timestep[smc_step]
            metadata["smc_timestep"] = smc_step

        return FireFrame(
            time=current_time,
            fire_grid=self._converted_grid_cache[ca_step],
            building_fire=building_fire,
            metadata=metadata,
            first_arrival_step_grid=self.first_arrival_step_grid,
        )

    def get_prev_frame_at(self, current_time: datetime) -> FireFrame | None:
        """Return the preceding distinct source frame on the combined timeline."""
        elapsed = (current_time - self.simulation_start_time).total_seconds()
        ca_index = bisect_right(self.available_ca_steps, elapsed)
        if os.environ.get("TRACE_BUILDING_END") == "12:00":
            previous = self._prev_ca_step_lt(int(elapsed))
            return None if previous is None else self.get_frame_at(
                self.simulation_start_time + timedelta(seconds=previous))
        smc_index = bisect_right(self.available_smc_timesteps, elapsed // self.smc_time_step_seconds)
        # Only the last two timestamps from each ordered source can contribute.
        times = set(self.available_ca_steps[max(0, ca_index - 2):ca_index])
        times.update(step * self.smc_time_step_seconds for step in
                     self.available_smc_timesteps[max(0, smc_index - 2):smc_index])
        if len(times) < 2:
            return None
        previous = sorted(times)[-2]
        return self.get_frame_at(self.simulation_start_time + timedelta(seconds=previous))

    def debug_summary(self) -> dict[str, Any]:
        return {
            "fire_spread_data_dir": str(self.fire_spread_data_dir),
            "snapshot_pattern": self.snapshot_pattern,
            "grid_value_mode": self.grid_value_mode,
            "num_ca_snapshots": len(self.available_ca_steps),
            "first_ca_step": int(self.available_ca_steps[0]),
            "last_ca_step": int(self.available_ca_steps[-1]),
            "grid_shape": self.grid_shape,
            "first_arrival_grid_ready": self.first_arrival_step_grid is not None,
            "building_burn_data_path": str(self.building_burn_data_path) if self.building_burn_data_path else None,
            "building_location_data_path": str(self.building_location_data_path) if self.building_location_data_path else None,
            "num_smc_timesteps": len(self.available_smc_timesteps),
        }


def build_fire_source(settings, **overrides) -> CoupledFireReplay:
    return CoupledFireReplay(
        fire_spread_data_dir=overrides.get(
            "fire_spread_data_dir",
            getattr(settings, "fire_spread_data_dir"),
        ),
        simulation_start_time=overrides.get(
            "simulation_start_time",
            getattr(settings, "simulation_start_time"),
        ),
        snapshot_pattern=overrides.get(
            "snapshot_pattern",
            getattr(settings, "snapshot_pattern", "ca_output_step_*.npz"),
        ),
        fire_grid_key=overrides.get(
            "fire_grid_key",
            getattr(settings, "fire_grid_key", "grid_state"),
        ),
        grid_value_mode=overrides.get(
            "grid_value_mode",
            getattr(settings, "grid_value_mode", "binary_accumulated"),
        ),
        building_burn_data_path=overrides.get(
            "building_burn_data_path",
            getattr(settings, "building_burn_data_path", None),
        ),
        building_location_data_path=overrides.get(
            "building_location_data_path",
            getattr(settings, "building_location_data_path", None),
        ),
        smc_time_step_seconds=overrides.get(
            "smc_time_step_seconds",
            getattr(settings, "smc_time_step_seconds", 300),
        ),
    )
