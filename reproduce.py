"""Rebuild the TRACE v5 results in a fresh workspace. No API calls or simulation jobs."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
FIGURES = {f"F{i}.svg" for i in range(5, 10)} | {f"G{i}.svg" for i in range(1, 5)}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_inventory():
    seen = set()
    with (ROOT / "SHA256.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            name = row["relative_path"]
            p = (ROOT / name).resolve()
            if name in seen or not p.is_relative_to(ROOT) or not p.is_file():
                raise ValueError(f"Missing or invalid path: {name}")
            if p.stat().st_size != int(row["bytes"]) or digest(p) != row["sha256"]:
                raise ValueError(f"File differs from the release: {name}")
            seen.add(name)
    if not seen:
        raise ValueError("Empty inventory")
    print(f"Verified {len(seen)} files against SHA256.csv.", flush=True)


def run(script, *args):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONOPTIMIZE", None)
    print(f"Running {script.name}", flush=True)
    subprocess.run([sys.executable, "-B", str(script), *args],
                   check=True, cwd=script.parent, env=env)


def equal_table(a, b):
    # CSV line endings and the representation of floating-point values can vary by OS.
    if a.read_text(encoding="utf-8-sig") == b.read_text(encoding="utf-8-sig"):
        return
    if a.suffix == ".json":
        if json.loads(a.read_bytes()) != json.loads(b.read_bytes()):
            raise ValueError(f"JSON mismatch: {a.name}")
        return
    import math
    with a.open(encoding="utf-8-sig", newline="") as left, b.open(encoding="utf-8-sig", newline="") as right:
        for i, (row, ref) in enumerate(zip(csv.reader(left), csv.reader(right), strict=True), 1):
            for j, (x, y) in enumerate(zip(row, ref, strict=True), 1):
                if x == y:
                    continue
                try:
                    if math.isclose(float(x), float(y), rel_tol=1e-11, abs_tol=1e-11):
                        continue
                except ValueError:
                    pass
                raise ValueError(f"Mismatch in {a.name}, row {i}, column {j}: {x!r} vs {y!r}")


def rebuild(work, output, quick):
    shutil.copytree(ROOT / "analysis", work / "analysis")
    shutil.copytree(ROOT / "data", work / "data")
    shutil.copytree(ROOT / "policies", work / "policies")
    (work / "figures").mkdir()
    if not quick:
        run(work / "policies/verify.py", "--output", str(work / "fitted"))
    for name in ("verify.py", "tables.py", "charts.py", "findings.py"):
        run(work / "analysis" / name)
    tables = sorted((ROOT / "results/tables").glob("*"))
    if len(tables) != 39:
        raise ValueError("Expected 39 reference table files")
    for ref in tables:
        equal_table(work / "data/derived" / ref.name, ref)
    charts = set((work / "figures").glob("*.svg"))
    if {f.name for f in charts} != FIGURES:
        raise ValueError("Unexpected set of graphics")
    for svg in charts:
        if ET.parse(svg).getroot().tag != "{http://www.w3.org/2000/svg}svg":
            raise ValueError(f"Invalid SVG: {svg.name}")
        reference = ROOT / "results/figures" / svg.name
        if svg.read_text(encoding="utf-8") != reference.read_text(encoding="utf-8"):
            raise ValueError(f"Figure differs from the analytical reference: {svg.name}")
    print(f"Matched {len(tables)} table files and {len(charts)} analytical SVGs.", flush=True)
    if output is not None:
        (output / "tables").mkdir(parents=True, exist_ok=False)
        for ref in tables:
            shutil.copyfile(work / "data/derived" / ref.name, output / "tables" / ref.name)
        shutil.copytree(work / "figures", output / "figures")
        if not quick:
            shutil.copytree(work / "fitted", output / "policies")
        print(f"Results written to {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--integrity-only", action="store_true", help="Check package files, paired design and warning clocks with the standard library.")
    mode.add_argument("--quick", action="store_true", help="Rebuild statistical results and SVGs, skipping policy compilation.")
    parser.add_argument("--output", type=Path, help="Write tables, graphics and any fitted policies in a new directory.")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with Python assertions enabled.")
    if args.output and (args.output.exists() or args.integrity_only):
        parser.error("Choose a new output directory and omit --integrity-only.")
    check_inventory()
    run(ROOT / "experiments/scenarios.py", "--verify")
    run(ROOT / "experiments/warning_clock.py")
    run(ROOT / "policies/teacher/example.py")
    subprocess.run([sys.executable, "-B", "-m", "unittest", "simulation.test_simulation"],
                   cwd=ROOT, check=True, env=dict(os.environ, PYTHONUTF8="1"))
    if not args.integrity_only:
        run(ROOT / "experiments/replay.py")
        with TemporaryDirectory(prefix="trace_results_") as tmp:
            rebuild(Path(tmp), args.output.resolve() if args.output else None, args.quick)
    print("All requested checks passed.")


if __name__ == "__main__":
    main()
