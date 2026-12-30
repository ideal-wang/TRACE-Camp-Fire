from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any


SIM_DATE = "2018-11-08"
TIME_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass(frozen=True)
class BroadcastEvent:
    time: str
    source: str
    level: str
    target_type: str
    content: str
    target_areas: tuple[str, ...] = ()
    target_community: str | None = None
    area_label: str | None = None


@dataclass
class PerceptionResult:
    time: str
    household_id: str
    semantic_area: dict[str, Any]
    broadcasts: list[dict[str, Any]] = field(default_factory=list)
    fire_observation: dict[str, Any] = field(default_factory=dict)
    social_observation: dict[str, Any] = field(default_factory=dict)
    pressure_cues: dict[str, bool] = field(default_factory=dict)
    pressure_reasons: list[str] = field(default_factory=list)


BROADCAST_TIMELINE: tuple[BroadcastEvent, ...] = (
    BroadcastEvent(
        time="06:51",
        source="CAL FIRE Twitter",
        level="info",
        target_type="general",
        content="Official update: A vegetation fire has been reported near the Camp Creek / Pulga area. The fire is spreading.",
    ),
    BroadcastEvent(
        time="06:55",
        source="Incident Command",
        level="order",
        target_type="areas",
        target_areas=("pulga",),
        area_label="Pulga",
        content="Evacuation order requested for Pulga due to rapid fire spread toward the community.",
    ),
    BroadcastEvent(
        time="07:13",
        source="CodeRED / BCSO",
        level="order",
        target_type="areas",
        target_areas=("pulga",),
        area_label="Pulga",
        content="Reverse-911 evacuation notification issued for Pulga. Residents in the Pulga area should evacuate immediately.",
    ),
    BroadcastEvent(
        time="07:22",
        source="Incident Command",
        level="warning",
        target_type="areas",
        target_areas=("concow",),
        area_label="Concow",
        content="Evacuation warning requested for Concow as the fire spreads southwest from Pulga.",
    ),
    BroadcastEvent(
        time="07:26",
        source="Town of Paradise Facebook",
        level="info",
        target_type="general",
        content="Official update: CAL FIRE reports a fire in the Concow area. More updates will follow as information becomes available.",
    ),
    BroadcastEvent(
        time="07:32",
        source="Incident Command / Law Enforcement",
        level="warning",
        target_type="areas",
        target_areas=("eastern_paradise_pentz",),
        area_label="eastern Paradise / Pentz Road corridor",
        content="Evacuation warning requested for the Pentz Road area of Paradise. Law enforcement is beginning field notifications.",
    ),
    BroadcastEvent(
        time="07:37",
        source="Incident Command / BCSO",
        level="order",
        target_type="areas",
        target_areas=("concow",),
        area_label="Concow",
        content="Evacuation order requested for Concow. Deputies are assisting with notifications and evacuations.",
    ),
    BroadcastEvent(
        time="07:46",
        source="Incident Command",
        level="order",
        target_type="areas",
        target_areas=("eastern_paradise_pentz",),
        area_label="eastern Paradise / Pentz Road corridor",
        content="Evacuation order issued for eastern Paradise near the Pentz Road corridor.",
    ),
    BroadcastEvent(
        time="08:01",
        source="Incident Command",
        level="warning",
        target_type="areas",
        target_areas=("central_paradise", "eastern_paradise_pentz"),
        area_label="central and eastern Paradise",
        content="Evacuation area expanded to additional Paradise zones. Residents in central and eastern Paradise should prepare to leave or evacuate.",
    ),
    BroadcastEvent(
        time="08:02",
        source="CAL FIRE Twitter",
        level="info",
        target_type="general",
        content="Official update: The fire has grown rapidly. Additional firefighting resources are en route.",
    ),
    BroadcastEvent(
        time="08:03",
        source="Butte County ECC / Paradise Police Dispatch",
        level="order",
        target_type="community",
        target_community="Paradise",
        area_label="all of Paradise",
        content="Evacuation orders are now being issued for all of Paradise.",
    ),
    BroadcastEvent(
        time="08:13",
        source="Town of Paradise Facebook",
        level="order",
        target_type="areas",
        target_areas=("eastern_paradise_pentz", "central_paradise"),
        area_label="eastern and central Paradise",
        content="Immediate evacuation order for multiple Paradise zones. Shelter information has been posted by the Town of Paradise.",
    ),
    BroadcastEvent(
        time="08:14",
        source="Town of Paradise Facebook",
        level="warning",
        target_type="community",
        target_community="Paradise",
        area_label="the remainder of Paradise",
        content="The remainder of the Town of Paradise is under an evacuation warning. Residents should prepare to leave.",
    ),
    BroadcastEvent(
        time="08:32",
        source="BCSO CodeRED",
        level="order",
        target_type="areas",
        target_areas=("central_paradise", "eastern_paradise_pentz"),
        area_label="additional Paradise zones",
        content="CodeRED evacuation notifications issued for additional Paradise zones.",
    ),
    BroadcastEvent(
        time="08:49",
        source="Incident Command",
        level="order",
        target_type="areas",
        target_areas=("central_paradise", "western_paradise_skyway", "southern_paradise_clark", "magalia_upper_ridge"),
        area_label="remaining Paradise areas and parts of Magalia",
        content="Evacuation orders expanded to remaining Paradise areas and parts of Magalia.",
    ),
    BroadcastEvent(
        time="09:04",
        source="Town of Paradise Facebook",
        level="order",
        target_type="community",
        target_community="Paradise",
        area_label="Paradise",
        content="Updated immediate evacuation order for multiple Paradise zones.",
    ),
    BroadcastEvent(
        time="09:06",
        source="CAL FIRE Twitter",
        level="info",
        target_type="general",
        content="Official update: The fire continues to grow rapidly. Residents should follow evacuation orders from law enforcement.",
    ),
    BroadcastEvent(
        time="12:48",
        source="Town of Paradise Facebook",
        level="order",
        target_type="community",
        target_community="Paradise",
        area_label="all of Paradise",
        content="Town Hall and the EOC have relocated. All Paradise zones are under immediate evacuation order. Leave as soon as possible.",
    ),
)


