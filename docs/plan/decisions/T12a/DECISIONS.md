# T12a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T12a-D1 | Build bounded immutable sensor geometry from the bound ConfigSnapshot and project base-frame rays independently of occupancy accumulation. Apply full quaternion/translation, separate FOV/grid signs, range correction and orientation-aware bottom bands; never map unknown wire slots to nominal centre. | Gives direct analytic geometric tests while using the same immutable hash/calibration revision as other owners. | Existing config/mapping contracts unchanged. | Proposed.

2026-10-01 | T12a-D2 | Preserve explicitly labelled legacy-unverified LiveMap/replay and no-snapshot MappingState adapters; require complete calibration in the new builder and forbid configured states falling back after missing/invalid configuration. | Integrator approved compatibility under the existing synchronous legacy adapter contract; shared simulator/scan-matching behavior remains meaningful. Retirement of legacy callers is an optional later migration, not a required new card. | Existing mapping/config contracts. | Proposed; integrator approved interpretation in task messages.

2026-10-01 | T12a-D3 | Prepare fresh geometry/map/path before atomic configuration pointer publication; staged snapshots remain non-live, reset retains bound geometry and reconnect carries only equal identity/hash/revision/epoch active maps. | Prevents legacy or incompatible pending rays/grid contents surviving under a new configuration. Config text and software tests do not establish physical calibration or safety. | Existing owner preparation/commit contract. | Proposed.

2026-10-01 | T12a-D4 | In the current planar mapper, base z=0 remains the floor plane and calibrated sensor translation supplies height; reject projected hits at/below it for origins above it. | Matches the existing floor-height convention while incorporating calibrated roll/pitch instead of a fixed beam elevation assumption. Terrain/chassis tilt evidence and dynamic floor models remain outside this card. | No new schema or physical evidence claim. | Proposed.
