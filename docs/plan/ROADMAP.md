# RRV2 restructuring roadmap

This is the implementation plan for the 21-task restructuring analysis, preserved in 67 session-sized cards with all necessary baseline findings. **No implementation is included in plan/setup.** Source baseline: `c40581c`; reviewed host suite: 66 passed, with socket permission. Application/firmware source is unchanged by this setup.

Read AGENTS.md, this roadmap, and your assigned card at the start of every session. The integrator owns scheduling and this file; task branches own their card and task-local decision inbox only. Use [BOUNDARIES.md](BOUNDARIES.md) for the Phase 0 interface checklist. See [INTEGRATION.md](INTEGRATION.md) for startup, requests, and merge checks and [DECISIONS.md](DECISIONS.md) for accepted architecture decisions.

## Authorized performance maintenance (2026-10-05)

Performance maintenance is complete: T21d M24 merged in `e975e3a` after an independent 3,475-test/all-12-build gate. See [performance notes](../control/firmware-performance.md) and [evidence](integration/T21d-M24.json). All 48 completed cards remain done and 19 remain deferred; T13b is still paused. No further task is assigned. The historical teleop delivery below is unchanged.

## Current stopping point — user-directed teleop delivery

**Delivery completed; autonomous run stopped.** T18b and all required teleop-path merges are accepted. Final merged-state gate on `ba698f77b1951f3dcc5c58c5ec3cfbd9dda35a79` passed 3,428 host tests and all 12 builds. There are 48 done cards and 19 deferred cards; T13b stays paused at `591906e` with its retained worktree/lease. See [HANDOFF-TO-USER.md](HANDOFF-TO-USER.md). No additional assignment is authorized by the historical scheduling sections below.

The authorized T21d M20 → T11c → T18a → T18b path and demonstrated necessary contract merges are complete. Do not start new mapping, navigation, coordination or validation cards, or later client migrations. The19 unfinished cards outside this path are **deferred**, not failed or complete. T13b is paused at clean committed request-only checkpoint591906e; retain its worktree/branch and lease. Earlier release waves below describe the full future plan, not current authorization.

The requested final full host suite and all 12 firmware environments passed once on the merged state. HANDOFF-TO-USER.md records changes, per-robot flash targets, Wi-Fi/camera checks and actual teleop commands. The run is stopped. Physical validation remains pending. Accepted T21d M21 supplies the explicit headless v2 CLI switch; M22 corrects the demonstrated local-grid traversal omission needed by safety and teleop. Replay/mapping M21 was never assigned and is deferred.

## Phase 0: serial foundation, one designated agent

Original tasks 1–3 (baseline, splitting main.cpp and fleet_server.py, configuration schema) are assigned to the same foundation agent, one card and worktree at a time. That agent also completes the protocol contract and boundary gate; the integrator merges each submission before the agent starts its successor. No network, camera, control, mapping, navigation, contracts, or validation lane runs until the complete chain below lands on main. All16 foundation cards are done; the status table below is authoritative for post-gate assignments. Extraction cards preserve all behavior, including known bugs and current timeouts. Behavior fixes are subsequent cards.

`T01a → T02a → T02b → T02c → T02d → T02e → T02f → T03a → T21a → T02h → T02i → T02j → T02k → T02l → T02m → T02g`

| Step | Scope |
|---|---|
| T01a | Baseline inventory, documentation reconciliation, initial source index. |
| T02a | Extract firmware motor/encoder/lease control from the 1,487-line main.cpp. |
| T02b | Extract sensor lifecycle/acquisition; preserve current scheduling. |
| T02c | Extract firmware network, camera, USB protocol, and app composition. |
| T02d | Extract host sessions/transport from the 719-line fleet_server.py. |
| T02e | Extract host control, guidance, configuration models, and odometry. |
| T02f | Extract host mapping, recording, simulator, clients, and launcher. |
| T03a | Freeze versioned JSON configuration schemas and layering semantics. |
| T21a | Freeze protocol version/capability and cross-lane service contracts; add compatible codecs/fixtures. |
| T02h | Add behavior-preserving firmware lifecycle hooks and source discovery. |
| T02i | Bind immutable host config inputs and optional service/recorder lifecycles. |
| T02j | Define bounded shared protocol feature vocabulary. |
| T02k | Bind host protocol policies and typed owner routing. |
| T02l | Define native session policy and bounded owned action storage. |
| T02m | Bind firmware protocol policies, ordered writes and feature callbacks. |
| T02g | Verify import/ownership boundaries, shims, tests, all builds; transfer ownership to lanes. |

Phase0 has created the target directories and verified their bindings; PHASE0-REPORT records the accepted boundary proof. The original planning setup itself contained no implementation. Legacy file:line references in cards are anchored at c40581c, accessible via `git show c40581c:<path>`. T01a creates SOURCE-MAP.md and each extraction updates it. T02g must verify all future lane hooks, including camera service startup independent of sensor success, control-mediated reset, diagnostics, config, estimator, mapper, recorder, and client subscriptions. Creating the hooks must not activate changed behavior.

## Parallel lanes after the gate