def parse_sim_time(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    for fmt in (TIME_FMT, "%H:%M"):
        try:
            dt = datetime.strptime(text, fmt)
            if fmt == "%H:%M":
                return datetime.strptime(f"{SIM_DATE} {text}:00", TIME_FMT)
            return dt
        except ValueError:
            pass
    return datetime.fromisoformat(text)


def format_sim_time(value: datetime) -> str:
    return value.strftime(TIME_FMT)


def minutes_after(start: str | datetime, current: str | datetime) -> float:
    return (parse_sim_time(current) - parse_sim_time(start)).total_seconds() / 60.0


def stable_unit(*parts: Any) -> float:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:16], 16) / float(0xFFFFFFFFFFFFFFFF)


def resolve_semantic_area(location: dict[str, Any] | None) -> dict[str, Any]:
    """Approximate semantic areas from household home location.

    """

    loc = dict(location or {})
    lat = loc.get("lat")
    lon = loc.get("lon")
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return {"area_id": "unknown", "area_label": "unknown", "community": "Paradise"}

    if lon >= -121.605:
        area_id = "eastern_paradise_pentz"
        label = "eastern Paradise / Pentz Road corridor"
    elif lat <= 39.748:
        area_id = "southern_paradise_clark"
        label = "southern Paradise / Clark Road corridor"
    elif lon <= -121.635:
        area_id = "western_paradise_skyway"
        label = "western Paradise / Skyway corridor"
    else:
        area_id = "central_paradise"
        label = "central Paradise"
    return {"area_id": area_id, "area_label": label, "community": "Paradise"}


