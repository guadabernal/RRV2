# Layered configuration loading

`load_profiles(path)` retains the legacy `{ "robots": { "chip-key": profile } }`
format. A versioned loader manifest selects three explicit source files per
robot. Paths are relative to the manifest directory; absolute paths are rejected.
This is an index for loading the four frozen configuration document kinds, not a
new physical configuration kind:

```json
{
  "schema_version": 1,
  "kind": "fleet",
  "robots": [{
    "hardware": "hardware/cam.example.json",
    "robot": "robots/examples/cam.json",
    "experiment": "experiments/examples/cam.json"
  }]
}
```

The illustrated paths assume the manifest lives in `configs/`. Every example is
synthetic and unvalidated. Each entry needs an explicit experiment document,
including for an empty override. Unknown keys, malformed source references,
duplicate normalized robot identities and more than 16 entries are rejected.
JSON boundaries enforce UTF-8, bounded size/depth, unique object keys, finite
numbers and the frozen RRV2-PYJSON-1 number/string rules.

`ConfigLoader.resolve(hardware, robot, experiment, compiled=None)` validates
all layers, exact source references and the complete merged document. Policy
precedence is hardware defaults, robot overrides, experiment overrides. Radio
and evidence objects replace completely; other objects merge recursively and
arrays replace as a whole. It returns a frozen `Resolution`: a `ConfigSnapshot`,
three canonical source byte strings in hardware/robot/experiment order,
namespaced declared evidence status, and diagnostic strings. The snapshot holds
the canonical resolved bytes and hash. No source input is mutated.

Keep one `ConfigLoader` across reloads to reject changed content reusing a source
kind/ID/revision. `loader.load_profiles(manifest, base=directory)` reuses this
catalog and commits catalog additions only after every entry succeeds. Separate
instances intentionally have separate catalogs. Retain `Resolution.sources`
alongside the snapshot for audit; a digest alone cannot prove source provenance.

`profile_for(resolution)` projects geometry and controller values for legacy
readers and binds the exact snapshot through `runtime.snapshot_for(profile)`.
The existing Session calls that seam before initializing domain owners. Fixed
ToF indices are A=0/B=1/C=2 independent of JSON ordering, with A/B only on CAM.
Unsupported slot inventories mark readiness failed. An optional observed
compiled manifest mismatch marks readiness mismatch. Neither changes source
content or falsely invents a valid activation hash.

All layered profiles are read-only (`calibrated=False`): even declared validated
evidence does not prove physical measurements or authenticated device activation.
Disk candidates have configuration epoch zero. Normal candidates are staged;
Configuration transactions own verified activation. This loader does not implement a device
transaction, grant motion, or turn source-file edits into an active configuration.
Invalid documents raise `ConfigValidationError`; no partial layered snapshot is
admitted. Legacy profiles retain their existing semantics.

`migrate_profile(key, profile, hardware, document_id=..., revision=...)` creates
an immutable **incomplete draft**, not a valid robot document. It maps every flat
Profile field explicitly, requires a named hardware source, maps fixed ToF slots,
and reports missing calibration revision/evidence/footprint/sensor models and
transforms. The legacy calibrated flag never supplies physical evidence.
`Migration.telemetry_profile()` admits read-only telemetry without a snapshot
while these omissions remain unresolved. `camera_url` is retained through the
existing Profile camera routing adapter, outside the physical configuration.
Complete the missing physical calibration explicitly and validate/resolve the
result before any later activation workflow.

## Local provisioning

`python -m rrv2.config` provides `manifest`, `candidate`, `inspect`, `apply`, and
read-only `reconcile`. Follow the [provisioning procedure](../../../docs/control/persistent-client-api.md#canonical-configuration-provisioning).
`build_manifest.py` verifies linked artifacts. `provision.py` owns immutable
source revisions and bundles. `transactions.py` owns durable bounded attempts
through the persistent API. The loader remains the source-resolution and
canonicalization owner.
