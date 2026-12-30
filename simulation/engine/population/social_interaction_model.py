from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

try:
    from .perception_model import PerceptionResult, stable_unit
except ImportError:  # pragma: no cover - supports direct script execution.
    from perception_model import PerceptionResult, stable_unit


SOCIAL_MODEL_VERSION = "social_interaction_model_v5"

TERMINAL_STATUSES = {"DEPARTED", "ENROUTE", "ARRIVED", "ESCAPED", "STRANDED", "ROUTE_FAILED"}
WARNING_STATUSES = {"AWARE", "CONCERNED", "PREPARING", "WAITING_FOR_PICKUP", "DEPARTED", "ENROUTE"}


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in ("", None):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _household_xy(household: dict[str, Any]) -> tuple[float, float] | None:
    loc = household.get("home_location") or {}
    x = loc.get("x")
    y = loc.get("y")
    try:
        if x is None or y is None:
            return None
        return float(x), float(y)
    except (TypeError, ValueError):
        return None


def _cell_key(x: float, y: float, cell_size_m: float) -> tuple[int, int]:
    return (math.floor(x / cell_size_m), math.floor(y / cell_size_m))


def _is_warning_speaker(household: dict[str, Any], perception: PerceptionResult | None) -> bool:
    status = str(household.get("status", "UNAWARE"))
    if status in WARNING_STATUSES:
        return True
    if household.get("received_evacuation_order") or household.get("received_evacuation_warning"):
        return True
    if household.get("received_neighbor_warning"):
        return True
    cues = perception.pressure_cues if perception is not None else {}
    return bool(
        cues.get("official_order")
        or cues.get("official_warning")
        or cues.get("adjacent_fire")
        or cues.get("fire_within_2km")
        or cues.get("burning_building_within_1km")
    )


def _speaker_urgency(household: dict[str, Any], perception: PerceptionResult | None) -> str:
    cues = perception.pressure_cues if perception is not None else {}
    status = str(household.get("status", "UNAWARE"))
    if (
        cues.get("official_order")
        or cues.get("adjacent_fire")
        or cues.get("fire_within_1km")
        or cues.get("burning_building_within_500m")
        or status in {"DEPARTED", "ENROUTE", "WAITING_FOR_PICKUP"}
    ):
        return "high"
    if cues.get("official_warning") or cues.get("fire_within_2km") or status in {"CONCERNED", "PREPARING"}:
        return "medium"
    return "low"


def _warning_probability(
    receiver: dict[str, Any],
    speaker: dict[str, Any],
    distance_m: float,
    radius_m: float,
    speaker_urgency: str,
) -> float:
    params = receiver.get("behavior_params") or {}
    social_influence = _as_float(params.get("social_influence"), 0.35)
    distance_factor = max(0.0, 1.0 - distance_m / max(radius_m, 1.0))

    prob = 0.12 + 0.42 * social_influence + 0.22 * distance_factor
    if not bool(receiver.get("has_smartphone", True)):
        prob += 0.18
    if not bool(receiver.get("has_internet", True)):
        prob += 0.05
    if speaker_urgency == "high":
        prob += 0.18
    elif speaker_urgency == "medium":
        prob += 0.08
    if str(speaker.get("status", "")) in {"DEPARTED", "ENROUTE", "WAITING_FOR_PICKUP"}:
        prob += 0.07
    return max(0.0, min(0.95, prob))


def build_social_observations(
    households: list[dict[str, Any]],
    base_perceptions: dict[str, PerceptionResult],
    current_time: str,
    neighbor_radius_m: float = 80.0,
    max_reported_senders: int = 5,
) -> dict[str, dict[str, Any]]:
    """Resolve social interaction into local cues."""

    radius_m = max(1.0, float(neighbor_radius_m))
    cell_size_m = radius_m
    speaker_cells: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    positions: dict[str, tuple[float, float]] = {}

    for household in households:
        household_id = str(household.get("household_id"))
        xy = _household_xy(household)
        if xy is None:
            continue
        positions[household_id] = xy
        perception = base_perceptions.get(household_id)
        if not _is_warning_speaker(household, perception):
            continue
        x, y = xy
        speaker_cells[_cell_key(x, y, cell_size_m)].append(
            {
                "household_id": household_id,
                "x": x,
                "y": y,
                "status": str(household.get("status", "UNAWARE")),
                "urgency": _speaker_urgency(household, perception),
                "pressure_reasons": list(perception.pressure_reasons if perception is not None else []),
            }
        )

    observations: dict[str, dict[str, Any]] = {}
    for household in households:
        household_id = str(household.get("household_id"))
        xy = positions.get(household_id)
        if xy is None or str(household.get("status", "UNAWARE")) in TERMINAL_STATUSES:
            observations[household_id] = {"neighbor_warning": False, "warning_count": 0}
            continue

        x, y = xy
        cx, cy = _cell_key(x, y, cell_size_m)
        heard: list[dict[str, Any]] = []
        nearby_warning_speakers = 0
        departing_neighbor_count = 0
        nearest_distance: float | None = None

        for gx in range(cx - 1, cx + 2):
            for gy in range(cy - 1, cy + 2):
                for speaker in speaker_cells.get((gx, gy), []):
                    sender_id = speaker["household_id"]
                    if sender_id == household_id:
                        continue
                    dx = x - float(speaker["x"])
                    dy = y - float(speaker["y"])
                    distance_m = math.hypot(dx, dy)
                    if distance_m > radius_m:
                        continue

                    nearby_warning_speakers += 1
                    nearest_distance = distance_m if nearest_distance is None else min(nearest_distance, distance_m)
                    if speaker["status"] in {"DEPARTED", "ENROUTE", "WAITING_FOR_PICKUP", "PREPARING"}:
                        departing_neighbor_count += 1

                    prob = _warning_probability(
                        receiver=household,
                        speaker=speaker,
                        distance_m=distance_m,
                        radius_m=radius_m,
                        speaker_urgency=str(speaker["urgency"]),
                    )
                    if stable_unit(household_id, sender_id, current_time, "neighbor_warning") <= prob:
                        heard.append(
                            {
                                "sender_household_id": sender_id,
                                "distance_m": round(distance_m, 2),
                                "sender_status": speaker["status"],
                                "sender_urgency": speaker["urgency"],
                                "sender_reasons": ";".join(speaker["pressure_reasons"]),
                            }
                        )

        heard.sort(key=lambda item: (float(item["distance_m"]), str(item["sender_household_id"])))
        warning_count = len(heard)
        observations[household_id] = {
            "neighbor_warning": warning_count > 0,
            "warning_count": warning_count,
            "nearby_warning_speaker_count": nearby_warning_speakers,
            "departing_neighbor_count": departing_neighbor_count,
            "nearest_warning_distance_m": round(nearest_distance, 2) if nearest_distance is not None else None,
            "warning_sender_ids": [item["sender_household_id"] for item in heard[:max_reported_senders]],
            "warning_senders": heard[:max_reported_senders],
            "social_model_version": SOCIAL_MODEL_VERSION,
            "neighbor_radius_m": radius_m,
        }

    return observations
