"""Read the external spatial inputs for panels c to e."""

import math
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from matplotlib.patches import Rectangle
from rasterio.transform import Affine, from_bounds
from rasterio.warp import reproject, Resampling
from scipy import ndimage
from settings import UTM


def inputs_buildings(data):
    b = gpd.read_file(data / "buildings_shape.geojson")[["build_id", "geometry"]].to_crs(UTM)
    states = pd.read_csv(data / "building_states.csv.gz")
    first = states.loc[states.state.ne("Safe")].groupby("building_id").timestep.min()
    b["first_step"] = b.build_id.map(first)
    hh = pd.read_csv(data / "household_assignment.csv")
    b["residents"] = (
        b.build_id.map(hh.set_index("building_id").household_size).fillna(0).astype(int)
    )
    if not (
        b.build_id.is_unique
        and hh.household_id.is_unique
        and hh.building_id.is_unique
        and hh.building_id.isin(b.build_id).all()
        and b.residents.sum() == hh.household_size.sum()
    ):
        raise ValueError("Building or household inputs do not match")
    # Use the assigned dwelling position for the 125 m grid.
    hh["east"] = np.floor(hh.home_x / 125) * 125
    hh["north"] = np.floor(hh.home_y / 125) * 125
    grid = hh.groupby(["east", "north"]).household_size.sum().reset_index()
    if grid.household_size.sum() != hh.household_size.sum():
        raise ValueError("Grid mismatch")
    print(
        f"Buildings: {len(b):,} footprints, {len(hh):,} households, {b.residents.sum():,} people, {len(grid):,} cells"
    )
    return b, grid


def traffic(data):
    dat = pd.read_csv(data / "nist_intersections.csv", index_col=0)
    obs = (dat >= 1) & (dat <= 5)
    closure = dat.isin([6, 7])
    result = (int(obs.sum().sum()), int(obs.any(axis=1).sum()), int(closure.sum().sum()))
    if not dat.index.is_unique or not dat.stack().isin(range(1, 8)).all():
        raise ValueError("Unexpected NIST data")
    print("Traffic: observations, sites, closures =", result)
    return [{"time": t, "observations": int(v)} for t, v in obs.sum().items()], result


def fire_grid_geometry(data):
    with rasterio.open(data / "grid_reference.tif") as ds:
        _, lat0 = ds.transform * (ds.width / 2, ds.height / 2)
        cell = (ds.res[0] * 111320 * math.cos(math.radians(lat0)) + ds.res[1] * 110574) / 2
        scale = cell / 30
        aff = ds.transform * Affine.scale(1 / scale, 1 / scale)
        dims = (int(ds.height * scale), int(ds.width * scale))
        crs = ds.crs
    if dims != (998, 1337):
        raise ValueError("CA extent changed")
    return aff, dims, crs


def fire_arrival(data, extent):
    aff, dims, crs = fire_grid_geometry(data)
    arrival = np.zeros(dims, dtype="uint8")
    # Arrival contours follow the largest 8-connected component in each frame, with holes filled.
    with np.load(data / "fire_grids.npz", allow_pickle=False) as frames:
        for step in range(1, 67):
            grid = frames[f"ca_output_step_{300*step:06}"]
            if grid.shape != dims:
                raise ValueError("Unexpected fire grid shape")
            labs, n = ndimage.label(grid > 0, np.ones((3, 3), dtype="uint8"))
            if n:
                lab = 1 + np.argmax(np.bincount(labs.ravel())[1:])
                new = ndimage.binary_fill_holes(labs == lab) & (arrival == 0)
                arrival[new] = step
    # Preserve the north-up grid and use nearest-neighbour resampling for arrival times.
    return warp(arrival, aff, crs, extent, 1200, 1080, 0, 0, Resampling.nearest)


def warp(data, transform, crs, extent, w, h, nodata, fill, resampling):
    result = np.full((h, w), fill, dtype=np.float32)
    reproject(
        data,
        result,
        src_transform=transform,
        src_crs=crs,
        src_nodata=nodata,
        dst_crs=UTM,
        dst_transform=from_bounds(*extent, w, h),
        dst_nodata=fill,
        resampling=resampling,
    )
    return result


def terrain(path, extent):
    """Align the USGS shaded relief to the locator grid."""
    width, height = 1266, 1139
    with rasterio.open(path) as src:
        bands = [1, 2, 3] if src.count >= 3 else [1]
        image = np.empty((len(bands), height, width), dtype=np.float32)
        reproject(
            rasterio.band(src, bands),
            image,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_crs=UTM,
            dst_transform=from_bounds(*extent, width, height),
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
    if not np.isfinite(image).all():
        raise ValueError(f"Relief does not cover the locator area: {path}")
    result = np.moveaxis(image, 0, 2) / 255.0
    if result.shape[2] == 1:
        result = np.repeat(result, 3, axis=2)
    return np.clip(1.0 + (result - 1.0) * 0.58, 0.0, 1.0)


def map_axes(c, rect, zorder=2):
    l, t, r, b = c.box
    x1, y1, x2, y2 = rect
    ax = c.fig.add_axes(
        ((x1 - l) / (r - l), (b - y2) / (b - t), (x2 - x1) / (r - l), (y2 - y1) / (b - t)),
        zorder=zorder,
    )
    ax.set_xticks([])
    ax.set_yticks([])
    ax.patch.set_facecolor("white")
    return ax


def freeze(ax, extent):
    x0, y0, x1, y1 = extent
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("auto")
    ax.set_axis_off()
    ax.add_patch(
        Rectangle(
            (0, 0),
            1,
            1,
            transform=ax.transAxes,
            fc="none",
            ec="#000",
            lw=0.6,
            zorder=85,
            clip_on=False,
        )
    )


def local_scale_bar(ax, extent, fontsize=7):
    # Match the 1 km scale shown in the Figure 3b web map.
    left, bottom, height = 0.018, 0.041, 0.039
    width = 1000 / (extent[2] - extent[0])
    right, top = left + width, bottom + height
    ax.add_patch(
        Rectangle(
            (left, bottom),
            width,
            height,
            transform=ax.transAxes,
            fc="#faf8ed",
            ec="none",
            alpha=0.85,
            zorder=19,
        )
    )
    ax.plot(
        [left, left, right, right],
        [top, bottom, bottom, top],
        transform=ax.transAxes,
        color="#4f5547",
        lw=0.6,
        zorder=20,
    )
    ax.text(
        left + 0.010,
        bottom + height / 2,
        "1 km",
        transform=ax.transAxes,
        va="center",
        fontsize=fontsize,
        fontweight="bold",
        color="#283027",
        zorder=21,
    )
