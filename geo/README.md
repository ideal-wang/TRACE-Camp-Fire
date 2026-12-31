# Figures 3 and 4

Run these commands from the repository root. Figures 3 and 4 use separate study archives. The scripts read local inputs and do not fetch maps or call a model. Keep the archives and rendered figures outside version control. The repository excludes the original map imagery, fire grids and location-linked records.

## Figure 3 – Camp Fire setting and inputs

Replace FIG3 with the extracted Figure 3 archive and OUTPUT with an output directory. For a full redraw, install the optional GIS and PDF dependencies in a separate environment. Use Arial to match the manuscript.

```sh
python -m pip install -r geo/requirements-figure3.txt
python geo/draw3.py --inputs FIG3 --out OUTPUT
```

The default command redraws panels c–e, the upper titles, the legends and the locator caption from the study inputs. It preserves the two supplied map frames at their native resolution. To use a separate GIS environment, pass its Python executable as `--plot-python PATH`. The outer interpreter then needs only PyMuPDF. The reference run used Python 3.10.20 with Matplotlib 3.10.8 for the panels and Python 3.12 with PyMuPDF 1.28.0 for assembly.

* **3a and 3b.** Supply `maps/3a.png` and `maps/3b.png` under FIG3. The reference frames were exported at four times the original map density in Edge, each 2,539 × 2,100 pixels. Use the English scale bars, inset and map annotations. Keep the outer titles and legends out of the frames. Use `--map-a PATH` or `--map-b PATH` to replace a frame.
* **3c.** The script draws time-labelled contours from the largest connected fire component in each five-minute frame. It colours building footprints by their first non-Safe step and separately marks buildings classified Safe through 13:05.
* **3d.** The detail uses residents per building. The locator aggregates residents at their assigned home coordinates on a 125 m grid.
* **3e.** The timeline combines issued notices, decision intervals, cumulative burned area, first ignitions and traffic observations. The fire area counts every reached cell once and holds the final value after noon.

### External inputs for a full redraw

Place `data` and `gis` under `FIG3/light` or directly under FIG3. The renderer uses the following paths within that directory.

| Path | Purpose |
| --- | --- |
| `data/buildings_shape.geojson`, `data/building_states.csv.gz` | Building footprints and state histories |
| `data/household_assignment.csv` | Assigned positions, household sizes and building IDs |
| `data/fire_grids.npz`, `data/grid_reference.tif` | Five-minute fire grids and spatial reference |
| `data/nist_intersections.csv`, `data/warnings.csv`, `data/run/decisions.csv` | Observation, warning and decision clocks |
| `gis/02_reference/Paradise.shp` and sidecars | Study boundary |
| `gis/03_terrain/Fig3c_Paradise_Mapbox.tif` | Georeferenced terrain for panel c |
| `gis/03_terrain/Fig3d-2_Paradise_NAIP.tif`, `gis/03_terrain/USGSShadedReliefOnly_z15.tif` | Aerial detail and locator relief |

### Assembly from cached panels

For an archive with existing PDF and SVG pairs, this command needs only PyMuPDF. It reads the two map frames and `cached/{Upper,Fig3c,Fig3d-2,Fig3e,Inset}` in both formats. Omit `--cached` after changing data or plotting code.

```sh
python geo/draw3.py --inputs FIG3 --out OUTPUT --cached
```

Both modes write `F3.png` (4,920 × 6,430 pixels at 750 dpi by default), `F3.pdf`, `F3.svg` and `F3.json`. The JSON records the map sizes and file checksums. The map frames remain raster images. The PDF and SVG preserve the contour lines, building outlines, grid cells and timeline as vector elements. Font substitution and library versions can affect rendering.

## Figure 4 – Native PDAT example

The example uses the base scenario, native fire mapping, PDAT and seed 20260721. The blue label in panel c sits above the 2,000 gridline. Change `ENTRY_LABEL_LIFT` in `geo/fig4.py` to adjust its height in canvas pixels. This setting only moves the text, leaving the peak marker, guide, series and panel d in place.

### Run from the repository root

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

### External inputs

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

### Checks and interpretation

The script matches cumulative releases, successful first-attempt entries and active vehicles against `data/main/evidence/time_runs.csv` in this repository. It checks 11,161 assigned households, 10,388 releases and 32 updates with 4,013 directed edges each.

For 08:30, 09:30 and 10:30, panel b uses the larger directional ratio of vehicles to nominal storage for each of 2,020 links. The colors use counts before movement. The active-vehicle totals below the maps use the end of the same update. First-attempt entries peak at 1,705 at 09:00 and active vehicles peak at 5,786 at 10:15. These values describe the selected run.

### Plot checks without private inputs

With the GIS dependencies installed, run `python geo/test_figures.py` to verify the peak values and label clearance against the public time series and check the Figure 3 panel bounds.
