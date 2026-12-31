"""Titles, legends and the population inset caption for Figure 3."""

from .page import Panel as Canvas

spec = {
    "a": {
        "title": "a Camp Fire",
        "legend": ["Final fire perimeter", "Town / city", "Census-designated place"],
    },
    "b": {
        "title": "b Study area and evacuation network",
        "legend": ["Local roads", "Evacuation corridors", "Paradise boundary", "Model exits"],
    },
}


def draw(out):
    c = Canvas((0, 0, 984 * 4, 452 * 4))

    def text(x, y, t, size, col, b=False):
        c.text(4 * x, 4 * y, t, 4 * size, bold=b, color=col)

    def rect(x, y, w, h, fill, edge="none", weight=0):
        c.rect(4 * x, 4 * y, 4 * w, 4 * h, fill, edge, 4 * weight)

    def stroke(x, y, w, col, weight, dashed=False):
        opts = {"solid_capstyle": "butt", "dash_capstyle": "butt"}
        if dashed:
            opts["linestyle"] = (0, (2.6, 1.75))
        c.line([x * 4, (x + w) * 4], [y * 4, y * 4], col, weight * 4, **opts)

    for letter, x, tx, ink in [("a", 31.5, 46.7, "#202922"), ("b", 498, 513.3, "#263127")]:
        num, title = spec[letter]["title"].split(" ", 1)
        text(x, 35.2, num, 17.3, ink, True)
        text(tx, 35.2, title, 16.25, ink, True)
    # 3a. Final perimeter, municipal limits and CDPs.
    center = 437.0
    rect(32, center - 2.55, 14.2, 5.1, "#eba421", "#cb2918", 1.28)
    stroke(169, center, 15.5, "#57615d", 1.32)
    stroke(260.5, center, 15.5, "#57615d", 1.32, True)
    for x, lab in zip((50.5, 189, 280.5), spec["a"]["legend"]):
        text(x, center, lab, 12.6, "#202922")
    # 3b. Styles mirror the four symbols in Fig3b_outdoors.html.
    center = 435.65
    stroke(497.5, center, 13.4, "#e6a54a", 0.72)
    rect(590.5, center - 1.25, 12.9, 2.5, "#e6a54a", "#715a3e", 0.72)
    stroke(732.5, center, 13.5, "#662408", 1.32, True)
    c.dot(868.5 * 4, center * 4, 2.8 * 4, "#000000")
    for x, lab in zip((515.5, 608, 750.5, 876.8), spec["b"]["legend"]):
        text(x, center, lab, 12.5, "#263127")
    c.save(out / "Upper", ("pdf", "svg"))
    c.fig.clear()
    # Keep the locator caption on a transparent layer above the population grid.
    inset = Canvas((0, 0, 332, 180))
    for label, y in [("Population", 11.8), ("density", 32.6)]:
        inset.text(5, 4 * y, label, 4 * 16.55, color="#000000")
    for fmt in ("pdf", "svg"):
        inset.fig.savefig(out / ("Inset." + fmt), format=fmt, transparent=True)
    inset.fig.clear()
