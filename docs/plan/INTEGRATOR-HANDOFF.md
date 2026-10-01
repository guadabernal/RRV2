# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active task cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. Keep physical validation pending separately from software tooling completion.

## Accepted state

23 of67 cards done: all16 foundation plus T03b,T04a,T06a,T06b,T19a,T19b,T21b. Every card was independently reviewed/rebased, full host suite/all12 firmware builds/ownership passed, then merged and annotated. Remove clean accepted worktrees and release leases, retain branches. Canonical decisions throughD135.

Latest T21b source `435ef2d3b73f571f0a11feac2862cfa57af2313e`, tested main7b6810d, merge `c32478e195de7fb4cda435ebf146d08635930c08`:931 hosttests passed,16warnings,122.34s; all12 default builds and29-path ownership passed. Independently repeated real Plus mode1 and CAM mode2 builds passed6.77/6.89s. Evidence docs/plan/integration/T21b.json and T21b-opt-in.json. Gate session69270 and opt-in session53316 both exited0; no root gate active. No submitted-review failure on T21b; its earlier requests were pre-review compatibility amendments. T01a/T02m each used one historical documentation correction, passed.

Foundation all done: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP/PHASE0-REPORT and merged cards retain exact proofs. Prior latest T06b merge8a99a48 passed788tests, T19b merge7710515 passed759, T04a mergec61cfa4 passed691.

## Workers and retained work

Three child workers plus integrator fit runtime. Reuse existing workers via followup_task; new spawns hit retained-thread limit. Workers cannot spawn children. Names do not identify current cards.

| Worker | Worktree/branch | State |
|---|---|---|
| task_worker_t03b | ../RRV2-T07a, task/T07a | Active network liveness assignment, basec42e71f; T21b cleanup/release completed. |
| task_worker_t06a | ../RRV2-T04b, task/T04b | Active actual provider integration from173f093; rebasedmain4f846ed. REQ1/2 resolvedc32478e. Host checkpoint98 targetedtests passed; final integration/checks remain. |
| task_worker_t19a | ../RRV2-T20a, task/T20a | Active final author gates fromb84b7cb; rebasedmainea188df. REQ2 resolvedc32478e; delivery/cooldown implementation unchanged. |
| retained, same camera author | ../RRV2-T12a, task/T12a | QUIESCENT/cleanb94f9db, implementation2b9d1ba. After camera review handoff, resume geometry final gates; provider now resolves its sole shared fixture request. |

Do not recreate retained worktrees or release unmerged leases. ROADMAP T07a/T04b/T20a are in-progress; T12a remains quiescent awaiting its author after camera review. T21b tree removed/lease released, branch retained. Prioritize camera, network and control/teleop. T12a/T12b/T13a are necessary teleop prerequisites; remaining mapping/navigation wait.

## Resolved providers and remaining implementation

T21b merge above resolves T04b REQ1/2, T20a REQ2 and T12a REQ1. T04b/T20a record this exact merge SHA after rebase; T12a still needs its rebase/annotation on resume. No additional shared scaffold card is needed.

T21b defaults remain legacy. Explicit native RRV2_PROTOCOL_MODE0/1/2 and host PolicyOptions provide opted-in negotiation. Shared codecs enforce identities/features/sequence/expiry; native final ACK must drain before active. App consumes optional RRV2_CONTROL_CONFIG_FEATURES only from implemented control owner (absent means0, required0). T04b has not declared production bits yet. Runtime exposes current immutable protocol_identity through bounded control read; raw typed STATE first reaches control, fenced before/after await. Ok(None) admits, Unsupported falls through to estimator, other errors fail; successful raw admission may replace estimator Unsupported but cannot fabricate a calibrated estimate. Control must fence its own callback mutations and keep normal operation failure separate from transport admission.

Runtime activate_config(snapshot,identity) preserves no-arg behavior; typed active matching snapshot/current identity uses fresh protocol_stopped plus pending/motion checks and atomic Session.bind_config preparations. Does not require legacy ready. T04b owns transaction/hash/result correlation and fresh same-revision post-activation STATE before publication.

T04b native checkpointed491d4 (rebased before activec5484c2), implementationcbf1507:65 targetedchecks, all12builds,coord30/ownership17 passed; full844passed/one now-resolved shared boundary assertion. Native fixed4608-byte docs/32-entry non-evicting boot ledger/48KiB total owner budget. Installed partition20KiB, modeled630entries with24existing and126GC reserve; six maximum updates pass. Dual blob+checksummed selector, known-good fallback, stopped motor barrier, unreadable selector disarms, selected config inhibits legacy drive until T05a. Unicode schema and93numeric parity vectors included. Current independent host core:86 targetedtests, bounded retained state, lost RESULT/STATE COMMIT-only retry/expiry, stale await fences, valid NACK/operation failure admitted without closing link, operation result via status/begin. Actual provider integration/feature declaration and full final gates still remain. Early review requested late ABORT/prior-result audit; author working on it.

