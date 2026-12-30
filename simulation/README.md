# TRACE v5 Camp Fire simulation

The main entry point runs one policy and one paired seed at a time. Run commands from the repository root. All behavior profiles come from the offline policy tables shipped with this release. No model API, account or network call is needed.

## Check the public configuration

```sh
python simulation/run.py --policy pdat --seed 20260721 --dry-run
```

This uses Python 3.10 or newer and only its standard library. It reads the policy files, resolves their referenced tables, checks the seed against `data/series/seeds.csv`, and constructs the eight commands. It creates no files and does not run a simulation or verify external data.

| Policy | Behavior profile | Destination profile |
| --- | --- | --- |
| Rule | rule.json | destination_rule.json |
| P | p.json | destination_rule.json |
| PD | p.json | destination_compiled.json |
| PDA | pda.json | destination_compiled.json |
| PDAT | pdat.json | destination_compiled.json |

The same seed sets the sequential action policy where active and the household extra-vehicle draw. Other fixed component seeds remain unchanged across arms. The first household vehicle can release one additional driver per eligible additional vehicle, with minimum age 16 and participation probability 0.78. Transfers reduce the original onboard counts. Official service vehicles never generate extra trips.

## Run with authorized external data

The public repository omits household and person records, assignments, mapped roads, hazard rasters, building records and observation geometry. Their absence prevents a full rerun from this repository alone. Use a separate trusted bundle with the case inputs and manifests. The listed dependency versions correspond to Python 3.10.

```sh
python -m pip install -r simulation/requirements.txt
python simulation/run.py --policy pd --seed 20260721 --inputs /path/to/data --output /path/to/new-run
```

Use an empty output directory outside the repository and separate from the input bundle. It will contain private inputs, intermediate tables and run outputs. Keep these outside version control.

| Path under the supplied data directory | Contents |
| --- | --- |
| `environment/manifest.json` | Mapping from each source filename relative to `environment/` to `target`, `bytes` and `sha256` for the expanded file. Targets are relative to the runtime data directory. |
| `environment/` | All files in that manifest. Includes native fire frames and georeferencing, building burn and location tables, drive graph, points of interest, safety and road supply inputs, NIST observations and corridor mapping. |
| `population/manifest.json` | A `files` array. Each selected entry has `file` under `data/population/initial_state/` and `uncompressed_sha256`. |
| `population/initial_state/` | Household, person and vehicle state JSON files named `household_states.json`, `person_states.json` and `vehicle_states.json`, plus any listed initial state index and summary. |

A source ending in `.gz` is decompressed before verification. Checks against the external manifests detect corruption relative to the supplied bundle. Verify provenance and access rights separately.

## Execution and interpretation

The pipeline runs behavior, pickup, destination assignment, vehicle demand, roads and three validations covering corridors, segments and intersections. Each stage must succeed and write its summary. The run configuration is in `camp_fire.json`. Behavior starts at 06:30 and road routing at 06:45 on 8 November 2018. Both run through 14:30 in 15-minute steps. Native landscape frames end at 12:00. Building records continue to 13:05. Later times hold the last available state of each field. Fire and building exposure affect speed. Observed NIST categories 6 and 7 constrain entry at intersections.

Supplementary callers use `configure` and `run_stages`. The noon building cutoff is restricted to S3 fixed-trip replay, which bypasses all trip-generation stages. That comparison measures road outcomes conditional on the input trips. It cannot identify behavioral responses to the clock change. A warning shift moves issue times before behavior, while a regional release delay reschedules assigned departures before vehicle expansion. Closure timing changes affect routing only. Both 30-minute shifts must preserve all 92 observed closure cells and the original validation observations.

The population preparation modules in `engine/population/` cover ACS calibration, building assignment and initial state construction. Inspect their arguments with `python -m simulation.engine.population.acs_calibrated_builder --help`, `python -m simulation.engine.population.spatial_assigner --help` and `python -m simulation.engine.population.evacuation_state_builder --help`. Rebuilding requires independent source tables and assignment inputs. A newly generated population does not establish identity with the study population.
