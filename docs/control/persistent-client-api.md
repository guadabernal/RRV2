# Persistent fleet API v1

The headless fleet process owns robot connections, recording, and domain services.
Independent Python clients connect to its authenticated loopback endpoint. Closing
a client leaves that process and other clients running. No GUI or second robot
connection is required. This is software behavior, not physical qualification.

Registered historical workspaces support authenticated occupancy, cost, and PNG
queries. See [shared maps](../mapping/shared-maps.md) for registration, immutable
revisions, bounded replies, and the separation from navigation readiness.

## Start the host

Provision the API credential separately from the fleet token. Use a fresh random
32–256 character ASCII secret, retain it in an operator-controlled secret store,
and supply the same value to host and clients. Do not put it in a fleet profile,
capture, source file, command argument, or diagnostic report. For an interactive
Bash session, hidden input avoids printing or putting it in shell history:

```sh
read -r -s -p 'Client API credential: ' RRV2_CLIENT_TOKEN
printf '\n'
export RRV2_CLIENT_TOKEN
export RRV2_CLIENT_API=1
export RRV2_CLIENT_PORT=8765
host/.venv/bin/rrv2-fleet --headless --protocol require-v2 \
  --config /operator/fleet-manifest.json --capture-dir /operator/captures
```

The API binds **127.0.0.1 only**; this implementation has no public-network/TLS
mode. Default `RRV2_CLIENT_API=0` creates no endpoint or subscription. Enabling it
without a valid credential fails startup. The fleet token/configuration follows
the existing host setup; neither token is a motion grant. Firmware must explicitly
support v2 and the implemented control features; default legacy firmware cannot
provide configured manual authority. Starting the host never configures or moves
a robot. `--protocol prefer-v2` is available for discovery alongside legacy robots,
but those robots cannot acquire manual authority through this API.

## Client library and teleop integration

```python
import asyncio, os
from rrv2.api.remote import connect, Endpoint
from rrv2.protocol.types import Ok, Velocity

async def inspect():
    result = await connect(Endpoint('rrv2-json', '127.0.0.1:8765'),
                           os.environ['RRV2_CLIENT_TOKEN'])
    if not isinstance(result, Ok):
        raise RuntimeError(result.code)
    client = result.value
    try:
        print(await client.list_robots())
        print(await client.diagnostic_epochs())
    finally:
        await client.close()

asyncio.run(inspect())
```

The client maintains only its API heartbeat; it **does not renew motor authority**.
`acquire(robot_id, mode='manual', lease_ms=300, takeover=False)` returns `Ok(ClientGrant)`
or `Error(Code)`. Pass that grant to `drive(robot_id, grant, Velocity(v_mps,
w_radps), lease_ms=300)`, `renew(robot_id, grant, lease_ms=300)` and
`release(robot_id, grant)`. Use the new grant returned by renewal. `stop(robot_id)`
is available to authenticated operators without a grant. Takeover explicitly
requests the existing stopped-proof transition before acquiring a new epoch.
`ClientGrant` is an immutable endpoint handle plus the complete shared `Grant`
(`.grant`); `.identity`, `.epoch`, `.owner_id`, `.expires_us`, and `.revision`
are read-only convenience properties. Drive/renew/release round-trip the handle
and complete evidence. Handles are never reused within the endpoint lifetime;
replacement/reacquisition cannot revive an old handle, even when every wire ID
and authority epoch repeats. Other clients cannot reuse a grant by copying its
epoch or owner ID. Renewal preserves the handle but replaces grant evidence.

Drive converts SI velocity using the actual active canonical wheel geometry;
no raw PWM or legacy profile fallback exists. Firmware remains the final safety
arbiter. An acknowledged command is not measured wheel velocity or proof of
physical movement. Missing calibration/configuration/sensing rejects motion.
Reverse/pivot may be rejected with present sensor coverage. A nominal 300 ms
lease can be clipped by the native checked sweep horizon (normally 100 ms, less
with aged pose); it is not a promise to keep driving for 300 ms.

