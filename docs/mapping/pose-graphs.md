# Bounded shared-map graphs

Graph work runs in the existing shared-map child. `Workspace.graph_plan` admits
a configured operation through `FleetServer(..., shared_workspace=workspace)`.
`SharedMaps.graph_catalog()` returns an `Ok` containing `source`, `generation`,
and immutable `nodes`. `SharedMaps.optimize(snapshot, pairs)` admits one operation
against the currently published catalog when the owner is idle. It returns
`STALE` for replaced inputs and `FULL` while another build is active.
RemoteClient graph admission is not implemented.

The optional `graph` dependency selects GTSAM 4.3.0. The backend imports only
inside its solve method in the child. Ordinary supplied-transform fusion does
not require GTSAM. SciPy is an independent test reference, not a runtime backend.
See [dependency notices](gtsam-notices.md).

## Construct a plan from an exact catalog

After an ordinary workspace has published, construct the snapshot from its
catalog. Every constraint names exact source and target node revisions.
An explicit anchor also needs a named frame, full covariance, authority, and
uncertainty evidence. A supplied `Alignment.authority` alone is not an anchor.

```python
from dataclasses import replace
from rrv2.mapping.graph import Node, Snapshot
from rrv2.mapping.shared_values import graph_plan

catalog = server.shared_maps.graph_catalog().value
revision = server.shared_maps.published
nodes = tuple(Node(*value) for value in catalog["nodes"])
snapshot = Snapshot(catalog["source"], catalog["generation"], nodes,
                    constraints=verified_constraints, anchors=explicit_anchors)
result = server.shared_maps.optimize(snapshot, requested_pairs)
```

For configured startup, the same exact operation is an immutable, versioned
byte value. The selected workspace must retain the source captures and prefixes
that produced the catalog.

```python
configured = replace(workspace, graph_plan=graph_plan(
    snapshot, requested_pairs, source_prefix=revision.sources))
server = FleetServer(token, capture_dir=capture_path, shared_workspace=configured)
await server.start("127.0.0.1", port)
```

`graph_plan()` validates version 1, at most 512 KiB, 256 nodes, 512 constraints
including requested registrations, 64 explicit anchors, 16 registration pairs,
and four pairs incident on any node. The catalog's node key hashes its canonical
segment, submap ordinal, and origin. Its revision hashes exact integrated
physical identities, immutable content, geometry, corrected acquisition poses,
and association. Source prefixes retain capture identity, watermark, and loss
state. The owner does no global pair search. Each requested pair is an explicit
bounded candidate with an initial relative pose.

## Registration and uncertainty

Each descriptor reads at most 256 canonical ray records, one bounded record at
a time, and takes at most 16 evenly indexed endpoints from each record.
Sorted unique endpoints are sampled at evenly spaced indices. Default point
count is 256, with a maximum of 384. Reference ray midpoints provide known-free
contradiction samples. One in four moving points is held out from refinement.

The coarse search is a full Cartesian lattice in the initial transform's local
coordinates. Its default is nine samples on each axis over ±0.4 m and ±0.26 rad,
including the center and endpoints, for 729 hypotheses. The maximum is 13³.
Four separated seeds receive at most 16 point-to-plane refinement iterations,
with a hard maximum of 20. Point neighborhoods estimate normals. Singular or
poorly conditioned information, insufficient overlap, competing modes,
held-out error, and known-free contradictions reject the pair. A search that
reaches its deadline cannot establish uniqueness.

`Policy.sigma_m` describes the declared independent point-noise assumption.
`Policy.systematic` is a full correlated covariance for non-averaging pose,
calibration, and other common uncertainty. Both require an explicit uncertainty
evidence identifier. An unknown term leaves a geometrically useful result
tentative. Tentative registrations cannot change the shared revision.
Synthetic tests declare these assumptions. They do not calibrate physical ToF.

The final covariance is the inverse full point-to-plane information scaled by
the larger of the declared pairwise noise variance and held-out residual
variance, plus the systematic covariance. No diagonal replacement or
pseudoinverse repairs a singular system.

## Solver convention and acceptance

Transforms map target coordinates into source coordinates. Every covariance
uses the residual `Log(Z_ab.inverse() * X_a.inverse() * X_b)`, ordered
`dx, dy, dtheta`, in meters and radians. It describes right perturbations in
the measured target frame. The convention has an explicit version string.

GTSAM CustomFactor evaluates that logarithm directly. Numerical Jacobians use
the actual Pose2 `retract` chart at zero perturbation. GTSAM's default Pose2
between-factor chart is not substituted for the declared residual. The
correlated, rotated, anisotropic test compares the result with an independent
SciPy objective and detects dropping the off-diagonal terms.

Odometry edges establish the initial consistency graph. Each subsequent edge
is checked against an existing path using composed full covariance and a
16.27 Mahalanobis gate. Rejected edges retain their identity and reason.
Robust loss does not replace this gate. The backend must return every node,
the exact admitted digest, finite poses, and convergence within its iteration
bound. All accepted edges and anchors pass a final normalized residual gate.
One failure rejects the entire result.

Components without an explicit anchor use deterministic named relative frames
and a numerical gauge. That gauge grants no world authority. Such components
remain in the complete transform result and do not contribute occupancy to a
different requested frame. All current shared-map readiness remains historical.

## Publication, append, and fallback

The child rebuilds occupancy from each unique accepted physical ray exactly
once. It commits the solved transforms, graph input and result, original
membership, occupancy, occupied mask, and conflicts in one SharedRevision.
Cost and PNG queries materialize only that exact committed revision.
`transforms` retains supplied alignment evidence. `graph` contains the complete
solved submap transforms used for a corrected revision.

Continuous append does not cancel a frozen candidate. The next build
revalidates the original graph-support prefix against current canonical
membership. Extra observations in those same submap frames can use the
correction. Changed original support rejects the candidate and revokes cached
publication. Explicit source retraction also clears publication immediately.
The recovery contribution and conflict watermarks retain their separate rules.
Before another candidate, the child also checks retained graph revisions with
that bounded eligibility reader. This includes appended members beyond the
original graph-support prefix. A later solver fault cannot preserve a revision
whose appended evidence is now known to conflict.

An otherwise unchanged support prefix followed by a new submap cannot extend
the graph without new evidence. That condition alone clears the selected plan
and schedules ordinary supplied-alignment fusion at the latest watermarks.
The new revision has empty graph evidence and a `graph_unresolved` diagnostic
with `graph_node_set_changed`. It retains all physical membership and uses the
original supplied transforms, never an old submap's solved correction.
The old corrected revision remains the previous immutable query revision
until the usual two-revision retention window expires. Solver exceptions,
timeouts, nonconvergence, and registration rejection do not trigger this
fallback. New corrected work requires a fresh catalog and plan.

Catalogs over 256 nodes do not limit ordinary fusion or its physical history.
They expose `graph_catalog_limit` and reject graph admission. Queries remain
cache-only. Graph initial poses normalize heading and allow translation up to
one million meters; larger supplied alignments retain ordinary fusion and
expose `graph_catalog_unavailable`. The owner retains one live or retiring child, one in-flight job,
the existing 4 MiB IPC ceiling, 16 query misses, and 16 MiB of query cache.
Registration has a default one-second internal deadline, at most 1.5 seconds.
The existing two-second worker-turn watchdog and sixty-second build watchdog
cover descriptor reads, solver work, and publication progress. A killed child
leaves eligible cached results available while its replacement recovers.
