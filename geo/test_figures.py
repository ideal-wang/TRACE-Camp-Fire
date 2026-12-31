"""Check public figure geometry and peak labels without any external GIS files."""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ["MPLBACKEND"] = "Agg"

import pandas as pd

from canvas import Canvas, select_font
from draw3 import H, W, panels
from fig4 import PANEL_YLIMS, draw_c, draw_d


class FigureTests(unittest.TestCase):
    def test_components_fit(self):
        parts = panels()
        self.assertEqual([p[0] for p in parts], ["Upper", "Fig3c", "Fig3d-2", "Fig3e", "Inset"])
        for name, (w, h), (l, t, r, b), x, y, scale in parts:
            with self.subTest(panel=name):
                self.assertTrue(0 <= l < r <= w and 0 <= t < b <= h)
                self.assertGreater(scale, 0)
                self.assertTrue(0 <= x and x + (r - l) * scale <= W)
                self.assertTrue(0 <= y and y + (b - t) * scale <= H)

    def test_peak_labels(self):
        select_font("auto")
        root = Path(__file__).resolve().parents[1]
        runs = pd.read_csv(root / "data/main/evidence/time_runs.csv")
        case = runs[
            (runs.arm == "PDAT")
            & (runs.seed == 20260721)
            & (runs["mode"] == "native")
            & (runs.minute > 0)
        ].sort_values("minute")
        series = case.set_index("clock")[["first_entries", "active"]]
        series.columns = ["entries", "vehicles"]
        self.assertEqual(len(series), 32)
        for index, draw, expected, top_grid_y in [
            (2, draw_c, "09:00   1,705 entries", 2199.45 - 2 * 129),
            (3, draw_d, "10:15   5,786 vehicles", 2636.92 - 2 * 128.75),
        ]:
            with self.subTest(label=expected):
                top, bottom = PANEL_YLIMS[index]
                c = Canvas((0, top, 2943, bottom))
                draw(c, SimpleNamespace(series=series))
                c.fig.canvas.draw()
                labels = [text for text in c.ax.texts if text.get_text() == expected]
                self.assertEqual(len(labels), 1)
                label = labels[0].get_window_extent(c.fig.canvas.get_renderer())
                line_y = c.ax.transData.transform((0, top_grid_y))[1]
                self.assertGreater(label.y0, line_y + 1)
                self.assertLess(label.y1, c.ax.bbox.y1)
                c.fig.clear()


if __name__ == "__main__":
    unittest.main()