def broadcast_applies(event: BroadcastEvent, semantic_area: dict[str, Any]) -> bool:
    if event.target_type in {"all", "general"}:
        return True
    if event.target_type == "community":
        return semantic_area.get("community") == event.target_community
    if event.target_type == "areas":
        return semantic_area.get("area_id") in set(event.target_areas)
    return False


def event_visible_to_household(
    event: BroadcastEvent,
    current_time: str | datetime,
    household: dict[str, Any],
    semantic_area: dict[str, Any],
) -> bool:
    if not broadcast_applies(event, semantic_area):
        return False

    posted = parse_sim_time(event.time)
    now = parse_sim_time(current_time)
    if now < posted:
        return False

    params = household.get("behavior_params") or {}
    if event.target_type == "general":
        base_delay = int(params.get("general_alert_delay_min", 0) or 0)
        jitter = int(round(10 * stable_unit(household.get("household_id"), event.time, "general_jitter")))
    else:
        base_delay = int(params.get("order_alert_delay_min", 0) or 0)
        jitter = int(round(8 * stable_unit(household.get("household_id"), event.time, "order_jitter")))

    channel_visible_time = posted + timedelta(minutes=base_delay + jitter)
    receptive_min = params.get("official_information_receptive_time_min_from_0600")
    if receptive_min not in ("", None):
        day_start = parse_sim_time(f"{SIM_DATE} 06:00:00")
        receptive_time = day_start + timedelta(minutes=max(0.0, float(receptive_min)))
        channel_visible_time = max(channel_visible_time, receptive_time)
    return now >= channel_visible_time


def format_broadcast(event: BroadcastEvent, semantic_area: dict[str, Any]) -> dict[str, Any]:
    applies = broadcast_applies(event, semantic_area)
    if applies and event.level == "order":
        actionability = "mandatory_action"
        content = f"Official evacuation order applies to your current area ({semantic_area.get('area_label')}). Leave immediately."
    elif applies and event.level == "warning":
        actionability = "prepare_to_leave"
        content = f"Official evacuation warning applies to your current area ({semantic_area.get('area_label')}). Prepare to leave."
    elif event.level == "info":
        actionability = "situational_awareness"
        content = event.content
    else:
        actionability = "background_information"
        content = event.content
    return {
        "time": event.time,
        "source": event.source,
        "level": event.level,
        "content": content,
        "applies_to_current_location": bool(applies and event.target_type != "general"),
        "agent_area": semantic_area,
        "raw_area_label": event.area_label,
        "actionability": actionability,
    }


def visible_broadcasts(household: dict[str, Any], current_time: str | datetime, max_messages: int = 5) -> list[dict[str, Any]]:
    semantic_area = resolve_semantic_area(household.get("home_location"))
    visible = [
        format_broadcast(event, semantic_area)
        for event in BROADCAST_TIMELINE
        if event_visible_to_household(event, current_time, household, semantic_area)
    ]
    if not visible:
        return [
            {
                "time": format_sim_time(parse_sim_time(current_time)),
                "source": "System",
                "level": "info",
                "content": "No new online official information has been released for your current area.",
                "applies_to_current_location": False,
                "agent_area": semantic_area,
                "actionability": "no_new_information",
            }
        ]
    return visible[-max_messages:]


