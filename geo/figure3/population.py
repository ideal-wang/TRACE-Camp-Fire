"""Figure 3d. Residents by building and by 125 m grid cell."""

import numpy as np
import rasterio
from matplotlib import patheffects
from matplotlib.collections import PolyCollection
from pyproj import Transformer

from settings import DETAIL_EXTENT, INK, UTM
from .layers import freeze, local_scale_bar, map_axes, terrain


MAIN_MAP = (46, 105, 1450, 1248)
LOCATOR_MAP = (56, 115, 636, 604)
TITLE_D = "Synthetic population and buildings"
BREAKS = (5, 10, 15, 20, 25, 30, 35)
LABELS = ("1–4", "5–9", "10–14", "15–19", "20–24", "25–29", "30–34", "35+")
GRID_COLORS = np.array(
    ("#f7fcf0", "#ddf2d8", "#c2e7c0", "#95d6bb", "#61bdcd", "#3597c4", "#0d6dae", "#084081")
)
INSET_COLORS = np.array(("#f9f9f8", "#ff0000", "#ff5500", "#ffaa00", "#ffff00"))


def draw_satellite(c, buildings, image_file):
    with rasterio.open(image_file) as raster:
        extent = tuple(raster.bounds)
        image = np.moveaxis(raster.read(), 0, -1)
        imagery_crs = raster.crs
    west, south, east, north = extent
    to_utm = Transformer.from_crs(imagery_crs, UTM, always_xy=True)
    to_satellite = Transformer.from_crs(UTM, imagery_crs, always_xy=True)
    footprint = to_utm.transform(
        (west, west, east, east, west), (south, north, north, south, south)
    )

    ax = map_axes(c, MAIN_MAP)
    freeze(ax, extent)
    ax.imshow(image, extent=(west, east, south, north), origin="upper", aspect="auto", zorder=-2)
    x, y = footprint
    candidates = buildings.cx[min(x) : max(x), min(y) : max(y)]
    detail = candidates.to_crs(imagery_crs).clip(extent, keep_geom_type=True)
    if detail.empty:
        raise ValueError("No building footprints inside the satellite view")
    building_colors = INSET_COLORS[detail.residents.clip(upper=4).astype(int).to_numpy()]
    detail.plot(
        ax=ax,
        facecolor=building_colors,
        edgecolor="#fff1d7",
        alpha=0.58,
        linewidth=0.26,
        aspect=None,
        zorder=4,
    )

    # Position the ground-distance scale clear of the attribution in the image.
    x_end = east - 0.044 * (east - west)
    y_scale = north - 0.075 * (north - south)
    utm_x, utm_y = to_utm.transform(x_end, y_scale)
    x_start, _ = to_satellite.transform(utm_x - 100, utm_y)
    halo = [patheffects.withStroke(linewidth=2.5, foreground="#263127")]
    ax.plot(
        [x_start, x_end],
        [y_scale, y_scale],
        color="white",
        linewidth=1.2,
        path_effects=halo,
        zorder=6,
    )
    ax.text(
        (x_start + x_end) / 2,
        y_scale + 0.019 * (north - south),
        "100 m",
        ha="center",
        va="bottom",
        color="white",
        fontsize=6.7,
        fontweight="bold",
        path_effects=halo,
        zorder=7,
    )
    return footprint


def draw_locator(c, grid, town, footprint, relief_file):
    ax = map_axes(c, LOCATOR_MAP, zorder=5)
    west, south, east, north = DETAIL_EXTENT
    freeze(ax, DETAIL_EXTENT)
    relief = terrain(relief_file, DETAIL_EXTENT)
    ax.imshow(
        0.62 + 0.38 * relief,
        extent=(west, east, south, north),
        origin="upper",
        aspect="auto",
        zorder=-2,
    )

    offsets = np.array([(0, 0), (125, 0), (125, 125), (0, 125)])
    corners = grid[["east", "north"]].to_numpy()[:, None, :] + offsets
    classes = np.digitize(grid.household_size.to_numpy(), BREAKS)
    ax.add_collection(
        PolyCollection(
            corners, facecolors=GRID_COLORS[classes], edgecolors="face", linewidth=0.05, zorder=3
        )
    )
    town.boundary.plot(
        ax=ax, color="#303732", linestyle="--", linewidth=0.55, aspect=None, zorder=5
    )
    ax.plot(*footprint, color="#d42b20", linewidth=1.25, zorder=8)
    local_scale_bar(ax, DETAIL_EXTENT, fontsize=3)


def legend_row(c, heading, y, labels, colors, positions):
    c.text(46, y, heading, 45, color=INK, bold=True)
    for x, label, color in zip(positions, labels, colors):
        c.rect(x, y + 32, 25, 25, color, "#8e9289", 1)
        c.text(x + 35, y + 48.5, label, 43, color=INK)


def draw(c, ctx):
    c.text(46, 55, "d", 55, bold=True)
    c.text(105, 55, TITLE_D, 55, bold=True)
    footprint = draw_satellite(c, ctx.buildings, ctx.terrain / "Fig3d-2_Paradise_NAIP.tif")
    draw_locator(
        c, ctx.grid, ctx.town.geometry, footprint, ctx.terrain / "USGSShadedReliefOnly_z15.tif"
    )
    legend_row(
        c,
        "Residents assigned per building",
        1290,
        ["Unassigned", "1", "2", "3", "4+"],
        INSET_COLORS,
        [46, 420, 600, 780, 960],
    )
    legend_row(
        c,
        "Residents per 125 × 125 m cell",
        1406,
        LABELS,
        GRID_COLORS,
        np.linspace(46, 1244, len(LABELS)),
    )
