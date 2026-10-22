# Maintenance handoff, 2026-10-19

The delivered software reaches standalone teleop. See [STATUS.md](STATUS.md) for
capabilities and unresolved limits, and [architecture](docs/architecture.md) for code locations.
No physical robot was operated during this host publication increment.

## Bounded replay storage integration, 2026-10-21

Replay and shared-map consumers use source leases, authenticated durable cuts and
bounded worker requests. Source charge requires bounded reconciliation after a
namespace change. Terminal chunk failure can persist incomplete metadata; failed
metadata cannot seal a capture. Recorder barriers bind the parent revision at the
acknowledged FIFO cut. Worker intake consumes a response before dispatching its
next bounded request. Landed ACK settlement, drive expiry, sparse STATE,
per-sensor keyframes, FIFO and native safety remain intact.

Independent replay-core acceptance passed at `12266abc49b9be6a878579be2ef18721a515452d`.
The prior review at `c084e1d` ran 350 cases across nine finite batches and found
two lifecycle fixture failures. The exact-head acceptance verified the test-only
correction and passed all 15 lifecycle and root-inventory cases with settled
processes and tasks. Native replay acceptance, portable-origin review, display
composition and physical qualification remain open. These prerequisites do not
complete the original project cards.

## ACK completion and fair delivery, 2026-10-21

Authority requires timely admitted ACK or HEALTH evidence and successful provider
settlement. Drive success also requires a current unexpired grant at return.
Logical timeout preserves captured writes and the first coalesced STOP deadline.
Optional consumers share one bounded cooperative runner with charged active items.
Current-root Authority, transport, API, protocol, native navigation and legacy ACK
checks passed 620 tests in finite batches with settled children and frozen inputs.
Native Authority setup first exposed a test-harness include-order ambiguity; a
separate fixture correction passed both SDK and non-SDK cases. Independent ACK
review passed at `508989478e1fbfdeced1ebcdcd9ab8876f0cbaa3` with 496 tests and
expiry/replacement probes. Final display composition and physical qualification
remain pending.

## Offline storage correction, 2026-10-20

