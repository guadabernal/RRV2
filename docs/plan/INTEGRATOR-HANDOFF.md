# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. No new cards or scaffolding splits. Physical validation is separate and pending. Root is the sole integrator; workers never merge or delegate.

## Accepted state

35 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a, T21d, T20b, T21e, T20c, T16a, T12b and T05a. T21d supplemental M1 is also independently accepted. Canonical decisions through D232; QUESTIONS Q001–Q012. All accepted source/gate/main/merge provenance is in cards and docs/plan/integration/*.json. Completed trees are removed and leases released; branches retained.

Foundation sequence: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP and PHASE0-REPORT retain boundary evidence.

## Immediate continuation

T21d M3 accepted mergea368dc59bf6d1c9ab6f3a6becaaf1251169cd076, source7617822a9909c3077ac690cb15ba0a33518792cc, testedmain3a3ac5fcf4d60834d35b1951251114d5a84802c0. Independent1769 tests/16warnings184.98s/all12/ownership16, stable clean refs; gate41999 completed0. Current T21d.json is M3; initial/M1/M2 proof archives retained. No root gate running. Acceptance committedf9fdadc; T21d tree removed/lease released. T12b M1 assigned immediately, metadata basea7f559b6175ae1bbc6edb9e2d0c674657ade23a4, startup25674369501f8fe25a90f8e999b687cd7ecfa1c7 in RRV2-T12b, mapping lease reserved. Count stays35/67 because supplemental owner work.

T07b retainedQUIESCENT9aac6513 and T05b retainedQUIESCENT85f12c8b have no product changes. REQ-T07b-4 and T05b-1 resolvedM3; shared portions REQ-T07b-5/T05b-2 resolved. T12b M1 must supply real legacy gap/control quality before T07b resumes; T07b must supply native current-session query before T05b resumes. All resolutions/metadata are on main.

| Worker | Next task | State |
|---|---|---|
| task_worker_t19a | T12b M1 | ACTIVE T12b M1 in RRV2-T12b from a7f559b; read M1/exactM3 ports, no broader T05b implementation. |
| task_worker_t06a | T07b | BLOCKED/QUIESCENT retained tree9aac6513; wait T12b M1 accepted SHA. |
| task_worker_t03b | none | M3 accepted; free after tree cleanup/release. |

Priority remains network T06–T09, completed camera goals, and control/standalone teleop T18. Mapping advances for teleop prerequisites; navigation successors wait T15c. Runtime supports three child workers plus root, within user's up-to-four-worker limit. Reuse these workers via followup_task; no child delegation.

## Recent acceptance and request provenance

- T21d M1: source1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a, testedmain3fd2ca1df370779f0db356a2ad05f725ad768a8c, mergeef55489 (use full SHA in requester cards), acceptance2ff4873. Independent1495 tests/16warnings168.58s, all12/ownership28 and actual Plusmode1/CAMmode2 builds6.92s/7.07s. Proofs T21d.json/T21d-opt-in.json; initial proofs archived T21d-initial.json/T21d-opt-in-initial.json. Removed/released. Resolves REQ-T07b-1/-2, REQ-T05a-3 and REQ-T12b-2; owner consumption is still required.
- T20c: sourceba43099110e7f310d29ff6b3ae1f413d5d83722e, testedmainda41acf5698bcb7a6cefad8b7746379cd441ceca, merge3806e4bf0d49decdd58e7275bb5f5e234c47d66d, acceptancea3934a1.1427 tests/all12/ownership6. Camera's five software/tooling cards done; all96 physical matrix cases pending.
- T21e: source16f95aeb43e00d83393af982eb0e9dbf368852c1, testedmain493f1ef00d4fc1f61133586ec47d7c8f82057adc, merge3d981c638629e078f7f6c67fc04f7b86ea6c5270, acceptancec29bf51.1396/all12/ownership7. Fixed-seed bounded application fault harness, stopped-only v1/v2 peer and loopback proxy; no radio emulation claim.
- T20b: source087f6aa7d7c1502bb1c59d143818e85efde0f9db, merged57b8afdbc8010752dfa600d03867133bca566287, acceptanceccde4059.1351/all12/ownership14. Camera viewer, demand-driven1/2fps capture, latest-only queues and registry generation fences; identity association is not HTTP authentication.
- T21d initial: source d5e070fb05fdb19be7b192d24bd1a564ca72ffcd, merge65a9718cbc29fd110d01ffa2d062f8aed0f48138.1257/all12/ownership22 plus2optin. Receipt/Grant/ResetBarrier/recording provider; archived proofs retain exact details.
- Earlier T07a1223/all12, T21c1179/all12, T12a1152/all12, T04b1091/all12 plusoptin, T20a992/all12 and T21b931/all12 plusoptin all have accepted cards/proofs. T21c used one submitted correction for integrator-added ownership metadata characterization; no product assertion was waived.

## Active review notes

T05a original source/request3f95df1 and handoff4713dce are preserved in its card/inbox. Root rebased on a5182b0 with doc-only conflicts resolved from the complete already-copied main checkpoint plus provider resolution; all owned code preserved, only accepted M1 lifecycle fixture added. Active author is now task_worker_t19a, not earlier task_worker_t06a.

Control must finish: native HEALTH only when admitted selected_features bit3; masks0/3 ACK-only STOP, mask15 correlated stopped HEALTH before first grant. Ordinary highest-priority STOP must work before active config/first owner binding. ACK is acknowledgment only; reset/takeover require explicit stronger stopped proof, and an earlier ordinary STOP ACK cannot satisfy a later proof request. Preserve bounded/coalesced sends and captured-generation fencing. MissionControl.stop/halt must not turn local authority TIMEOUT into healthy socket close. Incoming REQ-T07b-3 old pending-ACK >1.5s branch must pause/fault once, inhibit new drive/late resume, keep bounded STOP/correlation and let transport decide death. The native350ms motion/authority limits remain short.

Previously corrected control issues: assigned send under wait_for cancelled the provider and closed healthy delayed links; now local timeout shields bounded retained transport work. Forty repeated STOPs coalesce behind one in-flight send. Nullable test hooks cannot bypass production authority; actual caller binds the arbiter under the motor mutex. Active config/reset/session changes clear eligible STATE observations. Configured remote lease/freshness stricter values are honored, hard350ms ceiling. Actual native owner/host session tests required before final submission. Author development/setup failures are not independent-gate quota.

T12b original request5c2757c/handoff0f8e173 was blocked on runtime NOT_READY classification; accepted M1 now resolves it. Root rebased on a5182b0 preserving owned source and complete card/inbox. Previously deselected real-runtime test now passes. Current62 focused cases include initial IMU/no-pose, out-of-history ToF then good samples on the same connection, staged→active publication, failure atomicity and reset metadata fencing. New MappingState clear preallocates, clears _frames/_history/_typed_generation/_observations/_alignment_lost only on successful changed config/reset, and retains bounded retired-epoch floor. Same-object config binding stays a no-op. Failed allocation/geometry must preserve every old pointer/value.

Estimator invariants: no invented acquisition time/clock alignment; original Stamp/Revision and stream IDs retained. Boot/connection origins are explicit; global world alignment remains unknown, while valid local STATE+IMU evidence can become locally ready. Unknown displacement across loss/gap remains uncertain until a new origin. Bounded128 observation/64KiB retention,64 source identities and128 consumed barriers; strict128-pose history/max250ms interpolation without extrapolation/gap bridging. Config/reset needs trusted stopped proof, atomic preflight and one-time barrier; no fabricated Estimate before a new observation. Mapping epoch/order fences and actual JSONL records tested. Physical calibration remains pending.

T16a correction accepted: original1489-test gate passed but final review found global IDs incorrectly compared across STATE/IMU. Fixed per-stream replay plus independent strict acquired_us publication and epoch fence; current72 owned cases and integrated1567 suite pass. No failed automated-gate quota used. Catalog persists bounded latest revisions atomically; readiness only, no route/authority. Real runtime lacks conservative acquisition-age conversion; Q012 is REQUIRED before production navigation/device-expiry integration. T16b/T17a cards carry the follow-up. No fake converter or small Stamp uncertainty is proof.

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

T05a latest author update:39 focused authority cases and combined activation138 pass; all12/2optin/coord30/ownership14 pass. Full host final run beyond93%, no failures reported; await committed review and explicit quiescence before touching its tree/card. Root reviewed ordinary STOP ACK versus proof-only reset/takeover, capability-gated HEALTH and local TIMEOUT handling; no additional concern identified.

## Immediate M2 coordination update

T12b acceptance d0ca8ae completed and tree removed/released. T05a finalauthor full1533pass/1fail requires exact REQ-T05a-4 historical close assertion migration. Sourceb6e0325/checkpoint00945f8, all12/2optin/39focused/coord30/ownership16 pass. It is BLOCKED/QUIESCENT; copied complete card/inbox to main. Assign existing contracts T21d M2 next, shared-fixture-only; all workers currently quiescent. Initial/M1 proofs archived separately before M2. No root gate running. After M2 independent acceptance rebase/resume T05a, then network T07b and control T05b priority.

M2 is now assigned to task_worker_t03b in existing RRV2-T21d, startup5d2c5af. Root verified retained branch fully merged, reattached and fast-forwarded without reset, reserved contracts ledger, and committed local in-progress startup. Fresh isolated dependency setup required. Main retains initial/M1 done plus supplemental M2 in-progress row. No root gate running; wait author review then independent gate.

M2 final author REVIEW/QUIESCENT8bac9188baf544c2f1256074c66366092beb392e, sourcecfa0893, base9252fcd:1646full/16warnings185.34s, all12/39focused/coord30/ownership3 pass. Root reviewed exact helper/17 branch tests; no production changes. Rebase then independent gate next; hold main through merge.

M2 ACCEPTED source3e2d4cbadfe24eb585515205a79be27e72683df4, testedmainda8674bfb368e170a86b39bbadc74776477b49f1, merge244f8fb31bce00596f2bbeba49317b8f993035f0:1646full/16warnings158.72s, all12/ownership3. Current T21d.json is M2; initial and M1 proofs archived, opt-in proof still explicitly M1 source (none newly needed for fixture-only M2). Remove/release after commit; resume/rebase T05a immediately, sameworker_t19a. No root gate running.

Latest root resumption commit87d5a17 and worker followup: T05a active at97422ff, all other workers quiescent. Preserve existing branch/tree and no provider workaround. No root gate running.

T05a final REVIEW/QUIESCENT83956c575e533773066f30904dc47c1f67684f2d, source97422ff, base87d5a17:1685full/16warnings209.36s, all12/2optin/coord30/ownership15/diff pass. All requests resolved; no implementation changes after provider rebase. Root reviewed full source and remaining proof/timeout changes; independent rebase/gate next, hold main through gate and merge.


### M3 implementation review checkpoint

Root approved public snapshot unknown-displacement clarification in D224/main9be2d83881742b5cbf643d44d3211f598f2eb498; no path/metadata expansion. Active author records resolution in own card. Early read-only reset review sent: recheck stopped evidence/current after both preparations, preserve captured need for restoration, reject async callable commit objects before either commit. These are author-development comments, not submitted-gate failures. No root integration gate running. T12b M1 remains unassigned until independent M3 acceptance; its exact temporary control paths already authoritative on main.


### M3 boundary fixture amendment

Author checkpoint5b9f27b7a7f632fd040ed9c44db4b7d3c3a394b5, implementationb066ddafa51807eb82dd6f39b655c91b13864f10, QUIESCENT:1743pass/1metadatafail, all12/coord30/ownership15 passed. Main now preserves full card/inbox checkpoint and approves exact REQ-T21d-M3-2 ownership characterization in test_phase0_boundaries.py. Need rebase retained provider preserving all product/tests, resolve doc-only conflicts from complete main checkpoint+approval, then resume author for exact fixture+full gates. No independent submitted gate yet; no quota consumed.


M3 resumed after boundary approval17ad98834f3b4f2d257397b1b53999f93fbbb086. Rebased HEAD73d694e4723177a5925acb943b9c3ff92e480eff; all host/contracts/inbox byte-identical to quiescent5b9f27b, only copied doc history/approval/status changed. task_worker_t03b ACTIVE to implement exact metadata fixture and rerun full gates. No other lane runnable until this provider and T12b M1; retained requesters remain quiescent. No root gate running.


M3 author REVIEW/QUIESCENT b345d38f7202796ec6172fcdf3744a0631c60f26, implementationb3a67d9735dc227f9e364db666890f52da69e029, base17ad988. Exact1769 tests/16warnings187.22s, all12/coord30/ownership16/diff pass. Root source/contract/fixture review complete; independent current-main rebase/gate next. Source changes after initial provider are only approved exact boundary characterization plus docs. No unresolved requests; no submitted failure quota used.


### T12b M1 development review checkpoint

Worker_t19a ACTIVE in RRV2-T12b from a7f559b/start2567436. Five owned production modules changed (~166 lines) plus ongoing tests in test_time_frames.py; no submission/gate yet. Root reviewed early algorithm/control diff. Preserve uncalibrated/noencoder timestamp no-op, strict direct Odometry and typed500ms semantics. Owner corrected optional-token sentinel so captured initialNone cannot bypass gap→reset→anchor cancellation fences; first133 focused compatibility cases pass. Earlier six local fixture failures from dataclass default_factory under Session.__new__ were fixed with class defaultNone plus explicit omitted-argument sentinel, no external provider request/no submitted quota. Direct MappingState.reset preserves in-place trajectory identity; optional prepare_reset preallocates fresh state. Real connection/scheduled-resume/negative tests still being added. T07b/T05b remain quiescent request-only; contracts worker free.
