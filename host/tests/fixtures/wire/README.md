# Fleet contract byte vectors

`contracts.json` fixes asymmetric little-endian envelope values for all seven v1
kinds and twelve v2 kind codes, plus three capability offers including unknown
high bits. Payload `00ff5252` is deliberately opaque envelope data, not a valid
measurement/authentication payload; per-kind payload validation belongs to its
codec owner. IDs/tokens are synthetic and non-operational. Expected bytes were
constructed directly from the documented struct layouts, not the production codec.

`host/tests/contracts/test_wire_contracts.py` compares Python encoding/decoding,
legacy v1 encoding/reading, and separately compiled C++ decoding/re-encoding.
It also verifies opt-in, boundaries, every short header/offer, malformed identities,
reserved bytes, oversize/trailing data, immutable/numeric domains, native failure
output preservation, and deterministic mutated-frame parity. Existing native
CommandGuard and legacy golden tests remain unchanged and continue to run.

`config-transactions.json` contains independently packed kind9 BEGIN/CHUNK/
COMMIT/ABORT and all RESULT-code vectors, including the existing fixed CAM
canonical document split across two chunks and exact boundary sizes. The native
`config_transaction.cpp` driver decodes/re-encodes actual protocol headers with
sanitizers, checks unchanged failure outputs, and exercises the unchanged legacy
CONFIG CommandGuard. These fixtures describe bytes and identity fences only;
transaction staging, retry execution and durable activation belong to the configuration service.

`peers.py` supplies a frozen synthetic `Peer(version=1|2)` with explicit
identity, unchanged v1 HELLO/command helpers, and version-aware ACK/offer framing.
Tests may load this fixture module without modifying legacy expectations;
use `feature_wire` and credential-free records for v2 commands/measurements.
`features.cpp` checks strict native payload round trips; `negotiation.cpp` exercises
the real native SessionPolicy's stopped exchange, final drain phase, replay and
observation freshness with synthetic callbacks, without hardware or live sockets.
