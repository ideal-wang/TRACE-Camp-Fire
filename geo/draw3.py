"""Draw Figure 3 using external map frames and study inputs, or reassemble cached panels."""

from pathlib import Path
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
W, H = 984, 1286
PT = 0.48  # 166.624 mm width, reference maps at 300 ppi
SVG = "http://www.w3.org/2000/svg"
XL = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XL)


def tag(n):
    return "{" + SVG + "}" + n


# The Light panel canvases have different margins. Crop only empty outer
# margins, and apply one isotropic scale to every element within each panel.
# Records: file, nominal width and height, clip box, left, top, scale.
def panels():
    c, d, e = 371 / 1066, 370.7 / 1143, (948.2 - 263.6) / (2823 - 721)
    return [
        ("Upper", (3936, 1808), (0, 0, 3936, 1808), 0, 0, 0.25),
        ("Fig3c", (1496, 1475), (90, 0, 1382, 1380), 33.85 - 12 * c, 488.4 - 97 * c, c),
        ("Fig3d-2", (1496, 1510), (35, 0, 1460, 1500), 491.4 - 11 * d, 488.7 - 105 * d, d),
        ("Fig3e", (2943, 1031), (10, 0, 2915, 1000), 263.85 - (721 - 10) * e, 946.8, e),
        # Additional editable caption from the original assembled figure.
        ("Inset", (332, 180), (0, 0, 332, 180), 503.0, 499.4, 0.25),
    ]


def redraw(inputs, folder, python, font):
    folder.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        MPLBACKEND="Agg",
        PYTHONDONTWRITEBYTECODE="1",
        PROJ_NETWORK="OFF",
        PYTHONUTF8="1",
        SOURCE_DATE_EPOCH="1798675200",
    )
    subprocess.run(
        [
            python,
            str(BASE / "fig3.py"),
            "--inputs",
            str(inputs),
            "--out",
            str(folder),
            "--font",
            font,
        ],
        check=True,
        env=env,
    )


def map_input(f, k, fitz):
    if not f.is_file():
        raise FileNotFoundError(f)
    raw = f.read_bytes()
    if not raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise ValueError(f"{f.name}: use a PNG or a JPEG map frame.")
    pix = fitz.Pixmap(raw)
    w, h = pix.width, pix.height
    if abs(w / h - 634 / 525) > 0.045:
        raise ValueError(
            f"{f.name}: use the map frame alone (634:525), without the title or legend."
        )
    x, y, ht = (31, 50, 370) if k == "a" else (497.5, 51.5, 369.5)
    # Preserve the aspect of each full map frame, including its own scale bar.
    box = (x, y, ht * w / h, ht)
    if not 428 < box[2] < 462:
        raise ValueError(f"{f.name}: unexpected width for the 3{k} map.")
    return dict(
        path=f,
        raw=raw,
        width=w,
        height=h,
        box=box,
        mime="image/png" if raw.startswith(b"\x89PNG") else "image/jpeg",
        sha256=hashlib.sha256(raw).hexdigest(),
    )


def pdf_page(fitz, src, maps, out, scale):
    pdf = fitz.open()
    page = pdf.new_page(width=W * PT, height=H * PT)

    def box(x, y, w, h):
        return fitz.Rect(x * PT, y * PT, (x + w) * PT, (y + h) * PT)

    for name, (nw, nh), (l, t, r, b), x, y, s in panels():
        with fitz.open(src / (name + ".pdf")) as panel:
            p = panel[0].rect
            clip = fitz.Rect(
                l * p.width / nw, t * p.height / nh, r * p.width / nw, b * p.height / nh
            )
            page.show_pdf_page(
                box(x, y, (r - l) * s, (b - t) * s), panel, 0, clip=clip, keep_proportion=True
            )
    for a in maps.values():
        xref = page.insert_image(box(*a["box"]), stream=a["raw"], keep_proportion=True)
        pdf.xref_set_key(xref, "Interpolate", "true")
    # Keep the reference script identifier in PDF metadata for exact replay.
    pdf.set_metadata(
        dict(
            title="TRACE | Figure 3. Camp Fire setting and inputs",
            subject="Paradise, California, 8 November 2018. Light panels.",
            creator="TRACE Figure 3 | build_figure3.py",
        )
    )
    # Save original PDF objects as forms. Vector boundaries and fonts are retained.
    pdf.save(out.with_suffix(".pdf"), deflate=True, garbage=3, no_new_id=True)
    pdf.close()
    with fitz.open(out.with_suffix(".pdf")) as saved:
        page = saved[0]
        z = (W * scale - 0.004) / page.rect.width
        pix = page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False, colorspace=fitz.csRGB)
        assert (pix.width, pix.height) == (W * scale, H * scale), (pix.width, pix.height)
        dpi = round(72 * scale / PT)
        pix.set_dpi(dpi, dpi)
        pix.save(out.with_suffix(".png"))
        print(f"PNG    {pix.width} x {pix.height} px at {dpi} dpi")
        print(f"PDF    {page.rect.width*25.4/72:.2f} x {page.rect.height*25.4/72:.2f} mm")
    return dpi