All seven lanes below have disjoint ownership and may overlap when dependencies permit, but `.codex/config.toml` caps spawned workers at **four**. Schedule at most four eligible lanes at once, with one worker per lane; workers cannot delegate. Same-lane cards form a serial chain, and a successor starts only after its predecessor is done on main and its worktree lease is released. Cross-lane dependencies in the graph can temporarily hold a lane. Review/blocked work still occupies the lane.

| Lane | Cards | Main owned areas | Can overlap with |
|---|---:|---|---|
| contracts | 5 | Schemas, wire codecs, config loading, shared fixtures, dependencies/CI, composition | All other post-gate lanes, subject to dependencies |
| network | 9 | Firmware network; host transport/registry; network tests/tooling | All other post-gate lanes, subject to dependencies |
| control | 11 | Motor/safety/sensors; host control/API; dashboard/web/teleop; bench clients | All other post-gate lanes, subject to dependencies |
| mapping | 12 | Firmware/host estimation; host maps/storage; mapping tests | All other post-gate lanes, subject to dependencies |
| navigation | 6 | Firmware path tracker; host planning/coordinator; navigation tests | All other post-gate lanes, subject to dependencies |
| camera | 5 | Firmware camera; host camera worker/viewer; camera tests/tooling | All other post-gate lanes, subject to dependencies |
| validation | 3 | Simulator; system tests; qualification tooling/procedures | All other post-gate lanes, subject to dependencies |

Scheduling priority: network resilienceT06–T09, cameraT19–T20 and control/teleopT18, with contracts and mapping/navigation only as necessary prerequisites before their remaining work. No new scaffolding/prerequisite card splits; minimum complete acceptance and optional follow-ups in QUESTIONS.md.

Typical release waves (eligibility follows the exact graph, not the headings):

1. Gate landed: contracts T03b, network T06a, and camera T19a can start together.
2. Config loader landed: mapping T12a and navigation T16a become eligible. Config transaction permits control T04b.
3. Version negotiation landed: network liveness/reconnect, control authority, mapping time domains, and validation fault-harness work can advance independently.
4. Robot-local map T13a permits local safety T11c; local safety precedes teleop clients. Mapping continues with storage, registration, graph correction, and query workers.
5. Map-query T15c and local-safety T11c unlock obstacle-aware planning/tracking and coordination.
6. Final system validation T21f joins all lanes; T21g provides the human qualification procedure. Hardware results remain pending.

## Shared files: one owner

After T02g, the **contracts lane** is the only code owner of protocol definitions on both sides (`include/protocol/**`, `include/fleet_wire.h`, `host/rrv2/protocol/**`, `host/fleet_protocol.py`), `contracts/**`, `host/rrv2/config/**`, common `host/tests/fixtures/**`, `host/tests/foundation/**`, `host/tests/test_fleet.py`, and native wire fixtures. It also owns packaging/build declarations and app composition. Actual task permission is always the narrower Owns list; the lane reservation is not blanket permission to edit every shared file. Exact temporary exception: T21b owns transport/server.py only for the immutable negotiated-identity query after T06b is done; its new explicit dependency and T07a’s existing T21b dependency serialize this with every network editor. T21d has a second exact transport/server.py exception solely for assigned-sequence receipts; T07b explicitly depends on it, while firmware-only T07a remains concurrent. T21d M1 additionally owns only the exact post-activation estimator assertions in host/tests/control/test_config_activation.py; T04b→T21d→T05a serializes that exception, and both T05a/T12b are quiescent during maintenance.

The **integrator** alone owns AGENTS.md, ROADMAP.md, canonical DECISIONS.md, INTEGRATION.md, `scripts/agent/**`, and `.codex/**`. All task-local decision files and handoff cards are distinct. They are exempt from lane directory summaries because each belongs to exactly one task, not because they are shared.

All unassigned paths are read-only. In particular, board headers/private credentials, unrelated legacy USB analysis tools, old compatibility entry points not granted in a card, and other lanes' parent packages are not free-for-all paths. Future board/shim changes require an explicit contracts follow-up card. New cards must update the graph/status/coverage table and pass overlap validation before assignment.

Reserved post-gate directories and files:

- **contracts:** `contracts/**`, `include/protocol/**`, `include/fleet_wire.h`, `host/rrv2/protocol/**`, `host/fleet_protocol.py`, `host/rrv2/config/**`, `configs/hardware/**`, `configs/robots/examples/**`, `configs/experiments/examples/**`, `host/tests/contracts/**`, `host/tests/fixtures/**`, `host/tests/foundation/**`, `host/tests/test_fleet.py`, `host/tests/fleet_wire_test.cpp`, `docs/FLEET_PROTOCOL.md`, `pyproject.toml`, `uv.lock`, `host/requirements.txt`, `host/requirements-fleet.txt`, `platformio.ini`, `.github/workflows/**`, `host/rrv2/runtime/**`, `src/app/**`, `src/main.cpp`, `host/rrv2/__init__.py`.
- **network:** `src/network/**`, `include/network/**`, `host/rrv2/transport/**`, `host/rrv2/registry/**`, `host/tests/network/**`, `docs/network/**`, `scripts/radio/**`.
- **control:** `src/control/**`, `include/control/**`, `src/sensors/**`, `include/sensors/**`, `host/rrv2/control/**`, `host/rrv2/api/**`, `host/rrv2/clients/teleop/**`, `host/rrv2/clients/dashboard/**`, `host/rrv2/clients/web/**`, `host/bench/**`, `host/tests/control/**`, `docs/control/**`.
- **mapping:** `src/estimation/**`, `include/estimation/**`, `host/rrv2/estimation/**`, `host/rrv2/mapping/**`, `host/rrv2/storage/**`, `host/tests/mapping/**`, `docs/mapping/**`.
- **navigation:** `src/navigation/**`, `include/navigation/**`, `host/rrv2/navigation/**`, `host/tests/navigation/**`, `docs/navigation/**`.
- **camera:** `src/camera/**`, `include/camera/**`, `host/rrv2/camera/**`, `host/rrv2/clients/camera/**`, `host/tests/camera/**`, `docs/camera/**`, `scripts/camera/**`.
- **validation:** `host/rrv2/simulation/**`, `host/tests/system/**`, `scripts/validation/**`, `docs/validation/system/**`.

