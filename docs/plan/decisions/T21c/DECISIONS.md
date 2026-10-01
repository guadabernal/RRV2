# T21c decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-10-01 | T21c-D1 | Package the existing extracted host plus compatibility wire/launch modules with Hatchling 1.29.0; constrain Python to 3.12 and lock runtime, UI, analysis, test and firmware selections with uv 0.11.3. UI is an explicit empty pip group because Tk 8.6+ belongs to the Python/OS installation. Generated hashed requirements remain compatibility entry points. | Keep current imports and canonical JSON runtime while making clean installs repeatable. | pyproject/uv.lock/requirements; no wire or validation semantic change. | proposed

2026-10-01 | T21c-D2 | Build-time force-inclusion copies the five authoritative schemas unchanged into wheel resources, and includes originals in the sdist. Source/editable validation keeps repository discovery; installed validation uses importlib.resources. Installed capture defaults use the working directory; source defaults remain repository-relative. | Wheels must validate offline and write captures without relying on an adjacent checkout or writing into site-packages. | schema resource discovery and runtime paths only. | proposed

2026-10-01 | T21c-D3 | CI pins Python 3.12.13, uv 0.11.3, Node 26.5.0, PlatformIO 6.2.0 and action commit identities; runs all host/loopback tests and all twelve firmware environments with dummy credentials. Keep espressif32 7.0.1 and the reviewed Arduino 2.0.17 artifact, pin SparkFun 1.0.3 exactly. | No incidental framework upgrade; Node is a test prerequisite rather than product dependency. Local compilation/simulation is not physical validation, and hosted CI execution remains future until pushed by an authorized user. | build/CI only. | proposed

2026-10-01 | T21c-D4 | REQ-T07a-1 compatibility uses absent RRV2_NETWORK_DEADLINES_VERSION for exact legacy 1500/2000 ms cutoffs, marker1 for 5000 ms send no-progress and fixture-configured 4567 ms independent handshake, and compile-time rejection of unknown markers. Retain every other legacy/negotiated assertion including the 4567 ms deferred policy deadline. | Provider passes independently before network behavior lands; no protocol or firmware behavior changes in this card. | exact shared native_network_binding.cpp fixture. | proposed
