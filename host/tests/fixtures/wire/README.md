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
