from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

try:
    from .abm_state import (
        MODEL_VERSION,
        ActionState,
        EvacuationReadinessState,
        HouseholdState,
        InternalState,
        NavigationState,
        PersonState,
        VehicleState,
        to_plain_dict,
    )
except ImportError:  # pragma: no cover - supports direct script execution.
    from abm_state import (
        MODEL_VERSION,
        ActionState,
        EvacuationReadinessState,
        HouseholdState,
        InternalState,
        NavigationState,
        PersonState,
        VehicleState,
        to_plain_dict,
    )


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(to_plain_dict(payload), f, indent=2, ensure_ascii=False)


def stable_unit(*parts: Any) -> float:
    text = "|".join(str(p) for p in parts)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return int(digest[:16], 16) / float(0xFFFFFFFFFFFFFFFF)


def readiness_threshold(normalcy_bias: float, early_evacuation_tendency: float, needs_assistance: bool) -> float:
    threshold = 4.0 + 1.0 * float(normalcy_bias)
    if float(early_evacuation_tendency) < 0.08:
        threshold -= 0.5
    if needs_assistance:
        threshold -= 0.15
    return round(max(3.0, min(6.0, threshold)), 4)


def stable_range(parts: tuple[Any, ...], bounds: Any, default: float) -> float:
    if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
        lo = float(bounds[0])
        hi = float(bounds[1])
        return lo + stable_unit(*parts) * (hi - lo)
    if bounds is None:
        return float(default)
    return float(bounds)


def stable_bool(parts: tuple[Any, ...], probability: float) -> bool:
    return stable_unit(*parts) < max(0.0, min(1.0, float(probability)))


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    text = str(value).strip().lower()
    if text in {"yes", "true", "1", "y"}:
        return True
    if text in {"no", "false", "0", "n", ""}:
        return False
    return bool(value)


def as_int(value: Any, default: int = 0) -> int:
    try:
        if value in ("", None):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def as_float_or_none(value: Any) -> float | None:
    try:
        if value in ("", None):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_location(location: dict[str, Any] | None) -> dict[str, Any]:
    loc = dict(location or {})
    return {
        "x": as_float_or_none(loc.get("x")),
        "y": as_float_or_none(loc.get("y")),
        "lat": as_float_or_none(loc.get("lat")),
        "lon": as_float_or_none(loc.get("lon")),
        "coordinate_source": loc.get("coordinate_source") or "unknown",
    }


def load_rule_config(path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    payload = load_json(path)
    profiles = payload.get("archetypes", payload) if isinstance(payload, dict) else {}
    if not isinstance(profiles, dict):
        raise ValueError(f"Invalid rule profile file: {path}")
    globals_ = dict(payload.get("global_defaults") or {}) if isinstance(payload, dict) else {}
    return profiles, globals_


def load_rule_profiles(path: Path) -> dict[str, dict[str, Any]]:
    profiles, _ = load_rule_config(path)
    return profiles


def stable_gamma(parts: tuple[Any, ...], shape: float, scale: float) -> float:
    seed_text = "|".join(str(part) for part in parts)
    seed_value = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16], 16)
    return random.Random(seed_value).gammavariate(max(shape, 0.05), max(scale, 0.05))


def stable_normal(parts: tuple[Any, ...], mean_value: float, std_value: float) -> float:
    seed_text = "|".join(str(part) for part in parts)
    seed_value = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16], 16)
    return random.Random(seed_value).normalvariate(mean_value, max(std_value, 0.0))


def person_age(person: dict[str, Any]) -> int | None:
    age = person.get("age")
    if age in ("", None):
        return None
    return as_int(age, default=-1) if as_int(age, default=-1) >= 0 else None


def select_driver(persons: list[dict[str, Any]], has_vehicle: bool) -> str | None:
    if not has_vehicle:
        return None

    def rank(person: dict[str, Any]) -> tuple[int, int, str]:
        age = person_age(person)
        disabled = as_bool(person.get("disabled"))
        adult = age is not None and age >= 16
        senior = age is not None and age >= 75
        # Prefer non-disabled adults, then other adults, then oldest available person.
        return (
            0 if adult and not disabled else 1 if adult else 2,
            1 if senior else 0,
            str(person.get("person_id") or ""),
        )

    candidates = [p for p in persons if person_age(p) is not None and person_age(p) >= 16]
    if not candidates:
        return None
    candidates.sort(key=rank)
    return str(candidates[0].get("person_id"))


