from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Person:
    person_id: str
    household_id: str
    age: int | None = None
    sex: str | None = None
    disabled: bool = False
    education: str | None = None
    personal_income: float | None = None
    role: str = "adult"
    source_template_id: str | None = None


@dataclass
class BehaviorParams:
    normalcy_bias: float
    risk_sensitivity: float
    general_alert_delay_min: int
    order_alert_delay_min: int
    evacuation_threshold: float
    preparation_time_min: int
    needs_pickup: bool = False


@dataclass
class Household:
    household_id: str
    source_template_id: str | None = None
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
    home_building_id: str | None = None
    home_location: dict[str, float | None] = field(default_factory=lambda: {"lat": None, "lon": None})
    archetype_id: str | None = None
    behavior_params: BehaviorParams | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class VehicleAgent:
    vehicle_id: str
    household_id: str
    occupants: list[str] = field(default_factory=list)
    departure_time: str | None = None
    origin: dict[str, float | None] = field(default_factory=lambda: {"lat": None, "lon": None})
    destination_preference: str | None = None
    route_preference: str = "time_risk_balanced"
    state: str = "not_departed"


@dataclass
class HouseholdRuntimeState:
    household_id: str
    awareness_score: float = 0.0
    readiness_score: float = 0.0
    state: str = "UNAWARE"
    received_general_alert: bool = False
    received_evacuation_order: bool = False
    preparation_remaining_min: int | None = None
    needs_assistance: bool = False
    assigned_helper_household_id: str | None = None


@dataclass(frozen=True)
class ArchetypeRule:
    archetype_id: str
    description: str
    rule_defaults: dict[str, Any]
    llm_persona_template: str = ""

