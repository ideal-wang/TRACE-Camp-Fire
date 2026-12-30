# Data guide

## Units and joins

Times refer to 8 November 2018 in Paradise, California. The case clock starts at 06:30 and advances in 15-minute steps. In the main time series, `minute` is elapsed time from 06:30. Values in `clock` are local times. The `seed` field is a pairing identifier. Join by identifier within each comparison and retain the scenario name. The same identifier can occur in several different experiments.

| Location | Observation unit and use |
| --- | --- |
| [main/evidence/runs.csv](../data/main/evidence/runs.csv) | One configuration and identifier. The five configurations each have 50 rows. |
| [main/evidence/time_runs.csv](../data/main/evidence/time_runs.csv) | One configuration, identifier and clock time. Counts include household releases, scheduled trips, vehicles on the network and cumulative exits. |
| [main/evidence/observations.csv](../data/main/evidence/observations.csv) | Spatial view, time window and site. Use the intersection view for the 726 non-closure observations. |
| [main/evidence/grades.csv](../data/main/evidence/grades.csv) | Ordered traffic codes for each run. The analysis uses the corresponding observation order. |
| [series/tables](../data/series/tables) | Results by batch. Each subdirectory provides run-level evidence and paired summaries. Some files also carry comparison rows reused from another batch. |
| [notification](../data/notification) | Modeled notices, timing checks and aggregate responses. The issue-time scenarios shift ten modeled starts, including the 07:46 operational request preceding CodeRED initiation at 07:57. |
| [derived](../data/derived) | Compact statistical inputs, including traffic counts, release matches, trip demand, time arrays and road geometry. |
| [calibration](../data/calibration) | Historical intersection cells before calibration and the archived predictions at the selected threshold set. |

### Outcome definitions

- `released` counts households entering DEPARTED before pickup matching. Its denominator for the reported percentage is 11,161 households. The 767 households without a vehicle rely on a separate pickup process. This measure excludes departures as assisted passengers.
- `trips` counts all generated vehicle journeys. `peak` is the maximum number of active vehicles for one run. `exit_pct` is 100 times trips reaching a modeled exit by 14:30 divided by all generated trips. `T50` measures elapsed minutes until at least half of all generated trips reach an exit.
- `mae` is the mean absolute difference in traffic codes. `score` combines error ratios across intersections, segments, corridors, calibration roads and diagnostic roads, weighted 0.25, 0.25, 0.15, 0.15 and 0.20. These views overlap. The column labeled `holdout_road_nonblock_mae` denotes the diagnostic subset. All nine roads informed threshold selection.
- A change in percent uses the ratio of means. A change in percentage points uses the difference of completion shares on the 0–100 scale. The [comparison table](../results/tables/key_findings.csv) gives the paired direction counts. A lower value can have different implications for different metrics.

## Experimental comparisons

| Batch | Entries counted | Design |
| --- | ---: | --- |
| Main | 250 | Rule, P, PD, PDA and PDAT |
| Replay | 101 | One original PD roster of 15,488 trips plus 50 schedules for each of two donors |
| Controls | 150 | Full PDAT, omitted action history and activity-only duration |
| Interventions | 650 | Baseline and 12 alternatives. The baseline reuses 50 main PDAT road outputs. |
| Literature | 550 | Eleven adapted specifications |
| Counting | 100 | Two additional interval-based configurations |
| Interruption | 50 | Immediate danger can interrupt the activity in PDAT |

Together these represent 1,851 scenario entries. Some comparisons in the CSVs repeat the same references. Treat the shared population, learned policies and hazard export as fixed.

**S3.** [The anonymized schedules](../data/replay/schedules.npz) store PD slots, original release times, request times, official-vehicle flags and donor slot/time pairs in minutes from 06:30. A negative slot denotes an unmatched donor. A negative request time denotes a trip without an assigned request. Replays hold a single PD roster and both hazard fields at noon values for the period after noon. Unmatched trips retain PD timing. The original pickup assignments remain fixed. An early helper release precedes a request, which can occur before or after the helper leaves its origin. It does not establish the order of pickup arrival and request. Use the replay to study timing sensitivity conditional on the roster.

**S4.** Matching values in the three `roster_id` fields indicate equal household sets for the stated cohorts. These labels let readers compare cohorts across settings. Household membership cannot be recovered from the labels.

**S7.** [The calibration script](../analysis/findings.py) evaluates 3,274,410 ordered combinations. Excluding 92 observed closures leaves 726 records. The earlier Rule trial retains the simulated closure codes at 61 cells (48 of code 6 and 13 of code 7). It applies count thresholds at the remaining 665. The minimum absolute error sum is 849. The eight tied sets start at 1, 2, 3 and a fourth bound from 233 to 240. The analysis uses 233. [The later sensitivity check](../analysis/verify.py) instead uses counts at all 726 cells in each current Rule and PDAT run with upper cut points of 216, 233 or 240. The same observation set informed calibration and evaluation. Counts alone cannot identify the cause of an obstruction.

**S8a.** Use the reference within the controls batch. Official pickup vehicle IDs in that batch differ from those in the main series. The mean peak changes from 5,709.02 to 6,466.52 (+13.27%). The main PDAT peak of 5,666.52 belongs to the separate PDA–PDAT comparison.

## Output map

The [reference directory](../results/tables) contains numerical outputs and descriptive content from the table layouts. The latter supply labels and methodological statements. Rebuilding these tables does not independently validate every descriptive statement.

| Paper location | Files |
| --- | --- |
| Main Tables 1–2 | Main01–02 |
| S1 | Supp01–03, s1_ranks |
| S2 | Supp04–05, Table_S2c, s2_error_by_cell, s2_sites |
| S3–S4 | Supp06–08, s3_matching, s3_ratios, s4_rosters |
| S5–S6 | Supp09–13 |
| S7 | Supp14–15, S7_calibration, threshold_check |
| S8 | Supp16–20, s8_controls, s8_paired, key_findings |
| S9–S10 | Supp21, literature comparisons and road-level results |
| S11 | Supp22, s11_audit, figure8_curves |
| Figures 5–9 and S1–S4 | F5–F9 and G1–G4 in [results/figures](../results/figures) |

The SVGs are analytical renderings. Editorial annotations and typography may differ from the manuscript. The checks compare the regenerated tables and nine SVGs against the supplied analytical references.
