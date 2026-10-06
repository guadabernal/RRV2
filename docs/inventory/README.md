# Recorded fleet inventory

`recorded-fleet.json` transcribes public evidence from commit `c40581c`, including
the historical STATUS.md. It is not a current physical inventory. Each fact
contains its value and source; unknown facts retain a reason rather than a guess.
No private configuration or credentials belong in this file.

The four recorded robots are three Plus/WT901 units and one Sense/OV3660 camera
unit. Exact deployed source/image hashes and immutable calibration revisions remain
unknown. Historical robot 2/3 tilt, robot 3 encoder and camera faults need current
human evidence before the inventory can assert they are resolved.

`check_inventory.py` validates the structure, required facts and duplicate IDs.
Its `--require-known` option also rejects unknown values. Success establishes
record completeness, not deployment, calibration, readiness or physical safety.
Preserve sources and observation dates when updating facts.
