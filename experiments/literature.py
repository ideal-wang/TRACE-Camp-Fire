"""Literature-derived household behavior models used in the Paradise comparison."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import gzip
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean, median
from typing import Any


TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DEFAULT_START = "2018-11-08 06:30:00"
DEFAULT_END = "2018-11-08 14:30:00"
INPUTS = Path(__file__).resolve().parent / "literature_inputs"
DEFAULT_ROXBOROUGH_DATA = INPUTS / "roxborough2023_empirical_delays.json"
DEFAULT_AGENTSOZ_ASSIGNMENT_PROFILE = INPUTS / "agentsoz2023_castlemaine_assignment_profile.json"
DEFAULT_BELOGLAZOV_FIRE_CACHE = INPUTS / "beloglazov2016_campfire_trigger_context.json.gz"
DEFAULT_AGENTSOZ_CUE_CACHE = INPUTS / "agentsoz2023_campfire_cue_context.json.gz"


BASELINE_SPECS: dict[str, dict[str, Any]] = {
    "pishahang2025_wise_epif_poisson": {
        "family": "pishahang_2025_wise_epif_poisson",
        "evidence_family": "grajdura_camp_fire_survey_derived",
        "title": "A Bayesian agent-based model and software for wildfire safe evacuation planning and management",
        "doi": "10.1177/1748006X241259215",
        "native_case": "2018 Camp Fire, Paradise, California",
        "native_platform": "WiSE web GIS with Bayesian network and agent-based traffic simulation",
        "behavior_rule": "Published 300 m cell E-PIF time penalties with independent agent-level Poisson-process waiting times",
        "runtime_scope": "common_environment_camp_fire_epif_poisson_behavior_and_destination_port",
        "claim_tier": "published_camp_fire_mechanism_port_same_evidence_family_as_grajdura",
    },
    "agentsoz2023_castlemaine": {
        "family": "singh_2023_agentsoz_self_evacuation_archetypes",
        "title": "Modelling self-evacuation archetypes to improve wildfire evacuation traffic simulations: A regional case study",
        "doi": "10.36334/modsim.2023.singh54",
        "native_case": "Hypothetical Castlemaine-region wildfire, Victoria, Australia",
        "native_platform": "AgentSoz EES/SEEKER with Jill BDI, MATSim, and Phoenix RapidFire",
        "behavior_rule": "Published two-threshold archetype BDI response with fire/smoke/ember and official-message percepts",
        "runtime_scope": "common_environment_dynamic_archetype_behavior_pickup_and_destination_port",
        "claim_tier": "full_behavior_port_with_declared_demographic_and_percept_mapping",
    },
    "grajdura2022": {
        "family": "grajdura_2022_camp_fire",
        "title": "Fast-moving dire wildfire evacuation simulation",
        "doi": "10.1016/j.trd.2022.103190",
        "native_case": "2018 Camp Fire, Paradise and nearby communities",
        "native_platform": "NetLogo",
        "native_agent_count": 200,
        "behavior_rule": "Published OLS awareness and departure equations (Table 6)",
        "runtime_scope": "common_environment_behavior_and_destination_port",
    },
    "iabwem2022_zero": {
        "family": "siam_2022_iabwem",
        "title": "An interdisciplinary agent-based multimodal wildfire evacuation model",
        "doi": "10.1016/j.trd.2021.103147",
        "native_case": "2018 Mati wildfire, Greece",
        "native_platform": "NetLogo",
        "behavior_rule": "MCMC evacuation participation with simultaneous zero-milling departure",
        "runtime_scope": "common_environment_behavior_mode_and_destination_port",
    },
    "iabwem2022_rayleigh": {
        "family": "siam_2022_iabwem",
        "title": "An interdisciplinary agent-based multimodal wildfire evacuation model",
        "doi": "10.1016/j.trd.2021.103147",
        "native_case": "2018 Mati wildfire, Greece",
        "native_platform": "NetLogo",
        "behavior_rule": "MCMC evacuation participation with published 15-50 min Rayleigh milling range",
        "runtime_scope": "common_environment_behavior_mode_and_destination_port",
    },
    "beloglazov2016_dynamic": {
        "family": "beloglazov_2016_dynamic_factors",
        "title": "Simulation of Wildfire Evacuation with Dynamic Factors and Model Composition",
        "doi": "10.1016/j.simpat.2015.10.002",
        "native_case": "Basin, Montrose, and Tremont wildfire scenarios, Victoria, Australia",
        "native_platform": "IBM Evacuation Planner with SUMO",
        "behavior_rule": "Published mutually exclusive trigger groups, decision delays, and Rayleigh preparation modes (Table 2)",
        "runtime_scope": "common_environment_dynamic_fire_trigger_behavior_and_destination_port",
        "claim_tier": "full_behavior_port_with_declared_spatial_mapping",
    },
    "beloglazov2016_static_basin": {
        "family": "beloglazov_2016_static_rayleigh",
        "title": "Simulation of Wildfire Evacuation with Dynamic Factors and Model Composition",
        "doi": "10.1016/j.simpat.2015.10.002",
        "native_case": "Basin static comparison",
        "native_platform": "IBM Evacuation Planner with SUMO",
        "behavior_rule": "Published global Rayleigh departure distribution, sigma=148 min, with 85% participation",
        "runtime_scope": "common_environment_static_departure_and_destination_port",
        "claim_tier": "full_behavior_port",
    },
    "beloglazov2016_static_tremont": {
        "family": "beloglazov_2016_static_rayleigh",
        "title": "Simulation of Wildfire Evacuation with Dynamic Factors and Model Composition",
        "doi": "10.1016/j.simpat.2015.10.002",
        "native_case": "Tremont static comparison",
        "native_platform": "IBM Evacuation Planner with SUMO",
        "behavior_rule": "Published global Rayleigh departure distribution, sigma=160 min, with 85% participation",
        "runtime_scope": "common_environment_static_departure_and_destination_port",
        "claim_tier": "full_behavior_port",
    },
    "beloglazov2016_static_montrose": {
        "family": "beloglazov_2016_static_rayleigh",
        "title": "Simulation of Wildfire Evacuation with Dynamic Factors and Model Composition",
        "doi": "10.1016/j.simpat.2015.10.002",
        "native_case": "Montrose static comparison",
        "native_platform": "IBM Evacuation Planner with SUMO",
        "behavior_rule": "Published global Rayleigh departure distribution, sigma=204 min, with 85% participation",
        "runtime_scope": "common_environment_static_departure_and_destination_port",
        "claim_tier": "full_behavior_port",
    },
    "roxborough2023_gate_observed": {
        "family": "roxborough_2023_drill_empirical_timing",
        "title": "The Roxborough Park evacuation drill: data collection and model benchmark",
        "doi": "10.1007/s10694-023-01371-1",
        "native_case": "2019 Roxborough Park, Colorado evacuation drill",
        "native_platform": "Observed drill data benchmarked with WUI-NITY and EMS",
        "behavior_rule": "Empirical resampling from 107 gate-derived pre-evacuation times in Appendix A",
        "runtime_scope": "common_environment_empirical_departure_timing_and_destination_port",
        "claim_tier": "empirical_timing_component_port",
    },
    "roxborough2023_self_reported": {
        "family": "roxborough_2023_drill_empirical_timing",
        "title": "The Roxborough Park evacuation drill: data collection and model benchmark",
        "doi": "10.1007/s10694-023-01371-1",
        "native_case": "2019 Roxborough Park, Colorado evacuation drill",
        "native_platform": "Observed drill data benchmarked with WUI-NITY and EMS",
        "behavior_rule": "Empirical resampling from 75 self-reported pre-evacuation times in Appendix A",
        "runtime_scope": "common_environment_empirical_departure_timing_and_destination_port",
        "claim_tier": "empirical_timing_component_port",
    },
}


def load_json(path: Path) -> Any:
    if not path.exists() and path.with_suffix(path.suffix + ".gz").is_file():
        with gzip.open(path.with_suffix(path.suffix + ".gz"), "rt", encoding="utf-8-sig") as stream:
            return json.load(stream)
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def stable_unit(seed: int, *parts: Any) -> float:
    payload = "|".join([str(seed), *(str(part) for part in parts)])
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return int(digest[:16], 16) / float(0xFFFFFFFFFFFFFFFF)


def stable_normal(seed: int, key: str, mean_value: float, sd_value: float) -> float:
    u1 = max(1e-12, stable_unit(seed, key, "normal_u1"))
    u2 = stable_unit(seed, key, "normal_u2")
    z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    return mean_value + sd_value * z


def iter_times(start_time: str, end_time: str, step_minutes: int) -> list[str]:
    start = datetime.strptime(start_time, TIME_FORMAT)
    end = datetime.strptime(end_time, TIME_FORMAT)
    current = start
    values: list[str] = []
    while current <= end:
        values.append(current.strftime(TIME_FORMAT))
        current += timedelta(minutes=step_minutes)
    return values


def snap_minute_to_step(minute_from_0600: float, step_minutes: int) -> float:
    return float(math.ceil(max(0.0, minute_from_0600) / step_minutes) * step_minutes)


def minute_to_time(minute_from_0600: float) -> str:
    base = datetime(2018, 11, 8, 6, 0, 0)
    return (base + timedelta(minutes=float(minute_from_0600))).strftime(TIME_FORMAT)


def representative_person(
    household: dict[str, Any],
    people: list[dict[str, Any]],
) -> dict[str, Any]:
    driver_id = str(household.get("driver_person_id") or "")
    for person in people:
        if str(person.get("person_id") or "") == driver_id:
            return person
    adults = [person for person in people if bool(person.get("is_adult"))]
    if adults:
        return sorted(
            adults,
            key=lambda person: (-int(person.get("age") or 0), str(person.get("person_id") or "")),
        )[0]
    if people:
        return sorted(people, key=lambda person: str(person.get("person_id") or ""))[0]
    return {}


def sample_category(seed: int, key: str, shares: list[tuple[str, float]]) -> str:
    unit = stable_unit(seed, key, "category")
    cumulative = 0.0
    for name, share in shares:
        cumulative += float(share)
        if unit <= cumulative:
            return name
    return shares[-1][0]


BELOGLAZOV_EVENT_PARAMS: dict[str, dict[str, float]] = {
    "fire_visible": {"share": 0.40, "lead_min": 0.0, "decision_delay_min": 0.0, "rayleigh_sigma_min": 10.0},
    "warning_2h": {"share": 0.30, "lead_min": 120.0, "decision_delay_min": 10.0, "rayleigh_sigma_min": 20.0},
    "warning_6h": {"share": 0.10, "lead_min": 360.0, "decision_delay_min": 20.0, "rayleigh_sigma_min": 30.0},
    "warning_24h": {"share": 0.05, "lead_min": 1440.0, "decision_delay_min": 30.0, "rayleigh_sigma_min": 60.0},
}
BELOGLAZOV_STATIC_SIGMA = {
    "beloglazov2016_static_basin": 148.0,
    "beloglazov2016_static_tremont": 160.0,
    "beloglazov2016_static_montrose": 204.0,
}

WISE_GRID_SIZE_M = 300.0
WISE_ALERT_FAILURE_PROBABILITY = 1.0
WISE_TRIGGER_TO_FIRE_ARRIVAL_MIN = 60.0
WISE_EPIF_TOTAL_PENALTIES_MIN: dict[str, float] = {
    "elderly_60_plus": 101.0,
    "disability": 30.0,
    "income_below_50k": 60.0,
    "low_english_proficiency": 29.0,
    "no_household_vehicle": 1000.0,
}


def stable_rayleigh(seed: int, key: str, sigma: float, draw_name: str) -> float:
    unit = min(1.0 - 1e-12, max(1e-12, stable_unit(seed, key, draw_name)))
    return float(sigma) * math.sqrt(-2.0 * math.log(1.0 - unit))


def stable_exponential(seed: int, key: str, mean_value: float, draw_name: str) -> float:
    """Draw a seed-stable exponential waiting time with the requested mean."""

    value = float(mean_value)
    if value < 0.0:
        raise ValueError("Exponential mean must be non-negative")
    if value == 0.0:
        return 0.0
    unit = min(1.0 - 1e-15, max(1e-15, stable_unit(seed, key, draw_name)))
    return -value * math.log1p(-unit)


def wise_cell_id(household: dict[str, Any], grid_size_m: float = WISE_GRID_SIZE_M) -> str:
    location = household.get("home_location") or {}
    if location.get("x") is None or location.get("y") is None:
        return f"wise_missing_{household.get('household_id')}"
    x_index = math.floor(float(location["x"]) / float(grid_size_m))
    y_index = math.floor(float(location["y"]) / float(grid_size_m))
    return f"wise_{x_index}_{y_index}"


def build_wise_epif_poisson_context(
    households: list[dict[str, Any]],
    people: list[dict[str, Any]],
    seed: int,
    start_minute_from_0600: float = 30.0,
    grid_size_m: float = WISE_GRID_SIZE_M,
    alert_failure_probability: float = WISE_ALERT_FAILURE_PROBABILITY,
    trigger_to_fire_arrival_min: float = WISE_TRIGGER_TO_FIRE_ARRIVAL_MIN,
) -> dict[str, Any]:
    """Build the WiSE cell-average E-PIF and agent-level departure schedule.

    Demographic prevalence is person-weighted within each 300 m cell, matching
    WiSE's use of census population percentages.  Household income and vehicle
    access are inherited by each household member.  The current Camp Fire
    synthetic population has no English-proficiency field, so that E-PIF is
    explicitly set to zero rather than silently imputed.  Each household mapped
    to a WiSE demand agent independently samples an exponential waiting time
    whose mean is the cell E-PIF time.  This implements the framework paper's
    stated invariant that the group-average departure time is approximately t0;
    it does not treat t0 as the inter-departure time of one shared cell queue.
    """

    people_by_household: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for person in people:
        people_by_household[str(person.get("household_id") or "")].append(person)
    cells: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for household in households:
        cells[wise_cell_id(household, grid_size_m)].append(household)

    household_schedule: dict[str, dict[str, Any]] = {}
    cell_rows: dict[str, dict[str, Any]] = {}
    for cell_id, cell_households in sorted(cells.items()):
        person_denominator = 0
        elderly_count = 0
        disabled_count = 0
        low_income_count = 0
        no_vehicle_count = 0
        for household in cell_households:
            household_id = str(household.get("household_id") or "")
            members = people_by_household.get(household_id) or [{}]
            person_denominator += len(members)
            low_income = float(household.get("household_income") or 0.0) < 50000.0
            no_vehicle = not has_drive_mode(household)
            for person in members:
                elderly_count += int(float(person.get("age") or 0.0) >= 60.0)
                disabled_count += int(bool(person.get("disabled")))
                low_income_count += int(low_income)
                no_vehicle_count += int(no_vehicle)

        denominator = max(1, person_denominator)
        prevalence = {
            "elderly_60_plus": elderly_count / denominator,
            "disability": disabled_count / denominator,
            "income_below_50k": low_income_count / denominator,
            "low_english_proficiency": 0.0,
            "no_household_vehicle": no_vehicle_count / denominator,
        }
        information_delivery_min = (
            float(alert_failure_probability) * float(trigger_to_fire_arrival_min)
        )
        penalty_contributions = {
            name: prevalence[name] * WISE_EPIF_TOTAL_PENALTIES_MIN[name]
            for name in WISE_EPIF_TOTAL_PENALTIES_MIN
        }
        mean_pre_evacuation_min = information_delivery_min + sum(
            penalty_contributions.values()
        )
        departure_rate_per_min = 1.0 / max(mean_pre_evacuation_min, 1e-12)

        sampled_delays: list[float] = []
        for household in sorted(
            cell_households,
            key=lambda row: str(row.get("household_id") or ""),
        ):
            household_id = str(household.get("household_id") or "")
            elapsed_min = stable_exponential(
                seed,
                f"{cell_id}|{household_id}",
                mean_pre_evacuation_min,
                "wise_agent_waiting_time",
            )
            sampled_delays.append(elapsed_min)
            household_schedule[household_id] = {
                "cell_id": cell_id,
                "departure_elapsed_min": elapsed_min,
                "departure_min_from_0600": float(start_minute_from_0600 + elapsed_min),
                "mean_pre_evacuation_min": mean_pre_evacuation_min,
                "departure_rate_per_min": departure_rate_per_min,
                "person_denominator": person_denominator,
                "prevalence": prevalence,
                "penalty_contributions_min": penalty_contributions,
                "information_delivery_min": information_delivery_min,
                "sampling_unit": "household_agent",
                "waiting_time_distribution": "exponential",
            }

        cell_rows[cell_id] = {
            "household_agents": len(cell_households),
            "persons": person_denominator,
            "prevalence": prevalence,
            "penalty_contributions_min": penalty_contributions,
            "information_delivery_min": information_delivery_min,
            "mean_pre_evacuation_min": mean_pre_evacuation_min,
            "departure_rate_per_min": departure_rate_per_min,
            "sampled_departure_mean_min": mean(sampled_delays),
            "sampled_departure_max_min": max(sampled_delays),
        }

    return {
        "context_version": "pishahang2025_wise_epif_agent_waiting_time_context_v2",
        "source_parameters": {
            "grid_size_m": float(grid_size_m),
            "alert_failure_probability": float(alert_failure_probability),
            "trigger_to_fire_arrival_min": float(trigger_to_fire_arrival_min),
            "epif_total_penalties_min": WISE_EPIF_TOTAL_PENALTIES_MIN,
            "poisson_process_rate_equation": "lambda_agent = 1 / mean_pre_evacuation_time_cell",
            "waiting_time_sampling": "each household agent independently samples an exponential waiting time with mean equal to its cell E-PIF time",
        },
        "mapping_notes": {
            "decision_unit": "Camp Fire household mapped to one WiSE traffic-demand agent",
            "demographic_prevalence": "person-weighted within each 300 m Camp Fire cell",
            "low_english_proficiency": "set to zero because the synthetic state has no English-proficiency field",
            "no_vehicle": "1000-minute penalty contributes to the cell mean; it is not interpreted as nonparticipation",
            "source_interpretation": "implements the paper's per-agent sampling and group-average departure-time approximately t0 statements; rejects the shared cell-queue interpretation",
        },
        "households": household_schedule,
        "cells": cell_rows,
    }


def wise_schedule(
    household: dict[str, Any],
    context: dict[str, Any],
    start_minute_from_0600: float = 30.0,
) -> dict[str, Any]:
    household_id = str(household.get("household_id") or "")
    row = (context.get("households") or {}).get(household_id)
    if row is None:
        raise KeyError(f"Missing WiSE Poisson schedule for household {household_id}")
    return {
        "participant": True,
        "mode": "drive" if has_drive_mode(household) else "foot",
        "awareness_min_from_0600": float(start_minute_from_0600),
        "departure_min_from_0600": float(row["departure_min_from_0600"]),
        "preparation_min": float(row["departure_elapsed_min"]),
        "source": "pishahang2025_wise_cell_epif_poisson",
        "covariates": deepcopy(row),
    }


AGENTSOZ_ARCHETYPE_PARAMS: dict[str, dict[str, Any]] = {
    # Percept impacts use the public Castlemaine operational scenario. Threshold
    # means and the two-threshold structure are the values reported in Table 2
    # of Singh et al. (2023). The public scenario draws thresholds with sd=0.1
    # and response lags with sd=20% of the mean.
    "considered_evacuator": {
        "visible_smoke": 0.3, "visible_embers": 0.5, "visible_fire": 0.6,
        "message_advice": 0.103, "message_watch_and_act": 0.184,
        "message_emergency_warning": 0.337, "message_evacuate_now": 0.358,
        "threshold_initial_mean": 0.3, "threshold_final_mean": 0.3,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 10.0,
        "will_stay": False,
    },
    "community_guided": {
        "visible_smoke": 0.2, "visible_embers": 0.4, "visible_fire": 0.5,
        "message_advice": 0.091, "message_watch_and_act": 0.167,
        "message_emergency_warning": 0.326, "message_evacuate_now": 0.346,
        "threshold_initial_mean": 0.3, "threshold_final_mean": 0.5,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 15.0,
        "will_stay": False,
    },
    "threat_denier": {
        "visible_smoke": 0.0, "visible_embers": 0.2, "visible_fire": 0.5,
        "message_advice": 0.0, "message_watch_and_act": 0.0,
        "message_emergency_warning": 0.0, "message_evacuate_now": 0.0,
        "threshold_initial_mean": 0.6, "threshold_final_mean": 0.8,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 10.0,
        "will_stay": False,
    },
    "worried_waverer": {
        "visible_smoke": 0.1, "visible_embers": 0.4, "visible_fire": 0.5,
        "message_advice": 0.088, "message_watch_and_act": 0.163,
        "message_emergency_warning": 0.313, "message_evacuate_now": 0.311,
        "threshold_initial_mean": 0.3, "threshold_final_mean": 0.7,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 20.0,
        "will_stay": False,
    },
    "responsibility_denier": {
        "visible_smoke": 0.0, "visible_embers": 0.2, "visible_fire": 0.3,
        "message_advice": 0.0, "message_watch_and_act": 0.0,
        "message_emergency_warning": 0.0, "message_evacuate_now": 0.327,
        "threshold_initial_mean": 0.4, "threshold_final_mean": 0.5,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 10.0,
        "will_stay": False,
    },
    "dependent_evacuator": {
        # Dependent Evacuators are removed from the public Castlemaine driving
        # population and represented as people collected by others. Their
        # Table-2 percept values are retained here and mapped to the protected
        # Camp Fire pickup stage rather than to an independent vehicle.
        "visible_smoke": 0.2, "visible_embers": 0.4, "visible_fire": 0.5,
        "message_advice": 0.25, "message_watch_and_act": 0.25,
        "message_emergency_warning": 0.30, "message_evacuate_now": 0.50,
        "threshold_initial_mean": 0.3, "threshold_final_mean": 0.3,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 0.0,
        "will_stay": False,
    },
    "experienced_independent": {
        "visible_smoke": 0.0, "visible_embers": 0.3, "visible_fire": 0.4,
        "message_advice": 0.0, "message_watch_and_act": 0.0,
        "message_emergency_warning": 0.0, "message_evacuate_now": 0.325,
        "threshold_initial_mean": 0.4, "threshold_final_mean": 0.9,
        "initial_lag_mean_min": 15.0, "final_lag_mean_min": 5.0,
        "will_stay": True,
    },
}


def agentsoz_age_band(age: int | float | None) -> str:
    value = max(18, int(age or 18))
    if value <= 24:
        return "18-24 years"
    if value <= 34:
        return "25-34 years"
    if value <= 44:
        return "35-44 years"
    if value <= 54:
        return "45-54 years"
    if value <= 64:
        return "55-64 years"
    if value <= 74:
        return "65-74 years"
    return "75 years +"


def agentsoz_assignment_counts(
    profile: dict[str, Any],
    age_band: str,
    gender: str,
    dependent_group: str,
) -> tuple[dict[str, int], str]:
    cells = profile.get("conditional_counts") or {}
    exact_key = f"{age_band}|{gender}|{dependent_group}"
    if exact_key in cells:
        return {str(k): int(v) for k, v in cells[exact_key].items()}, "age_gender_dependents"

    parsed = []
    for key, counts in cells.items():
        parts = str(key).split("|")
        if len(parts) == 3:
            parsed.append((parts, counts))
    for level, predicate in (
        ("age_gender", lambda p: p[0] == age_band and p[1] == gender),
        ("age_dependents", lambda p: p[0] == age_band and p[2] == dependent_group),
        ("gender_dependents", lambda p: p[1] == gender and p[2] == dependent_group),
    ):
        combined: Counter[str] = Counter()
        for parts, counts in parsed:
            if predicate(parts):
                combined.update({str(k): int(v) for k, v in counts.items()})
        if combined:
            return dict(combined), level
    return (
        {str(k): int(v) for k, v in (profile.get("global_counts") or {}).items()},
        "global",
    )


def assign_agentsoz_archetype(
    household: dict[str, Any],
    people: list[dict[str, Any]],
    seed: int,
    assignment_profile: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    if not has_drive_mode(household):
        return "dependent_evacuator", {
            "assignment_level": "camp_fire_no_driver_or_vehicle",
            "age_band": None,
            "gender": None,
            "dependent_group": "dependent_evacuator",
        }
    person = representative_person(household, people)
    age_band = agentsoz_age_band(person.get("age"))
    gender = "Female" if str(person.get("sex") or "").lower().startswith("f") else "Male"
    dependent_group = (
        "with_dependents" if bool(household.get("has_child_member")) else "without_dependents"
    )
    counts, assignment_level = agentsoz_assignment_counts(
        assignment_profile,
        age_band,
        gender,
        dependent_group,
    )
    total = float(sum(counts.values()))
    shares = [(name, count / total) for name, count in sorted(counts.items())]
    archetype = sample_category(
        seed,
        f"{household.get('household_id')}|agentsoz_archetype",
        shares,
    )
    return archetype, {
        "assignment_level": assignment_level,
        "age_band": age_band,
        "gender": gender,
        "dependent_group": dependent_group,
        "cell_counts": counts,
    }


def load_case_cues(path: Path, households: list[dict[str, Any]]) -> dict[str, Any]:
    """Read the frozen Camp Fire study inputs, retaining full-area trigger times."""
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        context = json.load(stream)
    household_cues = context["households"]
    missing = {h["household_id"] for h in households}.difference(household_cues)
    if missing:
        raise ValueError(f"{len(missing)} household IDs have no archived cues in {path.name}")
    return context


def agentsoz_schedule(
    household: dict[str, Any],
    people: list[dict[str, Any]],
    seed: int,
    cue_context: dict[str, Any],
    assignment_profile: dict[str, Any],
    start_minute_from_0600: float = 30.0,
    end_minute_from_0600: float = 510.0,
) -> dict[str, Any]:
    household_id = str(household.get("household_id") or "")
    archetype, assignment = assign_agentsoz_archetype(
        household,
        people,
        seed,
        assignment_profile,
    )
    params = AGENTSOZ_ARCHETYPE_PARAMS[archetype]
    threshold_initial = stable_normal(
        seed,
        f"{household_id}|agentsoz_threshold_initial",
        float(params["threshold_initial_mean"]),
        0.1,
    )
    threshold_final = max(
        threshold_initial,
        stable_normal(
            seed,
            f"{household_id}|agentsoz_threshold_final",
            float(params["threshold_final_mean"]),
            0.1,
        ),
    )
    initial_lag = max(
        0.0,
        stable_normal(
            seed,
            f"{household_id}|agentsoz_initial_lag",
            float(params["initial_lag_mean_min"]),
            0.2 * float(params["initial_lag_mean_min"]),
        ),
    )
    final_lag_mean = float(params["final_lag_mean_min"])
    final_lag = max(
        0.0,
        stable_normal(
            seed,
            f"{household_id}|agentsoz_final_lag",
            final_lag_mean,
            0.2 * final_lag_mean,
        ) if final_lag_mean > 0 else 0.0,
    )

    row = (cue_context.get("households") or {}).get(household_id) or {}
    events: list[dict[str, Any]] = []
    for cue_name in (
        "visible_smoke",
        "visible_embers",
        "visible_fire",
        "message_advice",
        "message_watch_and_act",
        "message_emergency_warning",
        "message_evacuate_now",
    ):
        minute = row.get(f"{cue_name}_min_from_0600")
        impact = float(params.get(cue_name, 0.0) or 0.0)
        if minute is not None and impact != 0.0:
            events.append({"cue": cue_name, "minute_from_0600": float(minute), "impact": impact})
    events.sort(key=lambda item: (float(item["minute_from_0600"]), str(item["cue"])))

    anxiety = 0.0
    initial_trigger = None
    final_trigger = None
    trace: list[dict[str, Any]] = []
    for minute in sorted({float(item["minute_from_0600"]) for item in events}):
        current = [item for item in events if float(item["minute_from_0600"]) == minute]
        anxiety += sum(float(item["impact"]) for item in current)
        if initial_trigger is None and anxiety >= threshold_initial:
            initial_trigger = minute
        if final_trigger is None and anxiety >= threshold_final:
            final_trigger = minute
        trace.append(
            {
                "minute_from_0600": minute,
                "cues": [str(item["cue"]) for item in current],
                "increment": round(sum(float(item["impact"]) for item in current), 6),
                "cumulative_anxiety": round(anxiety, 6),
                "initial_threshold_reached": initial_trigger is not None,
                "final_threshold_reached": final_trigger is not None,
            }
        )

    final_response_reached = final_trigger is not None
    initial_response_reached = initial_trigger is not None
    will_stay = bool(params.get("will_stay"))
    if final_response_reached:
        departure = max(float(final_trigger), float(initial_trigger or final_trigger) + initial_lag) + final_lag
    else:
        departure = end_minute_from_0600 + 15.0
    mode = "stay" if will_stay or not final_response_reached else (
        "drive" if has_drive_mode(household) else "pickup"
    )
    participant = bool(final_response_reached and not will_stay)
    awareness = float(initial_trigger) if initial_trigger is not None else end_minute_from_0600
    return {
        "participant": participant,
        "mode": mode,
        "awareness_min_from_0600": awareness,
        "departure_min_from_0600": float(departure),
        "preparation_min": round(initial_lag + final_lag, 6),
        "source": "agentsoz2023_two_threshold_archetype_bdi_port",
        "initial_response_reached": initial_response_reached,
        "final_response_reached": final_response_reached,
        "will_stay": will_stay,
        "archetype": archetype,
        "threshold_initial": round(threshold_initial, 6),
        "threshold_final": round(threshold_final, 6),
        "initial_lag_min": round(initial_lag, 6),
        "final_lag_min": round(final_lag, 6),
        "anxiety_final": round(anxiety, 6),
        "event_trace": trace,
        "covariates": assignment,
    }


def has_drive_mode(household: dict[str, Any]) -> bool:
    return bool(
        household.get("has_vehicle")
        and household.get("driver_person_id")
        and household.get("vehicle_ids")
    )


def household_zone_id(household: dict[str, Any], grid_size_m: float = 1000.0) -> str:
    location = household.get("home_location") or {}
    try:
        x = float(location.get("x"))
        y = float(location.get("y"))
    except (TypeError, ValueError):
        lat = float(location.get("lat") or 0.0)
        lon = float(location.get("lon") or 0.0)
        x = lon * 111_320.0 * math.cos(math.radians(lat))
        y = lat * 110_540.0
    return f"z_{math.floor(x / grid_size_m)}_{math.floor(y / grid_size_m)}"


def beloglazov_dynamic_schedule(
    household: dict[str, Any],
    seed: int,
    trigger_context: dict[str, Any],
    start_minute_from_0600: float = 30.0,
) -> dict[str, Any]:
    household_id = str(household.get("household_id") or "")
    assigned_group = sample_category(
        seed,
        household_id,
        [
            ("fire_visible", 0.40),
            ("warning_2h", 0.30),
            ("warning_6h", 0.10),
            ("warning_24h", 0.05),
            ("stay", 0.15),
        ],
    )
    fire_row = (trigger_context.get("households") or {}).get(household_id) or {}
    zone_id = str(fire_row.get("zone_id") or household_zone_id(household))
    zone_impact = (trigger_context.get("zone_impact_min_from_0600") or {}).get(zone_id)
    visible_time = fire_row.get("fire_visible_min_from_0600")

    if assigned_group == "stay":
        return {
            "participant": False,
            "mode": "stay",
            "awareness_min_from_0600": start_minute_from_0600,
            "departure_min_from_0600": start_minute_from_0600,
            "preparation_min": 0.0,
            "source": "published_nonparticipant_group",
            "covariates": {"assigned_trigger_group": assigned_group, "zone_id": zone_id},
            "trigger_candidates": [],
        }

    ordered_events = ["warning_24h", "warning_6h", "warning_2h", "fire_visible"]
    first_allowed = ordered_events.index(assigned_group)
    allowed_events = ordered_events[first_allowed:]
    candidates: list[dict[str, Any]] = []
    for event_name in allowed_events:
        params = BELOGLAZOV_EVENT_PARAMS[event_name]
        if event_name == "fire_visible":
            trigger_time = visible_time
        elif zone_impact is None:
            trigger_time = None
        else:
            trigger_time = max(
                start_minute_from_0600,
                float(zone_impact) - float(params["lead_min"]),
            )
        if trigger_time is None:
            continue
        rayleigh = stable_rayleigh(
            seed,
            household_id,
            float(params["rayleigh_sigma_min"]),
            f"beloglazov_{event_name}_preparation",
        )
        departure = float(trigger_time) + float(params["decision_delay_min"]) + rayleigh
        candidates.append(
            {
                "event": event_name,
                "trigger_min_from_0600": float(trigger_time),
                "decision_delay_min": float(params["decision_delay_min"]),
                "rayleigh_preparation_min": rayleigh,
                "departure_min_from_0600": departure,
            }
        )
    if not candidates:
        return {
            "participant": False,
            "mode": "stay",
            "awareness_min_from_0600": start_minute_from_0600,
            "departure_min_from_0600": start_minute_from_0600,
            "preparation_min": 0.0,
            "source": "assigned_trigger_not_observed_in_shared_fire_horizon",
            "covariates": {"assigned_trigger_group": assigned_group, "zone_id": zone_id},
            "trigger_candidates": [],
        }
    selected = min(candidates, key=lambda row: (float(row["departure_min_from_0600"]), -ordered_events.index(str(row["event"]))))
    drive = has_drive_mode(household)
    return {
        "participant": True,
        "mode": "drive" if drive else "foot",
        "awareness_min_from_0600": float(selected["trigger_min_from_0600"]),
        "departure_min_from_0600": float(selected["departure_min_from_0600"]),
        "preparation_min": float(selected["departure_min_from_0600"]) - float(selected["trigger_min_from_0600"]),
        "source": f"beloglazov_dynamic:{selected['event']}",
        "covariates": {
            "assigned_trigger_group": assigned_group,
            "selected_trigger": selected["event"],
            "zone_id": zone_id,
            "zone_impact_min_from_0600": zone_impact,
            "fire_visible_min_from_0600": visible_time,
        },
        "trigger_candidates": candidates,
    }


def beloglazov_static_schedule(
    household: dict[str, Any],
    seed: int,
    model_id: str,
    start_minute_from_0600: float = 30.0,
) -> dict[str, Any]:
    household_id = str(household.get("household_id") or "")
    participant = stable_unit(seed, household_id, "beloglazov_static_participation") < 0.85
    sigma = BELOGLAZOV_STATIC_SIGMA[model_id]
    # Use a common quantile across the three published static scenarios so the
    # paired comparison isolates sigma rather than Monte Carlo draw identity.
    delay = stable_rayleigh(seed, household_id, sigma, "beloglazov_static_departure")
    drive = participant and has_drive_mode(household)
    return {
        "participant": participant,
        "mode": "drive" if drive else "foot" if participant else "stay",
        "awareness_min_from_0600": start_minute_from_0600,
        "departure_min_from_0600": start_minute_from_0600 + delay,
        "preparation_min": delay,
        "source": f"published_global_rayleigh_sigma_{int(sigma)}",
        "covariates": {"participation_probability": 0.85, "rayleigh_sigma_min": sigma},
    }


def roxborough_schedule(
    household: dict[str, Any],
    seed: int,
    model_id: str,
    empirical_data: dict[str, Any],
    start_minute_from_0600: float = 30.0,
) -> dict[str, Any]:
    household_id = str(household.get("household_id") or "")
    field = (
        "gate_observed_pre_evacuation_min"
        if model_id == "roxborough2023_gate_observed"
        else "self_reported_pre_evacuation_min"
    )
    values = [float(value) for value in empirical_data[field]]
    index = min(len(values) - 1, int(stable_unit(seed, household_id, model_id, "empirical_index") * len(values)))
    delay = values[index]
    return {
        "participant": True,
        "mode": "drive" if has_drive_mode(household) else "foot",
        "awareness_min_from_0600": start_minute_from_0600,
        "departure_min_from_0600": start_minute_from_0600 + delay,
        "preparation_min": delay,
        "source": f"roxborough2023_empirical_resample:{field}",
        "covariates": {
            "empirical_field": field,
            "empirical_n": len(values),
            "sampled_index": index,
            "sampled_delay_min": delay,
        },
    }


def grajdura_schedule(
    household: dict[str, Any],
    people: list[dict[str, Any]],
    seed: int,
) -> dict[str, Any]:
    """Apply the published equations used by the 2022 Camp Fire NetLogo ABM.

    Residence tenure and official-notice receipt are absent from the synthetic
    population, so they are deterministically imputed at their Camp Fire survey
    prevalences (23.9% and 19%).  The imputation is explicit in every record.
    """

    household_id = str(household.get("household_id") or "")
    person = representative_person(household, people)
    age65 = int(float(person.get("age") or 0.0) >= 65.0)
    male = int(str(person.get("sex") or "").strip().lower().startswith("m"))
    high_income = int(float(household.get("household_income") or 0.0) >= 50000.0)
    smartphone = int(bool(household.get("has_smartphone")))
    residence15 = int(stable_unit(seed, household_id, "grajdura_residence15") < 0.239)
    official_notice = int(stable_unit(seed, household_id, "grajdura_official_notice") < 0.19)
    source = sample_category(
        seed,
        household_id,
        [
            ("fire_firsthand", 0.446),
            ("told_in_person", 0.263),
            ("other_communication", 0.291),
        ],
    )
    told_in_person = int(source == "told_in_person")
    firsthand = int(source == "fire_firsthand")

    awareness = (
        150.0
        + 30.4 * age65
        - 28.0 * high_income
        - 18.7 * smartphone
        - 3.36 * told_in_person
        - 21.0 * firsthand
        + 0.107 * male
    )
    departure = (
        86.8
        + 0.864 * awareness
        + 35.7 * residence15
        + 26.2 * male
        + 20.6 * official_notice
    )
    awareness = min(480.0, max(0.0, awareness))
    departure = min(600.0, max(awareness, departure))
    has_drive_mode = bool(
        household.get("has_vehicle")
        and household.get("driver_person_id")
        and household.get("vehicle_ids")
    )
    return {
        "participant": True,
        "mode": "drive" if has_drive_mode else "foot",
        "awareness_min_from_0600": awareness,
        "departure_min_from_0600": departure,
        "preparation_min": max(0.0, departure - awareness),
        "source": source,
        "covariates": {
            "age65": age65,
            "male": male,
            "income_50k_plus": high_income,
            "smartphone": smartphone,
            "residence_15_plus_imputed": residence15,
            "received_official_notice_imputed": official_notice,
            "representative_person_id": person.get("person_id"),
        },
        "equations": {
            "awareness": "150 + 30.4*Age65 - 28.0*Income50k - 18.7*Smartphone - 3.36*ToldInPerson - 21.0*Firsthand + 0.107*Male",
            "departure": "86.8 + 0.864*Awareness + 35.7*Residence15 + 26.2*Male + 20.6*EvacNotice",
        },
    }


def iabwem_schedule(
    household: dict[str, Any],
    seed: int,
    model_id: str,
    run_participation_probability: float,
) -> dict[str, Any]:
    household_id = str(household.get("household_id") or "")
    participant = stable_unit(seed, household_id, "iabwem_participation") < run_participation_probability
    source_has_vehicle = bool(
        household.get("has_vehicle")
        and household.get("driver_person_id")
        and household.get("vehicle_ids")
    )
    drive = bool(
        participant
        and source_has_vehicle
        and stable_unit(seed, household_id, "iabwem_mode") < 0.762
    )
    if model_id == "iabwem2022_zero":
        delay = 0.0
        delay_source = "published_zero_milling_baseline"
    elif model_id == "iabwem2022_rayleigh":
        unit = max(1e-12, stable_unit(seed, household_id, "iabwem_rayleigh"))
        raw = 20.0 * math.sqrt(-2.0 * math.log(1.0 - unit))
        delay = min(50.0, max(15.0, raw))
        delay_source = "published_15_50_min_range_with_scale_20_implementation_assumption"
    else:  # pragma: no cover - guarded by the public dispatcher.
        raise ValueError(model_id)
    warning_min = 30.0
    return {
        "participant": participant,
        "mode": "drive" if drive else "foot" if participant else "stay",
        "awareness_min_from_0600": warning_min,
        "departure_min_from_0600": warning_min + delay,
        "preparation_min": delay,
        "source": "simultaneous_wildfire_warning_or_cue",
        "covariates": {
            "run_participation_probability": run_participation_probability,
            "vehicle_mode_probability": 0.762,
            "source_vehicle_available": source_has_vehicle,
        },
        "delay_source": delay_source,
    }


def schedule_for_household(
    model_id: str,
    household: dict[str, Any],
    people: list[dict[str, Any]],
    seed: int,
    run_participation_probability: float | None,
    trigger_context: dict[str, Any] | None = None,
    empirical_data: dict[str, Any] | None = None,
    assignment_profile: dict[str, Any] | None = None,
    start_minute_from_0600: float = 30.0,
    end_minute_from_0600: float = 510.0,
) -> dict[str, Any]:
    if model_id == "pishahang2025_wise_epif_poisson":
        if trigger_context is None:
            raise ValueError("WiSE baseline requires the cell E-PIF agent waiting-time context")
        return wise_schedule(
            household,
            context=trigger_context,
            start_minute_from_0600=start_minute_from_0600,
        )
    if model_id == "agentsoz2023_castlemaine":
        if trigger_context is None or assignment_profile is None:
            raise ValueError("AgentSoz baseline requires cue context and assignment profile")
        return agentsoz_schedule(
            household,
            people,
            seed,
            cue_context=trigger_context,
            assignment_profile=assignment_profile,
            start_minute_from_0600=start_minute_from_0600,
            end_minute_from_0600=end_minute_from_0600,
        )
    if model_id == "grajdura2022":
        return grajdura_schedule(household, people, seed)
    if model_id in {"iabwem2022_zero", "iabwem2022_rayleigh"}:
        if run_participation_probability is None:
            raise ValueError("I-ABWEM requires a run-level participation probability")
        return iabwem_schedule(
            household,
            seed=seed,
            model_id=model_id,
            run_participation_probability=run_participation_probability,
        )
    if model_id == "beloglazov2016_dynamic":
        if trigger_context is None:
            raise ValueError("Beloglazov dynamic baseline requires a fire trigger context")
        return beloglazov_dynamic_schedule(
            household,
            seed=seed,
            trigger_context=trigger_context,
            start_minute_from_0600=start_minute_from_0600,
        )
    if model_id in BELOGLAZOV_STATIC_SIGMA:
        return beloglazov_static_schedule(
            household,
            seed=seed,
            model_id=model_id,
            start_minute_from_0600=start_minute_from_0600,
        )
    if model_id in {"roxborough2023_gate_observed", "roxborough2023_self_reported"}:
        if empirical_data is None:
            raise ValueError("Roxborough timing baseline requires the Appendix A data")
        return roxborough_schedule(
            household,
            seed=seed,
            model_id=model_id,
            empirical_data=empirical_data,
            start_minute_from_0600=start_minute_from_0600,
        )
    raise ValueError(f"Unknown published baseline model: {model_id}")


def reset_household_runtime(household: dict[str, Any]) -> None:
    household["status"] = "UNAWARE"
    for key in (
        "arrival_time",
        "departure_time",
        "evacuation_decision_time",
        "preparation_started_time",
        "first_general_alert_time",
        "first_neighbor_warning_time",
        "first_order_time",
        "first_warning_time",
    ):
        household[key] = None
    action = household.setdefault("action_state", {})
    action["current_physical_action"] = "STAY"
    action["current_coordination_mode"] = "none"
    action["current_action_phase"] = "idle"


def select_households(
    households: list[dict[str, Any]],
    seed: int,
    limit_households: int | None,
) -> list[dict[str, Any]]:
    if limit_households is None or int(limit_households) >= len(households):
        return households
    limit = max(0, int(limit_households))
    return sorted(
        households,
        key=lambda row: stable_unit(seed, row.get("household_id"), "limit_rank"),
    )[:limit]


def build_published_behavior_output(
    model_id: str,
    source_initial_state_dir: Path,
    output_dir: Path,
    seed: int,
    start_time: str = DEFAULT_START,
    end_time: str = DEFAULT_END,
    step_minutes: int = 15,
    limit_households: int | None = None,
    beloglazov_fire_cache_path: Path = DEFAULT_BELOGLAZOV_FIRE_CACHE,
    roxborough_data_path: Path = DEFAULT_ROXBOROUGH_DATA,
    agentsoz_assignment_profile_path: Path = DEFAULT_AGENTSOZ_ASSIGNMENT_PROFILE,
    agentsoz_cue_cache_path: Path = DEFAULT_AGENTSOZ_CUE_CACHE,
) -> dict[str, Any]:
    if model_id not in BASELINE_SPECS:
        raise ValueError(f"Unknown model_id {model_id}; choose from {sorted(BASELINE_SPECS)}")
    source_households = load_json(source_initial_state_dir / "household_states.json")
    source_people = load_json(source_initial_state_dir / "person_states.json")
    source_vehicles = load_json(source_initial_state_dir / "vehicle_states.json")
    households = select_households(deepcopy(source_households), seed, limit_households)
    keep_ids = {str(row.get("household_id")) for row in households}
    people = [deepcopy(row) for row in source_people if str(row.get("household_id")) in keep_ids]
    vehicles = [deepcopy(row) for row in source_vehicles if str(row.get("household_id")) in keep_ids]

    people_by_household: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for person in people:
        people_by_household[str(person.get("household_id"))].append(person)
    vehicle_by_id = {str(row.get("vehicle_id")): row for row in vehicles}
    times = iter_times(start_time, end_time, step_minutes)
    start_minute = (datetime.strptime(start_time, TIME_FORMAT) - datetime(2018, 11, 8, 6, 0)).total_seconds() / 60.0
    end_minute = (datetime.strptime(end_time, TIME_FORMAT) - datetime(2018, 11, 8, 6, 0)).total_seconds() / 60.0
    run_participation_probability = None
    if model_id.startswith("iabwem2022"):
        run_participation_probability = min(
            1.0,
            max(0.0, stable_normal(seed, "iabwem_run_participation", 0.82, 0.03)),
        )
    trigger_context = None
    assignment_profile = None
    if model_id == "pishahang2025_wise_epif_poisson":
        trigger_context = build_wise_epif_poisson_context(
            households,
            people,
            seed=seed,
            start_minute_from_0600=start_minute,
        )
    elif model_id == "agentsoz2023_castlemaine":
        assignment_profile = load_json(agentsoz_assignment_profile_path)
        trigger_context = load_case_cues(agentsoz_cue_cache_path, households)
    elif model_id == "beloglazov2016_dynamic":
        trigger_context = load_case_cues(beloglazov_fire_cache_path, households)
    empirical_data = None
    if model_id in {"roxborough2023_gate_observed", "roxborough2023_self_reported"}:
        empirical_data = load_json(roxborough_data_path)

    decisions: list[dict[str, Any]] = []
    departures: list[dict[str, Any]] = []
    schedule_rows: list[dict[str, Any]] = []
    outcome_counts: Counter[str] = Counter()
    scheduled_departure_minutes: list[float] = []

    for household in households:
        reset_household_runtime(household)
        household_id = str(household.get("household_id") or "")
        schedule = schedule_for_household(
            model_id,
            household,
            people_by_household.get(household_id, []),
            seed,
            run_participation_probability,
            trigger_context=trigger_context,
            empirical_data=empirical_data,
            assignment_profile=assignment_profile,
            start_minute_from_0600=start_minute,
            end_minute_from_0600=end_minute,
        )
        snapped_departure = snap_minute_to_step(float(schedule["departure_min_from_0600"]), step_minutes)
        snapped_departure = max(start_minute, snapped_departure)
        schedule["snapped_departure_min_from_0600"] = snapped_departure
        schedule["snapped_departure_time"] = minute_to_time(snapped_departure)
        household.setdefault("extra", {})["published_rule_baseline"] = deepcopy(schedule)
        params = household.setdefault("behavior_params", {})
        schedule_needs_pickup = str(schedule.get("mode")) == "pickup"
        params.update(
            {
                "empirical_awareness_time_min_from_0600": round(float(schedule["awareness_min_from_0600"]), 3),
                "empirical_awareness_source": str(schedule["source"]),
                "preparation_time_min": round(float(schedule["preparation_min"]), 3),
                "preparation_time_source": f"published_rule_baseline:{model_id}",
                "published_evacuation_participant": bool(schedule["participant"]),
                "published_travel_mode": str(schedule["mode"]),
                "needs_pickup": schedule_needs_pickup,
                "needs_mobility_support": schedule_needs_pickup,
                "decision_source": f"published_rule_baseline:{model_id}",
            }
        )

        status = "SHELTERING_HOME"
        mobility_action = "STAY"
        decision_time = start_time
        vehicle_id = ""
        if not bool(schedule["participant"]):
            if bool(schedule.get("initial_response_reached")) and not bool(
                schedule.get("final_response_reached")
            ):
                outcome = "initial_response_only"
                status = "PREPARING"
                mobility_action = "PREPARING_TO_EVACUATE"
                decision_time = minute_to_time(float(schedule["awareness_min_from_0600"]))
            elif bool(schedule.get("will_stay")) and bool(
                schedule.get("final_response_reached")
            ):
                outcome = "final_response_stay_defend"
                decision_time = minute_to_time(float(schedule["awareness_min_from_0600"]))
            else:
                outcome = "nonparticipant_stay"
        elif snapped_departure > end_minute:
            outcome = "scheduled_after_horizon"
            status = "PREPARING"
            mobility_action = "PREPARING_TO_EVACUATE"
            decision_time = end_time
        elif str(schedule["mode"]) == "drive" and household.get("vehicle_ids"):
            candidate_id = str((household.get("vehicle_ids") or [""])[0])
            vehicle = vehicle_by_id.get(candidate_id)
            if vehicle is None:
                outcome = "drive_vehicle_missing"
                status = "ROUTE_FAILED"
                decision_time = schedule["snapped_departure_time"]
            else:
                outcome = "departed_drive"
                status = "DEPARTED"
                mobility_action = "EVACUATE_DRIVE"
                decision_time = schedule["snapped_departure_time"]
                vehicle_id = candidate_id
                vehicle["status"] = "DEPARTED"
                vehicle["departure_time"] = decision_time
                vehicle["destination_type"] = vehicle.get("destination_type") or "exit"
                vehicle.setdefault("navigation_state", {})["mode"] = "drive"
                vehicle["navigation_state"]["active"] = False
                departures.append(
                    {
                        "time": decision_time,
                        "vehicle_id": candidate_id,
                        "household_id": household_id,
                        "origin_lat": (vehicle.get("origin") or {}).get("lat"),
                        "origin_lon": (vehicle.get("origin") or {}).get("lon"),
                        "origin_x": (vehicle.get("origin") or {}).get("x"),
                        "origin_y": (vehicle.get("origin") or {}).get("y"),
                        "driver_person_id": vehicle.get("driver_person_id"),
                        "passenger_count": vehicle.get("passenger_count"),
                        "vehicle_weight": vehicle.get("vehicle_weight", 1.0),
                        "household_archetype_id": household.get("archetype_id"),
                        "household_size": household.get("household_size"),
                        "needs_mobility_support": schedule_needs_pickup,
                        "readiness_score": 1.0,
                        "evacuation_threshold": 1.0,
                        "trust_official": params.get("trust_official"),
                        "risk_sensitivity": params.get("risk_sensitivity"),
                        "route_risk_aversion": params.get("route_risk_aversion"),
                        "preparation_time_min": round(float(schedule["preparation_min"]), 3),
                        "published_baseline_model": model_id,
                    }
                )
                scheduled_departure_minutes.append(snapped_departure)
        elif str(schedule["mode"]) == "pickup":
            outcome = "waiting_for_pickup"
            status = "WAITING_FOR_PICKUP"
            mobility_action = "REQUEST_PICKUP"
            decision_time = schedule["snapped_departure_time"]
        else:
            outcome = "departed_foot"
            status = "DEPARTED_FOOT"
            mobility_action = "EVACUATE_FOOT"
            decision_time = schedule["snapped_departure_time"]
            scheduled_departure_minutes.append(snapped_departure)

        household["status"] = status
        household["evacuation_decision_time"] = decision_time if schedule["participant"] else None
        household["departure_time"] = decision_time if outcome.startswith("departed_") else None
        household.setdefault("action_state", {})["current_physical_action"] = mobility_action
        household["action_state"]["current_action_phase"] = "moving" if outcome.startswith("departed_") else "sheltering"
        outcome_counts[outcome] += 1
        decision_step = max(
            0,
            int(round((datetime.strptime(decision_time, TIME_FORMAT) - datetime.strptime(start_time, TIME_FORMAT)).total_seconds() / 60.0 / step_minutes)),
        )
        decisions.append(
            {
                "step": decision_step,
                "time": decision_time,
                "household_id": household_id,
                "hazard_level": "published_rule_schedule",
                "status_before": "UNAWARE",
                "status_after": status,
                "provisional_intent": "EVACUATE" if schedule["participant"] else "STAY",
                "mobility_action": mobility_action,
                "coordination_mode": "none",
                "pressure": 0.0,
                "adjusted_pressure": 0.0,
                "awareness_score": 1.0 if schedule["participant"] else 0.0,
                "readiness_score": 1.0 if schedule["participant"] else 0.0,
                "threshold": 1.0,
                "allow_evacuation": bool(schedule["participant"]),
                "immediate_trigger": False,
                "departure_vehicle_id": vehicle_id,
                "needs_pickup": schedule_needs_pickup,
                "semantic_area_id": "UNKNOWN",
                "reasons": f"published_rule_baseline:{model_id}",
                "published_outcome": outcome,
                "published_mode": schedule["mode"],
            }
        )
        schedule_rows.append(
            {
                "household_id": household_id,
                "model_id": model_id,
                "participant": bool(schedule["participant"]),
                "mode": schedule["mode"],
                "awareness_min_from_0600": round(float(schedule["awareness_min_from_0600"]), 3),
                "departure_min_from_0600": round(float(schedule["departure_min_from_0600"]), 3),
                "snapped_departure_min_from_0600": round(snapped_departure, 3),
                "preparation_min": round(float(schedule["preparation_min"]), 3),
                "outcome": outcome,
                "source": schedule.get("source"),
                "assigned_trigger_group": (schedule.get("covariates") or {}).get("assigned_trigger_group"),
                "selected_trigger": (schedule.get("covariates") or {}).get("selected_trigger"),
                "agentsoz_archetype": schedule.get("archetype"),
                "agentsoz_assignment_level": (schedule.get("covariates") or {}).get("assignment_level"),
                "agentsoz_initial_response_reached": schedule.get("initial_response_reached"),
                "agentsoz_final_response_reached": schedule.get("final_response_reached"),
                "agentsoz_threshold_initial": schedule.get("threshold_initial"),
                "agentsoz_threshold_final": schedule.get("threshold_final"),
                "agentsoz_anxiety_final": schedule.get("anxiety_final"),
                "wise_cell_id": (schedule.get("covariates") or {}).get("cell_id"),
                "wise_cell_mean_pre_evacuation_min": (schedule.get("covariates") or {}).get(
                    "mean_pre_evacuation_min"
                ),
                "wise_cell_departure_rate_per_min": (schedule.get("covariates") or {}).get(
                    "departure_rate_per_min"
                ),
            }
        )

    departure_by_time = Counter(str(row["time"]) for row in departures)
    departure_curve: list[dict[str, Any]] = []
    step_summary: list[dict[str, Any]] = []
    cumulative = 0
    for step, time_value in enumerate(times):
        count = int(departure_by_time.get(time_value, 0))
        cumulative += count
        departure_curve.append(
            {
                "time": time_value,
                "departed_vehicles": count,
                "cumulative_departed_vehicles": cumulative,
            }
        )
        step_summary.append(
            {
                "step": step,
                "time": time_value,
                "departures": count,
                "cumulative_departures": cumulative,
                "status_counts_json": "{}",
                "action_counts_json": "{}",
                "fire_observation_requests": 0,
                "fire_observation_runtime_queries": 0,
                "fire_observation_cache_size": 0,
                "social_warning_households": 0,
                "social_warning_events": 0,
            }
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(
        output_dir / "household_decision_timeseries.csv",
        decisions,
        list(decisions[0]) if decisions else ["household_id"],
    )
    departure_fields = list(departures[0]) if departures else [
        "time",
        "vehicle_id",
        "household_id",
        "origin_lat",
        "origin_lon",
        "origin_x",
        "origin_y",
        "driver_person_id",
        "passenger_count",
        "vehicle_weight",
        "household_archetype_id",
        "household_size",
        "needs_mobility_support",
        "readiness_score",
        "evacuation_threshold",
        "trust_official",
        "risk_sensitivity",
        "route_risk_aversion",
        "preparation_time_min",
        "published_baseline_model",
    ]
    write_csv(output_dir / "vehicle_departures.csv", departures, departure_fields)
    write_csv(output_dir / "departure_curve.csv", departure_curve, list(departure_curve[0]))
    write_csv(output_dir / "step_summary.csv", step_summary, list(step_summary[0]))
    write_csv(output_dir / "published_schedule.csv", schedule_rows, list(schedule_rows[0]))
    save_json(output_dir / "household_states_after_behavior.json", households)
    save_json(output_dir / "person_states_after_behavior.json", people)
    save_json(output_dir / "vehicle_states_after_behavior.json", vehicles)

    summary = {
        "engine_version": "published_rule_behavior_port_v3_wise",
        "model_id": model_id,
        "baseline_spec": BASELINE_SPECS[model_id],
        "seed": int(seed),
        "source_initial_state_dir": str(source_initial_state_dir.resolve()),
        "start_time": start_time,
        "end_time": end_time,
        "step_minutes": int(step_minutes),
        "full_source_households": len(source_households),
        "households": len(households),
        "persons": len(people),
        "source_vehicles": len(vehicles),
        "run_participation_probability": run_participation_probability,
        "outcome_counts": dict(outcome_counts),
        "departed_vehicles": len(departures),
        "scheduled_departure_min_from_0600": {
            "mean": round(mean(scheduled_departure_minutes), 3) if scheduled_departure_minutes else None,
            "median": round(median(scheduled_departure_minutes), 3) if scheduled_departure_minutes else None,
            "minimum": min(scheduled_departure_minutes) if scheduled_departure_minutes else None,
            "maximum": max(scheduled_departure_minutes) if scheduled_departure_minutes else None,
        },
        "common_environment_port_notes": [
            "The published behavioral rule is applied to the full Camp Fire synthetic population for comparison.",
            "Pedestrian departures are recorded in behavior outputs but are not injected into the vehicle road engine.",
            "Fire, NIST node-only blocks, road capacity, queueing, abandonment, and validation remain the shared Camp Fire environment.",
        ],
    }
    if model_id == "agentsoz2023_castlemaine":
        archetype_counts = Counter(
            str((row.get("extra") or {}).get("published_rule_baseline", {}).get("archetype"))
            for row in households
        )
        assignment_counts = Counter(
            str(
                ((row.get("extra") or {}).get("published_rule_baseline", {}).get("covariates") or {}).get(
                    "assignment_level"
                )
            )
            for row in households
        )
        summary["agentsoz_port"] = {
            "assignment_profile_path": str(agentsoz_assignment_profile_path.resolve()),
            "assignment_profile_source_url": (assignment_profile or {}).get("source_url"),
            "assignment_profile_source_sha256": (assignment_profile or {}).get("source_sha256"),
            "archetype_counts": dict(archetype_counts),
            "assignment_level_counts": dict(assignment_counts),
            "cue_context_cache_path": (
                str(agentsoz_cue_cache_path.resolve())
                if agentsoz_cue_cache_path
                else None
            ),
            "cue_context_signature": (trigger_context or {}).get("signature"),
            "cue_context_counts": (trigger_context or {}).get("counts"),
            "percept_mapping": (trigger_context or {}).get("implementation_mapping"),
            "parameter_sources": {
                "mechanism_and_threshold_means": "Singh et al. (2023), Figure 1 and Table 2",
                "operational_message_impacts_and_lags": "public AgentSoz Castlemaine scenario population and README",
                "dependent_evacuator": "Table 2 values mapped to the protected Camp Fire pickup stage",
            },
            "execution_boundary": (
                "BDI goals are represented by threshold-triggered initial/final response times. "
                "Camp Fire households begin at home, so AgentSoz go-home and external-dependent intermediate "
                "vehicle legs are not injected as separate MATSim trips; no-driver households request pickup."
            ),
        }
    if model_id == "pishahang2025_wise_epif_poisson":
        cell_values = list((trigger_context or {}).get("cells", {}).values())
        summary["wise_port"] = {
            "context_version": (trigger_context or {}).get("context_version"),
            "source_parameters": (trigger_context or {}).get("source_parameters"),
            "mapping_notes": (trigger_context or {}).get("mapping_notes"),
            "cell_count": len(cell_values),
            "cell_mean_pre_evacuation_min": {
                "mean": round(mean(float(row["mean_pre_evacuation_min"]) for row in cell_values), 3)
                if cell_values
                else None,
                "minimum": min(float(row["mean_pre_evacuation_min"]) for row in cell_values)
                if cell_values
                else None,
                "maximum": max(float(row["mean_pre_evacuation_min"]) for row in cell_values)
                if cell_values
                else None,
            },
            "evidence_boundary": (
                "WiSE supplies a published aggregation and stochastic demand-generation mechanism, "
                "but its E-PIF penalties are derived from the Grajdura Camp Fire survey evidence family."
            ),
        }
    if model_id == "grajdura2022":
        summary["imputation_notes"] = {
            "residence_15_plus": "Deterministic Bernoulli at published Camp Fire survey prevalence 0.239.",
            "received_official_notice": "Deterministic Bernoulli at reported prevalence 0.19.",
            "equation_noise": "No residual term added because the simulation chapter does not publish a residual scale for the reduced Table 6 equations.",
        }
    if model_id == "iabwem2022_rayleigh":
        summary["implementation_assumption"] = (
            "The paper publishes a 15-50 minute Rayleigh range but not the scale used in that sensitivity arm; "
            "the port uses scale=20 minutes and clamps draws to the published range."
        )
    if model_id == "beloglazov2016_dynamic":
        summary["dynamic_trigger_context"] = {
            "cache_path": str(beloglazov_fire_cache_path.resolve()) if beloglazov_fire_cache_path else None,
            "signature": (trigger_context or {}).get("signature"),
            "counts": (trigger_context or {}).get("counts"),
            "implementation_mapping": (trigger_context or {}).get("implementation_mapping"),
        }
        summary["implementation_assumption"] = (
            "The source model leaves visibility epsilon and warning-area geometry scenario-specific. "
            "The common-environment port uses the existing 2 km Camp Fire exposure distance and "
            "1 km square warning areas, with warnings computed from the shared fire field."
        )
    if model_id in BELOGLAZOV_STATIC_SIGMA:
        summary["published_parameters"] = {
            "participation_probability": 0.85,
            "rayleigh_sigma_min": BELOGLAZOV_STATIC_SIGMA[model_id],
        }
    if model_id in {"roxborough2023_gate_observed", "roxborough2023_self_reported"}:
        field = (
            "gate_observed_pre_evacuation_min"
            if model_id == "roxborough2023_gate_observed"
            else "self_reported_pre_evacuation_min"
        )
        summary["empirical_timing_source"] = {
            "data_path": str(roxborough_data_path.resolve()),
            "source_pdf_sha256": (empirical_data or {}).get("source_pdf_sha256"),
            "field": field,
            "n": len((empirical_data or {}).get(field) or []),
            "scope_boundary": "Empirical timing component only; the drill does not define a Camp Fire participation model.",
        }
    save_json(output_dir / "evacuation_behavior_summary.json", summary)
    return summary
