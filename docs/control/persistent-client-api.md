# Persistent fleet API v1

The headless fleet process owns robot connections, recording, and domain services.
Independent Python clients connect to its authenticated loopback endpoint. Closing
a client leaves that process and other clients running. No GUI or second robot
connection is required. This is software behavior, not physical qualification.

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
There is currently no dedicated compiled-manifest export or candidate-generation
CLI; the accepted public loader provides the following usable recipe.

Prepare operator-evidenced versioned hardware, robot and experiment JSON source
files with exact matching references, and a compiled-manifest JSON describing
the intended actual firmware build. `compiled` is the schema's compiled object,
not an entire configuration/profile. From the repository environment:

```python
import json
from pathlib import Path
from rrv2.config.loader import ConfigLoader

load = lambda path: json.loads(Path(path).read_bytes())
resolution = ConfigLoader().resolve(load('/operator/hardware.json'),
                                    load('/operator/robot.json'),
                                    load('/operator/experiment.json'),
                                    compiled=load('/operator/compiled-manifest.json'))
candidate = resolution.snapshot
assert candidate.readiness == 'staged'  # mismatch/failed is not admissible
assert all(v == 'validated' for v in resolution.calibration_status.values())
assert candidate.revision.config_epoch == 0
assert len(candidate.canonical) <= 4608  # current native durable-storage limit
Path('/operator/candidate.json').write_bytes(candidate.canonical)
print(candidate.revision.active_hash.hex())  # configuration hash, not a credential
```

Keep one `ConfigLoader` instance across reloads when checking immutable named
source revisions. This recipe resolves and hashes files; it does not upload,
activate, certify hardware, or synthesize a firmware manifest. The device also
checks board/build compatibility. Submitted canonical bytes must match precisely;
pretty-printing changes bytes and is rejected. The API verifies exact SHA256,
canonical schema, robot identity, evidence declarations and bounded document
before retaining a transaction ticket.

After stopping the robot and receiving current authenticated zero-PWM STATE,
submit through the already-connected client:

```python
import hashlib
from pathlib import Path
from rrv2.protocol.types import Ok

raw = Path('/operator/candidate.json').read_bytes()
robot_id = int('ccac39d9b4dc', 16)  # select/verify intended robot from list_robots
transaction = 1  # caller key, nonzero U64, scoped to this API connection
admission = await client.configure(robot_id, raw, hashlib.sha256(raw).digest(),
                                   transaction=transaction)
print(admission)
# Poll at a bounded cadence; Ok(None) means pending, never active.
status = await client.configuration_result(transaction)
print(status)
```

`Ok({'ticket': transaction, 'revision': ...})` is admission. Only
`configuration_result` returning a non-null Revision proves the host observed
**durable device RESULT + matching authenticated STATE + successful active
publication**. A plain ACK, completed socket write, or disk validation does not.
No motion is started on successful configuration.

The endpoint retains the caller-key → captured binding/native transaction/hash
mapping before the first awaited send. After a timeout retry exactly the same
`configure(..., transaction=...)`; it retains the same native transaction even
when the earlier COMMIT drain was ambiguous. Poll status first. A terminal NACK
remains terminal for that transaction; a deliberate new attempt uses a new caller
key. Changed bytes/hash under the same key conflict. Replacement makes old tickets
stale even if robot/boot/session wire IDs repeat. Tickets are connection-scoped,
non-evicting and limited to16 per client; disconnect loses the client ticket handle,
not knowledge or durability guarantees in the device. A fresh client must inspect
current discovery and deliberately reconcile configuration; do not claim an old
transaction was rolled back simply because the client disappeared.

## Reads, subscriptions and limits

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
  Reset/navigation/map-query operations return UNSUPPORTED. A reset barrier is
  not claimed as completed map reset.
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

Wire API v1 is a four-byte big-endian byte length followed by finite UTF-8 JSON.
Authenticate first with `{id:0, op:'auth', args:{credential:...}}`; subsequent
request IDs are strictly increasing nonzero U64. Heartbeat uses ID0, empty args,
no response. Replies carry `id`, `ok`, `value`, `code`; non-sensor events carry
`event`, `snapshot`, `dropped`. Sensor events carry `event`, `snapshot`, `loss`.
Byte values and hashes use lowercase hexadecimal. Existing non-sensor U64 numbers
are exact in the Python client but need lossless parsing in JavaScript. No external client
can provide an owner or consumer ID; those are allocated by the endpoint.
