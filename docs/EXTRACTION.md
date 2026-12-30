# From one completed case to the main evidence tables

This optional step follows the [simulation instructions](../simulation/README.md). It requires the outputs of a full main-series case, including the three validation stages. The small example time series under `data/main/runs/` is insufficient for extraction.

For example, run the following from the repository root after completing PDAT and Rule with the same seed. Replace the paths with the two output directories and an empty destination.

```sh
python analysis/extract_case.py --case work/pdat_20260721 --rule-case work/rule_20260721 --output work/export_pdat_20260721
```

Rule scores against itself. For another policy, omitting `--rule-case` uses only the five paired Rule error components from `data/main/evidence/runs.csv` as the score denominator. The script prints a notice in this case. Supplying a local Rule run allows the extraction to proceed without reading published run statistics. Both paths use the published observation keys and scoring weights.

## Three outputs

| File | How to compare it with the corresponding file under `data/main/evidence/` |
| --- | --- |
| `runs.csv` | Match by arm and seed. Household release times come from behavior departures. Trip counts include added vehicles. Exit shares and T50 use all generated trips, including trips scheduled after the last update. T50 stays blank if the run never reaches half. |
| `time_runs.csv` | Match by arm, seed and minute. The first of 33 behavior updates is at 06:30. The first of 32 road updates ends at 06:45, so the initial road values are zero. Scheduled trips and actual road entries are distinct. |
| `grades.csv` | Compare the 1,674 characters in `updated` in the row order of `observations.csv`. The script matches cells by view, minute, site, road and observed category. It excludes observed closures and keeps simulated closures. |

The validation stages produce traffic categories. Intersections use cut points 1, 2, 3 and 233. The segment and corridor stages each select a threshold set for their main error measure. Their separate `common_*` columns use 1, 2, 3 and 216. The extractor checks the stage summaries against cell errors. For the two road subsets it averages the four-decimal road errors weighted by observation counts. The unrounded intersection error supplies `mae`.

The extractor checks the case plan, vehicle occupancy mode, demand seed, clocks, household and vehicle counts, and validation keys. It writes aggregate results to the chosen directory and leaves the simulation files and repository evidence unchanged. Rebuilding the paper tables from the distributed evidence does not require this step.
