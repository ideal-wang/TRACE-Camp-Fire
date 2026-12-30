"""The offline preparation rule for the resident example in S6."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any


@dataclass
class ActionState:
    current_physical_action: str = "STAY"
    # STAY / EVACUATE_DRIVE / EVACUATE_FOOT / FOLLOW

    current_coordination_mode: str = "none"
    # none / request_pickup / pickup / regroup / warn / ask_info

    current_target_agent_id: str | None = None
    current_leader_agent_id: str | None = None
    current_destination_name: str | None = None
    current_destination_type: str | None = None

    last_physical_action: str = "STAY"
    last_coordination_mode: str = "none"

    current_action_phase: str = "idle"
    # idle / moving / waiting / following / sheltering

    with_family_now: bool = False
    responsible_for_others_now: bool = False


@dataclass
class FinalActionPlan:
    agent_id: str
    time_str: str
    hazard_level: str
    primary_goal: str
    current_goal: str
    subjective_impression: str
    world_assessment: str
    mobility_action: str
    reasoning: str
    communication: dict[str, Any] | None = None
    tool_info: dict[str, Any] | None = None
    destination_name: str | None = None
    destination_type: str | None = None
    navigation_decision: str = "NONE"
    navigation_reason: str = ""
    continue_evacuation: bool = False
    internal_state: dict[str, Any] | None = None
    log_text: str = ""


@dataclass
class EvacuationReadinessState:
    """
    Lightweight evidence-accumulation state for realistic evacuation timing.

    awareness_score: how much the agent knows that a wildfire exists.
    readiness_score: accumulated pressure toward physical departure.
    evacuation_threshold: heterogeneous threshold; higher means later evacuation.
    preparation_remaining_steps: delay between deciding to leave and actually entering the road network.
    """
    awareness_score: float = 0.0
    readiness_score: float = 0.0
    evacuation_threshold: float = 2.8
    preparation_remaining_steps: int = 0
    preparation_initialized: bool = False
    early_evacuation_tendency: float = 0.0
    last_trigger_reason: str = ""


class TeacherRules:
    """Authored decision methods operating on one replayed agent state."""

    def can_evacuate_independently(self) -> bool:
        return bool(self.evacuation_capacity.get("independent_evacuation", True))

    def has_vehicle(self) -> bool:
        return bool(self.evacuation_capacity.get("vehicle_ownership", False))

    def needs_assistance(self) -> bool:
        return not self.can_evacuate_independently()


    def _stable_unit_random(self, salt: str = "") -> float:
        """
        Deterministic pseudo-random number in [0, 1).
        The value is stable for the same agent_id and salt.
        """
        key = f"{self.id}-{salt}"
        h = hashlib.md5(key.encode("utf-8")).hexdigest()
        return int(h[:8], 16) / 0xFFFFFFFF

    def _initialize_pre_evacuation_delay(self, gate_info: dict[str, Any]) -> int:
        """Delay between deciding to leave and entering the road network.

        The offset in this offline model is three 15-minute steps before modifiers and caps.
        """
        DELAY_OFFSET = 3  # +45 min baseline delay

        has_order = bool(gate_info.get("has_order", False))
        adjacent_fire = bool(gate_info.get("adjacent_fire", False))
        fire_dist = float(gate_info.get("fire_dist_km", 999.0) or 999.0)
        has_warning = bool(gate_info.get("has_warning", False))

        if has_order or adjacent_fire or fire_dist <= 2.0:
            base = 0
        elif has_warning and fire_dist <= 5.0:
            base = 0
        elif fire_dist <= 5.0:
            base = 1
        else:
            base = 2

        base += DELAY_OFFSET

        hetero = int(round(self._stable_unit_random("pre_evac_delay") * 1))

        extra = 0
        if self.has_vehicle() and self.relationships_by_id:
            extra += 1
        if self.needs_assistance():
            extra += 1
        if self.evacuation_readiness.early_evacuation_tendency < 0.08:
            extra -= 1

        delay = max(0, int(base + hetero + extra))

        # Caps (also shifted by DELAY_OFFSET to preserve spread)
        if has_order or adjacent_fire or fire_dist <= 2.0:
            delay = min(delay, 1 + DELAY_OFFSET)
        else:
            delay = min(delay, 3 + DELAY_OFFSET)
        return delay

    def _apply_pre_evacuation_delay_from_plan(self, plan: FinalActionPlan) -> bool:
        """Apply or continue the pre-evacuation preparation delay.

        Once an agent has entered PREPARING_TO_EVACUATE, the
        preparation process should not be cancelled merely because the next LLM
        action text says STAY/ask_info.  Otherwise agents can oscillate between
        preparing and normal status, delaying road entry.
        """
        if self.status == "EVACUATING" or self.is_moving:
            return False

        is_evac_plan = plan.mobility_action in {"EVACUATE_DRIVE", "EVACUATE_FOOT"}
        already_preparing = (
            self.status == "PREPARING_TO_EVACUATE"
            and self.evacuation_readiness.preparation_initialized
            and self.evacuation_readiness.preparation_remaining_steps > 0
        )

        if not is_evac_plan and not already_preparing:
            return False

        gate_info = {}
        if isinstance(plan.tool_info, dict):
            gate_info = plan.tool_info.get("evacuation_gate", {}) or {}

        if is_evac_plan and not self.evacuation_readiness.preparation_initialized:
            self.evacuation_readiness.preparation_remaining_steps = self._initialize_pre_evacuation_delay(gate_info)
            self.evacuation_readiness.preparation_initialized = True

        if self.evacuation_readiness.preparation_remaining_steps > 0:
            self.evacuation_readiness.preparation_remaining_steps -= 1
            self.status = "PREPARING_TO_EVACUATE"
            self.is_moving = False
            self.action_state.current_physical_action = "STAY"
            self.action_state.current_coordination_mode = "ask_info"
            self.action_state.current_action_phase = "preparing"
            return True

        return False
