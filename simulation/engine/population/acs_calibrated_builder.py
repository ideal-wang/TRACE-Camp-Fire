from __future__ import annotations

import argparse
import csv
import json
import math
import random
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .archetypes import classify_household
from .schema import Household, Person, VehicleAgent


AGE_BUCKETS = [
    ("Under 5 years", 0, 4),
    ("5 to 9 years", 5, 9),
    ("10 to 14 years", 10, 14),
    ("15 to 19 years", 15, 19),
    ("20 to 24 years", 20, 24),
    ("25 to 34 years", 25, 34),
    ("35 to 44 years", 35, 44),
    ("45 to 54 years", 45, 54),
    ("55 to 59 years", 55, 59),
    ("60 to 64 years", 60, 64),
    ("65 to 74 years", 65, 74),
    ("75 to 84 years", 75, 84),
    ("85 years and over", 85, 200),
]

INCOME_BUCKETS = [
    ("Less than $10,000", None, 9999),
    ("$10,000 to $14,999", 10000, 14999),
    ("$15,000 to $24,999", 15000, 24999),
    ("$25,000 to $34,999", 25000, 34999),
    ("$35,000 to $49,999", 35000, 49999),
    ("$50,000 to $74,999", 50000, 74999),
    ("$75,000 to $99,999", 75000, 99999),
    ("$100,000 to $149,999", 100000, 149999),
    ("$150,000 to $199,999", 150000, 199999),
    ("$200,000 or more", 200000, None),
]


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value in ("", None):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in ("", None):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _clean_money(value: Any) -> float | None:
    val = _to_float(value, default=math.nan)
    if math.isnan(val) or val <= -19999:
        return None
    return val


def _puma_match(row: dict[str, Any], st: str, puma: str) -> bool:
    return str(row.get("ST", "")).zfill(2) == st.zfill(2) and str(row.get("PUMA", "")).zfill(5) == puma.zfill(5)


def _age_bucket(age: int | None) -> str | None:
    if age is None:
        return None
    for label, lo, hi in AGE_BUCKETS:
        if lo <= age <= hi:
            return label
    return None


def _income_bucket(income: float | None) -> str | None:
    if income is None:
        return None
    for label, lo, hi in INCOME_BUCKETS:
        if lo is None and income <= float(hi):
            return label
        if hi is None and income >= float(lo):
            return label
        if lo is not None and hi is not None and float(lo) <= income <= float(hi):
            return label
    return None


def _vehicle_bucket(num_vehicles: int) -> str:
    if num_vehicles <= 0:
        return "No vehicles available"
    if num_vehicles == 1:
        return "1 vehicle available"
    if num_vehicles == 2:
        return "2 vehicles available"
    return "3 or more vehicles available"


def _role(age: int | None) -> str:
    if age is None:
        return "unknown"
    if age < 18:
        return "child"
    if age >= 65:
        return "elderly"
    return "adult"


def _sex_label(value: Any) -> str | None:
    code = _to_int(value, default=0)
    if code == 1:
        return "Male"
    if code == 2:
        return "Female"
    return None


def _disability(value: Any) -> bool:
    return _to_int(value, default=2) == 1


def _smartphone(value: Any) -> bool:
    return _to_int(value, default=2) == 1


def _internet(value: Any) -> bool:
    return _to_int(value, default=3) in {1, 2}


def _household_type(value: Any) -> str:
    labels = {
        0: "N/A (GQ/vacant)",
        1: "Married couple household",
        2: "Other family household: Male householder, no spouse present",
        3: "Other family household: Female householder, no spouse present",
        4: "Nonfamily household: Male householder: Living alone",
        5: "Nonfamily household: Male householder: Not living alone",
        6: "Nonfamily household: Female householder: Living alone",
        7: "Nonfamily household: Female householder: Not living alone",
    }
    return labels.get(_to_int(value, default=0), "Unknown")


def _education_label(value: Any) -> str | None:
    code = _to_int(value, default=-1)
    labels = {
        0: "N/A (less than 3 years old)",
        1: "No schooling completed",
        13: "Grade 10",
        16: "Regular high school diploma",
        19: "1 or more years of college credit, no degree",
        20: "Associate's degree",
        21: "Bachelor's degree",
        22: "Master's degree",
        23: "Professional degree beyond a bachelor's degree",
        24: "Doctorate degree",
    }
    return labels.get(code, f"SCHL code {code}" if code >= 0 else None)


