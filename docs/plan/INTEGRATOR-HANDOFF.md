# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. Physical validation remains pending separately.

## Accepted state

29 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a and T21d. Each passed independent acceptance review, rebase, full host suite, all 12 firmware builds and ownership before merge. Accepted trees are removed, leases released, branches retained. Canonical decisions through D170; questions Q001–Q011.

Recent accepted proofs:

- T12a source `0b2b50620d6e19e2c1cdd75b42e810689d077136`, tested main `27a54597038a70d3d06e2b0c7a53c63c1ef09a76`: 1,152 tests, 16 warnings, 138.64s; all12 builds/7-path ownership passed. Acceptance commit `2d27565`, proof `docs/plan/integration/T12a.json`. Tree removed/released. T12b is eligible.
- T04b source `63e9283109111976b57fb4fad5f3fa5e6af98bf5`, tested main `f89f6331f10be3a0eb87f57d994c433fe4e55ddf`: 1,091 tests,16 warnings,137.59s; all12 builds/20-path ownership and extra Plus mode1/CAM mode2 builds passed. Acceptance `82d463e`, proofs T04b.json and T04b-opt-in.json. Tree removed/released.
- T20a source `662ffe6219bd9eea5498a3a3cf8ceb34b004db07`, merge `54efcba622266b510d8931ffdb13ef689e1374c9`: 992 tests/all12/ownership7 passed. Acceptance `fcb8fa4`, proof T20a.json; tree removed/released.
- T21b source `435ef2d3b73f571f0a11feac2862cfa57af2313e`, merge `c32478e195de7fb4cda435ebf146d08635930c08`: 931 tests/all12/ownership29 and extra opt-in builds passed; proofs T21b.json/T21b-opt-in.json.

Foundation completed: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP, PHASE0-REPORT, merged cards and integration proofs retain earlier provenance.

## Immediate continuation

Latest queue snapshot after interruption recovery: T21c merged, tree removed and lease released. Main dispatch is d6f6bee after provider amendment4e8483a. No integration gate is currently running. Coordination unit tests session5266 was started; poll if still active. Accepted count27, canonical decisions through D170.

| Worker | Current task | Exact state |
|---|---|---|
| task_worker_t03b | T07a | ACTIVE, retained branch resumed2804f01 after rebase main4f20ec2; REQ1 resolved by T21c merge in its card. Firmware-only deadlines and liveness, preserve short motion leases. |
| task_worker_t19a | T20b | ACTIVE, retained branch resumed9e73e8c after rebase main4f20ec2; independent implementation retained, camera identity/health provider resolved in card. |
| task_worker_t06a | T21d | ACTIVE, helper-created from4e8483a; main dispatchd6f6bee. Authority correlation and minimum Record/reset/recording provider acceptance. |
| retained | T05a | QUIESCENT blocked0b27630, no implementation. REQ1 waits T21d; REQ2 source-link grant resolved43b38c6. Main additionally specifies control-owned reset-barrier proof/issuance; rebase before resuming. |
| retained | T12b | QUIESCENT blocked95b09a4, no implementation. Rebased maind6f6bee, exact latest request copied main4e8483a; append-only inbox retained. Depends T21d; wait actual provider merge. |

All three child slots occupied. Runtime supports root plus3, reuse those workers via followup_task; no child delegation. Keep networking, camera and control/teleop prerequisites prioritized. T16a and T21e are ready only if a slot opens with higher-priority lanes blocked; do not ignore them if nothing else runs.

T21c corrected gate passed1179tests/16warnings137.97s/all12/ownership15; proof docs/plan/integration/T21c.json; accepted coordination4f20ec2. One correction used only for metadata ownership characterization, no assertion waived. Hosted CI remains unexecuted because never pushed. Locked setup is now documented in docs/development.md; use isolated environments.

T07a interpretation approved: complete decoded/authenticated current-identity newly sequenced traffic can prove transport activity even when a domain rejects an operation. It never renews authority/freshness. Malformed framing/auth/legacy guard failures and stale/replayed sequences cannot refresh; handshake remains independently bounded. No private v2 payload parser/shared API expansion. Worker records/tests this distinction.

T21d provider scope: read full main T05a/T12b requests and its amended card. Optional synchronous assigned(RequestMeta) after real sequence reservation/before writer handoff; omitted path unchanged, fail closed on invalid callback, no sequence rollback, captured-session recheck/cancellation isolation. Structural inert Grant; authority bit2 requires bits0|1|3; frozen bytes/mask3/default preserved. Existing control feature declaration may advertise15 only once T05a implements it; no app macro. Remote device mode remains conservative, host mode change stops/reacquires.

Main4e8483a adds exact protocol/features.py for frozen Record and accepts T12b minimum: shared ResetBarrier is structural only; trusted control-issued proof/current revision and estimator consumption; snapshot/reset can return None before new samples; optional captured-session bind_record_sink serializes original immutable record to existing synchronous JSONL with truthful flush/not-fsync semantics. Active configured origin reset without proof rejects before map/query/odom mutations; staging config and unconfigured legacy cancellation behavior preserved. No timestamp hook (original Stamp already exists), no carry hook (typed connection discontinuity and host-scoped source provenance). T05a owns issuance/proof, T12b actual algorithms/callers. No speculative runtime success adapter. Requests are assigned but unresolved until independent provider lands.

Main metadata: T05a and T07b depend on T21d; T12b now also depends T21d. Firmware T07a remains concurrent; shared transport exception receipt-only. All21 overlap pairs zero; contracts/mapping now4 after T12b serialization. No new cards or splits.

## Accepted behavior constraints

