from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.fire_replay import build_fire_source
from core.environment import FireEnvironment
from core.sensor_extractor import FireSensorExtractor
from core.observation_transfer import FireObservationTransfer
from core.fire_georeference import load_fire_geometry, mapping_mode


@dataclass
class FireRuntime:
    fire_source: Any
    env: FireEnvironment
    sensor_extractor: FireSensorExtractor
    observation_transfer: FireObservationTransfer
    geometry: Any = None

    def update_world(self) -> None:
        self.env.update_world()

    def reset(self) -> None:
        self.env.reset()

    # =========================================================
    # 原始结构化感知
    # =========================================================
    def get_agent_sensors(
        self,
        agent_location: dict[str, float],
        home_building_id: str | int | None = None,
    ) -> dict[str, Any]:
        return self.sensor_extractor.extract(
            current_frame=self.env.current_frame,
            prev_frame=self.env.prev_frame,
            agent_location=agent_location,
            current_time=self.env.current_time,
            # home_building_id=home_building_id,
        )

    # =========================================================
    # 转译后的 LLM 感知
    # =========================================================
    def get_agent_observation(
        self,
        agent_location: dict[str, float],
        home_building_id: str | int | None = None,
    ) -> dict[str, Any]:
        sensors = self.get_agent_sensors(
            agent_location=agent_location,
            # home_building_id=home_building_id,
        )
        return self.observation_transfer.build_llm_observation(sensors)

    def get_agent_observation_text(
        self,
        agent_location: dict[str, float],
        home_building_id: str | int | None = None,
    ) -> str:
        sensors = self.get_agent_sensors(
            agent_location=agent_location,
            # home_building_id=home_building_id,
        )
        return self.observation_transfer.build_observation_text(sensors)

    def get_agent_observation_payload(
        self,
        agent_location: dict[str, float],
        home_building_id: str | int | None = None,
    ) -> dict[str, Any]:
        sensors = self.get_agent_sensors(
            agent_location=agent_location,
            # home_building_id=home_building_id,
        )
        return self.observation_transfer.build_observation_payload(sensors)

    @property
    def current_time(self):
        return self.env.current_time

    @property
    def fire_active(self):
        return self.env.fire_active

    @property
    def current_frame(self):
        return self.env.current_frame

    @property
    def prev_frame(self):
        return self.env.prev_frame

    @property
    def fire_grid(self):
        return self.env.fire_grid

    @property
    def prev_fire_grid(self):
        return self.env.prev_fire_grid

    @property
    def lat_range(self):
        return self.env.lat_range

    @property
    def lon_range(self):
        return self.env.lon_range

    def debug_summary(self) -> dict[str, Any]:
        return {
            "fire_mapping": self.geometry.describe(),
            "fire_source": self.fire_source.debug_summary() if hasattr(self.fire_source, "debug_summary") else {},
            "environment": self.env.debug_state(),
            "sensor_extractor": {
                "lat_range": self.sensor_extractor.lat_range,
                "lon_range": self.sensor_extractor.lon_range,
                "local_radius_cells": self.sensor_extractor.local_radius_cells,
                "direction_search_radius_km": self.sensor_extractor.direction_search_radius_km,
                "nearby_building_search_radius_km": self.sensor_extractor.nearby_building_search_radius_km,
                "approach_threshold_km": self.sensor_extractor.approach_threshold_km,
            },
            "observation_transfer": {
                "enabled": True
            }
        }


def build_fire_runtime(settings, **overrides) -> FireRuntime:
    fire_source = build_fire_source(settings, **overrides)
    geometry = load_fire_geometry(
        overrides.get("fire_spread_data_dir", settings.fire_spread_data_dir),
        shape=fire_source.grid_shape, settings=settings,
        metadata_path=overrides.get("fire_georeference_path"),
    )

    simulation_start_time = overrides.get(
        "simulation_start_time",
        getattr(settings, "simulation_start_time"),
    )
    activation_time = overrides.get(
        "activation_time",
        getattr(settings, "activation_time"),
    )
    time_step_minutes = overrides.get(
        "time_step_minutes",
        getattr(settings, "time_step_minutes"),
    )

    lat_range = overrides.get(
        "lat_range",
        getattr(settings, "lat_range", (39.61, 39.88)),
    )
    lon_range = overrides.get(
        "lon_range",
        getattr(settings, "lon_range", (-121.80, -121.33)),
    )
    if geometry is not None:
        lat_range, lon_range = geometry.lat_range, geometry.lon_range

    local_radius_cells = overrides.get(
        "local_radius_cells",
        getattr(settings, "local_radius_cells", 3),
    )
    direction_search_radius_km = overrides.get(
        "direction_search_radius_km",
        getattr(settings, "direction_search_radius_km", 6.0),
    )
    nearby_building_search_radius_km = overrides.get(
        "nearby_building_search_radius_km",
        getattr(settings, "nearby_building_search_radius_km", 0.5),
    )
    approach_threshold_km = overrides.get(
        "approach_threshold_km",
        getattr(settings, "approach_threshold_km", 0.15),
    )
    max_fire_perception_km = overrides.get(
        "max_fire_perception_km",
        getattr(settings, "max_fire_perception_km", 5.0),
    )

    env = FireEnvironment(
        fire_source=fire_source,
        start_time=simulation_start_time,
        activation_time=activation_time,
        time_step_minutes=time_step_minutes,
        lat_range=lat_range,
        lon_range=lon_range,
    )

    sensor_extractor = FireSensorExtractor(
        geometry=geometry,
        lat_range=lat_range,
        lon_range=lon_range,
        local_radius_cells=local_radius_cells,
        direction_search_radius_km=direction_search_radius_km,
        nearby_building_search_radius_km=nearby_building_search_radius_km,
        approach_threshold_km=approach_threshold_km,
        max_fire_perception_km=max_fire_perception_km,
    )

    observation_transfer = FireObservationTransfer()

    return FireRuntime(
        fire_source=fire_source,
        env=env,
        sensor_extractor=sensor_extractor,
        observation_transfer=observation_transfer,
        geometry=geometry,
    )