def build_person_states(
    persons: list[dict[str, Any]],
    household_by_id: dict[str, dict[str, Any]],
    driver_by_household: dict[str, str | None],
    vehicle_by_household: dict[str, list[dict[str, Any]]],
) -> list[PersonState]:
    states: list[PersonState] = []
    first_vehicle_by_household = {
        hid: str(items[0].get("vehicle_id"))
        for hid, items in vehicle_by_household.items()
        if items
    }
    for person in persons:
        household_id = str(person.get("household_id"))
        household = household_by_id.get(household_id, {})
        age = person_age(person)
        disabled = as_bool(person.get("disabled"))
        is_child = age is not None and age < 18
        is_adult = age is None or age >= 18
        is_elderly = age is not None and age >= 65
        needs_assistance = disabled or (age is not None and (age < 16 or age >= 80))
        driver_person_id = driver_by_household.get(household_id)
        person_id = str(person.get("person_id"))
        assigned_vehicle_id = first_vehicle_by_household.get(household_id)
        states.append(
            PersonState(
                person_id=person_id,
                household_id=household_id,
                age=age,
                sex=person.get("sex"),
                role=person.get("role") or ("child" if is_child else "elderly" if is_elderly else "adult"),
                disabled=disabled,
                is_child=is_child,
                is_adult=is_adult,
                is_elderly=is_elderly,
                can_drive=bool(driver_person_id == person_id),
                needs_assistance=needs_assistance,
                assigned_vehicle_id=assigned_vehicle_id,
                passenger_status="home",
                source_template_id=person.get("source_template_id"),
                extra={
                    "education": person.get("education"),
                    "personal_income": person.get("personal_income"),
                    "household_archetype_id": household.get("archetype_id"),
                },
            )
        )
    return states


