"""Render Figure 4 from the external v5 native PDAT case and its offline GIS layers."""
import argparse
import os
from pathlib import Path
from types import SimpleNamespace


def map_links(gis, directions, links, times):
    import geopandas as gpd
    import numpy as np

    roads = gpd.read_file(gis / "01_model/roads.shp").to_crs(4326)
    keys = ["u", "v", "key"]
    roads[keys] = roads[keys].astype("int64")
    if roads.duplicated(keys).any():
        raise ValueError("Duplicate directed road geometry")
    directed = roads.set_index(keys).index.sort_values()
    roads["u"], roads["v"] = np.minimum(roads.u, roads.v), np.maximum(roads.u, roads.v)
    roads = roads.drop_duplicates(keys, keep="last").set_index(keys)
    result = {}
    for stamp in times:
        raw = directions.loc[directions.time == stamp].copy()
        if not raw.set_index(keys).index.sort_values().equals(directed):
            raise ValueError("Directional records do not match the GIS layer at " + stamp)
        raw["ratio"] = (raw.vehicles / raw.storage).round(4)
        raw["u"], raw["v"] = np.minimum(raw.u, raw.v), np.maximum(raw.u, raw.v)
        values = links.loc[links.time == stamp].set_index(keys).max_ratio
        if not values.index.sort_values().equals(roads.index.sort_values()):
            raise ValueError("Map records do not match the GIS layer at " + stamp)
        np.testing.assert_array_equal(values.sort_index(), raw.groupby(keys).ratio.max())
        result[stamp] = roads.assign(ratio=values)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path, help="External case directory (see geo/README.md)")
    parser.add_argument("--out", type=Path, help="Output directory for F4.png and F4.svg")
    parser.add_argument("--check-only", action="store_true", help="Validate case tables without GIS or rendering")
    args = parser.parse_args()
    if not args.check_only and args.out is None:
        parser.error("supply --out or select --check-only")
    if not (args.inputs / "archive/validated_case/run.json").is_file():
        parser.error("missing archive/validated_case/run.json under --inputs (see geo/README.md)")
    os.environ["MPLBACKEND"] = "Agg"
    os.environ["PROJ_NETWORK"] = "OFF"
    from prepare import build, TIMES

    homes, series, directions, links = build(args.inputs)
    if args.check_only:
        return

    import numpy as np
    from pyproj import Transformer
    from canvas import Canvas, select_font, minutes
    from settings import UTM
    from fig4 import PANEL_YLIMS, draw_all

    select_font("auto")
    gis = args.inputs / "gis"
    homes["release"] = homes.release_time.fillna("").map(lambda t: minutes(t) if t else np.inf)
    homes["lon"], homes["lat"] = Transformer.from_crs(UTM, 4326, always_xy=True).transform(
        homes.home_x.to_numpy(), homes.home_y.to_numpy()
    )
    ctx = SimpleNamespace(gis=gis, times=TIMES, homes=homes, series=series,
                          links=map_links(gis, directions, links, TIMES))
    canvas = Canvas((0, 0, 2943, sum(bottom - top for top, bottom in PANEL_YLIMS)))
    draw_all(canvas, ctx)
    canvas.save(args.out / "F4")
    canvas.fig.clear()


if __name__ == "__main__":
    main()

