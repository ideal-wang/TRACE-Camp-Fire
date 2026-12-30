# Data sources and reuse

The TRACE authors prepared the synthetic decision records, derived model policies, simulation outputs and analysis for the Camp Fire study. Household and resident identifiers refer to synthetic entities. The compact example uses simulated messages. Geographic features correspond to real locations.

- Traffic categories, notifications and closure chronology draw on Maranghides et al. (2023), [NIST Technical Note 2252](https://doi.org/10.6028/NIST.TN.2252). The time-window matching, grading and counterfactuals are TRACE calculations.
- Road geometry in `data/derived/map.json` and the road depiction in Figure S2 are derived from © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). See the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) for the OpenStreetMap database.
- Population construction used the U.S. Census Bureau's 2018 American Community Survey one-year California public use microdata and 2014–2018 five-year estimates. The location-linked household microdata are excluded from this release.
- Fire exposure inputs to the historical simulations came from Wang, Wang and Zhou, [WUI-CAST](https://doi.org/10.1016/j.ress.2026.113963). The original fire grids, third-party basemaps and source imagery are excluded.
- [Supplementary comparison definitions](results/tables/Supp21.csv) identify the studies used for the adapted behavioral rules.

## License scope

The [MIT License](LICENSE) covers the original TRACE source code and the reusable [prompt templates](policies/teacher/templates) contributed to this repository.

This release grants no separate data license for the synthetic histories, example field values, recorded prompts, fitted policy parameters, simulation evidence, reference tables or figures. Third-party material retains its source terms. Refer to the sources above and contact the authors for data reuse questions.

Please cite the paper and identify the revision used when reporting study results.