def svg_page(src, maps, out):
    # Respect references internal to each source SVG, including filters and clipping.
    root = ET.Element(
        tag("svg"),
        {"width": f"{W*PT}pt", "height": f"{H*PT}pt", "viewBox": f"0 0 {W} {H}", "version": "1.1"},
    )
    ET.SubElement(root, tag("title")).text = "Figure 3. Camp Fire setting and inputs"
    ET.SubElement(root, tag("rect"), width=str(W), height=str(H), fill="#fff")
    defs = ET.SubElement(root, tag("defs"))
    for name, (nw, nh), (l, t, r, b), x, y, s in panels():
        elem = ET.parse(src / (name + ".svg")).getroot()
        _, _, vw, vh = map(float, elem.get("viewBox").split())
        prefix = name.replace("-", "_") + "_"
        ref = {u.get("id"): prefix + u.get("id") for u in elem.iter() if u.get("id")}
        for u in elem.iter():
            if u.get("id"):
                u.set("id", ref[u.get("id")])
            for a, v in list(u.attrib.items()):
                if a.endswith("href") and v.startswith("#"):
                    u.set(a, "#" + ref.get(v[1:], v[1:]))
                elif "url(#" in v:
                    u.set(
                        a,
                        re.sub(
                            r"url\(#([^)]+)\)", lambda m: "url(#" + ref.get(m[1], m[1]) + ")", v
                        ),
                    )
            if u.tag == tag("style") and u.text:
                u.text = u.text.replace('id^="halo_', 'id^="' + prefix + "halo_")
                # Panel.save() gives every SVG label a white outline. The white
                # distance label on the NAIP image uses a dark outline in the PDF.
                if name == "Fig3d-2" and "halo_" in u.text:
                    u.text = u.text.replace(
                        "stroke:white;stroke-width:1.05px", "stroke:#263127;stroke-width:2.5px"
                    )
                elif name == "Fig3c" and "halo_" in u.text:
                    u.text = u.text.replace("stroke-width:1.05px", "stroke-width:1.4px")
        cid = "clip_" + name
        clip = ET.SubElement(defs, tag("clipPath"), id=cid, clipPathUnits="userSpaceOnUse")
        ET.SubElement(
            clip, tag("rect"), x=str(x), y=str(y), width=str((r - l) * s), height=str((b - t) * s)
        )
        layer = ET.SubElement(root, tag("g"), {"id": name, "clip-path": "url(#" + cid + ")"})
        content = ET.SubElement(
            layer, tag("g"), transform=f"translate({x-l*s} {y-t*s}) scale({s*nw/vw} {s*nh/vh})"
        )
        for u in elem:
            if u.tag != tag("metadata"):
                content.append(u)
    for k, a in maps.items():
        x, y, w, h = a["box"]
        url = "data:" + a["mime"] + ";base64," + base64.b64encode(a["raw"]).decode("ascii")
        ET.SubElement(
            root,
            tag("image"),
            {
                "id": "Map3" + k,
                "x": str(x),
                "y": str(y),
                "width": str(w),
                "height": str(h),
                "{" + XL + "}href": url,
                "preserveAspectRatio": "xMidYMid meet",
            },
        )
    ET.ElementTree(root).write(out.with_suffix(".svg"), encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs", type=Path, required=True, help="External study archive (geo/README.md)"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--cached", action="store_true", help="Reuse the five PDF/SVG pairs in INPUTS/cached"
    )
    parser.add_argument("--plot-python", default=sys.executable, help="GIS Python executable")
    parser.add_argument("--font", default="auto", help="Panel font, preferably Arial")
    parser.add_argument("--scale", type=int, choices=range(1, 11), default=5)
    parser.add_argument("--map-a", type=Path, help="Override the complete 3a map frame")
    parser.add_argument("--map-b", type=Path, help="Override the complete 3b map frame")
    args = parser.parse_args()
    try:
        import pymupdf as fitz
    except ImportError:
        parser.error("Install the Figure 3 dependencies from geo/requirements-figure3.txt")
    inputs = args.inputs.resolve()
    out = args.out.resolve()
    frames = {"a": args.map_a or inputs / "maps/3a.png", "b": args.map_b or inputs / "maps/3b.png"}
    for path in frames.values():
        if not path.is_file():
            parser.error(f"Missing map frame: {path}")
    maps = {k: map_input(path, k, fitz) for k, path in frames.items()}
    if args.cached:
        source = inputs / "cached"
    else:
        source = out / "panels"
        study = inputs / "light" if (inputs / "light/data").is_dir() else inputs
        if not (study / "data").is_dir() or not (study / "gis").is_dir():
            parser.error("Provide data and gis under INPUTS or INPUTS/light. See geo/README.md.")
        redraw(study, source, args.plot_python, args.font)
    for name, *_ in panels():
        for fmt in ["pdf", "svg"]:
            path = source / f"{name}.{fmt}"
            if not path.is_file():
                parser.error(f"Missing panel: {path}")
    out.mkdir(parents=True, exist_ok=True)
    stem = out / "F3"
    dpi = pdf_page(fitz, source, maps, stem, args.scale)
    svg_page(source, maps, stem)
    manifest = {
        "size_px": [W * args.scale, H * args.scale],
        "dpi": dpi,
        "cached": args.cached,
        "maps": {
            k: {"file": v["path"].name, "size_px": [v["width"], v["height"]], "sha256": v["sha256"]}
            for k, v in maps.items()
        },
        "panels": {
            name: hashlib.sha256((source / (name + ".pdf")).read_bytes()).hexdigest()
            for name, *_ in panels()
        },
        "outputs": {
            fmt: hashlib.sha256(stem.with_suffix("." + fmt).read_bytes()).hexdigest()
            for fmt in ["png", "pdf", "svg"]
        },
    }
    (out / "F3.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Wrote F3.png, F3.pdf, F3.svg and F3.json to", out)


if __name__ == "__main__":
    main()
