"""Figure 3c. Fire contours, local times and building exposure."""

import numpy as np
import rasterio
from matplotlib import patheffects as pe
from matplotlib.colors import BoundaryNorm, ListedColormap, to_rgb
from shapely import LineString, box, get_parts

from canvas import clock
from settings import DETAIL_EXTENT, TEXT_SCALE, UTM
from .layers import fire_arrival, freeze, local_scale_bar, map_axes

MAP_TEXT = "#212d36"
MAP_NOTE = "#596c77"


def label_fire_contours(ax, contours, town):
    west, south, east, north = DETAIL_EXTENT
    available = box(west + 450, south + 450, east - 450, north - 450)
    available = available.difference(town.buffer(380))
    available = available.difference(box(west, south, west + 1450, south + 850))
    for level, segments in zip(contours.levels, contours.allsegs):
        visible = (
            LineString(segment).intersection(available) for segment in segments if len(segment) > 1
        )
        best = max(
            (
                part
                for geometry in visible
                for part in get_parts(geometry)
                if part.geom_type == "LineString"
            ),
            key=lambda part: part.length,
            default=None,
        )
        if best is None or best.length < 650:
            continue
        point = best.interpolate(0.5, normalized=True)
        # Boundaries are between five-minute frames. Label the preceding whole step.
        time = clock(390 + 5 * int(level))
        before = best.interpolate(best.length / 2 - 180)
        after = best.interpolate(best.length / 2 + 180)
        a, b = ax.transData.transform([(before.x, before.y), (after.x, after.y)])
        dx, dy = b - a
        rotation = (np.degrees(np.arctan2(dy, dx)) + 90) % 180 - 90
        ax.text(
            point.x,
            point.y,
            time,
            rotation=rotation,
            ha="center",
            va="center",
            fontsize=5.8 * TEXT_SCALE,
            color=MAP_TEXT,
            zorder=8,
            clip_on=True,
            path_effects=[pe.withStroke(linewidth=1.4, foreground="white")],
        )
        available = available.difference(point.buffer(720))


def draw_fire(c, ctx):
    ax = map_axes(c, (102, 1582, 1369, 2648))
    west, south, east, north = DETAIL_EXTENT
    basemap_file = ctx.terrain / "Fig3c_Paradise_Mapbox.tif"
    with rasterio.open(basemap_file) as basemap:
        if basemap.crs != UTM or not np.allclose(tuple(basemap.bounds), DETAIL_EXTENT, rtol=0):
            raise ValueError(f"Basemap does not match Figure 3c extent: {basemap_file}")
        terrain_image = np.moveaxis(basemap.read(), 0, -1) / 255.0
    ax.imshow(terrain_image, extent=(west, east, south, north), origin="upper", zorder=-3)
    arrival = np.ma.masked_less_equal(fire_arrival(ctx.data, DETAIL_EXTENT), 0)
    rows, cols = arrival.shape
    dx, dy = (east - west) / cols, (north - south) / rows
    x = west + (np.arange(cols) + 0.5) * dx
    y = north - (np.arange(rows) + 0.5) * dy
    contours = ax.contour(
        x, y, arrival, levels=FIRE_LEVELS, cmap=TIME_CMAP, norm=TIME_NORM, zorder=-2, linewidths=1.0
    )
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MplPath

    outlines = [
        MplPath(np.asarray(g.exterior.coords)) for g in get_parts(ctx.town.geometry.iloc[0])
    ]
    mask = PathPatch(
        MplPath.make_compound_path(*outlines), fc="none", ec="none", transform=ax.transData
    )
    hill = ax.imshow(
        0.76 + 0.24 * terrain_image, extent=(west, east, south, north), origin="upper", zorder=0
    )
    hill.set_clip_path(mask)
    ctx.town.boundary.plot(ax=ax, color="#000", lw=1.0, linestyle="--", zorder=1, aspect=None)
    vals = ctx.buildings.first_step
    colors = TIME_CMAP(TIME_NORM(vals.fillna(TIME_STEPS[0]).to_numpy()))
    colors[vals.isna()] = (*to_rgb(SAFE), 1.0)
    ctx.buildings.plot(ax=ax, color=colors, lw=0.6, edgecolor=colors, zorder=5, aspect=None)
    freeze(ax, DETAIL_EXTENT)
    label_fire_contours(ax, contours, ctx.town.geometry.iloc[0])
    local_scale_bar(ax, DETAIL_EXTENT)


TITLE_C = "Fire progression and building exposure"

# Half-hour classes from 06:30, with the last bin ending at 13:05.
TIME_STEPS = (*range(0, 73, 6), 79)
TIME_LEVELS = np.asarray(TIME_STEPS) + 0.5
TIME_COLORS = (
    "black",
    "#5F1813",
    "red",
    "#fe7e00",
    "#D6B60B",
    "green",
    "#20A4AC",
    "#5183FF",
    "blue",
    "#6e00ff",
    "#ec00ff",
    "#ff0095",
    "#F49BDD",
)
TIME_CMAP = ListedColormap(TIME_COLORS)
TIME_NORM = BoundaryNorm(TIME_LEVELS, TIME_CMAP.N, clip=True)
FIRE_LEVELS = TIME_LEVELS[TIME_LEVELS <= 66.5]
SAFE = "#909090"


def draw(c, opts):
    c.text(104, 1527, "c", 55, bold=True, color=MAP_TEXT)
    c.text(170, 1527, TITLE_C, 55, bold=True, color=MAP_TEXT)
    draw_fire(c, opts)

    def xat(step):
        return 400 + step * 65 / 6

    c.text(104, 2700, "Arrival time", 40, bold=True, color="#243946")
    for index, (start, stop) in enumerate(zip(TIME_STEPS, TIME_STEPS[1:])):
        c.rect(xat(start), 2680, xat(stop) - xat(start), 24, TIME_CMAP(index))
    left, right = xat(TIME_STEPS[0]), xat(TIME_STEPS[-1])
    c.rect(left, 2680, right - left, 24, "none", "#979da1", 1.2)
    # Keep the 13:05 endpoint label and skip the nearby 12:30 label.
    labeled_steps = (*TIME_STEPS[::2][:-1], TIME_STEPS[-1])
    for step in TIME_STEPS:
        x = xat(step)
        c.line([x, x], [2680, 2715], MAP_NOTE, 1.7)
        if step in labeled_steps:
            c.text(x, 2745, clock(390 + 5 * step), 40, color="#294050", ha="center")
    c.rect(104, 2800, 44, 30, SAFE)
    c.text(167, 2820, "Building classified Safe through 13:05", 40, color="#000000")
