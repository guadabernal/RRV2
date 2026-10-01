# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. No new cards or scaffolding splits. Physical validation is separate and pending. Root is the sole integrator; workers never merge or delegate.

## Accepted state

35 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a, T21d, T20b, T21e, T20c, T16a, T12b and T05a. T21d supplemental M1, M2, M3 and M4 are also independently accepted. Canonical decisions through D239; QUESTIONS Q001–Q012. All accepted source/gate/main/merge provenance is in cards and docs/plan/integration/*.json. Completed trees are removed and leases released; branches retained.

Foundation sequence: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP and PHASE0-REPORT retain boundary evidence.

## Immediate continuation

T21d M5 is ACTIVE: worker_t03b, `/Users/gbernal/dev/RRV2-T21d`, task/T21d, base ec943f9de739806ad5834bbce46d688a9400086d, startup e888b9f. Contracts lease reserved. Exact REQ-T07b-7 fixture migration only; original T21d stays done, supplemental M5 row tracks live status. Previous current proof archived as T21d-M4.json. Fresh env/fullhost/all12/coordination/ownership then root independent rebase/gate required. D240 latest decision. No root gate running.

T07b BLOCKED/QUIESCENT at23f71aceed3627898bf3d01b5f9f656b67b34b25, tree clean, basefa292c2. All four owned product paths, two owned test files and full card/inbox must survive rebase byte-for-byte. REQ1–6 resolved, exact REQ7 mirrored to main. Full author1828passed/32shared failures preceded final cause/deadline refinements; focused final tests pass, all12+2optin builds pass. No independent submission/quota used. Add approved native KEEPALIVE marker1 only on explicit resume after accepted M5. Fix stale 28-byte comment to actual public MEASUREMENT.size56. Then rerun final fullhost/all12/2optin/ownership/coordination.

T05b stays BLOCKED/QUIESCENT85f12c8b7e38ea3550a97f86a20aecea81cd5503, request-only, until T07b native query independently accepted. REQ1 and REQ2 docs/SDK resolved by T21d M3; query consumer still required.

| Worker | Assignment | State |
|---|---|---|
| task_worker_t03b | T21d M5 | ACTIVE exact provider. |
| task_worker_t06a | T07b | BLOCKED/QUIESCENT23f71ac pending M5. |
| task_worker_t19a | T05b retained; temporary read-only T07b host audit | No edits/tests/builds; report then QUIESCENT. |

After M5 acceptance resolve REQ7 with merge SHA; rebase/resume T07b. After T07b acceptance resolve native query request, rebase/resume T05b and start new T08a concurrently. Follow exact dependencies for all later cards. Camera software/tooling complete; physical measurements pending. Runtime allows three children plus root; reuse workers without child delegation. No new cards or scaffolding splits.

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

## Current T07b source review

Latest23f71ac includes actual owned host/native regressions, public56-byte typed ToF offsets, bounded command/preparation slots and reader pins, callback delivery outside preparation, total negotiation deadline and captured cause reporting. Root reviewed source; earlier concrete issues were corrected before checkpoint. Native read-only frozen01fed2b review found no product defect. New independent host read-only review of23f71ac is running. No review result substitutes for final consumer gate.

REQ7 is narrow shared expectation migration: native HELLO exact masks select absent/0 versus1 KEEPALIVE marker; actual old/new legacy ACK test selects existing HOST_DEADLINES_VERSION. Preserve capability and identity assertions, no pre-drain STOP reservation, one post-drain STOP, sticky ACK fault, bounded10s idle. Current M4 negotiation assertion already passes; no timing-origin request. All exact requirements live in main T07b/T21d cards.

### Frozen23f71ac independent host review (worker_t19a, read-only)

Reviewer is QUIESCENT, no edits/tests/builds. Source-derived cases sent to T07b author for post-M5 reproduction: authenticated valid frame at9s followed by3s response drain may falsely hit10s idle because accept refreshes receipt only after awaited processing; separate validated receipt from response completion. Also mixed disposition send→awaited delivery/effect→later preconstructed send can be overtaken after preparation release. Real current NegotiatedPolicy emits single actions; public Disposition permits up to8 without order restriction. Evaluate exact support, preserve inline ordering and bounded cleanup, avoid speculative provider expansion. Author must reproduce actual defect and add owned regression on resume. No independent submission quota consumed; stale ToF28-byte comment also pending correction.
