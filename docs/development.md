# Reproducible development and installed host

Use CPython **3.12** (`>=3.12,<3.13`; CI pins **3.12.13**) and **uv 0.11.3**.
The configuration canonical-byte contract is Python 3.12-specific, so a newer
Python minor is not silently admitted. `uv.lock` fixes every direct/transitive
Python dependency and artifact hash. `pyproject.toml` is the dependency source;
requirements files are generated compatibility exports, not independent inputs.

The base project dependencies are the headless **runtime** (NumPy, pyserial,
JSON Schema and its offline reference resolver). The `ui` group deliberately has
no pip packages: the dashboard uses standard-library Tk. GUI use requires a
Python installation linked to **Tk 8.6+**, and a display. Check it with
`python -c 'import tkinter; print(tkinter.TkVersion)'`; importing Tk alone does
not open a window. uv-managed Python may omit Tk; use a suitable system or
python.org Python 3.12 for GUI work. Headless operation and tests do not require
a display. The `analysis` group adds matplotlib, pandas and PyYAML; `test` adds
pytest and pinned wheel/installation tools; `firmware` adds PlatformIO 6.2.0.

From a clean checkout (never copy an ignored private configuration):

```bash
uv venv --python 3.12 host/.venv
UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --all-groups
```

This retains the `host/.venv` path used by the integration gate. `uv sync` is an
exact sync: it removes packages outside the selected groups. For a small headless
installation, omit `--all-groups`; for analysis use `--group analysis`. Editing
requirements requires an intentional `uv lock` followed by the two exports:

```bash
uv export --locked --no-default-groups --no-emit-project --output-file host/requirements-fleet.txt
uv export --locked --no-default-groups --group analysis --group test --group ui --no-emit-project --output-file host/requirements.txt
```

Do not install the unrelated PyPI package `serial`; the distribution is
**pyserial**, imported as `serial`.

## Native and browser test prerequisites

Have `clang++` or `g++` on PATH, with C++11, AddressSanitizer, UndefinedBehaviorSanitizer,
`nm` and stack-usage reporting. macOS Command Line Tools or Ubuntu's `g++`
package supplies these. Tests open **loopback TCP sockets**; a sandbox must allow
binding `127.0.0.1`. No test substitutes real robots for simulators.

Install **Node.js 26.5.0** and put it on PATH before running tests. For an existing
nvm installation, use `nvm install 26.5.0 && nvm use 26.5.0`; alternatively install
the matching release from [Node.js downloads](https://nodejs.org/download/release/v26.5.0/).
`node --version` must print `v26.5.0`. CI provisions that exact release with
`actions/setup-node` before pytest. Node executes the embedded camera-page fault
tests; it is not a host or robot runtime dependency. Missing or wrong-version
Node is an environment failure, not a reason to skip those checks.

```bash
node --version
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'
```

## Wheel installation without a checkout

The wheel includes the entire `rrv2` package, existing fleet launch/import
wrappers, the two legacy wire modules still used by the host, and byte-identical
copies of the five authoritative `contracts/config/*.schema.json` files. Schema
validation stays offline. Source/editable runs read the repository documents;
installed wheels use `importlib.resources`. Validation semantics are unchanged.
The sdist includes those same build inputs and the lock; private credentials,
local fleet calibration, tests and captures are not distribution content.

Build with the locked tools and install into a separate environment:

```bash
host/.venv/bin/python -m hatchling build -t wheel -t sdist -d /tmp/rrv2-dist
uv venv --python 3.12 /tmp/rrv2-installed
uv pip sync --python /tmp/rrv2-installed/bin/python host/requirements-fleet.txt
uv pip install --python /tmp/rrv2-installed/bin/python --no-deps /tmp/rrv2-dist/rrv2-0.1.0-py3-none-any.whl
cd /tmp
/tmp/rrv2-installed/bin/rrv2-fleet --help
/tmp/rrv2-installed/bin/rrv2-fleet --demo --headless --port 0 --capture-dir /tmp/rrv2-demo-capture
```

Ctrl-C closes the simulated session. `python -m fleet_server` and the original
`python host/fleet_server.py` wrapper remain supported. A wheel run defaults its
capture directory to `./data` in the working directory; a checkout run retains
the existing repository `data` default. Explicit `--capture-dir` works in both.
The installed smoke test uses an isolated venv and working directory, validates
a synthetic hardware document and rejects an invalid one, then starts and closes
a simulated loopback session without importing Tk or analysis packages. This
proves packaging and simulated operation, not physical robot behavior.

## Firmware and CI

The platform remains **espressif32 7.0.1**, with the previously reviewed
**Arduino 2.0.17 / IDF 4.4.7** artifact
`framework-arduinoespressif32@3.20017.241212+sha.dcc1105b` and SparkFun VL53L5CX
**1.0.3** fixed exactly. This change does not upgrade the framework.
CI pins Python, uv, Node and PlatformIO, installs the lock, runs the full host
suite, and builds each of all twelve environments in a separate matrix job.
CI supplies only non-operational credentials and never uploads firmware.

First confirm `include/robot_local.h` is absent without reading it. If present,
use a clean worktree; do not overwrite or copy the private header. Then:

```bash
export RRV2_OTA_PASSWORD=rrv2-build-check-only
export PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'
host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest
```

There is no `upload` target. Package downloads need network access. GUI display,
physical calibration, radio recovery, camera thermals and motion outcomes remain
separate human validation work.
