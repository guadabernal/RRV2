# Architecture

Firmware composition is in `src/app/runtime.cpp`; the host composition root is
`host/rrv2/runtime/server.py`. Subsystems communicate through typed values and
narrow callbacks. Keep socket/session lifetime separate from motion authority.

| Subsystem | Firmware | Host |
| --- | --- | --- |
| Network/recovery | `src/network/` | `rrv2/transport/`, `rrv2/registry/` |
| Protocol | `src/protocol/`, `include/protocol/` | `rrv2/protocol/` |
| Configuration/authority/safety | `src/control/` | `rrv2/config/`, `rrv2/control/` |
| Acquisition | `src/sensors/` | decoded observations enter runtime |
| Estimation/local map | `src/estimation/` | `rrv2/estimation/`, `rrv2/mapping/` |
| Camera | `src/camera/` | `rrv2/camera/` |
| Persistent client API | — | `rrv2/api/`, `rrv2/clients/` |
| Capture recording | — | `rrv2/storage/recorder.py` |

The host paths in the table are relative to `host/`. Legacy `host/fleet_*.py`
modules remain compatibility imports/entry points, not duplicate implementations.

## Invariants

- JSON resolves hardware → robot → experiment. Validated canonical bytes and
  SHA-256 identify a revision. Admission or an ACK is not durable activation.
- Boot/session/reset/configuration identities fence delayed work. Acquisition
  time is never replaced with receive time to make old data appear fresh.
- Wi-Fi and TCP recover independently with bounded jittered retries. Transport
  liveness (seconds) is separate from motion freshness (milliseconds).
- Control retains reserved queue capacity; partial frames cannot be replaced.
  Optional streams may coalesce/drop with explicit counters and bounded memory.
- Authority and local safety must both permit motion. Reconnect, configuration,
  or UI focus returning cannot silently resume it. Keep STOP paths available.
- Camera uses independent JPEG requests and a latest-frame fanout. Slow viewers
  cannot impose an unbounded frame queue on capture.

Protocol details live in [fleet-v2](../contracts/protocol/fleet-v2.md),
[configuration transactions](../contracts/protocol/config-transaction.md) and
[shared values](../contracts/interfaces/types.md). Operator-facing current behavior
is in [the API reference](control/persistent-client-api.md) and [local safety](control/local-safety.md).

## Boundaries still incomplete

The local grid and existing live map are implemented. Persistent merged maps,
SQLite/chunk storage, outage replay and fleet collision coordination are not.
Navigation has validated goals/readiness primitives, but no production acquisition-age
provider or obstacle-aware route search. Map-query defaults are unsupported.
Do not infer capabilities from an interface or placeholder module existing.

The intended transform hierarchy is world → map/<robot> → odom/<robot>/<epoch>
→ base/<robot> → sensor/<robot>/<id>. Keep continuous local odometry separate
from corrections to the shared map. TCP remains the initial transport; UDP needs
measured justification. A future coordinator should be replaceable behind an interface.
