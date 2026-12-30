from __future__ import annotations

from .schema import ArchetypeRule, Household


DEFAULT_ARCHETYPES: dict[str, ArchetypeRule] = {
    "disabled_no_vehicle_no_phone": ArchetypeRule(
        archetype_id="disabled_no_vehicle_no_phone",
        description="Mobility-limited household without private vehicle or smartphone access.",
        llm_persona_template=(
            "You are a mobility-limited Paradise resident without reliable vehicle access "
            "or smartphone alerts. You are likely to need direct help before evacuating."
        ),
        rule_defaults={
            "normalcy_bias": (0.75, 0.95),
            "risk_sensitivity": (0.25, 0.55),
            "general_alert_delay_min": (90, 240),
            "order_alert_delay_min": (30, 120),
            "evacuation_threshold": (4.8, 6.0),
            "preparation_time_min": (45, 120),
            "needs_pickup_probability": 0.85,
        },
    ),
    "no_vehicle_phone_needs_pickup": ArchetypeRule(
        archetype_id="no_vehicle_phone_needs_pickup",
        description="Household with phone access but no private evacuation vehicle.",
        llm_persona_template=(
            "You are a Paradise resident who can receive alerts but does not have "
            "a reliable private vehicle. You may seek pickup, follow others, or walk only if necessary."
        ),
        rule_defaults={
            "normalcy_bias": (0.55, 0.85),
            "risk_sensitivity": (0.35, 0.70),
            "general_alert_delay_min": (0, 60),
            "order_alert_delay_min": (0, 45),
            "evacuation_threshold": (4.0, 5.4),
            "preparation_time_min": (30, 90),
            "needs_pickup_probability": 0.65,
        },
    ),
    "elderly_vehicle_phone": ArchetypeRule(
        archetype_id="elderly_vehicle_phone",
        description="Older household with vehicle and smartphone access.",
        llm_persona_template=(
            "You are an older Paradise resident with a vehicle and phone access. "
            "You can evacuate independently but may take longer to prepare."
        ),
        rule_defaults={
            "normalcy_bias": (0.55, 0.85),
            "risk_sensitivity": (0.35, 0.75),
            "general_alert_delay_min": (0, 45),
            "order_alert_delay_min": (0, 30),
            "evacuation_threshold": (3.8, 5.2),
            "preparation_time_min": (30, 75),
            "needs_pickup_probability": 0.10,
        },
    ),
    "vulnerable_vehicle_no_phone": ArchetypeRule(
        archetype_id="vulnerable_vehicle_no_phone",
        description="Vehicle-owning vulnerable household without smartphone access.",
        llm_persona_template=(
            "You are a vulnerable Paradise household with a vehicle but limited smartphone access. "
            "You can evacuate by vehicle, but official information may reach you late."
        ),
        rule_defaults={
            "normalcy_bias": (0.65, 0.90),
            "risk_sensitivity": (0.30, 0.65),
            "general_alert_delay_min": (90, 240),
            "order_alert_delay_min": (30, 120),
            "evacuation_threshold": (4.2, 5.7),
            "preparation_time_min": (30, 90),
            "needs_pickup_probability": 0.10,
        },
    ),
    "vehicle_no_phone_independent": ArchetypeRule(
        archetype_id="vehicle_no_phone_independent",
        description="Vehicle-owning household without smartphone access and no major mobility constraints.",
        llm_persona_template=(
            "You are a Paradise resident with a private vehicle but limited smartphone access. "
            "You may rely more on visible cues, neighbors, or direct official contact."
        ),
        rule_defaults={
            "normalcy_bias": (0.55, 0.90),
            "risk_sensitivity": (0.30, 0.70),
            "general_alert_delay_min": (60, 180),
            "order_alert_delay_min": (30, 120),
            "evacuation_threshold": (3.9, 5.5),
            "preparation_time_min": (20, 70),
            "needs_pickup_probability": 0.03,
        },
    ),
    "vehicle_phone_family_with_children": ArchetypeRule(
        archetype_id="vehicle_phone_family_with_children",
        description="Vehicle-owning household with children and phone access.",
        llm_persona_template=(
            "You are a Paradise household with children, a vehicle, and phone access. "
            "You pay attention to family coordination and may need extra preparation time."
        ),
        rule_defaults={
            "normalcy_bias": (0.45, 0.80),
            "risk_sensitivity": (0.45, 0.85),
            "general_alert_delay_min": (0, 45),
            "order_alert_delay_min": (0, 30),
            "evacuation_threshold": (3.6, 5.0),
            "preparation_time_min": (25, 70),
            "needs_pickup_probability": 0.05,
        },
    ),
    "vehicle_phone_independent": ArchetypeRule(
        archetype_id="vehicle_phone_independent",
        description="Vehicle-owning household with phone access and no major mobility constraints.",
        llm_persona_template=(
            "You are a Paradise resident with phone access and a private vehicle. "
            "You can evacuate independently once the situation feels serious enough."
        ),
        rule_defaults={
            "normalcy_bias": (0.45, 0.85),
            "risk_sensitivity": (0.35, 0.80),
            "general_alert_delay_min": (0, 45),
            "order_alert_delay_min": (0, 30),
            "evacuation_threshold": (3.5, 5.2),
            "preparation_time_min": (15, 60),
            "needs_pickup_probability": 0.02,
        },
    ),
}


def classify_household(household: Household) -> str:
    if household.has_disabled_member and not household.has_vehicle and not household.has_smartphone:
        return "disabled_no_vehicle_no_phone"
    if not household.has_vehicle and household.has_smartphone:
        return "no_vehicle_phone_needs_pickup"
    if household.has_vehicle and not household.has_smartphone and (
        household.has_disabled_member or household.has_elderly_member
    ):
        return "vulnerable_vehicle_no_phone"
    if household.has_vehicle and not household.has_smartphone:
        return "vehicle_no_phone_independent"
    if household.has_elderly_member and household.has_vehicle and household.has_smartphone:
        return "elderly_vehicle_phone"
    if household.has_child_member and household.has_vehicle and household.has_smartphone:
        return "vehicle_phone_family_with_children"
    if household.has_vehicle and household.has_smartphone:
        return "vehicle_phone_independent"
    if not household.has_vehicle:
        return "no_vehicle_phone_needs_pickup"
    return "vehicle_phone_independent"
