"""Figure 3e. Warnings, decision intervals, fire history and road observations."""

import numpy as np
import pandas as pd
from matplotlib.colors import to_rgba
from pyproj import CRS

from canvas import minutes, clock
from settings import GRID, SLATE
from .layers import fire_grid_geometry


START, END = 390, 870
LEFT, RIGHT = 721, 2823
PLOT_TOP, BASELINE = 3122, 3874
FIRE_TOP, FIRE_BASE = 3294, 3448
IGNITION_TOP, IGNITION_BASE = 3490, 3643
TRAFFIC_TOP = 3691
BIN_MINUTES = 15
NOTICE_Y = 3154
DECISION_FILL = "#C2DE8C"
DECISION_EDGE = "#199001"
DECISION_DIVIDER = "#909090"
FIXED = "#838e96"
FIRE_FILL = "#FFAE45"
FIRE_LINE = "#D9854F"
HIST = "#A3A1FF"
IGNITION = "gold"
RULE = "#dbe1e5"
NOTICE_TYPES = {
    "info": ("General update", "blue"),
    "warning": ("Evacuation warning", "orange"),
    "order": ("Evacuation order", "red"),
}


def xpos(minute):
    return LEFT + (minute - START) * (RIGHT - LEFT) / (END - START)


def fire_history(data):
    affine, shape, crs = fire_grid_geometry(data)
    geod = CRS.from_user_input(crs).get_geod()
    row_bounds = [affine * (0, row) for row in range(shape[0] + 1)]
    lon0 = row_bounds[0][0]
    lon1 = (affine * (1, 0))[0]
    # Geographic grid cells have equal area within each row.
    row_areas = np.array(
        [
            abs(geod.polygon_area_perimeter([lon0, lon1, lon1, lon0], [lat0, lat0, lat1, lat1])[0])
            for (_, lat0), (_, lat1) in zip(row_bounds, row_bounds[1:])
        ]
    )
    ever_reached = np.zeros(shape, dtype=bool)
    area_km2 = [0.0]
    with np.load(data / "fire_grids.npz", allow_pickle=False) as frames:
        keys = sorted(frames.files, key=lambda key: int(key.rsplit("_", 1)[1]))
        seconds = [int(key.rsplit("_", 1)[1]) for key in keys]
        frame_seconds = seconds[0]
        if seconds != list(range(frame_seconds, seconds[-1] + 1, frame_seconds)):
            raise ValueError("Missing fire frame")
        for key in keys:
            grid = frames[key]
            if grid.shape != shape:
                raise ValueError("Fire frame dimensions changed")
            # Count each reached cell once, across all fire components.
            ever_reached |= grid > 0
            area_km2.append(float(np.count_nonzero(ever_reached, axis=1) @ row_areas / 1e6))
    return [START, *(START + second // 60 for second in seconds)], area_km2, frame_seconds // 60


def timeline_data(data):
    notices = pd.read_csv(data / "warnings.csv", usecols=["time", "level"])
    notices["time"] = notices.time.map(minutes)
    notices = list(notices.sort_values("time").itertuples(index=False, name=None))
    decisions = pd.read_csv(data / "run" / "decisions.csv").time.map(minutes)
    differences = decisions.diff().dropna()
    decision_step = int(differences.iloc[0])
    if not differences.eq(decision_step).all():
        raise ValueError("Decision timestamps are not uniform")

    fire_times, area, fire_step = fire_history(data)
    buildings = pd.read_csv(
        data / "building_states.csv.gz", usecols=["building_id", "state", "timestep"]
    )
    first_ignition = (
        buildings.loc[buildings.state.eq("Ignite")].groupby("building_id").timestep.min()
    )
    ignition_times = START + first_ignition * fire_step
    ignition_bins = (ignition_times // BIN_MINUTES * BIN_MINUTES).value_counts().sort_index()
    return (
        notices,
        (int(decisions.min()), int(decisions.max()), decision_step),
        (fire_times, area, fire_step),
        list(ignition_bins.items()),
    )


def quantitative_axis(c, *, maximum, top, baseline, tick_step):
    ceiling = max(tick_step, int(np.ceil(maximum / tick_step)) * tick_step)
    factor = (baseline - top) / ceiling
    for value in range(0, ceiling + 1, tick_step):
        y = baseline - value * factor
        c.line([LEFT, RIGHT], [y, y], SLATE if value == 0 else RULE, 2)
        c.text(LEFT - 24, y, f"{value:,}", 30, color=SLATE, ha="right")
    return factor


def draw_histogram(c, bins, *, top, baseline, tick_step, color, bin_offset=0):
    factor = quantitative_axis(
        c,
        maximum=max((count for _, count in bins), default=0),
        top=top,
        baseline=baseline,
        tick_step=tick_step,
    )
    bar_width = (RIGHT - LEFT) * (BIN_MINUTES - 4) / (END - START)
    for minute, count in bins:
        if count:
            dy = count * factor
            c.rect(
                xpos(minute + bin_offset) - bar_width / 2,
                baseline - dy,
                bar_width,
                dy,
                color,
                "#000000",
                3.0,
            )


def draw_notices(c, notices):
    c.text(25, 3107, "Warnings issued", 43, bold=True)
    c.text(
        25,
        3146,
        f"{len(notices)} notices · {clock(notices[0][0])}–{clock(notices[-1][0])}",
        40,
        color=SLATE,
    )
    for x, (label, color) in zip((LEFT, 1205, 1775), NOTICE_TYPES.values()):
        c.dot(x + 12, 3078, 13, to_rgba(color, 0.7), to_rgba(color, 1), 3)
        c.text(x + 35, 3078, label, 40, color=SLATE)
    c.line([LEFT, RIGHT], [NOTICE_Y, NOTICE_Y], RULE, 2)
    for minute, level in notices:
        _, color = NOTICE_TYPES[level]
        c.dot(xpos(minute), NOTICE_Y, 13, to_rgba(color, 0.7), to_rgba(color, 1), 3)


def draw_decisions(c, decisions):
    start, end, step = decisions
    left, right = xpos(start), xpos(end)
    top, bottom = 3205, 3258
    c.text(25, (top + bottom) / 2, "Household decisions", 43, bold=True)
    c.rect(left, top, right - left, bottom - top, DECISION_FILL, DECISION_EDGE, 2)
    for minute in range(start + step, end, step):
        x = xpos(minute)
        c.line([x, x], [top, bottom], DECISION_DIVIDER, 2.8)
    c.line([left, right], [top, top], DECISION_EDGE, 7)
    c.text(
        (left + right) / 2,
        (top + bottom) / 2,
        f"{step}-minute intervals",
        40,
        color="#000000",
        bold=True,
        ha="center",
        bbox=dict(facecolor="none", edgecolor="none", pad=1.25),
    )


def draw_fire_area(c, fire):
    times, area, step = fire
    c.text(25, 3314, "Simulated burned area", 43, bold=True)
    c.text(25, 3352, "Cumulative area (km²)", 40, color=SLATE)
    c.text(25, 3389, f"{step}-min fire grid · through {clock(times[-1])}", 37, color=SLATE)
    factor = quantitative_axis(c, maximum=area[-1], top=FIRE_TOP, baseline=FIRE_BASE, tick_step=150)
    x = np.array([xpos(minute) for minute in times])
    y = FIRE_BASE - np.asarray(area) * factor
    c.ax.fill_between(x, FIRE_BASE, y, facecolor=FIRE_FILL, alpha=0.5, zorder=c.z())
    c.line(x, y, FIRE_LINE, 7)
    if times[-1] < END:
        c.rect(x[-1], y[-1], RIGHT - x[-1], FIRE_BASE - y[-1], FIXED, alpha=0.28)
        c.line([x[-1], RIGHT], [y[-1], y[-1]], FIXED, 6, linestyle=(0, (3.2, 2.6)))
        c.text((x[-1] + RIGHT) / 2, y[-1] - 23, "Held fixed", 40, color=SLATE, ha="center")
    c.dot(x[-1], y[-1], 9, FIRE_LINE, "white", 1.5)


def draw(c, opts):
    notices, decisions, fire, ignitions = timeline_data(opts.data)
    bins = [(minutes(row["time"]), int(row["observations"])) for row in opts.observations]
    times, counts = zip(*bins) if bins else ((), ())
    if (
        not bins
        or len(set(times)) != len(times)
        or min(times) < START
        or max(times) > END
        or min(counts) < 0
    ):
        raise ValueError("Use distinct local times from 06:30 to 14:30 and nonnegative counts.")

    c.text(23, 3015, "e", 60, bold=True)
    c.text(110, 3017, "Simulation timeline, fire impacts and traffic", 60, bold=True)
    c.text(600, 3920, "8 Nov 2018", 40, color=SLATE, ha="right")
    for minute in range(START, END + 1, 60):
        x = xpos(minute)
        c.line([x, x], [PLOT_TOP, BASELINE], GRID, 2)
        c.line([x, x], [BASELINE, BASELINE + 12], SLATE, 2)
        c.text(x, 3920, clock(minute), 39, color=SLATE, ha="center")

    draw_notices(c, notices)
    draw_decisions(c, decisions)
    draw_fire_area(c, fire)

    c.text(25, 3506, "New building ignitions", 43, bold=True)
    c.text(25, 3543, "First Ignite state per 15-min bin", 40, color=SLATE)
    c.text(25, 3580, f"{sum(count for _,count in ignitions):,} buildings", 37, color=SLATE)
    draw_histogram(
        c,
        ignitions,
        top=IGNITION_TOP,
        baseline=IGNITION_BASE,
        tick_step=500,
        color=IGNITION,
        bin_offset=BIN_MINUTES / 2,
    )

    c.text(25, 3705, "Traffic observations", 43, bold=True)
    c.text(25, 3741, "Counts per 15-min bin", 40, color=SLATE)
    _, sites, closed = opts.traffic_summary
    c.text(25, 3777, f"{sum(counts):,} observations · {sites} intersections", 37, color=SLATE)
    c.text(25, 3813, f"{closed} closure records excluded", 37, color=SLATE)
    draw_histogram(c, bins, top=TRAFFIC_TOP, baseline=BASELINE, tick_step=20, color=HIST)