A teleop client should drive/renew on a suitable cadence, such as 50 ms, only
while deliberate input is held. On key-up, focus loss, selected robot change,
failed/stale response or shutdown: stop/release the captured robot and cease
renewal. Never reacquire or resume automatically. The API heartbeat deadline is
600 ms; native motion leases remain at most350 ms and are independent. API
heartbeat/disconnect cleanup releases only that client's captured grant and its
own acquisition demand. Cleanup from an old control generation cannot target a
replacement with repeated wire identity. Delayed operations settle before the
client slot is released; disconnect does not cancel an assigned robot write.

Authority uses the original 350 ms operation deadline for ACK admission and
successful provider settlement. An available original receipt must fall between
command assignment and Authority admission. Missing receipts remain absent.
Timely recorded completion survives a delayed caller, subject to current ownership
and grant expiry. HEALTH grants and stopped proof stay provisional until send
success. Coalesced STOP callers share the first deadline. A queued safety STOP
may still send after timeout without restoring success, proof or a grant.

`demand(robot_id, ttl_ms=1000)` creates/renews that client's viewer acquisition
lease. `ttl_ms=0` releases it. Bounds are1–5000 ms; this is separate from motion.
Closing or releasing motion cannot turn off another viewer/mapping/recording
consumer. Clients must explicitly renew acquisition if desired.

## Canonical configuration provisioning

Legacy fleet profiles and checked-in examples are not active canonical
configuration proof. The examples contain unvalidated evidence. Do not change
status flags merely to pass validation. Actual wheel/encoder signs, geometry,
sensor mounting, board/pins/layout, flash/PSRAM budgets and calibration require
operator evidence. No physical calibration was performed by these software tests.
Use `python -m rrv2.config` from the project Python 3.12 environment. The CLI
exports public build facts, retains versioned sources, and sends an explicit
candidate through the persistent loopback API. It never opens a robot socket or
requests motion, authority, sensing, or reset.

Build the intended production target. Export its exact ELF, app image, and
partition binary with the pinned PlatformIO esptool package:

```sh
python -m platformio run -e rrv2_wt901
python -m rrv2.config manifest \
  --elf .pio/build/rrv2_wt901/firmware.elf \
  --image .pio/build/rrv2_wt901/firmware.bin \
  --partitions .pio/build/rrv2_wt901/partitions.bin \
  --esptool "$PLATFORMIO_CORE_DIR/packages/tool-esptoolpy/esptool.py" \
  --out data/provisioning/build.json
```

Set `PLATFORMIO_CORE_DIR` to the core used for the build. The exporter supports
the four production variants and their OTA aliases. Bringup, connection-test,
ToF-init, and camera-test images have no provisioning descriptor and are rejected.
The exporter requires the retained named symbol, checks the actual partition
digest, regenerates `firmware.bin` with esptool 4.11.0, and compares every byte.
Missing, stripped, or mismatched artifacts fail. Existing output files are never
replaced. Artifact hashes identify local files, not a deployed robot image.

The manifest records actual pins, drivers, inventory, policy budgets, partition
layout, configured flash size, compiled PSRAM support, and protocol mode.
Runtime flash size and usable PSRAM remain unavailable offline. Supply those
capacity declarations in the hardware source with the referenced hardware
evidence. Native activation still compares SDK measurements and installed
partitions. Production defaults remain protocol mode 0; offline candidate
admission does not establish v2 support or device readiness.

Prepare operator-evidenced hardware, robot, and experiment revisions with exact
references. The following paths are operator inputs, not supplied calibration:

```sh
python -m rrv2.config candidate \
  --hardware data/provisioning/hardware.json \
  --robot data/provisioning/robot.json \
  --experiment data/provisioning/experiment.json \
  --build data/provisioning/build.json --store data/provisioning
python -m rrv2.config inspect --bundle data/provisioning/candidates/BUNDLE_ID
```

`candidate` prints the actual bundle path, exact candidate SHA-256 and size,
capacity declarations, evidence statuses, and diagnostics. Exit 0 means an
admissible disk candidate. Exit 2 means a retained draft. Exit 1 means invalid
input or storage failure. A draft cannot be applied. Evidence, static build
agreement, native sensor identities, lease and gain limits, side swapping, and
the exact 4,608-byte cap determine admission. The CLI never changes evidence
labels, truncates fields, or rewrites source files.

