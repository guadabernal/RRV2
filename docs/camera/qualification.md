# Camera recovery and thermal qualification procedure

**Status: physical evidence pending.** Camera qualification delivers software tools and fake-server
proof only. No camera, robot, power supply or temperature instrument was operated.
Every generated physical case starts pending with null measurements. The historical
OV3660 failures in STATUS.md do not identify heat, power, software or hardware as
the cause. A successful fake request does not resolve those observations.

## Tool and evidence files

Use the repository's locked Python 3.12 environment. The script imports existing
public camera parsing/validation; it does not change firmware or host services.
Construction, import, `--help` and `matrix` perform no network work.

```bash
host/.venv/bin/python scripts/camera/qualify.py matrix --output /tmp/camera-matrix.json
host/.venv/bin/python scripts/camera/qualify.py --help
```

The matrix command generates96 planned combinations of1/2 fps,320×240/640×480,
JPEG quality12/20, default/single/single-on-demand buffering, ToF off/nominal, and
regulated bench supply/battery. These values are **planned factors**, not evidence
that they were applied. Default current firmware uses VGA/quality12 and adaptive
maximum2 fps. `configureDelivery` permits owner-local rate/buffer/on-demand
selection only while off; there is no public HTTP configuration API for these
factors. Frame-size/quality alternatives require an explicitly reviewed instrumented
build. This tool neither installs a build nor changes settings. Record source/build
SHA and applied-setting evidence for every physical case; leave inaccessible
combinations pending rather than silently relabeling defaults.

Only explicit `interrupt` or `sustain` commands open connections. Numeric loopback
URLs are the default scope. A future human-run non-loopback observation additionally
requires `--physical`; `--fast-fake` is incompatible with that flag and restricted
to loopback. Only GET `/capture` is used. There are no motion, sensor-demand,
reset/off, flashing, OS traffic shaping or credential-discovery operations. URL
userinfo, DNS, redirects and other paths are rejected. Example URLs below are
non-operational documentation placeholders, not commands executed by this task.

```bash
# Operator-provided numeric camera address; run only during a supervised case.
host/.venv/bin/python scripts/camera/qualify.py interrupt \
  --url http://192.0.2.10/capture --physical --requests 100 \
  --fps 1 --timeout-ms 5000 --recovery-attempts 3 \
  --output /tmp/camera-interruptions.jsonl

# A nominal thirty-minute schedule at2 fps; actual duration/rate comes from rows.
host/.venv/bin/python scripts/camera/qualify.py sustain \
  --url http://192.0.2.10/capture --physical --requests 3600 \
  --fps 2 --timeout-ms 5000 --output /tmp/camera-sustain.jsonl
```

A new output file is created exclusively; existing evidence is never overwritten.
JSONL records stream and flush one bounded metadata row at a time, with no JPEG
history or unbounded in-memory result list. A run has at most10000 cycles, at most10
recovery attempts per cycle, one socket and one request at a time. Each request
has one500–5000ms absolute timeout,8192-byte header bound and262144-byte maximum
JPEG. JPEG payloads, URLs and credentials are not written to reports. A filesystem
write failure stops the run; no final summary means incomplete evidence.

Interruption runs first request a valid baseline, then alternate abort after the
first response byte and abort after a bounded part of a valid declared JPEG body.
The socket is retired on success, error or cancellation. `client_aborted` proves
only that this client received part of a response and closed before consuming the
whole body. It does not prove that the remote SDK was still sending, that a frame
buffer was borrowed, or that firmware noticed an error. The fake server deliberately
waits for EOF after partial output and confirms100 interruptions per scenario;
physical server-side ownership still needs independently observed evidence.

A cycle is `recovered` only after a reached interruption and a later complete,
structurally valid JPEG with a strictly newer local frame ID than every previously
completed frame or observed partial-body ID in this run. It is `failed` if bounded
probes exhaust, and `not_exercised` if the interruption was never reached. Partial,
malformed, timed-out, oversized and stale frames cannot count as recovery. The
baseline must also complete for `passed_http_checks=true`. Recovery is explicitly
HTTP observation, not an explanation of the original failure or a physical pass.

Retries retain the configured request pacing; they do not silently wait through
firmware30-second/five-minute cooldowns or issue resets. Exhausting this finite
window accurately reports failure **within the tested window**, not permanent
hardware failure. Repeat with an explicitly documented longer observation plan
if cooldown recovery is the subject. A decreased/repeated local ID never proves
a reboot; stop and begin a separately identified run after human-observed reboot.
The tool invents no boot/session/registry identity. Standalone HTTP is unauthenticated.

Sustained mode makes independent requests at a nominal maximum1 or2 fps. It
spaces request starts and waits a fresh interval after any over-period response;
there are no catch-up bursts or overlapping captures. Firmware adaptation can
reduce delivered rate to1 fps; HTTP rate cannot establish continuous sensor
capture workload. Record requested and achieved rates separately from the actual
observation timestamps. A finite run stops after its request budget; Ctrl-C cancels
and retires the socket and reports incomplete evidence.