def pressure_cues_from_perception(broadcasts: list[dict[str, Any]], fire_observation: dict[str, Any], social_observation: dict[str, Any] | None = None) -> tuple[dict[str, bool], list[str]]:
    social_observation = dict(social_observation or {})
    has_order = any(msg.get("actionability") == "mandatory_action" for msg in broadcasts)
    has_warning = any(msg.get("actionability") == "prepare_to_leave" for msg in broadcasts)
    has_info = any(msg.get("actionability") in {"situational_awareness", "background_information"} for msg in broadcasts)

    fire = fire_observation.get("fire_status", {}) or {}
    local = fire_observation.get("local_area_status", {}) or {}
    building = fire_observation.get("building_risk", {}) or {}
    nearest_fire = float(fire.get("nearest_active_fire_km", 999.0) or 999.0)
    nearest_building = building.get("nearest_burning_building_km")
    nearest_building_val = float(nearest_building) if nearest_building is not None else 999.0

    cues = {
        "official_order": bool(has_order),
        "official_warning": bool(has_warning),
        "general_info": bool(has_info),
        "neighbor_warning": bool(social_observation.get("neighbor_warning", False)),
        "fire_within_5km": nearest_fire <= 5.0,
        "fire_within_2km": nearest_fire <= 2.0,
        "fire_within_1km": nearest_fire <= 1.0,
        "adjacent_fire": bool(local.get("adjacent_fire", False)),
        "burning_building_within_1km": nearest_building_val <= 1.0,
        "burning_building_within_500m": nearest_building_val <= 0.5,
    }
    reasons = [name for name, present in cues.items() if present]
    return cues, reasons


def apply_empirical_awareness_event(
    household: dict[str, Any],
    current_time: str | datetime,
    cues: dict[str, bool],
    social_observation: dict[str, Any],
) -> tuple[dict[str, bool], list[str]]:
    params = household.get("behavior_params") or {}
    awareness_min = params.get("empirical_awareness_time_min_from_0600")
    awareness_source = str(params.get("empirical_awareness_source") or "")
    if awareness_min in ("", None) or not awareness_source:
        return cues, [name for name, present in cues.items() if present]

    day_start = parse_sim_time(f"{SIM_DATE} 06:00:00")
    awareness_time = day_start + timedelta(minutes=max(0.0, float(awareness_min)))
    now = parse_sim_time(current_time)
    if now < awareness_time:
        gated = {name: False for name in cues}
        gated["empirical_awareness_event"] = False
        return gated, ["pre_empirical_awareness_gate"]

    if not household.get("first_empirical_awareness_time"):
        source_to_cue = {
            "fire_firsthand": "fire_within_5km",
            "social_in_person_or_call": "neighbor_warning",
            "online_tv_radio": "general_info",
            "official_notice": "official_warning",
        }
        cue_name = source_to_cue.get(awareness_source, "general_info")
        cues[cue_name] = True
        cues["empirical_awareness_event"] = True
        social_observation["empirical_awareness_source"] = awareness_source
        social_observation["empirical_awareness_target_time"] = format_sim_time(awareness_time)
    else:
        cues["empirical_awareness_event"] = False
    return cues, [name for name, present in cues.items() if present]


def perceive_household(
    household: dict[str, Any],
    current_time: str | datetime,
    fire_observation: dict[str, Any] | None = None,
    social_observation: dict[str, Any] | None = None,
) -> PerceptionResult:
    semantic_area = resolve_semantic_area(household.get("home_location"))
    broadcasts = visible_broadcasts(household, current_time)
    if fire_observation is None:
        fire_observation = {}
    social_observation = dict(social_observation or {})
    cues, reasons = pressure_cues_from_perception(broadcasts, fire_observation, social_observation)
    cues, reasons = apply_empirical_awareness_event(
        household,
        current_time,
        cues,
        social_observation,
    )
    return PerceptionResult(
        time=format_sim_time(parse_sim_time(current_time)),
        household_id=str(household.get("household_id")),
        semantic_area=semantic_area,
        broadcasts=broadcasts,
        fire_observation=fire_observation,
        social_observation=social_observation,
        pressure_cues=cues,
        pressure_reasons=reasons,
    )


def perception_to_dict(result: PerceptionResult) -> dict[str, Any]:
    return {
        "time": result.time,
        "household_id": result.household_id,
        "semantic_area": result.semantic_area,
        "broadcasts": result.broadcasts,
        "fire_observation": result.fire_observation,
        "social_observation": result.social_observation,
        "pressure_cues": result.pressure_cues,
        "pressure_reasons": result.pressure_reasons,
    }
