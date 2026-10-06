# Maintenance notes

Read [README.md](README.md) and [HANDOFF.md](HANDOFF.md) before changing code.
Keep changes scoped to the requested behavior and preserve safety, protocol and
configuration invariants. Update the relevant documentation when behavior changes.

Keep private `include/robot_local.h` and `configs/fleet.local.json` out of changes,
logs and reports. Do not operate physical robots or publish changes without authorization.
Simulated tests do not establish physical calibration, radio or thermal performance.

Run the relevant regression tests and record results and unfinished work in the handoff.
Test details are in [host/tests/README.md](host/tests/README.md).