The store retains original and canonical sources, the static manifest, exact
candidate bytes, and diagnostics. SQLite serializes immutable kind/ID/revision
claims across processes. Formatting-only changes keep the same source revision
identity but retain distinct raw-byte bundles. Changed canonical content needs a
new source revision and updated references. Bundle directories are immutable and
content-addressed. A publication crash can leave an unused source reservation or
hidden staging directory, but it cannot advertise a partial bundle. `inspect`
rechecks all hashes and resolves the retained sources again. Hashes detect
changed content; they do not authenticate evidence supplied by an operator.

After stopping the robot and receiving current authenticated zero-PWM STATE,
apply the inspected bundle to the explicit matching robot. The service owns the
current stopped-state check. Discovery alone cannot prove physical stopping.
Keep `RRV2_CLIENT_TOKEN` in the environment, separately from the fleet token.

```sh
python -m rrv2.config apply \
  --bundle data/provisioning/candidates/BUNDLE_ID \
  --robot ccac39d9b4dc --port 8765 --wait-seconds 30
python -m rrv2.config reconcile \
  --attempt data/provisioning/attempts/ATTEMPT_ID --port 8765
```

The commands print the actual bundle and attempt paths. Each apply creates a
unique append-only attempt journal before possible send. It uses one connection,
one caller key, and a default 30-second overall deadline, configurable from 1 to
55 seconds. Only a matching non-null `configuration_result` with nonzero epoch
proves completion. An admission reply, including a revision, remains pending.
The API's result means durable device RESULT, matching authenticated STATE, and
successful active publication. Successful configuration never starts motion.

After a service timeout on the open connection, apply polls status before at
most one identical same-key retry. A terminal refusal is not retried. Closure,
transport timeout, cancellation, exhausted deadline, generic service failure,
or final journal failure after possible send produces `unknown`. Exit 0 means
activated, 2 means rejected or stale, 3 means unknown, and 1 means invalid input.
Rejected or stale tickets do not prove that an earlier device state rolled back.
An interrupted journal ending in submitted or pending also has unknown outcome.

Reconcile opens a fresh connection and reads discovery only. It reports whether
the currently confirmed active revision matches the saved candidate and records
the current identity in its output. It does not modify the attempt, query the old
connection-scoped ticket, infer rollback, or retry. A deliberate later apply
creates a new attempt and caller key. API tickets remain non-evicting, limited to
16 per connection, and bound to the captured robot connection even if wire IDs
repeat after replacement.

## Reads, subscriptions and limits

`reset(robot_id)` closes origin-sensitive admission and starts a stopped reset.
It returns a pending result with an opaque `operation_id`, captured source and
configuration revision. Poll `reset_status(robot_id, operation_id)` for
`pending`, `complete`, `failed` or `ambiguous`. Completion includes the proved
native reset epoch and the newly published host odometry epoch. Neither field
is a native pose or host-to-native transform.
`list_robots().ready` is false while lifecycle admission is closed, including
mapper retirement. This detached availability flag never grants motion permission.

Keep the operation ID after a timeout or client disconnect. With the same
configured capture directory, a restarted host loads unresolved intent and an
explicit status call queries its exact native result. It never retries reset,
reconfigures the device or restores authority. A changed boot, expired native
result cache or later unrelated reset can leave the result ambiguous. A missing
qualified timing policy does not prevent reset; acquisition-age consumers remain
NOT_READY. See [lifecycle](../../contracts/protocol/lifecycle.md) for persistence,
source fencing and bounds.

- Discovery: ≤16 detached robots, including actual identity, connection generation,
  factual readiness and confirmed committed Revision. Display presence/readiness
  alone is not permission to move.
- Subscriptions: `subscribe(robot_id, ('state','imu','tof'))` returns an ID;
  `next_event()` returns the next observation; `unsubscribe(id)` clears queued
  events and returns the final available loss summary. Health, config and registry
  subscriptions retain their existing shapes. There are at most8 subscriptions
  per client and262144 queued bytes per client, plus one immutable active frame.
  STATE uses its latest value; IMU and ToF keep the latest value per sensor stream.
  A frame already active can finish before the unsubscribe reply. Closing one
  client releases its queued events and loss ledgers, wakes blocked `next_event()`
  calls with CLOSED, and leaves other subscriptions and robot connections intact.
  Connection loss has the same local cleanup; a disconnected client cannot drain
  buffered observations. A non-sensor unsubscribe with no loss keeps `Ok(None)`.