## Complete dependency graph

Every arrow is a required completed merge on main. Within-lane serial order is also enforced by the launcher. Phase 0 is explicitly chained; later cards inherit its gate transitively.

```mermaid
flowchart TD
  subgraph foundation["foundation"]
    T01a["T01a: Baseline inventory and source index"]
    T02a["T02a: Extract firmware motor and encoder control"]
    T02b["T02b: Extract firmware sensor services"]
    T02c["T02c: Extract firmware transport camera and USB adapters"]
    T02d["T02d: Extract host transport and robot registry"]
    T02e["T02e: Extract host control navigation and configuration models"]
    T02f["T02f: Extract host mapping recording and clients"]
    T03a["T03a: Define configuration schema and layering contract"]
    T21a["T21a: Define fleet version capabilities and service contracts"]
    T02h["T02h: Add firmware lifecycle extension hooks"]
    T02i["T02i: Bind host configuration and service lifecycles"]
    T02j["T02j: Define bounded protocol feature vocabulary"]
    T02k["T02k: Bind host session policy adapters"]
    T02l["T02l: Define native policy and owned action storage"]
    T02m["T02m: Bind firmware network and feature policy callers"]
    T02g["T02g: Seal Phase 0 boundaries and verify compatibility"]
  end
  subgraph contracts["contracts"]
    T03b["T03b: Implement layered config loading and migrations"]
    T04a["T04a: Implement configuration transaction codec"]
    T21b["T21b: Implement negotiated protocol compatibility"]
    T21c["T21c: Make packaging builds and CI reproducible"]
    T21d["T21d: Maintain shared fixtures and migration assertions"]
  end
  subgraph network["network"]
    T06a["T06a: Add firmware link diagnostic events"]
    T06b["T06b: Add host link and scheduler diagnostics"]
    T07a["T07a: Separate firmware transport and command deadlines"]
    T07b["T07b: Separate host liveness freshness and writes"]
    T08a["T08a: Implement firmware reconnect state machines"]
    T08b["T08b: Replace authenticated stale host sessions safely"]
    T09a["T09a: Implement firmware message-aware outgoing queues"]
    T09b["T09b: Implement host writer and subscription backpressure"]
    T10a["T10a: Prepare radio settings and conference diagnostic tooling"]
  end
  subgraph control["control"]
    T04b["T04b: Persist and activate device configuration atomically"]
    T05a["T05a: Implement mode and command authority arbitration"]
    T05b["T05b: Separate sensor acquisition from motion lifecycle"]
    T11a["T11a: Port reactive exploration into a local controller"]
    T11b["T11b: Isolate acquisition timing from networking"]
    T11c["T11c: Add local safety and disconnected autonomy policy"]
    T18a["T18a: Expose persistent fleet client API"]
    T18b["T18b: Build standalone dropdown and arrow-key teleop"]
    T18c["T18c: Convert dashboard and web UI into service clients"]
    T18d["T18d: Convert read-only bench tools to subscribers"]
    T18e["T18e: Convert motion and calibration bench clients"]
  end
  subgraph mapping["mapping"]
    T12a["T12a: Use calibrated sensor geometry in mapping"]
    T12b["T12b: Implement time domains odometry gaps and frames"]
    T13a["T13a: Build bounded robot-local obstacle representation"]
    T13b["T13b: Create per-robot submaps and outage buffers"]
    T14a["T14a: Merge submaps with known starting transforms"]
    T14b["T14b: Score and reject ambiguous submap registration"]
    T14c["T14c: Evaluate pose-graph backend and freeze adapter"]
    T14d["T14d: Integrate pose-graph optimization backend"]
    T14e["T14e: Rebuild fused tiles after graph corrections"]
    T15a["T15a: Move recording to bounded durable storage worker"]
    T15b["T15b: Add map checkpoints and deterministic replay"]
    T15c["T15c: Expose numeric map queries and cached display tiles"]
  end
  subgraph navigation["navigation"]
    T16a["T16a: Define goal critical-zone and readiness policy"]
    T16b["T16b: Plan paths over footprint-inflated occupancy"]
    T16c["T16c: Track bounded paths through local safety interface"]
    T17a["T17a: Implement centralized shared-space reservations"]
    T17b["T17b: Add assignment right-of-way and deadlock recovery"]
    T17c["T17c: Validate replaceable coordinator and partition policy"]
  end
  subgraph camera["camera"]
    T19a["T19a: Implement recoverable camera lifecycle"]
    T19b["T19b: Protect camera buffer ownership during shutdown"]
    T20a["T20a: Provide adaptive independent JPEG capture delivery"]
    T20b["T20b: Add host latest-frame fanout and viewer recovery"]
    T20c["T20c: Prepare camera thermal and recovery qualification"]
  end
  subgraph validation["validation"]
    T21e["T21e: Build reusable network fault simulator"]
    T21f["T21f: Add integrated recovery and scale scenarios"]
    T21g["T21g: Prepare staged physical fleet qualification"]
  end
  T01a --> T02a
  T02a --> T02b
  T02b --> T02c
  T02c --> T02d
  T02d --> T02e
  T02e --> T02f
  T02f --> T03a
  T03a --> T21a
  T21a --> T02h
  T02h --> T02i
  T02i --> T02j
  T02j --> T02k
  T02k --> T02l
  T02l --> T02m
  T02m --> T02g
  T02g --> T03b
  T03b --> T04a
  T04a --> T21b
  T06b --> T21b
  T21b --> T21c
  T04b --> T21d
  T21c --> T21d
  T12a --> T21d
  T07a --> T21d
  T02g --> T06a
  T06a --> T06b
  T06b --> T07a
  T21b --> T07a
  T05a --> T07b
  T07a --> T07b
  T21d --> T07b
  T07b --> T08a
  T08a --> T08b
  T08b --> T09a
  T09a --> T09b
  T09b --> T10a
  T02g --> T04b
  T04a --> T04b
  T03b --> T04b
  T04b --> T05a
  T21b --> T05a
  T21d --> T05a
  T05a --> T05b
  T07b --> T05b
  T05a --> T12b
  T12b --> T07b
  T05b --> T11a
  T11a --> T11b
  T11b --> T11c
  T13a --> T11c
  T11c --> T18a
  T18a --> T18b
  T18b --> T18c
  T18c --> T18d
  T18d --> T18e
  T02g --> T12a
  T03b --> T12a
  T12a --> T12b
  T21b --> T12b
  T21d --> T12b
  T12b --> T13a
  T11b --> T13a
  T13a --> T13b
  T15b --> T14a
  T14a --> T14b
  T14b --> T14c
  T14c --> T14d
  T14d --> T14e
  T13b --> T15a
  T15a --> T15b
  T14e --> T15c
  T02g --> T16a
  T03b --> T16a
  T16a --> T16b
  T15c --> T16b
  T16b --> T16c
  T11c --> T16c
  T16c --> T17a
  T21b --> T17a
  T17a --> T17b
  T17b --> T17c
  T02g --> T19a
  T19a --> T19b
  T19b --> T20a
  T20a --> T20b
  T20b --> T20c
  T02g --> T21e
  T21b --> T21e
  T21e --> T21f
  T10a --> T21f
  T18e --> T21f
  T15c --> T21f
  T17c --> T21f
  T20c --> T21f
  T21d --> T21f
  T21f --> T21g
```