def read_pums_templates(
    household_csv: Path,
    person_csv: Path,
    st: str = "06",
    puma: str = "00702",
    floor_weight: float = 1.0,
) -> list[dict[str, Any]]:
    persons_by_serial: dict[str, list[dict[str, Any]]] = {}
    with person_csv.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not _puma_match(row, st=st, puma=puma):
                continue
            serial = str(row.get("SERIALNO", ""))
            persons_by_serial.setdefault(serial, []).append(row)

    templates: list[dict[str, Any]] = []
    with household_csv.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not _puma_match(row, st=st, puma=puma):
                continue
            serial = str(row.get("SERIALNO", ""))
            members = persons_by_serial.get(serial, [])
            if not members:
                continue
            weight = max(float(_to_float(row.get("WGTP"), default=0.0)), floor_weight)
            templates.append(
                {
                    "serial": serial,
                    "household": row,
                    "members": members,
                    "base_weight": weight,
                    "calibrated_weight": weight,
                }
            )
    return templates


def read_acs_targets(tidy_csv: Path) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    with tidy_csv.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    def match(table: str, section: str, top: str, leaf: str, unit: str = "count") -> float | None:
        for row in rows:
            if (
                row.get("table") == table
                and row.get("section") == section
                and row.get("top") == top
                and row.get("leaf") == leaf
                and row.get("unit") == unit
            ):
                return _to_float(row.get("estimate"), default=math.nan)
        return None

    targets: dict[str, Any] = {
        "total_population": match("DP05", "SEX AND AGE", "Total population", "Total population"),
        "total_households": match("DP02", "HOUSEHOLDS BY TYPE", "Total households", "Total households"),
        "age": {},
        "vehicle": {},
        "income": {},
        "household_flags": {},
        "disability": {},
    }

    for label, _, _ in AGE_BUCKETS:
        val = match("DP05", "SEX AND AGE", "Total population", label)
        if val is not None and not math.isnan(val):
            targets["age"][label] = val

    for label in [
        "No vehicles available",
        "1 vehicle available",
        "2 vehicles available",
        "3 or more vehicles available",
    ]:
        val = match("DP04", "VEHICLES AVAILABLE", "Occupied housing units", label)
        if val is not None and not math.isnan(val):
            targets["vehicle"][label] = val

    for label, _, _ in INCOME_BUCKETS:
        val = match(
            "DP03",
            "INCOME AND BENEFITS (IN 2018 INFLATION-ADJUSTED DOLLARS)",
            "Total households",
            label,
        )
        if val is not None and not math.isnan(val):
            targets["income"][label] = val

    hh_under18 = match(
        "DP02",
        "HOUSEHOLDS BY TYPE",
        "Total households",
        "Households with one or more people under 18 years",
    )
    hh_65 = match(
        "DP02",
        "HOUSEHOLDS BY TYPE",
        "Total households",
        "Households with one or more people 65 years and over",
    )
    if hh_under18 is not None and not math.isnan(hh_under18):
        targets["household_flags"]["has_child_member"] = hh_under18
    if hh_65 is not None and not math.isnan(hh_65):
        targets["household_flags"]["has_elderly_member"] = hh_65

    disability_total = match(
        "DP02",
        "DISABILITY STATUS OF THE CIVILIAN NONINSTITUTIONALIZED POPULATION",
        "Total Civilian Noninstitutionalized Population",
        "With a disability",
    )
    if disability_total is not None and not math.isnan(disability_total):
        targets["disability"]["disabled_persons"] = disability_total

    return targets


def _household_income(row: dict[str, Any]) -> float | None:
    return _clean_money(row.get("HINCP")) or _clean_money(row.get("FINCP"))


def _num_vehicles(row: dict[str, Any]) -> int:
    veh = _to_int(row.get("VEH"), default=0)
    if veh < 0:
        return 0
    return min(veh, 6)


def template_features(template: dict[str, Any]) -> dict[str, dict[str, float]]:
    h = template["household"]
    members = template["members"]
    features: dict[str, dict[str, float]] = {
        "age": {},
        "vehicle": {},
        "income": {},
        "household_flags": {},
        "disability": {},
    }

    for person in members:
        age = _to_int(person.get("AGEP"), default=-1)
        bucket = _age_bucket(age if age >= 0 else None)
        if bucket:
            features["age"][bucket] = features["age"].get(bucket, 0.0) + 1.0
        if _disability(person.get("DIS")):
            features["disability"]["disabled_persons"] = features["disability"].get("disabled_persons", 0.0) + 1.0

    features["vehicle"][_vehicle_bucket(_num_vehicles(h))] = 1.0

    income_bucket = _income_bucket(_household_income(h))
    if income_bucket:
        features["income"][income_bucket] = 1.0

    ages = [_to_int(p.get("AGEP"), default=-1) for p in members]
    if any(0 <= age < 18 for age in ages):
        features["household_flags"]["has_child_member"] = 1.0
    if any(age >= 65 for age in ages):
        features["household_flags"]["has_elderly_member"] = 1.0

    return features


