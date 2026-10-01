"""Build/install the distribution into a clean venv; never import from the checkout."""
from pathlib import Path
import configparser
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[3]


def run(*args, cwd=ROOT, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    folder = tmp_path_factory.mktemp("installed-wheel")
    uv = shutil.which("uv") or str(Path(sys.executable).with_name("uv"))
    assert Path(uv).is_file(), "Install the locked test group (uv build/install runner required)"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    env.pop("VIRTUAL_ENV", None)
    run(sys.executable, "-m", "hatchling", "build", "-t", "wheel", "-t", "sdist", "-d", str(folder), env=env)
    wheel = next(folder.glob("*.whl"))
    requirements = folder / "runtime.txt"
    run(uv, "export", "--locked", "--no-default-groups", "--no-emit-project", "--output-file", str(requirements), env=env)
    run(uv, "venv", "--python", sys.executable, str(folder / "venv"), env=env)
    python = folder / "venv/bin/python"
    run(uv, "pip", "sync", "--python", str(python), str(requirements), env=env)
    run(uv, "pip", "install", "--python", str(python), "--no-deps", str(wheel), env=env)
    return folder, python, wheel, env


def test_wheel_contains_authoritative_schemas_and_no_private_files(installed):
    folder, _, wheel, _ = installed
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        for source in (ROOT / "contracts/config").glob("*.schema.json"):
            assert archive.read("rrv2/_schemas/" + source.name) == source.read_bytes()
        assert not any("robot_local" in name or "fleet.local" in name or "/tests/" in name for name in names)
    with tarfile.open(next(folder.glob("*.tar.gz"))) as archive:
        names = archive.getnames()
        assert any(name.endswith("/uv.lock") for name in names)
        assert any(name.endswith("/contracts/config/common.schema.json") for name in names)
        assert not any("robot_local" in name or "fleet.local" in name for name in names)


def test_clean_installed_imports_validation_and_headless_cli(installed):
    folder, python, _, env = installed
    # Only public synthetic data crosses into the clean working directory.
    example = json.loads((ROOT / "configs/hardware/cam.example.json").read_text())
    (folder / "hardware.json").write_text(json.dumps(example))
    script = '''
import asyncio, json, sys
from pathlib import Path
import rrv2, fleet_server, fleet_protocol, protocol
from rrv2.config.schema import validate_document, ConfigValidationError, SCHEMA_ROOT
from rrv2.runtime.paths import ROOT
from rrv2.runtime.launcher import run
from argparse import Namespace
assert Path(rrv2.__file__).is_relative_to(Path(sys.prefix))
assert ROOT == Path.cwd()
assert "tkinter" not in sys.modules
assert "matplotlib" not in sys.modules and "pandas" not in sys.modules
value = json.loads(Path("hardware.json").read_text())
validate_document(value)
value["unexpected"] = 1
try: validate_document(value)
except ConfigValidationError: pass
else: raise AssertionError("invalid installed config admitted")
async def smoke():
    done = asyncio.Event()
    def ready(server):
        assert server.port > 0
        asyncio.get_running_loop().call_later(.3, done.set)
    args = Namespace(demo=True, robots=1, max_robots=1, config=None, token="",
                     capture_dir=Path("captures"), bind="127.0.0.1", port=0,
                     web=None, sensors=False, test_forward=False)
    assert await run(args, ready=ready, shutdown=done) == 0
asyncio.run(smoke())
assert "tkinter" not in sys.modules
'''
    run(str(python), "-I", "-c", script, cwd=folder, env=env)
    output = run(str(python.with_name("rrv2-fleet")), "--headless", "--help", cwd=folder, env=env)
    assert "--demo" in output and "--headless" in output
    output = run(str(python), "-I", "-m", "fleet_server", "--help", cwd=folder, env=env)
    assert "--test-forward" in output


def test_locked_groups_and_ci_prerequisites():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert project["project"]["requires-python"] == ">=3.12,<3.13"
    assert {"ui", "analysis", "test", "firmware"} <= project["dependency-groups"].keys()
    assert project["dependency-groups"]["ui"] == []  # Tk remains an OS/Python prerequisite.
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    assert all(package.get("source") and package.get("version") for package in lock["package"])
    import yaml
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    environments = workflow["jobs"]["firmware"]["strategy"]["matrix"]["environment"]
    assert len(environments) == len(set(environments)) == 12
    config = configparser.ConfigParser()
    config.read(ROOT / "platformio.ini")
    assert set(environments) == {section[4:] for section in config.sections() if section.startswith("env:")}
    node = next(step for step in workflow["jobs"]["host"]["steps"] if step.get("uses", "").startswith("actions/setup-node"))
    assert node["with"]["node-version"] == "26.5.0"
    runner = shutil.which("node")
    assert runner, "Node.js v26.5.0 must be on PATH; see docs/development.md"
    assert run(runner, "--version").strip() == "v26.5.0"


def test_sdist_rebuilds_same_wheel_content_without_checkout(installed):
    folder, _, original, env = installed
    extracted = folder / "sdist-build"
    with tarfile.open(next(folder.glob("*.tar.gz"))) as archive:
        archive.extractall(extracted, filter="data")
    source = next(extracted.iterdir())
    output = folder / "rebuilt"
    run(sys.executable, "-m", "hatchling", "build", "-t", "wheel", "-d", str(output), cwd=source, env=env)
    with zipfile.ZipFile(original) as before, zipfile.ZipFile(next(output.glob("*.whl"))) as after:
        assert set(before.namelist()) == set(after.namelist())
        for name in before.namelist():
            assert before.read(name) == after.read(name), name