## Task status

Statuses are the integrator ledger on main. Branch names below are planned, not existing branches. While an author is active, the integrator updates only this table; the main card stays todo/ready while its branch-local copy carries progress. The integrator updates the card after merging with the author quiescent, never concurrently. Dependency completion requires a done card on main.

| Task ID | Lane | Status | Branch | Depends on |
|---|---|---|---|---|
| T01a | foundation | done | `task/T01a` | none |
| T02a | foundation | done | `task/T02a` | T01a |
| T02b | foundation | done | `task/T02b` | T02a |
| T02c | foundation | done | `task/T02c` | T02b |
| T02d | foundation | done | `task/T02d` | T02c |
| T02e | foundation | done | `task/T02e` | T02d |
| T02f | foundation | done | `task/T02f` | T02e |
| T03a | foundation | done | `task/T03a` | T02f |
| T21a | foundation | done | `task/T21a` | T03a |
| T02h | foundation | done | `task/T02h` | T21a |
| T02i | foundation | done | `task/T02i` | T02h |
| T02j | foundation | done | `task/T02j` | T02i |
| T02k | foundation | done | `task/T02k` | T02j |
| T02l | foundation | done | `task/T02l` | T02k |
| T02m | foundation | done | `task/T02m` | T02l |
| T02g | foundation | done | `task/T02g` | T02m |
| T03b | contracts | done | `task/T03b` | T02g |
| T04a | contracts | done | `task/T04a` | T03b |
| T21b | contracts | done | `task/T21b` | T04a, T06b |
| T21c | contracts | done | `task/T21c` | T21b |
| T21d | contracts | done | `task/T21d` | T21c, T04b, T12a, T07a |
| T06a | network | done | `task/T06a` | T02g |
| T06b | network | done | `task/T06b` | T06a |
| T07a | network | done | `task/T07a` | T06b, T21b |
| T07b | network | done | `task/T07b` | T07a, T21d, T05a, T12b |
| T08a | network | done | `task/T08a` | T07b |
| T08b | network | done | `task/T08b` | T08a |
| T09a | network | done | `task/T09a` | T08b |
| T09b | network | done | `task/T09b` | T09a |
| T10a | network | done | `task/T10a` | T09b |
| T04b | control | done | `task/T04b` | T02g, T04a, T03b |
| T05a | control | done | `task/T05a` | T04b, T21b, T21d |
| T05b | control | done | `task/T05b` | T05a, T07b |
| T11a | control | done | `task/T11a` | T05b |
| T11b | control | done | `task/T11b` | T11a |
| T11c | control | done | `task/T11c` | T11b, T13a |
| T18a | control | done | `task/T18a` | T11c |
| T18b | control | done | `task/T18b` | T18a |
| T18c | control | deferred | `task/T18c` | T18b |
| T18d | control | deferred | `task/T18d` | T18c |
| T18e | control | deferred | `task/T18e` | T18d |
| T12a | mapping | done | `task/T12a` | T02g, T03b |
| T12b | mapping | done | `task/T12b` | T12a, T21b, T21d, T05a |
| T13a | mapping | done | `task/T13a` | T12b, T11b |
| T13b | mapping | deferred | `task/T13b` | T13a |
| T14a | mapping | deferred | `task/T14a` | T15b |
| T14b | mapping | deferred | `task/T14b` | T14a |
| T14c | mapping | deferred | `task/T14c` | T14b |
| T14d | mapping | deferred | `task/T14d` | T14c |
| T14e | mapping | deferred | `task/T14e` | T14d |
| T15a | mapping | deferred | `task/T15a` | T13b |
| T15b | mapping | deferred | `task/T15b` | T15a |
| T15c | mapping | deferred | `task/T15c` | T14e |
| T16a | navigation | done | `task/T16a` | T02g, T03b |
| T16b | navigation | deferred | `task/T16b` | T16a, T15c |
| T16c | navigation | deferred | `task/T16c` | T16b, T11c |
| T17a | navigation | deferred | `task/T17a` | T16c, T21b |
| T17b | navigation | deferred | `task/T17b` | T17a |
| T17c | navigation | deferred | `task/T17c` | T17b |
| T19a | camera | done | `task/T19a` | T02g |
| T19b | camera | done | `task/T19b` | T19a |
| T20a | camera | done | `task/T20a` | T19b |
| T20b | camera | done | `task/T20b` | T20a |
| T20c | camera | done | `task/T20c` | T20b |
| T21e | validation | done | `task/T21e` | T02g, T21b |
| T21f | validation | deferred | `task/T21f` | T21e, T10a, T18e, T15c, T17c, T20c, T21d |
| T21g | validation | deferred | `task/T21g` | T21f |

