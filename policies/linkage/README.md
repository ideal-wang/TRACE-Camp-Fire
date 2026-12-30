# Optional linkage of archived decisions

The public policy fit starts at [transitions.csv.gz](../inputs/transitions.csv.gz). This earlier step is for people who already have the corresponding private simulation archive. It uses the Python standard library, makes no model calls and requires no credentials. It only reconstructs the paired intervals used for the v5 estimates. Resident destinations remain a separate input.

From the repository root, replace BATCH with the public source_run key, STATES with the directory of resident state files and CALLS with the chronological calls file.

```sh
python policies/linkage/pair.py --run BATCH STATES CALLS --check
python policies/linkage/pair.py --run BATCH STATES CALLS --output build/linked.csv.gz
```

Repeat `--run` once for each batch in a combined export. Use a distinct neutral key for every batch. The optional `--check` compares the selected batches with the released records by batch, resident and step across all 27 columns. Combining both flags validates before writing. The output must be a new file.

## Expected input

- STATES contains one `*_state.json` per resident, with a unique string ID (field `id`, retaining leading zeroes), a unique `persona` and the `evacuation_capacity` ownership fields.
- CALLS is a JSON Lines file with `stage`, `step`, `prompt` and a JSON response string in `response`. The extraction rules in [context.py](context.py) expect the study's structured prompt sections. Other stages are ignored.

## Inclusion rules

The prompt persona identifies the resident for each stage. A falling step counter must restart with cognition at step zero. Only the last execution contributes. Duplicate resident, stage and step combinations within an execution raise an error. The cognition clock starts at 06:45 and advances by 15 minutes.

Both stages must match on resident and step. The provisional reasoning in the cognition response must be nonempty and equal to the reasoning carried into the action prompt after trimming surrounding whitespace. Each retained pair also needs a modeled resident type, an intent type, three finite state changes, a known hazard, a physical action and a coordination field. Elapsed cue bins are computed from retained records for that resident in that batch.

The export omits prompt text, personas, reasoning and file locations. Matching decisions checks the linkage and cannot establish which model service handled an individual request.
