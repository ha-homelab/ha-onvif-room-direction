#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build a byte-reproducible, HACS-compatible ZIP from an explicit file list."""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "onvif_room_direction"
sys.path.insert(0, str(ROOT / "scripts"))

import version_plan  # noqa: E402  (vendored beside this script)
import version_state  # noqa: E402

# The committed tree carries a placeholder in every declared version input;
# the frozen release plan is the only writer that replaces it. Any version
# the plan stamps is packageable, including a channel suffix, so the guard
# names the placeholder itself rather than the shape of a release number.
PLACEHOLDER = re.compile(r"0\.0\.0(?:[-+]state)?\Z", re.ASCII)


def stamped_tree(root: Path, temporary: Path) -> Path:
    """Copy the release inputs and stamp the authored number over the placeholders."""
    policy = json.loads((root / ".release-policy.json").read_text())
    base = version_state.read_authored(root, policy)
    plan = version_plan.create_plan(base, "stable", None, "0" * 40, policy)
    copy = temporary / "stamped"
    shutil.copytree(root / "custom_components", copy / "custom_components")
    for name in ("version", "pyproject.toml", "LICENSE"):
        shutil.copy2(root / name, copy / name)
    version_plan.sync_versions(copy, policy, plan)
    return copy


def build(output: Path, root: Path = ROOT) -> Path:
    source = root / "custom_components" / DOMAIN
    version = (root / "version").read_text().strip()
    manifest = json.loads((source / "manifest.json").read_text())["version"]
    if PLACEHOLDER.fullmatch(version) is not None or PLACEHOLDER.fullmatch(manifest) is not None:
        raise SystemExit("version: stamp the frozen release plan before packaging")
    assert manifest == version
    assert tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"] == version
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"{DOMAIN}.zip"
    files = sorted([*source.glob("*.py"), *source.glob("*.json"), *source.glob("translations/*.json")])
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=9) as zf:
        for path in [*files, root / "LICENSE"]:
            name = path.relative_to(source).as_posix() if path.parent != root else "LICENSE"
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes(), compresslevel=9)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n")
    print(f"{archive.name}: {digest}")
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument(
        "--stamp",
        action="store_true",
        help="Stamp the authored version over the committed placeholders first.",
    )
    arguments = parser.parse_args()
    if not arguments.stamp:
        build(arguments.output)
    else:
        with tempfile.TemporaryDirectory() as temporary:
            build(arguments.output, stamped_tree(ROOT, Path(temporary)))