## Original 21-task coverage and card index

| Original task | Intended scope | Subtasks |
|---|---|---|
| 1 | Baseline and deployment inventory | [T01a](tasks/T01a-baseline-inventory-and-source-index.md) |
| 2 | Firmware/host extraction and boundaries | [T02a](tasks/T02a-extract-firmware-motor-and-encoder-control.md), [T02b](tasks/T02b-extract-firmware-sensor-services.md), [T02c](tasks/T02c-extract-firmware-transport-camera-and-usb-adapters.md), [T02d](tasks/T02d-extract-host-transport-and-robot-registry.md), [T02e](tasks/T02e-extract-host-control-navigation-and-configuration-models.md), [T02f](tasks/T02f-extract-host-mapping-recording-and-clients.md), [T02g](tasks/T02g-seal-phase-0-boundaries-and-verify-compatibility.md), [T02h](tasks/T02h-add-firmware-lifecycle-extension-hooks.md), [T02i](tasks/T02i-bind-host-configuration-and-service-lifecycles.md), [T02j](tasks/T02j-bind-protocol-session-policy-adapters.md), [T02k](tasks/T02k-bind-host-session-policy-adapters.md), [T02l](tasks/T02l-bind-firmware-session-policy-adapters.md), [T02m](tasks/T02m-bind-firmware-network-and-feature-policy-callers.md) |
| 3 | Layered versioned robot configuration | [T03a](tasks/T03a-define-configuration-schema-and-layering-contract.md), [T03b](tasks/T03b-implement-layered-config-loading-and-migrations.md) |
| 4 | Runtime configuration exchange and persistence | [T04a](tasks/T04a-implement-configuration-transaction-codec.md), [T04b](tasks/T04b-persist-and-activate-device-configuration-atomically.md) |
| 5 | Ownership and sensor policies | [T05a](tasks/T05a-implement-mode-and-command-authority-arbitration.md), [T05b](tasks/T05b-separate-sensor-acquisition-from-motion-lifecycle.md) |
| 6 | Diagnostics | [T06a](tasks/T06a-add-firmware-link-diagnostic-events.md), [T06b](tasks/T06b-add-host-link-and-scheduler-diagnostics.md) |
| 7 | Transport liveness versus motion freshness | [T07a](tasks/T07a-separate-firmware-transport-and-command-deadlines.md), [T07b](tasks/T07b-separate-host-liveness-freshness-and-writes.md) |
| 8 | Session and reconnect lifecycle | [T08a](tasks/T08a-implement-firmware-reconnect-state-machines.md), [T08b](tasks/T08b-replace-authenticated-stale-host-sessions-safely.md) |
| 9 | Message-aware backpressure | [T09a](tasks/T09a-implement-firmware-message-aware-outgoing-queues.md), [T09b](tasks/T09b-implement-host-writer-and-subscription-backpressure.md) |
| 10 | Radio/deployment experiments | [T10a](tasks/T10a-prepare-radio-settings-and-conference-diagnostic-tooling.md) |
| 11 | Robot-local exploration and safety | [T11a](tasks/T11a-port-reactive-exploration-into-a-local-controller.md), [T11b](tasks/T11b-isolate-acquisition-timing-from-networking.md), [T11c](tasks/T11c-add-local-safety-and-disconnected-autonomy-policy.md) |
| 12 | Mapping geometry, time, and frames | [T12a](tasks/T12a-use-calibrated-sensor-geometry-in-mapping.md), [T12b](tasks/T12b-implement-time-domains-odometry-gaps-and-frames.md) |
| 13 | Local maps, submaps, outage buffering | [T13a](tasks/T13a-build-bounded-robot-local-obstacle-representation.md), [T13b](tasks/T13b-create-per-robot-submaps-and-outage-buffers.md) |
| 14 | Multi-robot map merging and pose graph | [T14a](tasks/T14a-merge-submaps-with-known-starting-transforms.md), [T14b](tasks/T14b-score-and-reject-ambiguous-submap-registration.md), [T14c](tasks/T14c-evaluate-pose-graph-backend-and-freeze-adapter.md), [T14d](tasks/T14d-integrate-pose-graph-optimization-backend.md), [T14e](tasks/T14e-rebuild-fused-tiles-after-graph-corrections.md) |
| 15 | Durable storage, replay, map APIs | [T15a](tasks/T15a-move-recording-to-bounded-durable-storage-worker.md), [T15b](tasks/T15b-add-map-checkpoints-and-deterministic-replay.md), [T15c](tasks/T15c-expose-numeric-map-queries-and-cached-display-tiles.md) |
| 16 | Obstacle-aware waypoints | [T16a](tasks/T16a-define-goal-critical-zone-and-readiness-policy.md), [T16b](tasks/T16b-plan-paths-over-footprint-inflated-occupancy.md), [T16c](tasks/T16c-track-bounded-paths-through-local-safety-interface.md) |
| 17 | Fleet coordination and replaceable interface | [T17a](tasks/T17a-implement-centralized-shared-space-reservations.md), [T17b](tasks/T17b-add-assignment-right-of-way-and-deadlock-recovery.md), [T17c](tasks/T17c-validate-replaceable-coordinator-and-partition-policy.md) |
| 18 | Standalone manual control and service clients | [T18a](tasks/T18a-expose-persistent-fleet-client-api.md), [T18b](tasks/T18b-build-standalone-dropdown-and-arrow-key-teleop.md), [T18c](tasks/T18c-convert-dashboard-and-web-ui-into-service-clients.md), [T18d](tasks/T18d-convert-read-only-bench-tools-to-subscribers.md), [T18e](tasks/T18e-convert-motion-and-calibration-bench-clients.md) |
| 19 | Camera lifecycle and buffer recovery | [T19a](tasks/T19a-implement-recoverable-camera-lifecycle.md), [T19b](tasks/T19b-protect-camera-buffer-ownership-during-shutdown.md) |
| 20 | Low-rate camera delivery and thermal qualification | [T20a](tasks/T20a-provide-adaptive-independent-jpeg-capture-delivery.md), [T20b](tasks/T20b-add-host-latest-frame-fanout-and-viewer-recovery.md), [T20c](tasks/T20c-prepare-camera-thermal-and-recovery-qualification.md) |
| 21 | Protocol compatibility, packaging, CI, fault/system validation | [T21a](tasks/T21a-define-fleet-version-capabilities-and-service-contracts.md), [T21b](tasks/T21b-implement-negotiated-protocol-compatibility.md), [T21c](tasks/T21c-make-packaging-builds-and-ci-reproducible.md), [T21d](tasks/T21d-maintain-shared-fixtures-and-migration-assertions.md), [T21e](tasks/T21e-build-reusable-network-fault-simulator.md), [T21f](tasks/T21f-add-integrated-recovery-and-scale-scenarios.md), [T21g](tasks/T21g-prepare-staged-physical-fleet-qualification.md) |

