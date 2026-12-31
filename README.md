# TRACE · Camp Fire evacuation in Paradise, California

Research code and data for *TRACE: Modeling wildfire evacuation traffic from household response sequences with LLM-derived policies* (v5).

TRACE estimates household rules from synthetic resident histories, generates vehicle trips and routes them through the 2018 Camp Fire road network. The household and road simulations use compiled policies. They make no online language-model calls. Traffic congestion does not feed back into pre-departure choices.

[MIT license](LICENSE) · [Prompt templates](policies/teacher/templates) · [Full prompt example](policies/teacher/TRACE_S6_Full_Prompts.md) · [Key findings](results/tables/key_findings.csv) · [Data guide](docs/DATA.md) · [Table guide](docs/TABLES.md) · [Data sources and reuse](NOTICE.md)

## Reproduce the results locally

Use Python 3.12 with assertions enabled in a fresh environment. Run from the directory containing this README.

```sh
python -m pip install -r requirements.txt
python reproduce.py --output build
```

Choose a new output directory for each run. The command checks the package, case definitions and warning clocks. It checks the S6 cognition, dialogue and action inputs against the linked example, tests the preparation rule and rebuilds 100 fixed-trip schedules. It estimates the policies from linked records, evaluates the traffic data and repeats the intersection calibration search. The resulting 39 table files and nine analytical SVGs are compared with the [reference results](results). The program works in a temporary directory. It reads the supplied simulation outputs and leaves them unchanged.

| Command | Scope |
| --- | --- |
| `python reproduce.py --integrity-only` | Public file inventory, experimental design, warning times, S6 preparation and simulation unit tests using the standard library |
| `python reproduce.py --quick` | Also reproduce schedule checks, numerical results, calibration and graphs |
| `python reproduce.py` | Also fit and verify the policies, without keeping temporary products |
| `python reproduce.py --output build` | Keep regenerated tables, figures, intermediate activity records and fitted policies |

[SHA256.csv](SHA256.csv) covers distributed files only. Use an unmodified release for verification. Run the individual modules for development.

## What each part does

| Location | Inputs and outputs |
| --- | --- |
| [policies](policies/README.md) | Estimate state, destination, activity and persistence policies from linked synthetic decisions. Includes the [S6 example](policies/teacher/example.py) and [optional linkage](policies/linkage/README.md). |
| [simulation](simulation/README.md) | Construct the population and run Rule, P, PD, PDA or PDAT for one seed. The case driver starts from the prepared population. |
| [experiments](experiments/README.md) | Run timing replay, history and duration controls, counting and interruption tests, literature adaptations and interventions. |
| [analysis](docs/EXTRACTION.md) | Extract a completed main case. Rebuild estimates and analytical figures from [study inputs](data). |
| [geo](geo/README.md) | Rebuild Figures 3 and 4 with the separately supplied map frames and geographic inputs. |
| [results](results) | Compare new results with tables and analytical renderings of Figs. 5–9 and S1–S4. Figures 1–2 are conceptual. |

## Read the comparisons

The five main policies use 50 paired identifiers, a shared population, native fire mapping and the same driver-transfer rule. The [design](data/main/evidence/design.json) records how the 50 identifiers were selected. The supplementary analysis contains 1,601 design entries. Fifty intervention baseline entries reuse the main PDAT runs. Other main reference rows appear in comparison tables for pairing. Counting all rows as independent experiments would overstate replication.

| Comparison | Mean result |
| --- | ---: |
| PDAT versus Rule, intersection category MAE | −12.20% |
| PDAT versus PDA, peak active vehicles | −22.60% |
| PDAT versus PDA, time for half of generated trips to exit | +16.8 min |
| Activity-only durations versus full PDAT within S8a, peak active vehicles | +13.27% |
| Interruptible PDAT versus PDA within S8c, peak active vehicles | +9.64% |
| Government issue times 30 minutes earlier versus baseline, exit share at 14:30 | +1.75 percentage points |

S3 holds one 15,488-trip PD roster fixed and varies matched times. S7 distinguishes the original Rule threshold search from sensitivity checks on the current paired runs. S8a uses its own full-PDAT reference. The [data guide](docs/DATA.md) gives denominators and interpretation limits.

## Run additional cases

These previews do not need external data.

```sh
python simulation/run.py --policy pdat --seed 20260721 --dry-run
python experiments/scenarios.py --list
python experiments/scenarios.py --group controls --arm full_pdat --seed 20260721 --dry-run
```

Full road simulations require separate georeferenced hazard, network and population inputs. Figures 3 and 4 require external inputs listed in [the map guide](geo/README.md). Use separate environments for the simulation and map dependencies. Keep any resulting location-linked files outside version control. The optional linkage step requires the private decision archive. The public records support policy estimation and cannot independently identify the model that served each offline request.

## License

TRACE source code and reusable prompt templates are distributed under the [MIT License](LICENSE). See [data sources and reuse](NOTICE.md) for the separate scope of study data, fitted parameters, outputs and third-party materials.
