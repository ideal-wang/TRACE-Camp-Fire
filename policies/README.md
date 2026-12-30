# TRACE v5 household policies

Run these commands from the repository root. They use Python 3.12 and pandas with no network calls.

```sh
python policies/verify.py
python policies/verify.py --output build/policy-fit
```

The first command estimates the policies in memory, compares the fitted objects with the supplied files, checks the S6 example and exits without changing the inputs. The second also writes profiles, fitted tables, intermediate activity records and duration spells to a new directory. Select a fresh output location on subsequent runs.

## Estimation inputs

- [Linked decisions](inputs/transitions.csv.gz) cover 88,027 matched resident intervals. The unique key is the combination of `source_run`, `agent_id` and `step`. Preserve leading zeroes when reading agent IDs.
- [Resident destinations](inputs/agent_destinations.csv.gz) contain 4,512 resident–run histories, including histories without a named exit. Of those, 4,170 belong to the seven modeled types and 3,063 of those have one of the five modeled exits.
- [Behavior settings](inputs/settings.json), the [Rule profile](runtime/rule.json), [initial destination rules](runtime/destination_rule.json) and [action schema](runtime/action_schema.json) specify the configuration used for fitting and execution. They are fixed inputs. Policy profile version tags refer to components, while v5 identifies the study.

The project reports DeepSeek-V4-Flash and temperature 0. Per-request model identity and temperature cannot be checked from these released records. The start of the reproducible workflow is the linked synthetic decisions. The offline population consists of 1,003 residents in 426 households. Four runs included every resident. Five runs each included a different 100-resident subset. A history counts one resident participating in a run even if records end early. The batch `memory_6.26_batch_b` contains three complete paired steps. It contributes 2,778 linked transitions and 1,859 activity onsets.

## Estimators and references

| Component | Estimation unit | Source |
| --- | --- | --- |
| P, state changes | 88,027 linked intervals, 1,294 supported cells | [psychology.py](compiler/psychology.py) |
| D, exit preferences | Eligible resident histories grouped by type and source run | [destinations.py](compiler/destinations.py) |
| A, activity choice | 16,832 onsets, 538 supported cells in the main analysis | [actions.py](compiler/actions.py) and [onset_mask](verify.py) |
| T, persistence | 9,167 completed spells, 166 supported cells | [durations.py](compiler/durations.py) |

The main activity fit counts the first eligible label, each change and the first label after a gap. The S8b interval fit counts all 37,617 eligible intervals, producing 1,086 supported cells. In [counts.json](counts.json), `action_fit_rows` and `action_cells` describe the interval fit. `activity_onsets` and `onset_action_cells` describe the main fit. Both fits share the duration table. T spans identical labels separated by gaps and excludes 755 right-censored spells from the 9,922 persistent spells.

## Profiles used at execution

Paths in the second and third columns are relative to [runtime](runtime). The simulation supplies the run-specific identifier to the action sampler.

| Arm | Household profile | Destination profile |
| --- | --- | --- |
| Rule | rule.json | destination_rule.json |
| P | p.json | destination_rule.json |
| PD | p.json | destination_compiled.json |
| PDA | pda.json | destination_compiled.json |
| PDAT | pdat.json | destination_compiled.json |

Rule starts preparation at the first update at or after empirical awareness. P also changes this trigger. Readiness or immediate danger can initiate preparation under P and PD. PDA and PDAT use the fitted action-choice policy. Activity durations apply in PDAT.

- [S8a controls](controls) remove the preceding activity from the lookup context or pool durations by activity alone. The latter preserves the support checks at every lookup level.
- [S8b profiles](interval) use the interval-based activity fit. The separate directory allows the profiles to resolve the correct neighboring lookup table.
- [S8c interruptible PDAT](controls/INT.json) uses the onset-based tables and permits immediate danger to interrupt the current activity.

## Worked S6 example

[example.csv](example.csv) contains the eligible records for synthetic resident `01002` in batch `memory`. The field `minute` is elapsed time since 06:30. At 07:30, step 3, PREPARE begins. The repeated label at 07:45 contributes only to the interval fit. At 08:00, step 5, the proposed driving action maps to DEPART_DRIVE and begins a new episode. This label represents a proposal. It cannot determine when the resident actually entered traffic.


The [optional linkage program](linkage/README.md) takes external resident states and matching cognition and action records. The public inputs start after this step.

[The S6 gate check](teacher/example.py) uses the linked actions and a compact record of the synthetic resident's state. The first drive proposal occurred under an evacuation order. The offline preparation rule held the resident for four updates. The recorded status changed to driving at 09:00. Run the check with `python policies/teacher/example.py`. The illustrative offline preparation rule is separate from the household simulator's Rule comparator.

[Read the three complete S6 prompts](teacher/TRACE_S6_Full_Prompts.md) for resident `01002` at 08:00. This example includes the local observations, the dialogue turn and the final action context exactly as recorded. The three [prompt templates](teacher/templates) use preformatted fields. The example checker renders each template and compares the entire text with its recorded input. The original call archive and full response logs are excluded.

Run any of these commands from the repository root to print one prompt without making a model call.

```sh
python policies/teacher/example.py --show-prompt cognition
python policies/teacher/example.py --show-prompt dialogue
python policies/teacher/example.py --show-prompt action
```

## Reuse the prompt templates

| Template | Fields | Context |
| --- | ---: | --- |
| [Cognition](teacher/templates/cognition.txt) | 14 | Observations, previous actions, broadcasts and memories |
| [Dialogue](teacher/templates/dialogue.txt) | 10 | Updated state, preliminary intent and local conversation |
| [Action](teacher/templates/action.txt) | 15 | Current state, dialogue, permitted actions and exit candidates |

The [S6 field values](teacher/example_fields.json) are preformatted strings extracted from the three recorded inputs. Values that contain serialized JSON preserve the exact spelling and spacing of the original prompts. To try another case, edit a copy of this file outside the repository and replace FIELDS below with that copy's path. The renderer uses Python string substitution and makes no network calls.

```sh
python policies/teacher/example.py --render-prompt cognition
python policies/teacher/example.py --render-prompt dialogue
python policies/teacher/example.py --render-prompt action
python policies/teacher/example.py --render-prompt action --fields FIELDS
```