T04b:4608 canonical-byte native documents,32 non-evicting per-boot transactions,48KiB owner budget,20KiB NVS capacity model/six max updates. Dual exact-byte slots/checksummed selector/stopped barrier; invalid recovery disarms. Host16 peers/32 IDs each/8MiB logical charge. Correlated durable RESULT plus fresh matching raw STATE precede atomic Session/estimator/mapper publication; preactivation raw STATE has truthful zero revision. Actual mask3 callers tested; config does not grant authority. Explicit COMMIT retry/expiry/abort; valid NACK/not-ready keeps link. Reset/replacement fences proof, retains raw acquisition anchor and forbids stale raw→legacy fallback. Physical persistence/calibration remain pending.

T12a: strict snapshot-derived quaternion/translation/FOV/grid/range/floor geometry, at most64 first-target rays; absent/unknown sensor/grid mismatch rejects. Atomic config preflight/reset/carry avoids old geometry under new revisions. Explicit legacy-unverified no-snapshot compatibility remains; configured path never falls back. Planar base z=0 floor is documented, not physical terrain evidence.

T20a:1–2fps independent bounded JPEG delivery/lease safety; four short retries then30s automatic probes through five-minute same-boot outages. Last complete decoded browser frame retained. SDK calls cannot be preempted; completed late sends count served plus overrun. Optional single-buffer/on-demand settings carry no thermal claim; default PSRAM buffers unchanged. Q007 whole-device reboot freshness reset is explicit Play until trustworthy boot association exists.

T21b defaults remain legacy; explicit host per-instance PolicyOptions/native modes0/1/2 opt in. Fixed native state, final ACK drain budget, current immutable identity independent of diagnostic retention. Raw STATE control-first routing has before/after-await fences; successful raw admission never fabricates calibrated estimation. Typed active publication preserves no-arg legacy path and atomic domain preparation.

## Integrator commands and rules

No further scaffolding splits/prerequisite cards. Minimum complete acceptance; optional followups QUESTIONS; same card may span sessions. Narrow requests through existing owner with explicit author quiescence before metadata amendment/rebase. One retained branch per lane including blocked/review. Root edits ROADMAP only while authors active. A failed submitted gate gets one correction, then block on repeated failure. Never waive tests or physical evidence.

Use committed scripts/agent helpers, not /tmp:

1. Inspect acceptance/diff/inbox; require clean QUIESCENT author and no running author processes.
2. Publish ROADMAP review/commit, rebase task on main. Inspect dependent results; stop on conflicts. Preserve authoritative metadata and handoffs, never commit conflict markers.
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`. Exact pytest/all12/ownership, clean stable refs. **Hold main fixed until gate completes and merge finishes.**
4. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent`: one guarded merge, leaves coordination/proof uncommitted.
5. Append canonical decisions/handoff/questions, validate plan/diff, commit coordination. `git worktree remove ../RRV2-ID` without force, then `python3 scripts/agent/coordination.py release ID`; retain branch.
6. `scripts/agent/new-task.sh ID` serially creates/reserves from main; publish ROADMAP in-progress and dispatch. Never also direct-create. `rrv2-plan-status.py` lists ready/occupied; --card only quiescent.

Exact pytest/dummy flags/twelve environments in AGENTS. Fresh isolated Python3.12 and current declared dependencies; check private-header absence only, never copy private files/environments. Loopback permitted; old17 sandbox failures are not product defects. All hardware outcomes stay pending. Coordination suite30 tests; plan67 cards/all21 lane-pair overlaps zero. Q001–3 physical/GUI, Q004 firmware diagnostic delivery, Q005 optional route registration, Q006 client diagnostics, Q007 camera boot, Q008 timing projection, Q009 config client exposure, Q010 legacy mapping migration.

## Latest queue update

T07a accepted source4b477d1c912325e481f43e08f2a7349da9b3f21a/base307726f98da4fcb313e3c2361a3f8248f13b2145; mergeb4c244e2979a8910111a8d7478812f9acf6df378. Independent1223tests/16warnings151.49s/all12/ownership9 pass; proof T07a.json. Root session87728 complete. Remove/release tree next. T21d full author checks finishing; root code/docs reviewed including scoped assigned cancellation and native ResetBarrier. T20b91 focused pass, full gates running. T12b remains95b09a4 blocked. Coordination30 passed17.931s (session5266 done).

## Latest integration and dispatch (authoritative over older snapshots)

T21d accepted source d5e070fb05fdb19be7b192d24bd1a564ca72ffcd/base2430c7c01dbb883954e8261741b3c1f0bfd92b78, merge65a9718cbc29fd110d01ffa2d062f8aed0f48138:1257tests/16warnings152.17s,all12/ownership22 and independent Plusmode1/CAMmode2 builds passed. Proofs T21d.json/T21d-opt-in.json; root sessions77247/23657 complete. Next remove/release T21d and rebase/resume retained T05a with task_worker_t06a. T12b provider request resolved, retained tree95b09a4 ready for later worker (no recreation). T07b ready; prioritize it for next available worker. task_worker_t03b now ACTIVE T21e in helper-created tree from749b13b, main dispatch18c8550; network fault simulator supports resilience priority while provider was pending. task_worker_t19a ACTIVE T20b;91 focused checks pass, author full suite caught domain→client import (not submitted review); it is fixing locally by hosting server/page in camera and keeping separate optional browser client. No shared assertion waiver. Q011 records optional legacy cancellation cleanup; new assigned path is robust and omitted path preserved.

T21d tree removed/released. T05a resumed ACTIVE with task_worker_t06a at12040b8, rebase1029c2e; exact provider-resolution note replaced obsolete assignment-only note after inspecting conflict. T12b retained branch rebased1029c2e; inbox preserved and main provider-resolution card authoritative, READY/QUIESCENT awaiting worker. T21e and T20b remain active; next free worker should take T07b before remaining mapping/navigation. No root tool sessions/gates are running.
