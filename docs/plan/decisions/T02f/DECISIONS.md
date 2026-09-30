# T02f decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


2026-09-30 | T02f-D1 | Move LiveMap/Recorder/SimRobot algorithms mechanically to mapping/storage/simulation; retain identity re-exports at all five legacy paths and a runtime-owned launcher/composition facade. | Gives later lanes owned implementations without changing synchronous work, command-line behavior, captures or map results. | Runtime/import compatibility, mapping, storage, simulation | proposed for integration

2026-09-30 | T02f-D2 | MappingState owns map/trajectory/latest-ToF fields behind the original Session dataclass descriptors; runtime supplies narrow pose/anchor values and sequences estimator/map/control effects. | Prevents mapping from receiving the broad Session while preserving initialize, partial-update, reconnect and reset order. | Mapping/estimation/control composition | proposed for integration

2026-09-30 | T02f-D3 | Normalize legacy WebServer(fleet) and Dashboard ready callbacks to frozen ClientAPI read/command adapters; keep map reads/rendering inline and detach only client snapshots from live domain buffers. | Keeps existing routes, payloads and embedded lifecycle while excluding mutable Session/estimator/map internals from clients; persistent clients remain T18a/T18c. | Staged in-process clients, runtime wiring | proposed for integration

2026-09-30 | T02f-D4 | Preserve repository-root defaults in runtime.paths and test Tk lifecycle with fakes plus simulator/web lifecycle on loopback. | Moved launchers must keep capture paths and shutdown behavior without opening a display or operating physical robots. | Runtime paths, client/simulator characterization | proposed for integration
