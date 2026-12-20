# SPDX-License-Identifier: MIT
"""Release metadata and the shipped integration must form one coherent artifact."""

import importlib.util
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from zipfile import ZipFile

import pytest

from custom_components.onvif_room_direction.const import VERSION

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import version_plan  # noqa: E402  (vendored beside the release builder)
import version_state  # noqa: E402

POLICY = json.loads((ROOT / ".release-policy.json").read_text())
INTEGRATION = "custom_components/onvif_room_direction"


def stamped_root(tmp_path):
    """Copy the release inputs and stamp the authored number over the placeholders."""
    root = tmp_path / "stamped"
    shutil.copytree(ROOT / "custom_components", root / "custom_components")
    for name in ("pyproject.toml", "version", "LICENSE"):
        shutil.copy2(ROOT / name, root / name)
    plan = version_plan.create_plan(
        version_state.read_authored(ROOT, POLICY), "stable", None, "0" * 40, POLICY
    )
    version_plan.sync_versions(root, POLICY, plan)
    return root


def placeholders():
    """Return the value each declared version input must carry before stamping."""
    return {item["path"]: version_state.placeholder(item) for item in POLICY["versioning"]["files"]}


def test_versions_and_translation_contract():
    integration = ROOT / INTEGRATION
    manifest = json.loads((integration / "manifest.json").read_text())
    expected = placeholders()
    version_state.check(ROOT, POLICY)
    assert manifest["version"] == expected[f"{INTEGRATION}/manifest.json"]
    assert VERSION == expected[f"{INTEGRATION}/const.py"]
    assert (
        tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        == expected["pyproject.toml"]
    )
    assert manifest["config_flow"] and manifest["dependencies"] == ["onvif"]
    strings = json.loads((integration / "strings.json").read_text())
    assert strings == json.loads((integration / "translations/en.json").read_text())
    assert "already_configured" in strings["config"]["abort"]


def test_zip_is_reproducible_installable_and_has_no_test_or_local_files(tmp_path):
    spec = importlib.util.spec_from_file_location("release_builder", ROOT / "scripts/build-release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = stamped_root(tmp_path)
    first = module.build(tmp_path / "first", root)
    second = module.build(tmp_path / "second", root)
    assert first.read_bytes() == second.read_bytes()
    with ZipFile(first) as archive:
        names = archive.namelist()
        assert {
            "__init__.py",
            "manifest.json",
            "core.py",
            "sensor.py",
            "config_flow.py",
            "translations/en.json",
            "LICENSE",
        } <= set(names)
        assert all(not name.startswith(("/", "..", "tests", ".")) for name in names)
        assert all(not name.endswith((".pyc", ".env")) for name in names)
        assert archive.testzip() is None


@pytest.mark.ha
def test_packaged_integration_in_isolated_home_assistant(tmp_path):
    pytest.importorskip("homeassistant")
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/build-release.py"),
            "--output",
            str(tmp_path),
            "--stamp",
        ],
        check=True,
    )
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(ROOT / "tests/ha_install_canary.py"),
            str(tmp_path / "onvif_room_direction.zip"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "passed"


def test_a_channel_stamped_tree_is_packaged_and_a_placeholder_is_refused(tmp_path):
    """The builder packages what the frozen plan stamped, at any channel.

    The published release is not always the plain authored number: the plan
    stamps its package projection, which carries the channel (`0.1.7b1` for a
    beta). The guard therefore refuses the placeholder the committed tree carries
    and nothing else — a beta run of `release-pipeline.yml` died in
    `build / package` on run 50651079360 because the guard also rejected it.
    """
    spec = importlib.util.spec_from_file_location("release_builder", ROOT / "scripts/build-release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(SystemExit):
        module.build(tmp_path / "refused", ROOT)
    root = tmp_path / "beta"
    shutil.copytree(ROOT / "custom_components", root / "custom_components")
    for name in ("pyproject.toml", "version", "LICENSE"):
        shutil.copy2(ROOT / name, root / name)
    plan = version_plan.create_plan(
        version_state.read_authored(ROOT, POLICY), "beta", 1, "0" * 40, POLICY
    )
    version_plan.sync_versions(root, POLICY, plan)
    assert plan["version"].endswith("-beta.1")
    archive = module.build(tmp_path / "beta-out", root)
    with ZipFile(archive) as packaged:
        manifest = json.loads(packaged.read("manifest.json"))
    assert manifest["version"] == (root / "version").read_text().strip()
    assert manifest["version"] != version_state.read_authored(ROOT, POLICY)