Each observation records host monotonic start/latency, separate host UTC start,
complete byte count/dimensions/local frame ID, fixed outcome/reason and process
lifetime maximum RSS in bytes. UTC supports instrument-log alignment only;
latency comes from monotonic time. `host_maxrss_bytes` is a high-water mark, not
current heap, device heap, allocator ownership or proof of a leak. No camera
power/temperature/current/heap value is inferred from HTTP success, latency, RSS,
frame headers or the text `/health` response. The existing endpoint does not expose
those measurements. Missing physical fields remain null in every automated summary.

Exit0 means the selected HTTP checks passed (or a plan was generated). Exit2 means
failed checks/tool failure; exit130 means interrupted. Neither exit0 nor
`passed_http_checks=true` changes `qualification=physical_pending`.

## Human-operated physical matrix

Use the generated case IDs and copy
[`qualification-measurements.csv`](qualification-measurements.csv) for instrument
samples. It contains headers only: there are no synthetic physical readings.
Create a separate run manifest with operator/date, exact case ID, board/module
identifiers, firmware/host SHAs, configuration/calibration provenance, PSRAM
presence, applied frame/quality/buffer settings, ToF rate, supply configuration,
instrument make/ID/calibration references, and evidence-file hashes. Preserve
unknowns explicitly. The capture script does not claim to observe any of those.

| Factor or evidence | Planned coverage | Required human evidence |
|---|---|---|
| Request rate |1 and2 fps, sustained and interrupted | Requested rate plus timestamp-derived successful frame rate and failure/late counts |
| Frame/quality |320×240 and640×480; quality12 and20 | Applied build/setting proof and decoded-image quality review, not just response dimensions |
| Buffer mode | Default driver buffers, single, single/on-demand | PSRAM/DRAM, actual buffer allocation/mode, init count and frame-return evidence |
| ToF load | Off and configured nominal acquisition | Actual sensor inventory/rate, gaps and concurrent fleet-loop observations |
| Supply | Regulated bench and representative battery | Measured voltage at the device under load, wiring/instrument setup, supply state; no assumed voltage/current rating |
| Temperature | Ambient, camera/module and board | External calibrated sensor locations, UTC samples, equilibration evidence and operator-approved limits |
| Current/power | Idle, sustained1/2 fps, interruption and recovery | External measured current/voltage, sample rate, peak/average window and instrument evidence |
| Device memory | Free/minimum heap before/during/after, PSRAM when available | Existing diagnostics/serial instrumented-build evidence with reset/boot markers; no substitution of host RSS |
| Host memory | Capture metadata and host max RSS | Separate process/profile trace if investigating retained memory; high-water RSS alone is inconclusive |
| Recovery |100 reached interruptions per selected representative setting, plus sustained run | Client JSONL, server-side release/reinit observations and subsequent fresh valid JPEG; failed/not-exercised cycles retained |
| Control case | Camera-disabled/no-capture comparison | Matched firmware/config/supply/ToF/environment observations; historical STATUS.md is not a matched control |

For each selected physical case, a human first defines safe operating limits,
stop conditions, instrument placement and duration from the actual board/module,
supply and test setup. This procedure supplies no invented temperature or electrical
rating. Secure the device in a stationary test arrangement and keep motion disabled
through the operator's established controls. Record baseline supply/temperature/
memory and camera-disabled or no-capture control observations before sustained work.

Observe supply, current and temperature independently while the finite capture tool
runs. Sample external instruments at a documented cadence and correlate their UTC
records with capture observations; preserve original instrument data and uncertainty.
Record device diagnostics independently, including resets, minimum heap and ToF/fleet
gaps. Continue only within the operator-defined limits; abort on a limit violation,
unexpected motion, unstable supply or unavailable supervision. No automatic tool
result authorizes continuing past a human stop condition.

After interruption/sustained testing, record idle recovery and final memory/supply/
temperature observations. Keep failed and interrupted runs, elapsed observation
windows and applied settings. A human reviews evidence completeness and deviations
before changing a case's status outside this repository task. No single image or
low-rate delivery proves thermal improvement. Do not promote single-buffer or
on-demand defaults without measured latency, memory, power and temperature evidence.
All96 generated cases and the control comparison remain pending in this delivery.

## Software proof

```bash
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/camera/test_qualification_tools.py
```

Loopback tests confirm at least100 partial-request EOFs each for immediate recovery,
persistent failure and retry recovery. Additional tests cover bounded parsing,
stale IDs, missed injections, cancellation, settings/scope validation, fake-clock
pacing, exclusive output and all-pending matrix generation. Existing camera-native
lease and page/worker tests remain unchanged and run in the full suite. These are
software observations only; the task has no physical qualification result.
