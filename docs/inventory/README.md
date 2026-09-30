# Recorded fleet inventory

`recorded-fleet.json` transcribes public repository evidence at `c40581c`,
principally `STATUS.md` dated 2026-09-30. It is not a live inventory. T01a
contacted no robots, opened no private headers/profiles, and performed no
physical verification. Chip IDs are already public in that evidence; network
addresses, network names, tokens, passwords and private profile contents are
excluded from this artifact.

Each robot has a label and ten evidence-bearing facts: identity, recorded
build description, deployed build revision, board, build environment,
calibration revision, calibration status, ToF, IMU and camera. Every fact has
`value` and `source`. An unknown is JSON `null` with a nonempty
`unknown_reason`; an empty string is invalid. A build date is not a source
revision, and “calibrated” is not an immutable calibration revision.

Run from the repository root (standard library only):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 docs/inventory/check_inventory.py docs/inventory/recorded-fleet.json
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s docs/inventory -p 'test_*.py'
# Strict completeness audit: expected exit 1 while the eight unknowns remain.
PYTHONDONTWRITEBYTECODE=1 python3 docs/inventory/check_inventory.py docs/inventory/recorded-fleet.json --require-known
```

The normal check requires every fact and its evidence to be present and
reports unknown field paths. It rejects unexpected fields and duplicate
known identities/labels. Success means structurally complete *recording*,
not verified deployment or readiness to move. `--require-known` requires all
facts to be known. The checker neither discovers omitted robots nor proves
that a supplied value is true or secret-free. Never feed it raw private
configuration: only hand-redacted evidence belongs here. Diagnostic errors
never echo supplied values.

For a future authorized inventory update:

1. Compare the expected chassis roster with the four records. Preserve old
   evidence through Git; add/remove robots only with an explicit source.
2. Obtain an operator-approved, redacted identity/build/board report and
   calibration revision. Do not infer deployment from a successful local
   build, an IP address, a profile name, or an intended upload environment.
3. Record which sensor hardware is fitted separately from its firmware
   enablement/health. Record observation dates in the source description.
4. Replace nulls only when matching evidence exists. Do not invent hashes or
   read private credentials/profile files to fill gaps. A public revision of
   a redacted calibration record can be supplied by the operator later.
5. Run normal and strict checks, inspect the diff for credentials and missing
   chassis, and report remaining unknowns explicitly. Physical calibration,
   radio checks, motion, camera health and thermal outcomes require separate
   authorized human procedures; this inventory procedure performs none.

Pending human evidence: exact deployed image/source hashes and immutable
calibration revisions for robots 1–4; whether the historical robot 3 encoder
failure, robot 2/3 IMU mounting issues, and CAM camera failure have since
changed. These uncertainties do not block the software documentation baseline.
