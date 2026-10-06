# Sensor geometry and live map adapters

`geometry_from_snapshot(ConfigSnapshot)` builds immutable per-sensor geometry
from the complete validated configuration. It rejects missing calibration and
unsupported wire sensor identities. `Geometry.project(frame)` returns at most
64 immutable `Ray(zone, origin, hit, weight)` values in the base frame, separate
from map accumulation. It never selects another sensor's transform or a default
mounting angle when a sensor is absent. A/B/C wire slots retain the configuration
loader's fixed identities; left/center/right roles do not renumber them. CAM has
A right and B left in the illustrative example, with no center or C sensor.

Projection follows the configuration contract: signed row/column indices centered
at `(n-1)/2`, separate horizontal/vertical FOV divided by grid size, corrected
range `raw_mm/1000 * range_scale + range_offset_m`, then quaternion rotation and
translation into base. Configured min/max range gates use the corrected 3-D
range. The first target of each zone supplies distance/status; accepted status
5 has weight 1 and status 9 weight 0.5, preserving the existing observation
weight convention. Malformed targets, booleans, nonfinite/out-of-wire-domain
ranges, invalid status and out-of-range measurements contribute no ray. Sensor
identity and exact calibrated 4×4/8×8 frame shape are required; unknown sensors
or malformed frames raise ValueError without partial projection.

Bottom bands are selected after the configured vertical sign, independently of
memory row order. Full roll/pitch/yaw rotates each 3-D direction before floor
filtering. This 2-D mapper treats base z=0 as the floor plane, consistent with
the existing sensor-height model: for sensor origins above it, hits on/below
that plane are excluded. Installation calibration must express sensor height
relative to that plane; terrain, chassis tilt and a moving floor model are not
inferred here. Synthetic geometry tests do not prove measured mounting or floor
safety. The planar mapper uses each projected sensor origin and endpoint for
free-space/hit accumulation, transformed by its existing odometry/map pose.

`LiveMap(cfg, geometry=...)` uses those calibrated rays in accumulation and scan
matching. The old `LiveMap(cfg)`, `frame_points`, `replay` and no-snapshot
`MappingState` adapter retain their explicit legacy geometry for compatibility.
Map snapshots label that path **legacy-unverified**, with no calibration revision,
config hash or claimed readiness. Legacy calibration flags do not establish
measured geometry. The snapshot-bound path never falls back to this adapter.
Retiring the remaining legacy runtime/replay path requires a later explicit
migration of its callers and historical/simulator characterizations.

`MappingState.prepare_config` constructs strict geometry and, for active config,
a fresh map/path during preflight. Commit only swaps the already prepared pointers
along with the immutable snapshot. Staged/validated/mismatch/failed config does
not enable live mapping. The standalone geometry function can still evaluate a
complete staged/synthetic document offline without claiming activation. Binding
another snapshot conservatively replaces the previous map and its pending rays;
failed preparation changes nothing. Once a state has bound configuration, removing
it disables mapping instead of opting back into legacy defaults. Reset rebuilds
from the bound geometry; reconnect carries map/path only for the same robot,
config hash, calibration revision and active epoch. Incompatible configured and
legacy states cannot share maps. Latest raw ToF transport observations remain
separate from successfully projected map observations.

The existing map correction, keyframing, grid size and interpolation algorithms
remain unchanged. Full time-domain/acquisition alignment and typed sample/estimate
consumption are Estimation and later mapping work. Configuration activation and sensor
sampling boundaries belong to their existing owners; this implementation does not establish
physical readiness or motion permission. Snapshot metadata explicitly reports
physical validation as not established, including for configured geometry.
