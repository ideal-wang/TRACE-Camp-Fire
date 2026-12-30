"""Materialize the external environment and initial population for the v5 simulation."""

import gzip
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def _digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def _materialize(source, target, size, checksum):
    if target.is_file() and (size is None or target.stat().st_size == size) and _digest(target) == checksum:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    open_input = gzip.open if source.suffix == ".gz" else open
    hasher = hashlib.sha256()
    tmp_path = None
    try:
        with open_input(source, "rb") as inp, NamedTemporaryFile(
            dir=target.parent, prefix=".stage-", delete=False
        ) as out:
            tmp_path = Path(out.name)
            for block in iter(lambda: inp.read(1024 * 1024), b""):
                out.write(block)
                hasher.update(block)
        if hasher.hexdigest() != checksum or (size is not None and tmp_path.stat().st_size != size):
            raise ValueError(f"Unexpected data in {source.name}: SHA-256 or size mismatch")
        os.replace(tmp_path, target)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)



def _under(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes data directory: {name!r}")
    return path


def prepare_inputs(inputs, out):
    """Verify and expand the two separately supplied data bundles."""
    source = Path(inputs).expanduser().resolve()
    root = Path(out).expanduser().resolve() / "inputs"
    if root.is_relative_to(source) or source.is_relative_to(root):
        raise ValueError("Keep the data bundle and working directory separate.")
    env = root / "environment"
    state = root / "initial_state"
    manifests = {}
    for key in ("environment", "population"):
        path = source / key / "manifest.json"
        if not path.is_file():
            raise FileNotFoundError(f"External {key} data required: {path}. See simulation/README.md.")
        manifests[key] = json.loads(path.read_text(encoding="utf-8-sig"))
    for name, item in manifests["environment"].items():
        _materialize(_under(source / "environment", name), _under(env / "data", item["target"]),
                     item["bytes"], item["sha256"])
    modules = Path(__file__).resolve().parent / "engine" / "environment"
    for package in ("core", "tools"):
        for module in sorted((modules / package).glob("*.py")):
            _materialize(module, env / package / module.name, module.stat().st_size, _digest(module))
    for item in manifests["population"]["files"]:
        path = Path(item["file"])
        if path.parent != Path("data/population/initial_state"):
            continue
        source_file = _under(source / "population/initial_state", path.name)
        name = path.stem if path.suffix == ".gz" else path.name
        _materialize(source_file, _under(state, name), None, item["uncompressed_sha256"])
    for filename in ("household_states.json", "person_states.json", "vehicle_states.json"):
        if not (state / filename).is_file():
            raise FileNotFoundError(f"Initial state missing {filename}")
    return env, state
