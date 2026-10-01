# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. No new cards or scaffolding splits. Physical validation is separate and pending. Root is the sole integrator; workers never merge or delegate.


## Accepted state

42 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a, T21d, T20b, T21e, T20c, T16a, T12b, T05a, T07b, T08a, T05b, T11a, T08b, T11b and T09a. T21d supplemental M1, M2, M3, M4, M5, M6, M7, M8, M9, M10, M11 and M12 are also independently accepted. Canonical decisions through D314; QUESTIONS Q001–Q014. All accepted source/gate/main/merge provenance is in cards and docs/plan/integration/*.json. Completed trees are removed and leases released; branches retained.

Foundation sequence: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP and PHASE0-REPORT retain boundary evidence.

## Immediate continuation (latest, supersedes historical checkpoints below)

42/67 cards and T21d M1–M13 accepted. Main now includes M14 exact ownership grant and M1 review metadata; no root integration gate is running. Canonical decisions D001–D314, questions Q001–Q014. Read the final dated entries in cards for full evidence; historical WIP prose is retained as history.

- Contracts worker_t03b: ACTIVE T21d M14, existing tree/branch, rebased clean to20fa89abe5019a96da981a78847e03f960d52c75 on approved6c7d827639a1948ec05cdaca790785e906ae7c2a. REQ-T21d-M14-1 adds only foundation/test_phase0_boundaries.py strict canonical two-path exception and negatives to the eleven assigned runtime/mapping provider paths. Two inspected card-only conflicts retained full request/grant; inbox byte-identical. No blanket historical Owns permission. Full provider gates remain required; no new scaffold/card. Current main ownership metadata needs this characterization before root's next full suite, so do not charge M1 for a known coordination-provider failure. Initial card remains done; M14 supplemental in-progress.
- Network worker_t06a: limited T09b private backpressure.py/test_backpressure.py/card/inbox only. Thirty focused tests pass; preparing clean incomplete checkpoint. No transport/server.py, liveness.py, registry or runtime edits while M14 owns those callers. REQ1/2 await accepted M14. Keep actual integration/scale/STOP/session fences and full gates required.
- Control worker_t19a: T11b M1 REVIEW/QUIESCENT at ee85069b744915b7daa848a067eb8698e57ecd7c, frozen source d77fc6e131611653bf5615f8e5d2e47373e4171d/base5d9fc8d1f86b9f071e817a6f61271858dea2a6e4. Author2485tests16warnings418.96s/all12 77.932s/Plusmode1 7.919s/CAMmode2 8.110s/coord30/ownership10 clean. Production unchanged from previously reviewed e33dc; own test consumes accepted M13 guard/alias. Root source review finds no additional blocker. Rebase and independently gate after M14's ownership characterization is accepted. Prior proofs archived, no submitted failure quota used.
- Mapping T13a retained BLOCKED/QUIESCENT at033f50b0ab53d8c945a22d62cd2c8ce043b6b565, pure kernel source5b1ec719a66e90c284008244adc44748f3218b84.208focused/43new sanitizer-oracle tests, no complete-card acceptance. Service remains inert/no API marker. REQ2 resolved acceptedM13c2fce477; REQ1 awaits M1 merge. After M1 accepted, resolve request, rebase and assign same worker actual configured native service integration/full gates, then T11c→T18.

Continue until nothing runnable. Hold main fixed only once root gate starts through opt-ins/merge. Contracts/network independent edits can continue. No resets/pushes/secrets/hardware.

## Recent acceptance and request provenance

- T21d M1: source1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a, testedmain3fd2ca1df370779f0db356a2ad05f725ad768a8c, mergeef55489 (use full SHA in requester cards), acceptance2ff4873. Independent1495 tests/16warnings168.58s, all12/ownership28 and actual Plusmode1/CAMmode2 builds6.92s/7.07s. Proofs T21d.json/T21d-opt-in.json; initial proofs archived T21d-initial.json/T21d-opt-in-initial.json. Removed/released. Resolves REQ-T07b-1/-2, REQ-T05a-3 and REQ-T12b-2; owner consumption is still required.
- T20c: sourceba43099110e7f310d29ff6b3ae1f413d5d83722e, testedmainda41acf5698bcb7a6cefad8b7746379cd441ceca, merge3806e4bf0d49decdd58e7275bb5f5e234c47d66d, acceptancea3934a1.1427 tests/all12/ownership6. Camera's five software/tooling cards done; all96 physical matrix cases pending.
- T21e: source16f95aeb43e00d83393af982eb0e9dbf368852c1, testedmain493f1ef00d4fc1f61133586ec47d7c8f82057adc, merge3d981c638629e078f7f6c67fc04f7b86ea6c5270, acceptancec29bf51.1396/all12/ownership7. Fixed-seed bounded application fault harness, stopped-only v1/v2 peer and loopback proxy; no radio emulation claim.
- T20b: source087f6aa7d7c1502bb1c59d143818e85efde0f9db, merged57b8afdbc8010752dfa600d03867133bca566287, acceptanceccde4059.1351/all12/ownership14. Camera viewer, demand-driven1/2fps capture, latest-only queues and registry generation fences; identity association is not HTTP authentication.
- T21d initial: source d5e070fb05fdb19be7b192d24bd1a564ca72ffcd, merge65a9718cbc29fd110d01ffa2d062f8aed0f48138.1257/all12/ownership22 plus2optin. Receipt/Grant/ResetBarrier/recording provider; archived proofs retain exact details.
- Earlier T07a1223/all12, T21c1179/all12, T12a1152/all12, T04b1091/all12 plusoptin, T20a992/all12 and T21b931/all12 plusoptin all have accepted cards/proofs. T21c used one submitted correction for integrator-added ownership metadata characterization; no product assertion was waived.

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

## T05b accepted source review before gate

Corrected expiry reconciliation stays in one captured task with50ms→1s capped retry, truthful uncertainty and exact book cleanup; typed success clears uncertainty and new short demand resets old retry timing. Transient/persistent/replacement/close tests plus actual negotiated takeover keep mapping demand. Nonzero host minimum rate is NOT_READY without applied acquisition evidence; native local rate uses live owner config. Public sensor header no longer imports hardware-time dependency, and reset distinguishes harmless WELCOME/SENSORS from pending motion/STOP/config. All shared adapter/reset assertions remain unchanged. Read-only reviewer found no remaining blocker in sourced53833a.

## Current scheduling constraints

T09a cleanup/release complete after acceptance794ab29. `new-task.sh T09b` made no tree/branch/lease: it correctly reports historical T21d transport/server.py ownership overlap while M13 is active. Do not repeat startup until M13 integrated/released. worker_t06a has a read-only bounded request-design assignment on main, no edits or tests. Network successor remains ready, not active.

Root M13 source review found two future fixture type redefinitions: lifecycle GRID_UNAVAILABLE includes sensors/snapshot.h, which M1 makes concrete LocalConfig/ConfigSnapshot. worker_t03b is correcting only provider tests with actual-header completeness probes and safe explicit fallback types. No import of unfinished M1. Record old fullgate then rerun final source; no submitted review failure quota used. Root reviewed restored GridConfig/age/reset and projection rate documentation without another blocker.

T11b M1 latest independent owned source audit found no additional blocker; new clock-regression guard rejects time earlier than admission. Worker still must finish exact-source checks, freeze/quiesce, rebase accepted M13, select external shared fake seam and complete fullgate. Prior isolated fullchecks do not establish current source acceptance. Do not edit active cards.

## Supplemental maintenance and proofs

Initial done dependencies remain accepted while existing owner gets a named maintenance section/ROADMAP row. Consumer request remains blocked until accepted maintenance SHA. Reattach only a fully merged retained branch, ff-only main, reserve lane, record startup; never reset. Scope is the exact maintenance section, not every historical Owns path. Quiesce author before card/rebase/integration. Archive prior proof first. Current T21d.json is M12; T21d-M12.json archived for M13. Current T11b.json is initial; T11b-initial.json and T11b-opt-in-initial.json archived for M1. Current T21d-opt-in.json is historical M10, never imply fixture-only M11/M12/M13 opt-in verification.

Native source changes also require root actual Plus rrv2 mode1/CAM rrv2_cam mode2 after all12 at the same source/main. Use exact AGENTS dummy flags plus -DRRV2_PROTOCOL_MODE=1/2. Confirm private header/config absence without reading them. Store opt-in.json in the gate's system temporary folder then copy into docs/plan/integration after finish. Gate root is Python tempfile.gettempdir()/rrv2-integration, not necessarily /tmp.

Root metadata tests use isolated ignored host/.venv-fleet/integrator (Python3.12); main's original host/.venv is Python3.9 and untouched. Task fullgate always uses its isolated host/.venv with locked editable project setup. Plan validates67cards/all21originals/zerooverlap; coordination30tests. Re-run script tests for script changes, plan/diff on each integration.

## Latest author checkpoints

T11b M1 e33dc9064178ba0786eaa5230554a964820337ae explicitly BLOCKED/QUIESCENT, clean/no processes,52new+99prior151passed24.56s/all12 88.704s/+2 8.139s/7.330s/coord30/ownership10. Full card mirrored on main with initialdone/suppblocked. Root retains exact source audit and will rebase afterM13.

M13 first author full2415passed/2setup errors448.25s revealed one extra exact shared alias consumer in test_acquisition_provider.py:425 (fleet==nullptr). Author preparing owned completeness correction and exact request then quiescence; root will grant only sensorFleetFake substitution. No general scope widening or submitted correction quota.

M13 checkpoint2de7ff2ed0119f1b6de477f1c48d2f9fc4546e5e BLOCKED/QUIESCENT,153focused/9owned clean. Exact one-line extra alias assertion grant committed now; root rebase then resume full checks on acceptedT09abase. No new card, no submitted failure quota.

## Limited mapping work while provider gates run

T13a author may implement only actual pure grid/odometry/ray kernel and owned tests in exact main-card limited assignment after rootrebase. service.h/service.cpp stay inert; no API marker or unfinished provider import, no calibrated-readiness/fullacceptance claim. T11b M1 remains quiescent; same worker will checkpoint mapping and return to M1 final checks after acceptedM13. No new card/split.

## M13 submitted for independent gate

Author01c6294fc7b1a967a4d42c6fd47f9bb5eb150350 explicitly REVIEW/QUIESCENT clean/no processes, testedsourcec624f863 onbased031cba.2433host342.24s/210focused/all12 75.661s/coord30/ownership10. Root reviewed8exactproviderfiles and fullhandoff/inbox with no remaining known blocker. Mirrorinitialdone/suppreview now; rootrebase, verifybyteidentity then fullgate. Holdmainfixed during gate/merge; fixture-only nooptins. T13a purekernel remainsactive, serviceinert.

## M13 accepted, next startup/resumption

M13 accepted mergec2fce47794092a5a0cf29d8e1f3b4d46a47e7e97, root2433tests323.27s/all12/ownership10 stableclean, sourcebdf441adefecff31f363cacde22056b934032cb8/main665e25c; all10submittedfilesbyteidentical. Fixtureonly/nooptins. D310–312. Finish called once; remove/release cleanT21d after this commit then helperstartT09b immediately. worker_t06a has concrete request prep; M14 remains unassigned until its committed request.

T13a kernel author41focused3.79s inclsanitizers/8host-odomseeds/16geometrycombinations, now16samplehistory/stickycurrentcountdiscontinuity, preparing clean checkpoint. Wait explicitquiescence, mirrorfullcard/request2providerresolution with aboveSHA, then rootrebase/resume retainedT11bM1 e33dc906 for acceptedguard/alias adaptation andfinalgates. T11b maincard already recordsREQ6resolution; supplemental status remainsblocked until explicitassignment. Rootnoactivegate afterM13acceptance.

T21d M13 tree removed/lease released. T09b helper-created normally from acceptancef6d9c550669b462511b2aac6bb4a22e3d3ce4cf6 at ../RRV2-T09b/task/T09b, lane reserved, no startup repetition. Root publishes in-progress; assignworker_t06a tocommit exact independently compatible runtime/capacity/opcode/subscription and mapping-owner requests, no outsidepath edits.

## Sensor final integration resumes

T13a kernel033f50b0ab53d8c945a22d62cd2c8ce043b6b565 BLOCKED/QUIESCENT,208focused43new/coord30/ownership6clean, inertservice/no fullgateclaim; mainmirroredfullhandoff+REQ2M13resolution. REQ1stillpendingM1. Rootrebased T11b e33dc906 onto5d9fc8d toHEAD6cb91f7cabce46ef861b6932b9a51dcfb7da331a; one inspectedcard-onlyconflict preservesfullmainresolution/handoff, all9source/test/inboxbyteidentical, ownership10clean. Explicitly assignworker_t19a finalM1 adaptation of newownedtest toacceptedM13 externalcontrolguard/alias then fullhost/all12/actualPlusmode1+CAMmode2/coord/ownership/review. No startup.

## M14 routing now assigned

T09b requestcheckpoint2f3f2d0e66c7881b88969148667deb0817285446 BLOCKED/QUIESCENT, ownscard/inboxonly noimplementation. Rootmirroredfullcard and assigned existing T21d M14 exact11providerpaths/card/inbox, including temporary precise mapping state/live_map/deferredtest boundary; addedT12a→T21d dependency toserializehistoricaloverlap and regenerated67card/all21/zerooverlaptable. T13a kernelquiescent; nativeT11bM1disjoint. ArchiveT21d-M13.json. Nextreattach fullymergedT21d/ff-onlymain/reservecontractslease/startlocalcard anddispatchworker03b. No newcard/schema/wire/algorithm/worker grant.

T11b M1 author d77fc6e131611653bf5615f8e5d2e47373e4171d froze accepted-provider ownharnessadaptation (productionunchanged);142focusedpassed26.99s; full43711/builds82541/coord52302 active. Awaitfinalsourcechecks/review. No rootgate running.

T09b limited independent queue implementation authorized afterrootrebase: onlynew transport/backpressure.py andnetwork/test_backpressure.py/card/inbox. No server/liveness/registry edit whileM14; publicproviderABI stillpending. This keeps networkalgorithms, M14contracts andM1native checks disjoint. No newcard orfullacceptancewaiver.

## Resumption checkpoint: M14 boundary characterization / M1 review

Contracts M14 request d7527bb7b80a3fa66e21e1201687d0c63cfd99f7 explicitly quiescent; exact foundation ownership checker amendment approved now. Rebase and resume same worker/provider. Current main metadata intentionally requires this strict characterization before the next independent full gate; no test waiver or submitted-failure charge. T09b worker is restricted to new private backpressure module/tests/card/inbox while M14 owns runtime/server compatibility.

T11b M1 REVIEW ee85069b744915b7daa848a067eb8698e57ecd7c, source d77fc6e131611653bf5615f8e5d2e47373e4171d on base5d9fc8d1f86b9f071e817a6f61271858dea2a6e4, explicitly quiescent. Author2485passed16warnings418.96s/all12 77.932s/Plusmode1 7.919s/CAMmode2 8.110s/coord30/ownership10 clean. Await accepted M14 characterization before root rebase/full gate. T13a retained pure kernel033f50b0 blocked/quiescent awaits M1 accepted provider. No root gate running.

## T09b private implementation checkpoint

QUIESCENT clean1b1c608c44c9a03c45e61a36d925958ab67ec038, source2541b673f674790bcdc2825fe0d444ecd7d340d6/base5c137277183837cc8f7002430aa63134580320b5. Thirty focused tests0.12s, ownership4/diff passed. Onlynewbackpressure.py/test_backpressure.py/card/inbox; actual runtime, registry and writer adapters unfinished pendingM14. Mailbox pins activebytes/counts, transactional same-topic replacement/approved sample eviction,16lossrecordcap; PriorityAdmission reserves priority count/bytes and holds cancelled/closed reservations until actualownerexit. Rootread-only review no immediate blocker; actual adapters must validate opcode/session/generation and bound callbacks. No fullsuite/build/reviewclaim. Main mirrors blocked card now. Resume after acceptedM14 exactrequestresolution/rebase.

Limited T13a pure payload/metadata completion explicitly assigned while M1 review awaits M14. Only samefourkernelpaths/card/inbox; service staysinert/noM1imports/nofullgateclaim. Root rebase thenworker19 resumes isolated native work. M14 mappingstate/live_map is host-only, disjoint. Request1stillpending acceptedM1.

## Latest T13a payload checkpoint

BLOCKED/QUIESCENT2b36b553fae3e027ca374dee84c6c2748f7f69ac, source8133207791440e5bd91a4acef69993c25377d957 on mainfbd3da7352610df7704a0396c5b8e237b71253a3.244focused9.63s (79owned/36new plus165prior),30coord19.485s,ownership6/diff/clean; allprocessesexited. Exactcompletebodydecode max3190/alltargets/detached4096 bound, originalnativeobservation IDs/times and explicit uncertain/gap/unknownage, no pure-ready claim. Rootsource reviewed; finalservice must account decoder~4KiB localtemporary plus callerstaging/stack in boardbudget, not inferphysicalstackproof. service.h/cpp unchanged/inert/no marker; REQ1 awaitsM1, no fullgateclaim. Mainmirrors fullcheckpoint now.

Independent read-only worker06 also reviewed frozenM1 ee85069 with no concrete concurrency/reset/lifetime blocker; no additionaltestclaim. M14 draft review found real connection_generation returns Ok(int), correctedbyauthor; numericper-target validation and publicper-subscription queue grouping required beforefinalprovider review. No submittedgatefailure used.

Q015 now explicitly tracks remaining typed mapping/CPU and recorder/disk isolation. Inactive T13b acceptance amended within original mapping goal to require actual owner/runtime isolation tests; T15a already covers slow disk. M14/T09b must state legacy/cooperative limits, not silentlyclaim wholepipelineisolation. Noownership/dependency/newcardchange.
