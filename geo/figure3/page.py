"""Panel exports with editable text and a vector halo around time labels."""

import matplotlib
from canvas import Canvas


class Panel(Canvas):
    def __init__(self, box):
        super().__init__(box)
        matplotlib.rcParams["svg.hashsalt"] = "trace-panels-v4"

    def save(self, stem, formats=("pdf", "svg")):
        stem.parent.mkdir(parents=True, exist_ok=True)
        for fmt in formats:
            # Preserve editable text and use a CSS halo for the exported SVG.
            halos = []
            if fmt == "svg":
                from matplotlib.text import Text

                for t in self.fig.findobj(Text):
                    if t.get_path_effects():
                        halos.append((t, t.get_path_effects()))
                        t.set_gid(f"halo_{len(halos)}")
                        t.set_path_effects([])
            self.fig.savefig(
                stem.with_suffix("." + fmt),
                format=fmt,
                dpi=self.export_dpi,
                facecolor="white",
                transparent=False,
            )
            if halos:
                svg = stem.with_suffix(".svg")
                css = (
                    '<style type="text/css">g[id^="halo_"] text {paint-order:stroke fill;'
                    "stroke:white;stroke-width:1.05px;stroke-linejoin:round}</style>"
                )
                text = svg.read_text(encoding="utf8").replace("</defs>", css + "</defs>", 1)
                svg.write_text(text, encoding="utf8")
                for artist, effects in halos:
                    artist.set_path_effects(effects)