Capture interchange version 2 preserves source-scoped delivery aggregates and
retained conflict evidence. Exact import retries do not add arrivals. Changed
aggregates under one capture identity reject because copied captures can diverge.
The focused storage and mapping seam suite passed 146 tests; the supplied
independent probe passed after reproducing the original failure. Independent
gpt-6-sol review passed at `d074fc0`, including 146 tests and a reviewer-owned
interchange and numerical replay probe. See the
[interchange contract](contracts/interfaces/mapping-runtime.md#offline-interchange)
for source overlap, upgrade, and partial-import limits.

## Native lifecycle exchange, 2026-10-20

Opt-in v2 kind 14 / bit 11 now carries authenticated timing, reset, status, and
native epoch evidence. Reset completion follows the prepared native grid/odometry
swap. Capture epochs fence queued measurements across reset and reconnect;
v1 defaults remain unchanged. See [the wire reference](contracts/protocol/lifecycle.md)
and [native provenance](docs/control/native-provenance.md).

The affected regression recorded 2,799 passed, 39 skipped, and one obsolete
kind-boundary assertion. After correcting that assertion and adding reserved
kind/bit rejection checks, the focused lifecycle and wire suites passed 103 tests.
Four firmware builds passed: Plus and WT901 defaults, Plus mode 1, and CAM mode 2.
Independent gpt-6.1-sol review passed at `244dc92` with 401 tests, 38 expected
skips, seven cross-codec layouts, and a CAM mode 2 build. Hardware qualification
and fresh review of the combined integration remain pending.
Explicit nonlegacy host modes now offer bit 11 with a loaded source-bound
timing/origin owner and durable public reset/status transactions. Native completion
has no pose or encoder reset anchor; host completion also requires prepared
estimator/map publication. A missing physical timing policy leaves Planner
freshness NOT_READY. Actual native fake-SDK cases now pass public first
configuration, reset, retained STATE timing and exact reconciliation across
same-child host restart for both IMUs. Pre-origin STATE remains raw control
evidence only. Combined independent host review and physical qualification
remain pending.

## Host publication increment

Commits `8de66c7` through `9307bf4` preserve exact ingress receipt nanoseconds
through protocol waits and publish STATE, IMU and per-sensor ToF observations
through the existing authenticated API. Observations retain source identity and
time; legacy records leave unavailable provenance absent. Runtime-instance scope
distinguishes service restarts. Sensor uint64 fields are decimal strings.

Bounded delivery reports separate upstream, socket-peer and client losses.
Subscription teardown clears loss records; client unsubscribe and close also
discard buffered observations.
Independent review found three teardown gaps, which were reproduced and fixed
before integration. Its final check passed 331 tests plus independent lifecycle,
churn and control-priority probes at `9307bf4`.

The broad runnable regression at that same commit passed **3,097 tests** in
471.86 seconds. It excluded `test_quick_offline.py` and `test_runner_offline.py`,
which cannot collect without compatible pandas and PyYAML, and deselected the
installed-entrypoint case because `rrv2-fleet` is absent from the environment.
The shim-entrypoint case passed. No dependencies were installed. Checks use
existing Python 3.12.13 and package paths, not a complete environment provisioned
from `uv.lock`. The unavailable checks are not counted as passing.

The API schema and lifecycle behavior are in
[persistent-client-api.md](docs/control/persistent-client-api.md). Q020's
sensor-publication prerequisite is complete. Reset, navigation and map-query
operations and the 19 deferred cards remain open.
No native implementation, production firmware build or physical qualification
is claimed by this increment. Commits remain local.

## Recent correction

Commit `e975e3a` contains the firmware performance fixes. Diagnostic heap/RSSI
sampling is 1 Hz while event ingress and safety checks still run every pass.
Normal IMU batches survive the 25 ms flush interval; pressure replaces older
pending samples while preserving control reserve and immutable active frames.
Counters distinguish coalescing, capacity loss and invalid metadata. Smaller
producer buffers and cached mounting trigonometry save 19,744 bytes of static
RAM on WT901 and 19,736 on other production variants.

The correction was verified with 3,475 tests and all twelve firmware variants
before this cleanup. That is historical software evidence, not a runtime heap,
radio or thermal measurement. [Performance notes](docs/control/firmware-performance.md)
describe the hardware comparison still needed.

## Continue here

1. Complete independent host/native lifecycle composition review. Preserve exact
   operation reconciliation, source-bound timing and control priority as the
   native first-configuration path is integrated.
2. Build remaining navigation and map-query API operations when their
   domain owners are implemented. Sensor publication is now available. Preserve
   its bounded delivery, original provenance and control priority.
3. Isolate expensive mapping and recording from the host loop before expanding
   mapping/storage features. Historical outage observations must never refresh
   live safety. There is no negotiated replay carrier yet.
4. Qualify physical configuration and stopping/cliff behavior before motion.
   Test Tk focus/key-release/close visually, then Wi-Fi interruption and camera
   recovery with the documented procedures. Record firmware/configuration identity,
   loop timing, heap/stack margins and loss-counter deltas under identical load.

Future map storage was intended to use SQLite plus compressed chunks; merged-map
transforms follow world → map → odom → base → sensor. A replaceable centralized
coordinator and measured-only consideration of UDP remain design intentions,
not implemented features.

## Run the delivered clients

Use [persistent-client-api.md](docs/control/persistent-client-api.md) for service
launch and canonical configuration admission. The host and clients share a separately
provisioned `RRV2_CLIENT_TOKEN`; the API is loopback-only. The fleet token is separate.
Configuration activation alone never starts motion. The firmware must support v2;
legacy discovery does not establish manual readiness.

With the service running, launch teleop with
`host/.venv/bin/python -m rrv2.clients.teleop --port 8765`.
Select a robot, Arm, and hold an arrow. Release, focus loss, selection change and
close disarm. There is no automatic takeover/reconnect/resumed motion. Current
front-only sensing can reject reverse/pivot; native motion horizons may be 100 ms
or less despite a nominal 300 ms requested lease.

For camera viewing, enable `RRV2_CAMERA_FANOUT=1` in the service and run
`host/.venv/bin/python -m rrv2.clients.camera --port 8081`.
The viewer is at `http://127.0.0.1:8081/`; capture defaults to 1 fps with independent
requests and retry backoff. See [camera qualification](docs/camera/qualification.md)
and [radio procedure](docs/network/conference-radio-procedure.md).

## Historical cleanup verification, 2026-10-05

The repository now uses direct maintenance documentation and one regression CI job.
Historical migration records remain available in Git at `9df4fa3`.
The existing checkout's `host/.venv` resolves to Python 3.9 and is unsuitable for
this project. It was left untouched. Cleanup verification uses an isolated Python
3.12.13 environment at `/tmp/rrv2-cleanup-venv`; runtime command examples above
assume a Python 3.12 project environment. Initial collection under the old 3.9
environment failed, then verification restarted under 3.12.

Cleanup verification: **3,092 tests passed**, 16 warnings, in 506.18 seconds under
Python 3.12.13. The command was `PYTHONDONTWRITEBYTECODE=1
/tmp/rrv2-cleanup-venv/bin/python -m pytest -q -p no:cacheprovider
--disable-warnings host/tests` (one shell line). Inventory checks: **6 passed**.
The dependency lock check, final environment imports, Python syntax, Markdown
links and diff whitespace checks passed. Firmware executable settings are unchanged;
firmware was not recompiled for this documentation/test-infrastructure cleanup.

The cleanup removes 383 migration/meta/packaging cases from the earlier 3,475-test
suite, plus obsolete coordination tooling, reference firmware and duplicate dependency
exports. The tracked tree is approximately 44% smaller by bytes. Remaining regression
coverage still takes about eight minutes; no runtime-speed improvement is claimed.
Private configuration and the old local Python environment were left untouched.
