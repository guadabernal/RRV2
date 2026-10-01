# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. No new cards or scaffolding splits. Physical validation is separate and pending. Root is the sole integrator; workers never merge or delegate.

## Accepted state

35 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a, T21d, T20b, T21e, T20c, T16a, T12b and T05a. T21d supplemental M1, M2, M3 and M4 are also independently accepted. Canonical decisions through D239; QUESTIONS Q001–Q012. All accepted source/gate/main/merge provenance is in cards and docs/plan/integration/*.json. Completed trees are removed and leases released; branches retained.

Foundation sequence: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP and PHASE0-REPORT retain boundary evidence.

## Immediate continuation

T21d M4 accepted mergef96dbea4d0f596c4474b4e77d0cf59d8f7725c52, source08c87c9c9e2ee468dc1f9b613394d03185c99194, testedmainc9a61a8fd2a6a97448837b8c533a36c1f81f33a4. Independent1833 tests/16warnings189.07s/all12/ownership5, stable clean refs; gate14137 completed0. Current T21d.json is M4; initial/M1/M2/M3 proofs archived. No product code or new opt-in build claim. REQ-T07b-6 resolved; no root gate running. Acceptance committedfa292c2; T21d tree removed/lease released. Root rebased T07b source onto fa292c2, resolving two card-only conflicts from complete authoritative main. All four owned production paths/inbox byte-identical to c541b09a; rebased source01fed2b. Local/main status setin-progress for explicit worker resumption.

T07b source checkpointc541b09a2989c240686e6fae080122855b628685 is unfinished and now ACTIVE after rebase01fed2b. Preserve its four owned product paths and full card/inbox on rebase. Initial targeted62passed/3failed (two M4 cases now resolved, one local message mismatch corrected but not rerun). Needs owned actual tests/native compilation/policy reservation audit and all gates. T05b remains quiescent85f12c8 until accepted T07b current-session query.

| Worker | Next task | State |
|---|---|---|
| task_worker_t06a | T07b | ACTIVE resumed01fed2b/basefa292c2; REQ1–6 resolved, real implementation unfinished. |
| task_worker_t19a | T05b | BLOCKED/QUIESCENT85f12c8; wait accepted T07b query. |
| task_worker_t03b | none | M4 QUIESCENT/accepted; free after tree cleanup/release. |

Priority remains network T06–T09, completed camera goals, and control/standalone teleop T18. Mapping advances for teleop prerequisites; navigation successors wait T15c. Runtime supports three child workers plus root, within user's up-to-four-worker limit. Reuse these workers via followup_task; no child delegation.

## Recent acceptance and request provenance

- T21d M1: source1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a, testedmain3fd2ca1df370779f0db356a2ad05f725ad768a8c, mergeef55489 (use full SHA in requester cards), acceptance2ff4873. Independent1495 tests/16warnings168.58s, all12/ownership28 and actual Plusmode1/CAMmode2 builds6.92s/7.07s. Proofs T21d.json/T21d-opt-in.json; initial proofs archived T21d-initial.json/T21d-opt-in-initial.json. Removed/released. Resolves REQ-T07b-1/-2, REQ-T05a-3 and REQ-T12b-2; owner consumption is still required.
- T20c: sourceba43099110e7f310d29ff6b3ae1f413d5d83722e, testedmainda41acf5698bcb7a6cefad8b7746379cd441ceca, merge3806e4bf0d49decdd58e7275bb5f5e234c47d66d, acceptancea3934a1.1427 tests/all12/ownership6. Camera's five software/tooling cards done; all96 physical matrix cases pending.
- T21e: source16f95aeb43e00d83393af982eb0e9dbf368852c1, testedmain493f1ef00d4fc1f61133586ec47d7c8f82057adc, merge3d981c638629e078f7f6c67fc04f7b86ea6c5270, acceptancec29bf51.1396/all12/ownership7. Fixed-seed bounded application fault harness, stopped-only v1/v2 peer and loopback proxy; no radio emulation claim.
- T20b: source087f6aa7d7c1502bb1c59d143818e85efde0f9db, merged57b8afdbc8010752dfa600d03867133bca566287, acceptanceccde4059.1351/all12/ownership14. Camera viewer, demand-driven1/2fps capture, latest-only queues and registry generation fences; identity association is not HTTP authentication.
- T21d initial: source d5e070fb05fdb19be7b192d24bd1a564ca72ffcd, merge65a9718cbc29fd110d01ffa2d062f8aed0f48138.1257/all12/ownership22 plus2optin. Receipt/Grant/ResetBarrier/recording provider; archived proofs retain exact details.
- Earlier T07a1223/all12, T21c1179/all12, T12a1152/all12, T04b1091/all12 plusoptin, T20a992/all12 and T21b931/all12 plusoptin all have accepted cards/proofs. T21c used one submitted correction for integrator-added ownership metadata characterization; no product assertion was waived.

## Active review notes

No active submission. T12b M1 author and read-only reviewer are QUIESCENT. Root reviewed the final source and independently passed gates. Three review corrections are accepted: captured explore timeout cleanup, ACK expiry independent of localization hold without duplicate STOP, and group-forward token/handle retention. Two original author compatibility failures were fixed in owned implementation, never shared fixtures; no submitted independent failure quota used.

## Accepted behavior constraints

T21d M1 defines v2 heartbeat bit9, legacy HELLO bit5, canonical post-startup WELCOME with zero ancillary fields. Native v2 consumes it with ACK and no control/STOP. Legacy consumer/advertisement belongs to T07b. Host policy heartbeat(context,command_seq) reserves one5s correlation/eight retired IDs and returns placeholders for normal sealing; transport owns actual seq/cadence/serialization/current generation. Old host/new native10s idle expiry is explicitly retained, not hidden interoperability. Generous host defaults remain T07b. Native selected_features is overwritten by current admitted policy; metadata proves no authority. Sample estimator/mapping NOT_READY is nonfatal receipt only; control/stale/failed/malformed outcomes and identity fences unchanged.

T07a network deadlines:5s connect,5s independent handshake,5s send no-progress,10s peer silence. Positive writes only renew send progress; complete authenticated current fresh sequence frames only renew liveness. Outbound telemetry/keepalive never renew leases. TCP keepalive5/2/3 supplements application deadlines. Native config projects connect only; Q008 requires explicit semantics before claiming configurable write/idle/heartbeat projection.350ms lease/500ms command age unchanged.

T21d initial: assigned callback follows actual sealing before writer handoff, registration not delivery/authority. Cancellation after reservation closes only captured assigned-send path; omitted callback compatibility Q011 remains. Structural Grant/ResetBarrier are not stopped proof. Authority feature bit2 requires stamp/config/HEALTH. Recording binds captured current owner, preserves stamps/revisions and flushes JSONL; not fsync or async storage.

T04b config:4608 canonical-byte docs,32 non-evicting transactions,48KiB owner/20KiB NVS model. Dual slots/checksummed selector/stopped barrier; invalid recovery disarms. Host16 peers/32 IDs each/8MiB; correlated durable RESULT plus fresh matching raw STATE precede atomic publication. Pre-activation raw STATE zero revision prevents dependency cycle. Configuration never grants authority. Physical flash/calibration evidence pending.

T12a geometry comes only from active snapshot;64 rays max, unknown sensor/grid rejected, base z=0 planar floor is documented. Explicit no-snapshot legacy-unverified compatibility remains Q010; configured mapping never silently falls back.

Camera: bounded1–2fps independent capture/delivery, latest-only consumers, recovery probes after short retries, immutable registry generations. HTTP association is not identity authentication. SDK calls cannot be preempted. Whole-device standalone counter reuse needs explicit Play under Q007; no fabricated boot proof. Thermal/heap/power/radio measurements remain unknown. T20c tools record genuine client interruption/recovery evidence; fake EOF is not SDK/physical evidence.

## Integration commands and safeguards

Use committed scripts/agent helpers, not /tmp helpers (logs in system temp are fine):

1. Read card, diff and inbox; require clean explicit author QUIESCENCE and no running author tests. Root edits only ROADMAP while an author is active.
2. Publish review/commit, rebase task on main. Inspect every conflict; preserve authoritative metadata and all handoffs. Never reset or force anything.
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`. Hold main fixed until gate and merge finish. Exact host, all12 and ownership; stable refs required.
4. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent` merges once and leaves done/card/proof uncommitted. Append accepted decisions/questions/handoff; validate/diff and commit. `git worktree remove ../RRV2-ID` without force, then `python3 scripts/agent/coordination.py release ID`; keep branch.
5. `scripts/agent/new-task.sh ID` serially reserves/creates eligible new work. Publish ROADMAP then assign worker. Retained blocked trees are rebased/resumed, not created again. `rrv2-plan-status.py` reports readiness/occupied lanes; --card only quiescent.

A failed submitted independent gate gets one correction; repeated failure blocks with evidence. Do not count author development/environment fixes as that quota. Do not skip failed assertions or physical evidence. No new scaffolding cards. Supplemental accepted-owner maintenance uses INTEGRATION.md workflow with old proofs archived and initial accepted dependency status retained; requests remain blocked until new acceptance SHA.

Exact AGENTS host command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`. Fresh tree setup: `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`. Exported requirements alone omit project and break CLI subprocess imports; also install editable project if using exports. Never copy another environment/private file. Node26.5.0 is required for camera browser tests. Loopback access is available; historical17 sandbox failures are not defects.

All12 environments and exact dummy credential flags are in AGENTS/gate helper; never upload. For changed opt-in protocol/native behavior independently also build Plus rrv2 mode1 and CAM rrv2_cam mode2 with the same dummy flags plus RRV2_PROTOCOL_MODE. Coordination suite30 tests; plan67 cards/all21 lane-pair overlaps zero. Re-run coordination tests when scripts change; validate plan every integration.

Questions: Q001–3 deployed calibration/physical/GUI; Q004 required diagnostic LOG delivery T09a; Q005 optional camera route cleanup; Q006 diagnostics client surface T09b/T18; Q007 camera boot; Q008 policy projection; Q009 config API exposure T18; Q010 legacy mapping retirement; Q011 optional omitted-callback cancellation cleanup; Q012 required real acquisition-age conversion before navigation integration.

## T07b unfinished source review for resumption

Root read-only audit c541b09a: public typed measurement prefix is feature_wire.MEASUREMENT `<QQII32s>`=56bytes, not current provisional28; worker already marks offset verification unfinished. Policy-generated begin/tick/received dispositions need reservation contention audit before _execute slot; preserve early incoming receipt/HEALTH delivery while a write drains. Sent both to quiescent worker for later resumption, not authorization to edit during M4. Author owns new actual-source tests and all gates after provider acceptance.

## Current active T07b review checkpoint

Worker_t06a ACTIVE from resumestart885e66a/source01fed2b/basefa292c2, current main ee4199f before this note. All six requests resolved; no root gate. Must finish actual host/native implementation and tests, not submit prior checkpoint as complete. Root added cause-reporting review: idle timeout must use owned diagnostics/error hook to distinguish reason3 timeout from default5 ordinary disconnect, with captured-link cause tests. Existing public diagnostics supports this; no shared hook needed. Prior public typed ToF56-byte prefix and policy reservation contention notes remain.

Worker_t19a performed bounded READ-ONLY frozen01fed2b native review and is QUIESCENT: no production defect identified in query/legacy heartbeat. Active-v2 gates/false unchanged outputs, generation exhaustion/reuse/retirement-beforecallbacks and canonical authenticated fresh no-STOP heartbeat fit accepted contracts. New actual-source native test file and all builds were not yet present in frozen checkpoint; active author must supply them. No tests/builds/edits by reviewer; no independent-gate failure quota consumed. Worker_t03b QUIESCENT after M4 acceptance, available for bounded independent work.

### Active T07b continuation details

Worker_t06a continues source on top of885e66a; no submission or root gate yet. New owned test_host_liveness.py/test_host_heartbeat_native.py are being added. Author reports81 targeted compatibility cases passed before latest refinements. Public MEASUREMENT.size replaces typed ToF offset. Slot preparation barrier now releases at first writer handoff so incoming HEALTH/receipts remain processable while drain holds the command slot. Root flagged waiting-policy Slot lifetime and mixed send/delivery callback deadlocks; author added reader pins and releases preparation before owner callbacks, with paused-seal cancel/failure, mixed callback and bounded contender/replacement tests under development. Idle timeout preserves reason3 on captured link; ordinary EOF stays5; tests add cause/generation checks. Native frozen audit passed read-only as above, but real scenarios/builds still await author result. Do not treat unfinished source as accepted.

### Latest network deadline review

Author reports _policy_step now labels its outer evaluation/preparation timeout as captured reason3 before cleanup, with explicit test pending; owner delivery runs outside that operation timeout. It is also retaining the initial public ProtocolContext total negotiation deadline and checking it in maintenance/before later actions so delayed drain cannot release a stale negotiation barrier. No private policy deadline read/new interface. Root warned that M4 shared strict5s lower-bound timing starts just before STOP-trigger ACK, slightly after negotiation began: do not stretch real deadlines to fit that assertion; reproduce first and request only an exact timing-origin clarification if it actually fails. No such new request exists yet. Full host/all12/optin gates still pending.

### Latest author gate: pending exact REQ7

Worker_t06a reports full author1828passed/32failed/16warnings305.95s, all12 plus actual Plusmode1/CAMmode2 builds passed. Failures are only three shared families: foundation/native_network_binding.cpp:147 old HELLO==7, fixtures/wire/native_callers.cpp:129/132 old HELLO masks (now missing required bit5), and control/test_authority.py::test_actual_legacy_ack_fault_does_not_kill_live_transport expecting pre-drain STOP reservation plus silent-close within3s. These require exact legacy/new assertion migration through existing T21d M5, not product capability suppression/deadline changes. Latest owned/native/negotiated-runtime35passed; M4 timing passed concretely, so no timing-origin request. Author is preparing precise bundled REQ7/source checkpoint and quiescence; do not copy active card/inbox or start provider until that arrives. Worker_t03b has heads-up only, remains UNASSIGNED/QUIESCENT. Root asked owned follow-up to preserve TimeoutError through _execute so post-drain _check_negotiation does not become generic reason4; record/fix on resumption, no need to rerun full before request checkpoint. No submitted independent-gate quota used.

## Authoritative latest checkpoint — T21d M5 assigned

T07b BLOCKED/QUIESCENT at23f71aceed3627898bf3d01b5f9f656b67b34b25, clean, no processes. Complete own card/inbox copied to main; REQ1–6 resolved, REQ7 pending. Full author1828passed/32shared failures preceded final cause/deadline refinements; final focused tests pass, all12+2optin builds passed, final full rerun required. No independent submission quota consumed. Preserve all four product paths, two new owned tests and inbox byte-for-byte on rebase. Native marker1 authorized only after provider.

T21d M5 exact request scope assigned; original done dependency retained. Archive T21d-M4.json now preserves preceding gate. Reattach fully merged retained branch/ff-only main and reserve contracts; worker_t03b assigned after startup. T07b/T05b stay quiescent. After M5 acceptance resolve REQ7, rebase/resume T07b; then T05b and new T08a in parallel. No root gate running. D240 is latest canonical decision.