T20a checkpoint3fcefc43:61 new focusedtests/all12builds/coord30/ownership pass; full817passed/3 known shared SDK errors (now resolved by T21b), no complete pass claimed yet. Firmware adaptive1–2fps, independent bounded JPEG, fixed leases/no-copy, exact header lifetime, optional single-buffer/on-demand evaluation. SDK-completed late sends remain served with separate lateness/pressure; cannot retract sent bytes or preempt SDK. Page now four bounded1/2/4/4s retries then one probe every30s, saturated failure count; success resets normal rate. Actual-page tests cover30s/5min/64probes/pause/no parallel readers. Q007 records whole-device reboot freshness limitation: no truthful boot identity in standalone page; Play resets that window. No thermal claim. Node prerequisite resolvedmain1d4894e, localv26.5.0, T21c owns pinned CI provisioning.

T12a checkpointb94f9db:61 geometrytests/37 unchanged lifecyclecharacterizations/all12/coord30/ownership7 pass; full846passed/one now-resolved shared ownership assertion. Strict snapshot-derived quaternion/FOV/grid/range/floor geometry separate from accumulation. Explicit legacy-unverified no-snapshot adapter retained under mapping contract; configured path never falls back. Binding/reset/carry prevents old geometry under new revision. No physical validation inference.

## Persistent rules and commands

No new scaffolding splits or prerequisite cards; implement minimum complete acceptance, continue same card across sessions, optional follow-ups QUESTIONS. Narrow shared requests use existing contracts owner with explicit quiescence before main metadata amendment/rebase. One unmerged task per lane including blocked/review. Never edit active authors' cards; root edits ROADMAP only until quiescence. One merger; main must stay fixed during independent gate. Inspect each dependent tool result; stop on rebase conflicts and preserve authoritative metadata plus request/handoff history. A failed submitted test/ownership gate gets one correction attempt then blocks; continue other runnable work.

Committed helpers under scripts/agent (not /tmp):

1. Inspect acceptance/diff/decisions; obtain clean QUIESCENT author with all processes exited.
2. Publish ROADMAP review/commit, rebase task onto currentmain.
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`; exactpytest/all12/ownership, clean stable refs. Do not move main until completion/merge.
4. After review and passinggate, `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent`; one guarded merge and uncommitted coordination/proof.
5. Append canonicaldecisions, updatehandoff/questions, validateplan/diff, commit coordination. `git worktree remove ../RRV2-ID` withoutforce; `python3 scripts/agent/coordination.py release ID`; retainbranch.
6. `scripts/agent/new-task.sh ID` seriallycreates/reserves readyworktree, publishROADMAPin-progress anddispatch. Never also directcreate. `rrv2-plan-status.py` showsready/occupied; --card onlyquiescent.

Exactpytest, dummy buildflags and12envs in AGENTS. Fresh isolatedenv via /Users/gbernal/.local/bin/uv Python3.12 +declaredrequirements; nevercopyignoredprivatefiles/environments. Check privateheaderabsence only. Loopbacksallowed; historical17sandboxfalsefailures notproduct. Native/testtools do notvalidatehardware. Coordination30tests; planvalidator67cards/all21lanepairszerooverlap. Q001–3physicalevidence, Q004T09afirmwarediagnosticdelivery, Q005optionalHTTPregistration, Q006laterhostdiagnosticclients, Q007standalonecamerabootidentity are inQUESTIONS.

Resume note: main34c7cd4 before this handoff edit; no root command/gate active. T04b checkpointa323807/implementatione71937d rebased/resumed173f093; actual owner integration must always require correlated raw evidence. Legacy publication adapter may retain pre-raw behavior, but expired/invalidated raw evidence cannot fall back to fresh legacy fields. T20a finalauthorgates ongoing. After camera submits review, assign its author T12a rebase/finalchecks while root independently gates/integrates camera; then prioritize T20b.

Current dispatch before camera integration: T20a is REVIEW/QUIESCENTa736801 (992tests/all12/coord30/ownership7 passed, no processes), ready rootrebase/gate. T12a cleanrebased/resumedc5d80e3 onmaine4d5fba, REQ1 resolvedc32478e; task_worker_t19a nowonlyT12afinalgates. T07a retainedQUIESCENT310aaa1, REQ1 exactshareddeadlinefixtureblocksbehavior; maincc771c1 grants onlypriornetworkdiagnostics_harness.cpp toT07a andsharednative_network_binding.cpp toexistingT21c. T21c createdbasecc771c1, task_worker_t03b assignedoriginalpackaging/CI+exactfixturecompatibility andwheel schemaresource discovery (no validationsemanticschange); allOwns/acceptancemain. T04b stillactive actualintegrationfrom173f093. Q008 recordsunprojectednativeJSONdeadlinefields; owner-local defaults areexplicit, no claimallJSONtimingsapplied. No newcards.
