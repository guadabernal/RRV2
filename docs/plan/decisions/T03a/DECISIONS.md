# T03a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


- 2026-09-30 | T03a-D1 | Freeze four strict v1 documents with explicit build capabilities, robot identity/calibration and policy-only layering; radio is complete replacement and all arrays use whole replacement semantics | Prevent pin overrides, partial calibration and uncleared static/BSSID state | contracts/config, contracts/interfaces/config.md | proposed
- 2026-09-30 | T03a-D2 | Use pinned jsonschema 4.26.0 with offline local registry and supplementary semantic/type/finite checks | Maintained Draft 2020-12 validation and schema meta-validation avoid a partial custom evaluator; REQ-T03a-1 resolved at be0b83a4fed6caa4de64ba55fcee1f603eb098d8 | host/requirements-fleet.txt, schema.py | proposed
- 2026-09-30 | T03a-D3 | Hash complete resolved bytes with documented RRV2-PYJSON-1 profile, normalized integral floats, finite bounded numbers, fixed goldens and exact-byte receiver hashing | No unproven cross-language JSON float reserialization equivalence; provenance participates without secrets or self-hash | config.md, schema.py, config fixtures | proposed
- 2026-09-30 | T03a-D4 | Keep contract dormant and examples synthetic/unvalidated; specify stopped-only durable activation and explicit legacy migration diagnostics for missing physical facts/discovery URL | Software schema validity is not calibration, regulatory, memory-allocation or thermal evidence; no existing runtime behavior is activated | config.md, examples, SOURCE-MAP | proposed