- Sensor `snapshot.data` has `schema='rrv2.observation.v1'`, `topic`, `stream`,
  `robot_key`, `host_scope`, `generation`, `ordinal`, optional `sensor_id`,
  `provenance` and `measurement`. The measurement retains raw decoded state, IMU
  or ToF fields. A v2 provenance record has authenticated robot, boot and session
  IDs, acquisition ID and device time, serialized uptime, configuration revision
  and original host receipt nanoseconds. A legacy record says `source='legacy'`
  and has its original wire sequence and receipt; boot, acquisition, revision,
  reset and authority facts remain null. An observation does not imply a
  calibrated pose or motion permission. `host_scope` distinguishes service
  restarts; `generation` changes on connection replacement; `ordinal` is a host
  publication sequence per connection stream, separate from the acquisition ID.
- Sensor U64 identity, time, generation, ordinal, subscription and loss fields are
  decimal strings in JSON. The Python client retains them as strings; JavaScript
  can parse this sensor schema with ordinary `JSON.parse` and convert selected
  fields with `BigInt`. Existing non-sensor API v1 numbers retain their old format.
  Sensor events carry separate cumulative `loss.upstream`, `loss.peer` and
  `client_loss` counts. Upstream counts belong to the shared API service
  subscription; peer and client counts belong to one client. Older generation
  counts move into labelled `upstream_archived`, `peer_archived` and
  `client_archived` totals when their bounded ledgers fill. If robot attribution
  also ages out, the terminal summary labels that total `unattributed`.
  The unsubscribe result includes final available counts,
  including a drop with no later sample. A disconnected client cannot receive a
  terminal response. The queues are bounded and cooperative; they do not isolate
  blocking CPU or disk work.
- Camera subscription is unavailable; use the separate camera viewer.
  Navigation operations remain UNSUPPORTED. Reset requires negotiated lifecycle
  support and current confirmed configuration; historical map reads remain
  separate from live readiness.
- `diagnostic_epochs()`, `diagnostic_snapshot(epoch_generation)`,
  `diagnostic_replay(epoch_generation, after_id=0, limit=128)` and
  `diagnostic_usage()` preserve original historical epoch identity, event IDs,
  timestamps and loss. Inventory≤16, replay≤128. An evicted handle is stale, never
  silently redirected to a replacement. These are existing redacted host records;
  no credentials, raw profile/LOG strings or physical Wi-Fi cure claims.
- Default8 clients, configurable in-process1–16. Unauthenticated clients count
  against capacity and have a2s authentication timeout. One ordinary operation
  plus one reserved STOP operation/client, four queued responses, each≤262144 bytes.
  One immutable active output frame; writer drain deadline2s. Client requests cap
  at16384 bytes including envelope; oversized frames close only the client.
- Client reply deadlines:2s ordinary,15s configuration (allows existing10s owner
  deadline). Silent endpoint timeout closes the API connection, fails pending
  client futures and stops heartbeat. It does not cancel assigned robot writes.
  Native leases still bound motion. All state is event-loop owned; no synchronous
  CPU/disk isolation or physical timing certification is claimed.

The transport rotates optional consumer contexts through one cooperative runner.
It executes one synchronous delivery callback between yields. Per-context FIFO,
LATEST replacement position, loss reporting and active byte charges remain owned
by each mailbox. Retiring one context does not cancel another context's delivery.
A callback's own synchronous work remains non-preemptible.

Wire API v1 is a four-byte big-endian byte length followed by finite UTF-8 JSON.
Authenticate first with `{id:0, op:'auth', args:{credential:...}}`; subsequent
request IDs are strictly increasing nonzero U64. Heartbeat uses ID0, empty args,
no response. Replies carry `id`, `ok`, `value`, `code`; non-sensor events carry
`event`, `snapshot`, `dropped`. Sensor events carry `event`, `snapshot`, `loss`.
Byte values and hashes use lowercase hexadecimal. Existing non-sensor U64 numbers
are exact in the Python client but need lossless parsing in JavaScript. No external client
can provide an owner or consumer ID; those are allocated by the endpoint.