def sample_behavior_params(
    household: dict[str, Any],
    profile: dict[str, Any],
    driver_person_id: str | None,
    seed: int,
    rule_globals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rule_globals = dict(rule_globals or {})
    defaults = dict(profile.get("rule_defaults") or profile)
    hid = str(household.get("household_id"))
    base = (seed, hid, household.get("archetype_id"))

    params = {
        "normalcy_bias": round(stable_range(base + ("normalcy_bias",), defaults.get("normalcy_bias"), 0.8), 4),
        "risk_sensitivity": round(stable_range(base + ("risk_sensitivity",), defaults.get("risk_sensitivity"), 0.55), 4),
        "trust_official": round(stable_range(base + ("trust_official",), defaults.get("trust_official"), 0.8), 4),
        "social_influence": round(stable_range(base + ("social_influence",), defaults.get("social_influence"), 0.35), 4),
        "evacuation_threshold": round(stable_range(base + ("evacuation_threshold",), defaults.get("evacuation_threshold"), 4.5), 4),
        "general_alert_delay_min": int(round(stable_range(base + ("general_alert_delay_min",), defaults.get("general_alert_delay_min"), 60))),
        "order_alert_delay_min": int(round(stable_range(base + ("order_alert_delay_min",), defaults.get("order_alert_delay_min"), 30))),
        "route_risk_aversion": round(stable_range(base + ("route_risk_aversion",), defaults.get("route_risk_aversion"), 0.5), 4),
        "early_evacuation_tendency": round(stable_unit(*base, "early_evacuation_tendency"), 4),
    }

    prep_model = dict(rule_globals.get("preparation_time_model") or {})
    prep_mean = float(prep_model.get("base_mean_min", 78.0))
    prep_shape = float(prep_model.get("gamma_shape", 1.5))
    prep_scale = prep_mean / max(prep_shape, 0.05)
    prep_min = stable_gamma(base + ("preparation_time_gamma",), prep_shape, prep_scale)

    household_size = as_int(household.get("household_size"), 1)
    if as_bool(household.get("has_disabled_member")):
        prep_min += float(prep_model.get("disabled_member_add_min", 15.0))
        params["evacuation_threshold"] = round(max(3.0, params["evacuation_threshold"] - 0.15), 4)
    if as_bool(household.get("has_elderly_member")):
        prep_min += float(prep_model.get("elderly_member_add_min", 0.0))
    if as_bool(household.get("has_child_member")):
        prep_min += float(prep_model.get("child_member_add_min", 10.0))
    if household_size > 3:
        prep_min += float(prep_model.get("extra_member_add_min", 5.0)) * (household_size - 3)
    prep_min = max(
        float(prep_model.get("minimum_min", 0.0)),
        min(float(prep_model.get("maximum_min", 300.0)), prep_min),
    )
    params["preparation_time_min"] = int(round(prep_min))
    params["preparation_time_source"] = "grajdura_mean_bounded_gamma_with_household_logistics"

    awareness_model = dict(rule_globals.get("awareness_receptivity_model") or {})
    awareness_mean = float(awareness_model.get("target_mean_min_from_0600", 120.0))
    source_shares = dict(awareness_model.get("source_shares") or {
        "fire_firsthand": 0.446,
        "social_in_person_or_call": 0.434,
        "online_tv_radio": 0.107,
        "official_notice": 0.013,
    })
    source_order = (
        "fire_firsthand",
        "social_in_person_or_call",
        "online_tv_radio",
        "official_notice",
    )
    share_total = sum(max(0.0, float(source_shares.get(source, 0.0))) for source in source_order)
    source_unit = stable_unit(*base, "empirical_awareness_source") * max(share_total, 1.0)
    cumulative = 0.0
    awareness_source = source_order[-1]
    for source in source_order:
        cumulative += max(0.0, float(source_shares.get(source, 0.0)))
        if source_unit <= cumulative:
            awareness_source = source
            break
    source_coefficients = dict(awareness_model.get("source_coefficients_min") or {
        "fire_firsthand": -19.936,
        "social_in_person_or_call": -7.053,
        "online_tv_radio": 0.0,
        "official_notice": 0.0,
    })
    centered_source_effect = sum(
        (max(0.0, float(source_shares.get(source, 0.0))) / max(share_total, 1e-9))
        * float(source_coefficients.get(source, 0.0))
        for source in source_order
    )
    awareness_mean += float(source_coefficients.get(awareness_source, 0.0)) - centered_source_effect
    if as_bool(household.get("has_elderly_member")):
        awareness_mean += float(awareness_model.get("age65_coefficient_min", 33.855)) * (
            1.0 - float(awareness_model.get("reference_elderly_prevalence", 0.4408))
        )
    else:
        awareness_mean -= float(awareness_model.get("age65_coefficient_min", 33.855)) * float(
            awareness_model.get("reference_elderly_prevalence", 0.4408)
        )
    if as_bool(household.get("has_smartphone")):
        awareness_mean += float(awareness_model.get("smartphone_coefficient_min", -29.083)) * (
            1.0 - float(awareness_model.get("reference_smartphone_prevalence", 0.7429))
        )
    else:
        awareness_mean -= float(awareness_model.get("smartphone_coefficient_min", -29.083)) * float(
            awareness_model.get("reference_smartphone_prevalence", 0.7429)
        )
    income = as_float_or_none(household.get("household_income"))
    high_income = income is not None and income >= 50000.0
    income_coef = float(awareness_model.get("income_50k_coefficient_min", -23.480))
    income_reference = float(awareness_model.get("reference_income_50k_prevalence", 0.4942))
    awareness_mean += income_coef * ((1.0 if high_income else 0.0) - income_reference)
    receptive_time = stable_normal(
        base + ("empirical_awareness_time",),
        awareness_mean,
        float(awareness_model.get("residual_std_min", 57.562)),
    )
    receptive_time = max(
        float(awareness_model.get("minimum_min_from_0600", 0.0)),
        min(float(awareness_model.get("maximum_min_from_0600", 480.0)), receptive_time),
    )
    params["empirical_awareness_source"] = awareness_source
    params["empirical_awareness_time_min_from_0600"] = round(receptive_time, 2)
    params["awareness_receptivity_source"] = "grajdura_2021_source_share_regression_and_residual"

    support_probability = float(defaults.get("needs_pickup_probability", 0.0) or 0.0)
    needs_pickup = not as_bool(household.get("has_vehicle")) or driver_person_id is None
    needs_mobility_support = (
        needs_pickup
        or as_bool(household.get("has_disabled_member"))
        or stable_bool(base + ("needs_mobility_support",), support_probability)
    )
    params["evacuation_threshold"] = readiness_threshold(
        normalcy_bias=params["normalcy_bias"],
        early_evacuation_tendency=params["early_evacuation_tendency"],
        needs_assistance=needs_mobility_support,
    )
    params["needs_pickup"] = bool(needs_pickup)
    params["needs_mobility_support"] = bool(needs_mobility_support)
    params["needs_pickup_probability"] = support_probability
    params["decision_source"] = "evidence_informed_rule_gate_parameters"
    return params


def build_household_states(
    households: list[dict[str, Any]],
    persons_by_household: dict[str, list[dict[str, Any]]],
    vehicle_by_household: dict[str, list[dict[str, Any]]],
    rule_profiles: dict[str, dict[str, Any]],
    seed: int,
    time_step_minutes: int,
    rule_globals: dict[str, Any] | None = None,
) -> tuple[list[HouseholdState], dict[str, str | None]]:
    states: list[HouseholdState] = []
    driver_by_household: dict[str, str | None] = {}

    for household in households:
        hid = str(household.get("household_id"))
        people = persons_by_household.get(hid, [])
        has_vehicle = as_bool(household.get("has_vehicle"))
        driver_person_id = select_driver(people, has_vehicle=has_vehicle)
        driver_by_household[hid] = driver_person_id

        archetype_id = household.get("archetype_id") or "vehicle_phone_independent"
        profile = rule_profiles.get(archetype_id) or rule_profiles.get("vehicle_phone_independent") or {}
        behavior_params = sample_behavior_params(
            household,
            profile,
            driver_person_id,
            seed,
            rule_globals=rule_globals,
        )
        threshold = float(behavior_params["evacuation_threshold"])
        prep_min = int(behavior_params["preparation_time_min"])
        prep_steps = max(0, int(round(prep_min / max(1, time_step_minutes))))
        has_driver = driver_person_id is not None
        needs_assistance = bool(behavior_params.get("needs_mobility_support") or not has_vehicle or not has_driver)
        vehicle_ids = [str(v.get("vehicle_id")) for v in vehicle_by_household.get(hid, [])]
        person_ids = [str(p.get("person_id")) for p in people]

        independent_evacuation = bool(has_vehicle and has_driver)
        evacuation_capacity = {
            "independent_evacuation": independent_evacuation,
            "vehicle_ownership": bool(has_vehicle),
            "smartphone_ownership": as_bool(household.get("has_smartphone")),
            "driver_available": bool(has_driver),
        }

        states.append(
            HouseholdState(
                household_id=hid,
                archetype_id=str(archetype_id),
                home_building_id=str(household.get("home_building_id")) if household.get("home_building_id") is not None else None,
                home_location=normalize_location(household.get("home_location")),
                person_ids=person_ids,
                vehicle_ids=vehicle_ids,
                driver_person_id=driver_person_id,
                household_size=as_int(household.get("household_size"), len(person_ids)),
                household_type=household.get("household_type"),
                household_income=as_float_or_none(household.get("household_income")),
                num_vehicles=as_int(household.get("num_vehicles"), len(vehicle_ids)),
                has_vehicle=has_vehicle,
                has_smartphone=as_bool(household.get("has_smartphone")),
                has_internet=as_bool(household.get("has_internet")),
                has_disabled_member=as_bool(household.get("has_disabled_member")),
                has_elderly_member=as_bool(household.get("has_elderly_member")),
                has_child_member=as_bool(household.get("has_child_member")),
                needs_assistance=needs_assistance,
                evacuation_capacity=evacuation_capacity,
                behavior_params=behavior_params,
                internal_state=InternalState(
                    normalcy_bias=float(behavior_params["normalcy_bias"]),
                    current_goal="Maintain safety and assess the wildfire situation.",
                ),
                action_state=ActionState(
                    responsible_for_others_now=bool(
                        as_bool(household.get("has_child_member"))
                        or as_bool(household.get("has_elderly_member"))
                        or as_bool(household.get("has_disabled_member"))
                    )
                ),
                readiness=EvacuationReadinessState(
                    evacuation_threshold=threshold,
                    preparation_remaining_steps=prep_steps,
                    preparation_remaining_min=prep_min,
                    early_evacuation_tendency=float(behavior_params["early_evacuation_tendency"]),
                ),
                status="UNAWARE",
                source_template_id=household.get("source_template_id"),
                extra={
                    **dict(household.get("extra") or {}),
                    "rule_profile_description": profile.get("description"),
                    "time_step_minutes": time_step_minutes,
                },
            )
        )

    return states, driver_by_household


def build_vehicle_states(
    vehicles: list[dict[str, Any]],
    driver_by_household: dict[str, str | None],
    vehicle_weight: float = 1.0,
) -> list[VehicleState]:
    states: list[VehicleState] = []
    for vehicle in vehicles:
        hid = str(vehicle.get("household_id"))
        origin = normalize_location(vehicle.get("origin"))
        passenger_ids = [str(p) for p in vehicle.get("occupants", [])]
        passenger_count = len(passenger_ids)
        states.append(
            VehicleState(
                vehicle_id=str(vehicle.get("vehicle_id")),
                household_id=hid,
                origin=origin,
                current_location=dict(origin),
                driver_person_id=driver_by_household.get(hid),
                passenger_person_ids=passenger_ids,
                passenger_count=passenger_count,
                capacity=max(2, passenger_count),
                status="NOT_DEPARTED",
                route_preference=vehicle.get("route_preference") or "time_risk_balanced",
                destination_preference=vehicle.get("destination_preference"),
                vehicle_weight=float(vehicle_weight),
                navigation_state=NavigationState(mode="drive"),
                extra={
                    "source_state": vehicle.get("state"),
                    "expected_vehicle_weight": float(vehicle_weight),
                },
            )
        )
    return states


def write_household_index(path: Path, households: list[HouseholdState]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "household_id",
        "archetype_id",
        "home_building_id",
        "home_x",
        "home_y",
        "home_lat",
        "home_lon",
        "household_size",
        "has_vehicle",
        "has_smartphone",
        "needs_assistance",
        "needs_pickup",
        "needs_mobility_support",
        "driver_person_id",
        "vehicle_count",
        "evacuation_threshold",
        "preparation_time_min",
        "normalcy_bias",
        "risk_sensitivity",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for household in households:
            loc = household.home_location
            writer.writerow(
                {
                    "household_id": household.household_id,
                    "archetype_id": household.archetype_id,
                    "home_building_id": household.home_building_id,
                    "home_x": loc.get("x"),
                    "home_y": loc.get("y"),
                    "home_lat": loc.get("lat"),
                    "home_lon": loc.get("lon"),
                    "household_size": household.household_size,
                    "has_vehicle": household.has_vehicle,
                    "has_smartphone": household.has_smartphone,
                    "needs_assistance": household.needs_assistance,
                    "needs_pickup": household.behavior_params.get("needs_pickup"),
                    "needs_mobility_support": household.behavior_params.get("needs_mobility_support"),
                    "driver_person_id": household.driver_person_id,
                    "vehicle_count": len(household.vehicle_ids),
                    "evacuation_threshold": household.readiness.evacuation_threshold,
                    "preparation_time_min": household.readiness.preparation_remaining_min,
                    "normalcy_bias": household.internal_state.normalcy_bias,
                    "risk_sensitivity": household.behavior_params.get("risk_sensitivity"),
                }
            )


def summarize(
    household_states: list[HouseholdState],
    person_states: list[PersonState],
    vehicle_states: list[VehicleState],
    rule_profile_path: Path,
    time_step_minutes: int,
) -> dict[str, Any]:
    prep_times = [h.readiness.preparation_remaining_min for h in household_states]
    thresholds = [h.readiness.evacuation_threshold for h in household_states]
    return {
        "model_version": MODEL_VERSION,
        "rule_profile_path": str(rule_profile_path),
        "time_step_minutes": time_step_minutes,
        "persons": len(person_states),
        "households": len(household_states),
        "vehicles": len(vehicle_states),
        "vehicle_weight": 1.0,
        "archetype_counts": dict(Counter(h.archetype_id for h in household_states).most_common()),
        "households_with_vehicle": sum(1 for h in household_states if h.has_vehicle),
        "households_without_vehicle": sum(1 for h in household_states if not h.has_vehicle),
        "households_with_driver": sum(1 for h in household_states if h.driver_person_id),
        "households_needing_assistance": sum(1 for h in household_states if h.needs_assistance),
        "households_needing_pickup": sum(1 for h in household_states if h.behavior_params.get("needs_pickup")),
        "households_needing_mobility_support": sum(1 for h in household_states if h.behavior_params.get("needs_mobility_support")),
        "households_with_smartphone": sum(1 for h in household_states if h.has_smartphone),
        "persons_needing_assistance": sum(1 for p in person_states if p.needs_assistance),
        "drivers": sum(1 for p in person_states if p.can_drive),
        "preparation_time_min": {
            "mean": round(mean(prep_times), 2) if prep_times else None,
            "min": min(prep_times) if prep_times else None,
            "max": max(prep_times) if prep_times else None,
        },
        "evacuation_threshold": {
            "mean": round(mean(thresholds), 3) if thresholds else None,
            "min": round(min(thresholds), 3) if thresholds else None,
            "max": round(max(thresholds), 3) if thresholds else None,
        },
        "coordinate_source_counts": dict(Counter(h.home_location.get("coordinate_source", "unknown") for h in household_states)),
        "outputs": [
            "household_states.json",
            "person_states.json",
            "vehicle_states.json",
            "household_state_index.csv",
            "abm_initial_state_summary.json",
        ],
    }


def build_initial_state(
    population_dir: Path,
    rule_profile_path: Path,
    output_dir: Path,
    seed: int = 42,
    time_step_minutes: int = 15,
) -> dict[str, Any]:
    households = load_json(population_dir / "synthetic_households.json")
    persons = load_json(population_dir / "synthetic_persons.json")
    vehicles = load_json(population_dir / "synthetic_vehicles.json")
    rule_profiles, rule_globals = load_rule_config(rule_profile_path)

    household_by_id = {str(h["household_id"]): h for h in households}
    persons_by_household: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for person in persons:
        persons_by_household[str(person.get("household_id"))].append(person)

    vehicle_by_household: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for vehicle in vehicles:
        vehicle_by_household[str(vehicle.get("household_id"))].append(vehicle)

    household_states, driver_by_household = build_household_states(
        households=households,
        persons_by_household=persons_by_household,
        vehicle_by_household=vehicle_by_household,
        rule_profiles=rule_profiles,
        seed=seed,
        time_step_minutes=time_step_minutes,
        rule_globals=rule_globals,
    )
    person_states = build_person_states(
        persons=persons,
        household_by_id=household_by_id,
        driver_by_household=driver_by_household,
        vehicle_by_household=vehicle_by_household,
    )
    vehicle_states = build_vehicle_states(vehicles, driver_by_household)

    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(output_dir / "household_states.json", household_states)
    save_json(output_dir / "person_states.json", person_states)
    save_json(output_dir / "vehicle_states.json", vehicle_states)
    write_household_index(output_dir / "household_state_index.csv", household_states)
    summary = summarize(
        household_states=household_states,
        person_states=person_states,
        vehicle_states=vehicle_states,
        rule_profile_path=rule_profile_path,
        time_step_minutes=time_step_minutes,
    )
    save_json(output_dir / "abm_initial_state_summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Build rule-based ABM initial states from the synthetic Camp Fire population.")
    parser.add_argument("--population-dir", type=Path, required=True)
    parser.add_argument("--rule-profiles", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--time-step-minutes", type=int, default=15)
    args = parser.parse_args()

    summary = build_initial_state(
        population_dir=args.population_dir,
        rule_profile_path=args.rule_profiles,
        output_dir=args.output_dir,
        seed=args.seed,
        time_step_minutes=args.time_step_minutes,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
