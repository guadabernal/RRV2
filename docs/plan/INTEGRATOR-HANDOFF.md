# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. No new cards or scaffolding splits. Physical validation is separate and pending. Root is the sole integrator; workers never merge or delegate.

## Accepted state

36 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a, T21d, T20b, T21e, T20c, T16a, T12b, T05a and T07b. T21d supplemental M1, M2, M3, M4, M5 and M6 are also independently accepted. Canonical decisions through D251; QUESTIONS Q001–Q012. All accepted source/gate/main/merge provenance is in cards and docs/plan/integration/*.json. Completed trees are removed and leases released; branches retained.

Foundation sequence: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP and PHASE0-REPORT retain boundary evidence.

## Immediate continuation

T07b accepted merge `f62119dbe6be09b6838ff113b89fc8aef98b8b87`, source58b38f7c05c34a110f9131718f55bee1d31478ed, testedmain5525e621ea594ae2763ed7143a1191511bf79c65. Independent1902 tests/16warnings244.95s/all12/ownership8, stableclean; root gate7376 completed0. Actual Plusmode1/CAMmode2 separately passed7.74s/7.69s, proofT07b-opt-in.json. One inspected status-only rebase conflict; all eight submitted files verified byte-identicala3009944. Accepted consumer includes all review corrections. No independent failure quota used.

T07b acceptance committed1ce9448; tree removed/lease released. Current workers:

- worker_t03b: QUIESCENT, T21d M6 accepted merge5d1d9bd5e52043e348e1bd978ffa8bbda16ac36f, source34718377ccf2b2f4fb8b075857e5895cbf9cf10b, testedmain1ca6d004fdd3457395e7c3c486decaa308aff767; independent1904/16warnings301.67s/all12/ownership4 stableclean. Gate4129 completed0. Earlier gate52911/0f63851b terminated143 because author amended handoff wording after start; restarted full gate, no accepted stale proof/product-failure quota. Commit acceptance, remove/release tree. T21d.json=M6; previous M5 archived. D251 latest.
- worker_t06a: T08a QUIESCENTd7ceb341 request-only. Both requests now resolved: M6 SDK provider merge above, exact native query fixture grant2a2f286. Rebase retained tree preserving full request/inbox/new Owns, then resume actual reconnect implementation. Originalbase1ce9448/start3319c888.
- worker_t19a: T05b ACTIVE after REQ3 grant59d5b68. Retained tree rebased base59d5b68, source03e089e2bfc0b3af13157625b1ab2de79e11bf7a, resumestart3d7195e, main2af9f38 publishes. Two card-only conflicts restored complete main, all product/tests/inbox byte-identicalc25d7f74. Prior partialsourcefa79aa4 has native/host demand, per-profile config/reset guard, only2newtests. Must finish actual native/runtime failure/cancellation/rate/TTL/expiry/concurrency tests and all gates; no submission quota used. Focused176passed/2 exact mapping reset expectations are assigned under REQ3. Grant only those two gap_reset_anchor branches/strict declaration expectation tests; no other mapping edits. T12b done/transitive prerequisite and futuremapping gated/disjoint. All3requests resolved. D250 latest decision.

T08a SDK nuance remains: pinned Arduino2.0.17 package3.20017.241212+sha.dcc1105b WiFiGeneric.cpp:1036,1079–1095 has one static first_connect retry even with autoReconnect(false). Root verified source. Approved one application-owned recurring schedule containing at most that bootstrap subattempt within fixed association/IP window, no overlapping app begins/deadline extension; subsequentSDK recurringretry off. Need actual cancellation via public disconnect(false,false), never erase/radiooff/TCP-drivenradio teardown. Software tests are not RF timing proof.

T21d M5 accepted merge72270ec9bd961fec08e4cd2f2bb974c5296afa93, sourcef95199f9e1867664ea51e63c902df0c26005fe79, testedmain62b553912e9d9fa38b316b4c50a2a354158a6bee; independent1867/all12/ownership8. Acceptancea1cfdd9; tree removed/lease released. T21d.json=M5 with prior proofs archived. D250 latest canonical decision. No root gate running. Continue until nothing runnable; no new cards.

## Recent acceptance and request provenance

- T21d M1: source1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a, testedmain3fd2ca1df370779f0db356a2ad05f725ad768a8c, mergeef55489 (use full SHA in requester cards), acceptance2ff4873. Independent1495 tests/16warnings168.58s, all12/ownership28 and actual Plusmode1/CAMmode2 builds6.92s/7.07s. Proofs T21d.json/T21d-opt-in.json; initial proofs archived T21d-initial.json/T21d-opt-in-initial.json. Removed/released. Resolves REQ-T07b-1/-2, REQ-T05a-3 and REQ-T12b-2; owner consumption is still required.
- T20c: sourceba43099110e7f310d29ff6b3ae1f413d5d83722e, testedmainda41acf5698bcb7a6cefad8b7746379cd441ceca, merge3806e4bf0d49decdd58e7275bb5f5e234c47d66d, acceptancea3934a1.1427 tests/all12/ownership6. Camera's five software/tooling cards done; all96 physical matrix cases pending.
- T21e: source16f95aeb43e00d83393af982eb0e9dbf368852c1, testedmain493f1ef00d4fc1f61133586ec47d7c8f82057adc, merge3d981c638629e078f7f6c67fc04f7b86ea6c5270, acceptancec29bf51.1396/all12/ownership7. Fixed-seed bounded application fault harness, stopped-only v1/v2 peer and loopback proxy; no radio emulation claim.
- T20b: source087f6aa7d7c1502bb1c59d143818e85efde0f9db, merged57b8afdbc8010752dfa600d03867133bca566287, acceptanceccde4059.1351/all12/ownership14. Camera viewer, demand-driven1/2fps capture, latest-only queues and registry generation fences; identity association is not HTTP authentication.
- T21d initial: source d5e070fb05fdb19be7b192d24bd1a564ca72ffcd, merge65a9718cbc29fd110d01ffa2d062f8aed0f48138.1257/all12/ownership22 plus2optin. Receipt/Grant/ResetBarrier/recording provider; archived proofs retain exact details.
- Earlier T07a1223/all12, T21c1179/all12, T12a1152/all12, T04b1091/all12 plusoptin, T20a992/all12 and T21b931/all12 plusoptin all have accepted cards/proofs. T21c used one submitted correction for integrator-added ownership metadata characterization; no product assertion was waived.

## Review state

No current submission or independent root gate. T21d M6 author gates run; T05b implementation continues; T08a request-only branch waits its provider. T07b final review corrections are accepted, not outstanding. Submitted-gate correction quota has not been used for these active cards.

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

## Accepted T07b review outcomes

Two source-reviewed cases were reproduced on old code and corrected before accepted1902-test gate: validated receipt now refreshes link before response drain, separately from owner/stream acceptance; mixed disposition callbacks before later preconstructed sends reject nested sends BUSY before reservation under a bounded callback budget. Terminal deliveries may await replies. Current/replaced/malformed fences and public56-byte ToF prefix are tested. Native canonical heartbeat and active-v2 generation query have actual-source/opt-in build proof. No remaining T07b review correction or provider request.

## T08a fixture scope

Exact existing network diagnostics_harness.cpp/liveness_harness.cpp retry assertions/setup and query/query-exhaustion retry identity setup in test_host_heartbeat_native.py are main-granted. Preserve diagnostics, liveness, STOP, heartbeat, boot/session/generation checks. Shared foundation2s assumptions remain read-only; request only a concrete failure from actual chosen policy. The demonstrated missing SDK disconnect fake is M6. No other SDK/provider seam granted.

### Root-only metadata check environment

After T08a ownership amendment, main boundary suite91passed2.53s using a new isolated ignored `host/.venv-fleet/integrator` environment installed by `UV_PROJECT_ENVIRONMENT=host/.venv-fleet/integrator /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`. Main's pre-existing host/.venv is Python3.9: accidental initial boundary invocation there produced11 environment failures/80passes (unsupported union/StrEnum). It was left unchanged; no source/test fixes. All prior independent gates used their task-local Python3.12 environments, unaffected. For root-only future checks use the new integrator environment; task gates retain the exact AGENTS command in their own locked environments.


## Current resumption override

M6 acceptance committed44e6edc, tree removed and contracts lease released. T08a rebased onto44e6edc and explicitly resumed in its retained worktree after two inspected card-only conflicts; decision inbox unchanged fromd7ceb341, no product existed. Both requests resolved. worker_t06a owns actual network implementation; worker_t19a continues T05b final audit/gates (owned demand suite23passed; earlier focused344passed/one delayed_drain STATE wait failure passed immediately in isolation, retained for full regression review). worker_t03b quiescent/unassigned. No root gate currently running. After explicit QUIESCENCE no worker edits/amends or commands are permitted during integration; M6 handoff-only amendment invalidated a gate and required full restart.

## T05b pre-submission audit continuation

Author sourcefa5c66e passed all12 builds71.776s plus Plusmode1 7.077s/CAMmode2 7.506s, coordination30/ownership12. First full author run `/tmp/rrv2-t05b-full.log`:1891passed/3failed/38errors/16warnings333.86s; not a submitted independent gate.38 errors are transitive demand.h esp_timer.h inclusion in legacy public sensor service header;3 failures are blanket pending-WELCOME rejection before historical reset proof tests. Root requested owned layering and precise safety-pending audit before any shared request. Keep original log intact.

Root and read-only reviewer worker_t03b confirmed actual expiry bug: short legacy demand, first OFF fails transiently (including real transport AdmissionError while link remains open), task exits with uncertain empty book; no retry after contention clears. Root reproduced on actual Session/Demands: on/off only, sensors_onTrue, peer/taskdone/uncertainTrue after400ms. Author assigned bounded automatic reconciliation plus transient/persistent/replacement tests, truthful nonzero minimum-rate rejection where actual applied acquisition rate is unavailable, and real takeover preservation regression. These are pre-submission fixes; no correction quota used. Reviewer otherwise found no additional native lifecycle/bounds blocker and is QUIESCENT. T08a implementation active. Root not running a gate; main may advance for coordination until a stable gate starts.
