# Figure 4 · Native PDAT example

This optional renderer uses the v5 Figure 4 preparation and plotting code. The case is the base scenario with native fire mapping, PDAT and seed 20260721. Figure 3 was supplied as a finished image and has no drawing step here.

## Run from the repository root

Replace INPUTS with the path to the separate Figure 4 case directory. The table check uses only NumPy and pandas.

```sh
python geo/draw.py --inputs INPUTS --check-only
```

For the full map, use a separate environment for the optional packages. The tested configuration used Python 3.10.20 and Arial. Font substitution may change the layout.

```sh
python -m pip install -r geo/requirements.txt
python geo/draw.py --inputs INPUTS --out OUTPUT
```

The script writes `F4.png` and `F4.svg` under OUTPUT. It reads local files and prepares the tables in memory. Both outputs depict household locations.

## External inputs

These files come from the study's Figure 4 case archive. They are excluded from this repository. Preserve the relative paths below. The first five files suffice for the table check.

| Path under INPUTS | Source and purpose |
| --- | --- |
| `data/household_assignment.csv` | Model household IDs and assigned home coordinates in EPSG:32610 |
| `archive/validated_case/run.json` | Run metadata identifying the example |
| `archive/validated_case/behavior/vehicle_departures.csv` | Simulated release times and origins |
| `archive/validated_case/road/road_step_summary.csv` | Traffic counts for each 15-minute update |
| `archive/validated_case/road/road_state_by_step.csv` | Directed link IDs, counts and nominal storage |
| `gis/01_model/roads.shp` | Model road network with the matching directed u, v and key fields |
| `gis/02_reference/Paradise.shp` | Paradise town boundary from the Census reference layer |
| `gis/03_terrain/Fig4_Paradise_USGSTopo.tif` | Georeferenced USGS topographic basemap cropped to the study extent |

Include the .dbf, .shx, .prj and .cpg sidecars with each shapefile. Exact map reproduction requires the study's geometry and raster extent. The public aggregate time series alone cannot reconstruct them.

## Checks and interpretation

The script matches cumulative releases, successful first-attempt entries and active vehicles against `data/main/evidence/time_runs.csv` in this repository. It checks 11,161 assigned households, 10,388 releases and 32 updates with 4,013 directed edges each.

For 08:30, 09:30 and 10:30, panel b uses the larger directional ratio of vehicles to nominal storage for each of 2,020 links. The colors use counts before movement. The active-vehicle totals below the maps use the end of the same update. First-attempt entries peak at 1,705 at 09:00 and active vehicles peak at 5,786 at 10:15. These values describe the selected run.
