"""Render the five Figure 3 components for draw3.py with the GIS environment."""

import argparse
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd

from canvas import select_font
from figure3 import exposure, headers, layers, population, timeline
from figure3.page import Panel
from settings import UTM


def render(study, out, font):
    select_font(font)
    data, gis = study / "data", study / "gis"
    town = gpd.read_file(gis / "02_reference/Paradise.shp").to_crs(UTM)
    if len(town) != 1 or not town.is_valid.all():
        raise ValueError("Expected a single valid Paradise town geometry")
    buildings, grid = layers.inputs_buildings(data)
    observations, totals = layers.traffic(data)
    ctx = SimpleNamespace(
        data=data,
        terrain=gis / "03_terrain",
        town=town,
        buildings=buildings,
        grid=grid,
        observations=observations,
        traffic_summary=totals,
    )
    for name, box, plot in (
        ("Fig3c", (0, 1485, 1496, 2960), exposure.draw),
        ("Fig3d-2", (0, 0, 1496, 1510), population.draw),
        ("Fig3e", (0, 2960, 2943, 3991), timeline.draw),
    ):
        panel = Panel(box)
        plot(panel, ctx)
        panel.save(out / name)
        panel.fig.clear()
    headers.draw(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--font", default="auto")
    opts = parser.parse_args()
    render(opts.inputs, opts.out, opts.font)