## Overlap proof

Generated from all Owns patterns (including future paths) using `python3 scripts/agent/validate-plan.py`. Exact paths and directory/** prefixes are checked symbolically, so this is not limited to files that currently exist. A pair is potentially concurrent only if it crosses post-gate lanes and neither task transitively depends on the other. Same-lane/Phase 0 work is always serial.

| Lane pair | Potentially concurrent card pairs | Shared owned paths |
|---|---:|---:|
| camera / contracts | 25 | 0 |
| camera / control | 55 | 0 |
| camera / mapping | 60 | 0 |
| camera / navigation | 30 | 0 |
| camera / network | 45 | 0 |
| camera / validation | 5 | 0 |
| contracts / control | 2 | 0 |
| contracts / mapping | 3 | 0 |
| contracts / navigation | 4 | 0 |
| contracts / network | 5 | 0 |
| contracts / validation | 2 | 0 |
| control / mapping | 55 | 0 |
| control / navigation | 37 | 0 |
| control / network | 48 | 0 |
| control / validation | 11 | 0 |
| mapping / navigation | 12 | 0 |
| mapping / network | 53 | 0 |
| mapping / validation | 12 | 0 |
| navigation / network | 34 | 0 |
| navigation / validation | 6 | 0 |
| network / validation | 7 | 0 |

Phase 0 intentionally shares extraction paths but has **zero concurrently runnable pairs**. After Phase 0, shared schemas/codecs/fixtures are reserved to contracts and global coordination documents to the integrator. Therefore there are no unresolved concurrent file-ownership conflicts.

## Session sizing and open decisions

Cards are bounded by code surface and a coherent verifiable mechanism, not calendar estimates. Approximate split triggers are 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves/fixtures. Main.cpp is divided into three extraction cards; fleet_server.py into three. Map registration, backend evaluation, solver integration, and tile rebuilding are separate cards. Client conversion is split into teleop, dashboard/web, four read-only tools, and four motion tools.

T14c is an explicit research decision before T14d; a new solver dependency requires a contracts follow-up before implementation. Actual memory budgets, stopping distances, sensor mounting corrections, RF settings, and thermal limits remain unmeasured. Human-in-loop cards deliver instrumentation/procedures only. If a card exceeds its surface estimate, implement minimum complete acceptance and continue the same card across sessions as needed; send optional follow-ups to QUESTIONS.md. The latest user instruction prohibits further scaffolding/prerequisite splits. No card currently authorizes a full new SLAM solver or decentralized consensus implementation.

## Gate audit amendment — 2026-09-30

T21a identified missing concrete owner interfaces: camera startup, resolved config propagation, awaitable recorder shutdown, optional service lifecycle, and negotiation policy dispatch. These are split into serial foundation T02h/T02i/T02j before T02g instead of expanding the final seal into an unbounded refactor. All preserve legacy behavior. Foundation now has 13 cards; post-gate counts and all 21 zero-overlap lane pairs remain unchanged. No additional lane may start early.

## Protocol adapter sizing amendment — 2026-09-30

REQ-T02j-1/2 identified missing shared values and a concrete 900–1400-line implementation spanning two independent executors. Narrow T02j to bounded vocabulary, then T02k host wiring and T02l native wiring before T02g. Foundation now has15 cards; total66. Cumulative acceptance is unchanged; no post-gate lane starts early. Shared types remain contracts-owned after the gate. All21 post-gate overlap pairs remain zero, with unchanged counts.

## Native ownership/executor sizing amendment — 2026-09-30

REQ-T02l-1 separates independently testable header policy/deep-owned buffers (T02l) from real firmware network/application binding (T02m), then T02g. All cumulative native criteria remain required. Foundation now has16 cards; total67, with unchanged post-gate counts and all21 zero-overlap lane pairs. The explicit bounded native PolicyConfig projection carries protocol input only, never full configuration readiness or physical validation by inference.

### T02g downstream context-path audit

The integrator updated 13 historical Reads entries in 12 inactive cards (T06a, T11a, T11b, T12a, T12b, T14b, T15a, T15b, T16a, T19a, T19b, T20a) to concrete extracted modules. Baseline findings remain anchored at c40581c and SOURCE-MAP retains provenance. Owns, dependencies, acceptance and all zero-overlap lane pairs are unchanged. T02g records the detailed audit and resolution commit in PHASE0-REPORT.

### T02g final boundary resolutions

REQ-T02g-2 permits one bounded, inert numeric map-query adapter within the serial gate (estimated250–350 production lines), including exact shared value/API/mapping-factory paths and two-runtime/reset-fence proofs. Actual map queries remain T15c behavior. REQ-T02g-3 makes T11b sensor snapshot publication an explicit prerequisite of T13a; local mapping cannot race its sensor interface provider. Counts remain67 cards/16 foundation and all21 concurrent lane pairs have zero ownership overlap.

## Supplemental maintenance assignments

Initial done rows preserve independently accepted dependency baselines. These supplemental assignments use the existing owner/card/branch, never new prerequisite cards. Consumers with unresolved requests remain blocked until the supplemental merge SHA is recorded.

| Existing card | Maintenance | Status | Request / exclusion |
|---|---|---|---|
| T21d | M1 | in-progress | Accepted mergeef55489b4c1b3e677031f4752ea5b5318df9b4ff; REQ-T07b-1/-2, REQ-T05a-3 and REQ-T12b-2 provider resolved. Initial proofs archived. T07b still waits T05a; T05a/T12b resume after rebase. |

| Supplemental task | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M2 | in-progress | Accepted merge244f8fb31bce00596f2bbeba49317b8f993035f0; REQ-T05a-4 resolved, exact fixture only. T05a can rebase/resume; T07b waits T05a. |


### Congestion and acquisition provider amendments

T07b and T05b are explicitly blocked/quiescent request-only branches. Existing T21d M3 supplies shared adapters/fixtures; existing T12b M1 implements sticky legacy gap recovery with exact temporary control quality paths. T05a→T12b→T07b→T05b serializes all exceptions. T07b additionally owns the exact native current-session query needed by acquisition; no new card or wire/schema field.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M3 | in-progress | REQ-T07b-4/-5 composition and REQ-T05b-1/-2 shared providers; both requesters quiescent. |
| T12b | M1 | done | REQ-T07b-5 real legacy estimator/control quality after M3; original dependency baseline retained. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M4 | in-progress | Exact REQ-T07b-6 deadline/serialized receipt assertions only; T07b blocked and quiescent until accepted provider. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M5 | in-progress | Exact REQ-T07b-7 HELLO/legacy ACK fixture migration; T07b and T05b quiescent pending accepted provider. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M6 | in-progress | Exact REQ-T08a-1 additive public SDK disconnect fake; T08a quiescent, T05b concurrent in disjoint owned files. |

Exact serialized exception: T05b may migrate only the two requested pending-reset branches and strict declaration expectation tests in mapping/test_time_frames.py (REQ-T05b-3). T12b→T07b→T05b prevents concurrent ownership; no other mapping work is granted.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M7 | in-progress | Exact REQ-T08b-1 recovery hooks/retained-generation query/shared reconnect fixture; T08b quiescent, T11b concurrent in disjoint sensor paths. |
| T21d | M8 | in-progress | Exact REQ-T11b-1/-2 snapshot/USB/app/shared fixtures plus REQ-T08b-2 absent-map repair; both requesters quiescent. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M9 | in-progress | Exact REQ-T11b-4 existing IMU SDK hold/intLevel fake and signature/call tests; T11b quiescent, T08b disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M10 | in-progress | Exact REQ-T11b-5 side-effect-free LED duty accessor and fixtures; T11b quiescent, T09a disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M11 | in-progress | Exact REQ-T09a-1 priority-aware completion fixture and strict selector regressions; T09a quiescent, T11b disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M12 | in-progress | Exact REQ-T09a-2 heartbeat window fixture and strict provider tests; T09a quiescent, T13a disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T11b | M1 | done | Exact REQ-T13a-1 configured control/sensor projection/application; T13a quiescent, contracts M12/network disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M13 | in-progress | Exact REQ-T13a-2/REQ-T11b-6 native docs and shared fixture support; both requesters quiescent, network disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M14 | in-progress | Exact REQ-T09b-1/-2 runtime and mapping boundary provider; T09b/T13a quiescent, native T11b M1 disjoint. |

M14 exact temporary mapping state/live_map/new deferred test ownership follows T12a; added T12a→T21d edge serializes historical broad mapping ownership. T12b and all later mapping cards already depend on T21d. T09b requests do not grant network permission to edit mapping/runtime. Actual assigned scope remains M14's thirteen exact paths including the approved ownership characterization and two-fake keyword migration; historical broader Owns is not a parallel-write grant.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M15 | in-progress | Exact REQ-T09b-3 four absent-port test setups; T09b requester quiescent at amendment, later owned work disjoint. Native T13a disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M16 | in-progress | Exact REQ-T13a-3 committed revision query; temporary control/service.h+service.cpp exception after acceptedT11bM1, controllanefree/T13aquiescent, T09bdisjoint. |

M16 changes only its six original assigned paths plus the exact sensor TryGuard/four-lock definitions in src/sensors/service.cpp; historical broad Owns is not permission. Existing T04b→T21d→latercontrol dependency ancestry plus explicit supplemental owner reservation prevents overlapping nativecontrol work. No schema/wire/newcard.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M17 | in-progress | Exact REQ-T10a-1 active radio projection/shared SDK fixture; T10a native requester quiescent, T13a estimation disjoint, native control lane reserved. |

M17 changes only its twelve exact provider paths, including the approved context size assertion160→168. T10a separately owns five network fixture header-emission additions under REQ2, after provider acceptance. No reverse dependency or new card; original T21d done baseline remains accepted.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M18 | in-progress | Q017 exact app/USB/local tick and transport-retirement provider; T10a quiescent, control lane reserved, T13b request-only. |

M18 has ten exact provider paths plus own notes. T07a→T21d serializes the temporary native network exception with historical T07a; all later network cards already descend T21d. M17 is accepted. Only M18's exact current paths are granted; no historical control/mapping scope or replay provider implementation. T11c remains blocked on this caller/retirement request until resolution, and T10a is held until network source is released. No new card.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M19 | in-progress | Q018 bounded persistent-client discovery/diagnostic reads; exact ten host/docs/test/fixture provider paths after two narrow characterization amendments, disjoint from active T10a native network and T11c control. |

M19 grants no historical native/control/mapping scope. T18a waits T11c and accepted M19 provider; T13b replay waits native source release. No new card or concurrent path intersection.

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M20 | in-progress | Exact REQ-T11c-2/-3 eight SDK/positive-evidence fixtures; T11c quiescent, corrected native T10a gate disjoint. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M21 | in-progress | Minimal headless v2 teleop launcher/provider tests/docs only; disjoint from T11c. No replay/mapping scope. |

| Existing card | Maintenance | Status | Scope / serialization |
|---|---|---|---|
| T21d | M22 | in-progress | REQ-T11c-4/-5 exact grid traversal/fixture correction necessary for teleop; T13a done, T13b paused, T11c source disjoint. No new mapping card or replay scope. |

## Supplemental M23

| Task | Amendment | Status | Effective scope / concurrency |
|---|---|---|---|
| T21d | M23 | in-progress | Exact sensor-demand source-list fixture and existing contracts provider test; T11c quiescent, T05b/T11b done, no production or new card. |
