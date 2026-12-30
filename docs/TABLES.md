# Reading the v5 table outputs

Use `python reproduce.py` for an isolated rebuild. To inspect each stage, run these commands in a disposable copy of the repository with assertions enabled.

```sh
python analysis/verify.py
python analysis/tables.py
python analysis/charts.py
python analysis/findings.py
```

The scripts write tables and diagnostics to `data/derived/`. The reference copies in `results/tables/` are for comparison. The four scripts do not read them. The JSON layouts in `data/` supply labels, design choices, explanatory text and blank cells for computed values. The verification script checks selected published values as regression tests. Those checks do not supply numbers to the table generator.

## What the scripts can reproduce

| Files | Source and scope |
| --- | --- |
| Main01–02 | Design and method descriptions. In Main01 the P comparison changes both the psychological-state updates and the preparation trigger. |
| Supp01–08 | Run inventories, rankings, paired contrasts, observation-level diagnostics, schedule replay and pickup summaries from the main and supplementary series. |
| Supp09 | Case specifications and assumptions. The script inserts quantities from the closure, pickup and vehicle-access data. The Rule delay starts at awareness, uses whole-minute rounding and then rounds to 15-minute steps. |
| Supp10 | Release, trip and peak statistics. The release denominator is the case population of 11,161 households. The peak column averages individual run maxima. |
| Supp11 | Policy evidence counts from `policies/counts.json` and the destination records. The policy verification step checks the compilation counts separately. |
| Supp12 | The example uses `policies/example.csv` for the intent, action labels and changes in state. Prompt excerpts, selected response fields and the execution narrative are supplied illustrations. The [preparation check](../policies/teacher/example.py) independently tests the waiting steps against the recorded status. The [three complete prompts](../policies/teacher/TRACE_S6_Full_Prompts.md) document the 08:00 step for this resident. |
| Supp13 | A worked example using fitted action and duration cells. The context, eligible actions and two uniform draws are fixed for illustration. The script recovers counts from the smoothed weights, applies the mask and computes the sampled action and duration. |
| Supp14–20 | Scoring weights and view sizes, threshold sensitivity, policy controls, interval counting and interruption comparisons. Scoring definitions and threshold choices are design inputs. |
| Supp21–22 | Literature families and their adaptation descriptions are supplied. The variant counts and intervention contrasts are computed by scenario name. |
| Table_S2c | Observed record counts for each of the seven road condition codes, with category descriptions from `data/S2c_layout.json`. |

`tables.json` combines table content for reuse. The other CSV files include intermediate checks, figure data and selected findings. Several files present different summaries of the same runs.

## Pairing and interpretation

Each of five main configurations has 50 identifiers. The script aligns configurations by identifier and rejects duplicate or missing pairs. It recomputes all five error components for each of the 250 runs from 1,674 observation codes in the distributed row order of `data/main/evidence/observations.csv`. Each component must agree with the exported four-decimal value to within 0.0000500001. The last two views overlap the first. Treating all five as independent samples would double-count observations. A tie for the most frequent predicted category is resolved in favor of the lower code.

The S3 replay uses one PD reference schedule and 50 schedules each for PDA and PDAT. All 101 records report the same reference seed (20260721), 15,488 trips, 716 pickup assignments and 84 official trips. The script checks those totals and the reported matching counts. Aggregate counts cannot establish that individual roster entries are identical. The replay contrast is conditional on the fixed cohort and matching procedure. It excludes the effect of generating a different travel demand.

The S7 calibration search and the sensitivity comparisons answer different questions. Calibration evaluates candidate cut points against the calibration records. Sensitivity applies alternative category 5 cut points to the comparison runs. The paired 95% intervals describe variation over simulation identifiers for this case.
