from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any


MODEL_VERSION = "rule_abm_state_v5"


@dataclass
class InternalState:
    """Household behavior state."""

    panic_level: float = 0.0
    normalcy_bias: float = 0.8
    confusion: float = 0.0
    health: int = 100
    stamina: int = 100
    primary_goal: str = "Ensure the life safety of myself and my family."
    current_goal: str = "Maintain safety and assess the situation."
    internal_thought: str = ""
    subjective_impression: str = "No clear danger perceived yet."
    world_assessment: str = "Everything seems normal for now."


@dataclass
class ActionState:
    """Structured action state aligned with the LLM-agent labels."""

    current_physical_action: str = "STAY"
    current_coordination_mode: str = "none"
    current_target_household_id: str | None = None
    current_target_person_id: str | None = None
    current_leader_household_id: str | None = None
    current_leader_vehicle_id: str | None = None
    current_destination_name: str | None = None
    current_destination_type: str | None = None
    last_physical_action: str = "STAY"
    last_coordination_mode: str = "none"
    current_action_phase: str = "idle"
    with_family_now: bool = False
    responsible_for_others_now: bool = False


@dataclass
class NavigationState:
    """Vehicle/household navigation state compatible with the old road engine."""

    active: bool = False
    mode: str | None = None
    destination_name: str | None = None
    destination_type: str | None = None
    destination_lat: float | None = None
    destination_lon: float | None = None
    planned_at: str | None = None
    last_replan_reason: str | None = None
    replan_count: int = 0
    next_waypoint_idx: int = 0
    route_distance_m: float | None = None
    route_eta_min: float | None = None
    route_edges: list[dict[str, Any]] = field(default_factory=list)
    current_edge_id: str | None = None
    current_edge_index: int = 0
    current_road_name: str | None = None
    distance_on_edge_m: float = 0.0


@dataclass
class EvacuationReadinessState:
    """Evidence-accumulation gate inherited from the agent logic."""

    awareness_score: float = 0.0
    readiness_score: float = 0.0
    evacuation_threshold: float = 4.5
    preparation_remaining_steps: int = 0
    preparation_remaining_min: int = 0
    preparation_initialized: bool = False
    early_evacuation_tendency: float = 0.0
    last_trigger_reason: str = ""


@dataclass
class PersonCognitionState:
    """Individual wildfire cognition; it does not directly create road demand."""

    awareness_score: float = 0.0
    risk_perception: float = 0.0
    readiness_score: float = 0.0
    evacuation_intention: float = 0.0
    intention_state: str = "MONITOR"
    evacuation_threshold: float = 4.5
    preparation_remaining_steps: int = 0
    preparation_remaining_min: int = 0
    preparation_initialized: bool = False
    preferred_destination: str | None = None
    willingness_to_help: float = 0.0
    first_awareness_time: str | None = None
    intention_time: str | None = None
    ready_time: str | None = None


@dataclass
class PersonCoordinationState:
    """Household-resource assignment kept separate from individual intention."""

    status: str = "HOME"
    assigned_vehicle_id: str | None = None
    assigned_driver_person_id: str | None = None
    caregiver_person_id: str | None = None
    is_household_coordinator: bool = False
    boarded_time: str | None = None
    departure_time: str | None = None


@dataclass
class PersonState:
    person_id: str
    household_id: str
    age: int | None = None
    sex: str | None = None
    role: str = "adult"
    disabled: bool = False
    is_child: bool = False
    is_adult: bool = True
    is_elderly: bool = False
    can_drive: bool = False
    needs_assistance: bool = False
    assigned_vehicle_id: str | None = None
    passenger_status: str = "home"
    behavior_params: dict[str, Any] = field(default_factory=dict)
    internal_state: InternalState = field(default_factory=InternalState)
    cognition: PersonCognitionState = field(default_factory=PersonCognitionState)
    coordination: PersonCoordinationState = field(default_factory=PersonCoordinationState)
    source_template_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class HouseholdState:
    household_id: str
    archetype_id: str
    home_building_id: str | None
    home_location: dict[str, Any]
    person_ids: list[str] = field(default_factory=list)
    vehicle_ids: list[str] = field(default_factory=list)
    driver_person_id: str | None = None
    household_size: int = 0
    household_type: str | None = None
    household_income: float | None = None
    num_vehicles: int = 0
    has_vehicle: bool = False
    has_smartphone: bool = False
    has_internet: bool = False
    has_disabled_member: bool = False
    has_elderly_member: bool = False
    has_child_member: bool = False
    needs_assistance: bool = False
    evacuation_capacity: dict[str, bool] = field(default_factory=dict)
    behavior_params: dict[str, Any] = field(default_factory=dict)
    internal_state: InternalState = field(default_factory=InternalState)
    action_state: ActionState = field(default_factory=ActionState)
    readiness: EvacuationReadinessState = field(default_factory=EvacuationReadinessState)
    status: str = "UNAWARE"
    received_general_alert: bool = False
    received_evacuation_warning: bool = False
    received_evacuation_order: bool = False
    received_neighbor_warning: bool = False
    first_general_alert_time: str | None = None
    first_warning_time: str | None = None
    first_order_time: str | None = None
    first_neighbor_warning_time: str | None = None
    social_warning_count: int = 0
    assigned_helper_household_id: str | None = None
    assigned_pickup_vehicle_id: str | None = None
    evacuation_decision_time: str | None = None
    preparation_started_time: str | None = None
    departure_time: str | None = None
    arrival_time: str | None = None
    source_template_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class VehicleState:
    vehicle_id: str
    household_id: str
    origin: dict[str, Any]
    current_location: dict[str, Any]
    driver_person_id: str | None = None
    passenger_person_ids: list[str] = field(default_factory=list)
    passenger_count: int = 0
    capacity: int = 4
    status: str = "NOT_DEPARTED"
    route_preference: str = "time_risk_balanced"
    destination_preference: str | None = None
    destination_name: str | None = None
    destination_type: str | None = None
    departure_time: str | None = None
    arrival_time: str | None = None
    vehicle_weight: float = 1.0
    navigation_state: NavigationState = field(default_factory=NavigationState)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class InteractionEvent:
    step: int
    time: str
    event_type: str
    source_household_id: str | None = None
    target_household_id: str | None = None
    source_vehicle_id: str | None = None
    target_vehicle_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


def to_plain_dict(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, list):
        return [to_plain_dict(item) for item in value]
    if isinstance(value, tuple):
        return [to_plain_dict(item) for item in value]
    if isinstance(value, dict):
        return {str(k): to_plain_dict(v) for k, v in value.items()}
    return value
