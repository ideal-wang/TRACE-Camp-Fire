# Supplementary experiments

Run these commands from the project root. A design preview needs only Python and the package files. The S3 schedule check also uses NumPy.

```sh
python experiments/scenarios.py --list
python experiments/scenarios.py --verify
python experiments/scenarios.py --group interventions --arm warning_issue_early30 --seed 20260721 --dry-run
python experiments/replay.py
python experiments/warning_clock.py
```

The verifier checks scenario identifiers, constructs commands for each arm at the first [paired seed](../data/series/seeds.csv) and checks reused references. Arm names are case-sensitive.

| Group | Study question | Entries |
| --- | --- | ---: |
| `replay` | Fig. 7 and S3. Substitute PDA or PDAT times on one PD trip roster. | 101 |
| `controls` | S8a. Compare full PDAT with two reduced lookup rules. | 150 |
| `counting` | S8b. Compare the interval fit with the main activity-onset fit. | 100 |
| `interrupt` | S8c. Allow immediate danger to interrupt ongoing activity. | 50 |
| `literature` | S1 and S9–S10. Adapt 11 published specifications to the common case. | 550 |
| `interventions` | Figs. 8–9 and S11. Compare 12 alternatives with the PDAT baseline. | 650 |

The `source` field marks reused main runs. For interventions the 50 PDAT reference entries are already in the 650. Controls have their own reference with household-based official vehicle identifiers. The rest use sequential IDs. Use the within-batch S8a contrast.

## External runs

Use the [simulation environment and input bundle](../simulation/README.md). Replace the capitalized paths with local paths and use a separate, empty output directory for each case.

```sh
python experiments/scenarios.py --group interventions --arm warning_issue_late30 --seed 20260721 --inputs DATA --output NEW_CASE
```

[Intervention settings](interventions.json) control issue starts, regional release, closures, pickup response and road supply. The timing shift preserves recipient delays, jitter keys and background messages. Regional staggering applies after destination assignment. The intervention series ends at the road stage. [Assistance accounting](assistance.py) links assigned vehicles to passenger households for the three response settings. Nominal delays of 22.5, 45 and 67.5 minutes correspond to 30, 45 and 75 minutes on the simulation clock.

[Literature adaptations](literature.py) supply household schedules using [case-specific cues and parameters](literature_inputs). Only the Castlemaine adaptation enables the public fleet. TRACE implements selected mechanisms on a shared case. The comparisons do not reproduce the original simulation platforms.

## Fixed-trip timing replay

Use `--arm pd`, seed 20260721 and `--pd-trips` alone for the reference. For a comparison, select the donor arm and seed. Both input files must be expanded vehicle departures from the corresponding [main runs](../simulation/README.md), under `road/vehicle_demand/vehicle_departures_expanded.csv` in each case.

```sh
python experiments/scenarios.py --group replay --arm pdat --seed 20260722 --inputs DATA --output NEW_REPLAY --pd-trips PD_CSV --donor-trips PDAT_CSV
```

[The matching code](replay.py) uses private vehicle IDs and official passengers' household IDs. Only matched departure times change. The public check performs the substitutions using anonymous integer slots and compares all 100 schedules with [matching counts](../data/series/tables/replay/matching.csv). It cannot verify private identities. Supply the correct original roster and donor for an external run. Both hazard fields remain fixed at noon values after noon. A helper leaving before a passenger requests assistance does not establish when it reaches the passenger. Interpret S3 as a timing comparison given the chosen roster.