def calibrate_weights(
    templates: list[dict[str, Any]],
    targets: dict[str, Any],
    iterations: int = 60,
    groups: tuple[str, ...] = ("age", "vehicle", "income", "household_flags", "disability"),
) -> None:
    feature_cache = [template_features(t) for t in templates]
    weights = [float(t["base_weight"]) for t in templates]

    for _ in range(iterations):
        for group in groups:
            group_targets: dict[str, float] = targets.get(group, {}) or {}
            if not group_targets:
                continue
            current: dict[str, float] = {k: 0.0 for k in group_targets}
            for w, feats in zip(weights, feature_cache):
                for key, val in feats.get(group, {}).items():
                    if key in current:
                        current[key] += w * val

            ratios = {}
            for key, target in group_targets.items():
                if target <= 0:
                    continue
                cur = current.get(key, 0.0)
                if cur <= 0:
                    continue
                ratios[key] = max(0.2, min(5.0, target / cur))

            for idx, feats in enumerate(feature_cache):
                vals = feats.get(group, {})
                if not vals:
                    continue
                contribution_sum = sum(abs(v) for k, v in vals.items() if k in ratios)
                if contribution_sum <= 0:
                    continue
                factor = 1.0
                for key, val in vals.items():
                    if key in ratios and val > 0:
                        factor *= ratios[key] ** (val / contribution_sum)
                weights[idx] *= factor

        # Keep weights numerically stable. Absolute scale does not matter for sampling probabilities.
        mean_weight = sum(weights) / max(1, len(weights))
        if mean_weight > 0:
            weights = [max(1e-9, w / mean_weight) for w in weights]

    for template, weight in zip(templates, weights):
        template["calibrated_weight"] = float(weight)


def _build_household(template: dict[str, Any], household_id: str) -> tuple[Household, list[Person]]:
    h = template["household"]
    members = template["members"]
    persons: list[Person] = []
    has_disabled = False
    has_elderly = False
    has_child = False

    for idx, member in enumerate(members, start=1):
        age = _to_int(member.get("AGEP"), default=-1)
        age_val = age if age >= 0 else None
        disabled = _disability(member.get("DIS"))
        role = _role(age_val)
        person = Person(
            person_id=f"{household_id}_p{idx:02d}",
            household_id=household_id,
            age=age_val,
            sex=_sex_label(member.get("SEX")),
            disabled=disabled,
            education=_education_label(member.get("SCHL")),
            personal_income=_clean_money(member.get("PINCP")),
            role=role,
            source_template_id=template["serial"],
        )
        persons.append(person)
        has_disabled = has_disabled or disabled
        has_elderly = has_elderly or role == "elderly"
        has_child = has_child or role == "child"

    num_vehicles = _num_vehicles(h)
    household = Household(
        household_id=household_id,
        source_template_id=template["serial"],
        household_size=len(persons),
        household_type=_household_type(h.get("HHT")),
        household_income=_household_income(h),
        num_vehicles=num_vehicles,
        has_vehicle=num_vehicles > 0,
        has_smartphone=_smartphone(h.get("SMARTPHONE")),
        has_internet=_internet(h.get("ACCESS")),
        has_disabled_member=has_disabled,
        has_elderly_member=has_elderly,
        has_child_member=has_child,
        extra={
            "pums_wgtp": _to_float(h.get("WGTP"), default=0.0),
            "calibrated_weight": template.get("calibrated_weight"),
            "vehicle_bucket": _vehicle_bucket(num_vehicles),
            "income_bucket": _income_bucket(_household_income(h)),
        },
    )
    household.archetype_id = classify_household(household)
    return household, persons


def create_vehicle_agents(households: list[Household], persons: list[Person], one_vehicle_per_household: bool = True) -> list[VehicleAgent]:
    persons_by_household: dict[str, list[str]] = {}
    for person in persons:
        persons_by_household.setdefault(person.household_id, []).append(person.person_id)

    vehicles: list[VehicleAgent] = []
    for household in households:
        if household.num_vehicles <= 0:
            continue
        vehicle_count = 1 if one_vehicle_per_household else household.num_vehicles
        for idx in range(vehicle_count):
            vehicles.append(
                VehicleAgent(
                    vehicle_id=f"{household.household_id}_veh{idx + 1:02d}",
                    household_id=household.household_id,
                    occupants=persons_by_household.get(household.household_id, []) if idx == 0 else [],
                    origin=dict(household.home_location),
                )
            )
    return vehicles


def sample_population(
    templates: list[dict[str, Any]],
    target_population: int,
    seed: int,
) -> tuple[list[Household], list[Person], list[VehicleAgent]]:
    rng = random.Random(seed)
    weights = [max(1e-9, float(t.get("calibrated_weight", t["base_weight"]))) for t in templates]
    households: list[Household] = []
    persons: list[Person] = []

    while len(persons) < target_population:
        template = rng.choices(templates, weights=weights, k=1)[0]
        household_id = f"hh_{len(households) + 1:06d}"
        household, household_persons = _build_household(template, household_id)
        households.append(household)
        persons.extend(household_persons)

    vehicles = create_vehicle_agents(households, persons, one_vehicle_per_household=True)
    return households, persons, vehicles


def summarize(
    households: list[Household],
    persons: list[Person],
    vehicles: list[VehicleAgent],
    targets: dict[str, Any],
    templates: list[dict[str, Any]],
) -> dict[str, Any]:
    def count_dict(values: list[str | None]) -> dict[str, int]:
        out: dict[str, int] = {}
        for value in values:
            key = value or "unknown"
            out[key] = out.get(key, 0) + 1
        return dict(sorted(out.items()))

    age_counts: dict[str, int] = {}
    for person in persons:
        bucket = _age_bucket(person.age)
        if bucket:
            age_counts[bucket] = age_counts.get(bucket, 0) + 1

    return {
        "templates": len(templates),
        "households": len(households),
        "persons": len(persons),
        "vehicles": len(vehicles),
        "acs_target_population": targets.get("total_population"),
        "acs_target_households": targets.get("total_households"),
        "archetypes": count_dict([h.archetype_id for h in households]),
        "vehicle_buckets": count_dict([h.extra.get("vehicle_bucket") for h in households]),
        "income_buckets": count_dict([h.extra.get("income_bucket") for h in households]),
        "age_buckets": age_counts,
    }


def write_diagnostics(path: Path, summary: dict[str, Any], targets: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    groups = [
        ("age", "age_buckets"),
        ("vehicle", "vehicle_buckets"),
        ("income", "income_buckets"),
    ]
    for group, summary_key in groups:
        synthetic = summary.get(summary_key, {}) or {}
        for category, target in (targets.get(group, {}) or {}).items():
            observed = float(synthetic.get(category, 0.0))
            diff = observed - float(target)
            pct_diff = (diff / float(target) * 100.0) if float(target) else 0.0
            rows.append(
                {
                    "group": group,
                    "category": category,
                    "target": round(float(target), 4),
                    "synthetic": round(observed, 4),
                    "diff": round(diff, 4),
                    "pct_diff": round(pct_diff, 4),
                }
            )

    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["group", "category", "target", "synthetic", "diff", "pct_diff"])
        writer.writeheader()
        writer.writerows(rows)


def scale_targets(targets: dict[str, Any], target_population: int) -> dict[str, Any]:
    original_population = float(targets.get("total_population") or target_population)
    if original_population <= 0:
        return targets
    factor = float(target_population) / original_population

    scaled = json.loads(json.dumps(targets))
    scaled["total_population"] = float(target_population)
    if scaled.get("total_households") is not None:
        scaled["total_households"] = float(scaled["total_households"]) * factor

    for group in ("age", "vehicle", "income", "household_flags", "disability"):
        for key, value in (scaled.get(group, {}) or {}).items():
            scaled[group][key] = float(value) * factor
    scaled["scale_factor_from_acs_population"] = factor
    scaled["original_acs_total_population"] = original_population
    return scaled


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an ACS-calibrated synthetic Paradise population from PUMS.")
    parser.add_argument("--household-csv", type=Path, required=True)
    parser.add_argument("--person-csv", type=Path, required=True)
    parser.add_argument("--acs-tidy-csv", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--st", default="06")
    parser.add_argument("--puma", default="00702")
    parser.add_argument("--target-population", type=int, default=None)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--iterations", type=int, default=60)
    args = parser.parse_args()

    templates = read_pums_templates(args.household_csv, args.person_csv, st=args.st, puma=args.puma)
    targets = read_acs_targets(args.acs_tidy_csv)
    target_population = args.target_population or int(round(float(targets["total_population"])))
    targets = scale_targets(targets, target_population)

    calibrate_weights(templates, targets, iterations=args.iterations)
    households, persons, vehicles = sample_population(templates, target_population=target_population, seed=args.seed)
    summary = summarize(households, persons, vehicles, targets, templates)
    summary["seed"] = args.seed
    summary["iterations"] = args.iterations
    summary["st"] = args.st
    summary["puma"] = args.puma

    save_json(args.output_dir / "synthetic_households.json", [asdict(x) for x in households])
    save_json(args.output_dir / "synthetic_persons.json", [asdict(x) for x in persons])
    save_json(args.output_dir / "synthetic_vehicles.json", [asdict(x) for x in vehicles])
    save_json(args.output_dir / "acs_targets.json", targets)
    save_json(args.output_dir / "summary.json", summary)
    write_diagnostics(args.output_dir / "calibration_diagnostics.csv", summary, targets)


if __name__ == "__main__":
    main()
