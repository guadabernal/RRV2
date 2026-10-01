# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and the active cards after compaction. Root is the sole integrator. Continue the authorized full run until nothing is runnable; do not end after one integration. No pushes, force-pushes, resets of main, secrets, hardware operation or new scaffold/prerequisite cards. Keep required acceptance; optional follow-ups go to QUESTIONS. Workers never merge or delegate. Runtime capacity is three child workers plus root.

## Accepted state

42/67 cards accepted, including all16 foundation; T21d M1–M15 and T11b M1 supplemental maintenance are independently accepted. Canonical decisions D001–D325; QUESTIONS Q001–Q016. All67/original21/zero-overlap validation passes. Current primary product count does not double-count maintenance.

Latest T21d M14 accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f: root2580/all12/ownership15. Latest T11b M1 mergeec1227bca1a780e4f81e675d4f968e23f71fc34c: root2632/all12/Plusmode1/CAMmode2/ownership10, source5c3f03e2bdbd562a2b5e2ab1024fc6eddc3c4292 on070486cc779f5e7caa52c919aefe59790f4c273f. Initial proofs remain archived. No physical validation claimed.

## Active and retained work

No rootgate running. M15accepted merge5f0368bb758cdc787540411832ef6850cff5e675/acceptance4aad1db, root2632/413.30s/all12/ownership6, sourcee453ed45/testedmain356a0af, all6filesbyteidentical. Clean tree removed/lease released, then reusedretainedbranch forM16 as below. CurrentT21d.json=M15, M14/M15proofs archived, no newopt-inclaim.

T21d M16 worker_t03b ACTIVE in ../RRV2-T21d, task/T21d startup a0a979937c33e3375bf35eb916562af7964876de frommain36bd78ffeea3b3b11d1e659d2b22e7753dcefbaf, contractslease reserved. Exact sixpaths+owncard/inbox fromfinalM16section; includes temporary control/service.h+service.cpp, no othercontroltask untilaccepted. T13arequesterblocked. No newcard. Complete actualprovider/fullhost/all12/Plus1/CAM2 before review.

T09b worker_t06a ACTIVE finalchecks in ../RRV2-T09b, task/T09b resume40030d9b498eb3d18455daffc4acb400b66bda43 from36bd78f; REQ3resolvedM15, REQ4approved342d5ba/migrationdone. Rootrebase inspected2card-onlyconflicts preservingfullresolvedcard, all8noncardfiles byteidentical abed8adcec25a34cbd85fe53bf96a5ba5978efa8. Latest290network/ownership9, actualfinalfullhost/all12 pending. Mainledgerce09795 in-progress. M16nativeproviderpaths disjoint. No submittedgatefailurequota used.

T13a retained e402b01e4647aa55c24d86d2925fe8fe5bff54e0 BLOCKED/QUIESCENT forwriting, source5218b324385ad06af2d74a58a979d8f260596048.276focusedpass/one retainedrequired immediateconfig→oldreadysnapshot regression. FirstPlus195640RAM/996349flash; staticowner26208+lock1+6144stackreserve32353nativebytes. Mainmirrorsfullcard/REQ3. Worker_t19a currentlyboundedread-only transitivecompilerstackaudit only, noedits/builds. Fullhost/all12/+2 andcompletecurrentrevisionqueryconsumption waitacceptedM16/rootrebase/resumption.

## Immediate scheduling

Integrate T09b orM16 as each completes, one gate/merge atatime; rebase/retest ifmainmoves. Rootgateholds mainfixed throughnativeopt-ins/merge. T09benablesT10a networkradio-tooling; prioritizethat andT13a→T11c→T18teleop. AfterM16resolveT13aREQ3, rebaseretainedtree/preservehistory/byteidentity thenfullservicecompletion. Camera5cardsdone, physical96casespending. Othermapping/navigationfollowsuserpriority. Continueuntilnothingrunnable.

M16 agreed design: MotorPublication.enter try-locks separate cache beforemotorbarrier; failedcache/motorenterpreservesoldproof. Holdcachethroughtransaction, readersimmediatelyfalse; leavecachesfinalengine->active aftercommit/rollback/recovery, releasesmotorbarrierthencache. FullRevision40bytes(twoU32+hash32), no newcounter/wrapmechanism necessary. No readerengine/parser/motor/driveraccess or ordinaryfieldseqlock. Actualthread/contention/recoverytestsmandatory; querylinearizationpointretains explicitrevision, neverfuturemotionpermission.

M14/T09bcooperativelegacyToF/servicesonly; typedmapping/Recorderremaininline. Q015/T13b/T15a requireactualCPU/diskisolation. No arbitraryblockingcallback/physicalperformanceclaim. Originalreceipts/immutablework/currentgenerationandretirementfences retained.

## Gate and integration commands

Root alone writes global coordination/canonical decisions/scripts. Active authors alone write their cards/inboxes; obtain explicit quiescence before mirroring, amendment or rebase. Hold main fixed from root gate through opt-ins and merge. No author processes, dirty files or amendments during that window.

1. Review complete card, requests, exact source diff and inbox. Mirror full review card only after quiescence; supplemental main primary status remains done, maintenance row review. Archive previous integration JSON. Rebase task on main, inspect every conflict and preserve all request/handoff history. Compare submitted source/test/inbox bytes after rebase. Never reset.
2. Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`. It runs exact full host suite, all12 builds and ownership, requires clean/stable current main/HEAD. Logs use Python tempfile.gettempdir()/rrv2-integration (not necessarily /tmp).
3. Native behavior additionally needs actual Plus rrv2 mode1 and CAM rrv2_cam mode2 on same frozen HEAD/main, using exact AGENTS dummy credentials plus -DRRV2_PROTOCOL_MODE=1/2. Confirm private header/config absent without reading them. Save opt-in.json with task/head/main/results/stable in gate folder and copy to integration after finish.
4. Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent` **once**. It merges and leaves coordination edits dirty. Append accepted decisions/provenance, resolve requests, update supplemental status/QUESTIONS/handoff, validate and commit. Never rerun finish after it has merged.
5. Remove clean worktree with no force, then `python3 scripts/agent/coordination.py release ID`; retain branch. For new cards use new-task.sh serially, publish ROADMAP then dispatch. For retained blocked trees rebase/resume; never repeat startup.

Already-done owner maintenance: ensure retained branch fully merged/no tree/no lease, reattach with git worktree add, ff-only current main (never reset), reserve lane per INTEGRATION, set local in-progress/startup commit. Main original done status remains, supplemental status tracks maintenance. Exact assignment narrows historical Owns. Incoming requests resolve only with accepted maintenance SHA.

A submitted failed independent gate gets one correction, then blocked if it fails again. Author development/environment corrections and root coordination-provider mismatch are not that quota. No active submission has used a correction. Keep blocked worktrees/leases; never waive acceptance.

## Environment and coordination

Fresh worktree: `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`. Do not copy environments/private files. Exported requirements alone omit the project; editable install is also required. Node26.5.0 supports camera JS tests. Loopback sockets are available; historical17 sandbox failures are not product failures.

Exact host: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`. Main's original Python3.9 host/.venv is untouched; root metadata environment is ignored host/.venv-fleet/integrator Python3.12. All12 PIO environments/dummy flags are in AGENTS/gate helper. Never upload.30 coordination tests; run them when scripts change. Validate plan/diff each integration. Use checked subprocess calls so a failed validator cannot be followed by an accidental commit/rebase. Dependency changes require regenerating the overlap count table as well as Mermaid/status metadata.

Send concise progress about every60seconds; waits at most55seconds. Keep main/current SHAs and source evidence in cards; do not claim omitted gates or physical proof. Preserve queued user steering and continue after compaction.

## Resource audit follow-up

T13aworker19 read-onlyauditcomplete/QUIESCENT e402b01e, noedits. Maincardretains exactcompilerchains; Q016/T21g captures pendingphysicalstackhigh-water/libraryunknowns andfinalmatrixresourceevidence. M16worker03active; T09bworker06fullsuiteactive/all12+coordgreen. No rootgate currently.

## T09b independent gate window; M16 author paused

T09b REVIEW/QUIESCENT32f7b881c5385743ffb99960ca699fdabf651633 on36bd78f, full2696/410.46s/all12/82.816s/coord30/ownership9; no blockers. Root mirror/rebase then fullgate, holdmainfixed throughmerge; hostonly no newopt-ins.

M16 authorcorrected newcache frombyteatomic_flag to aligned32CAS at777e2d3;185focused/30.97s, targetPlus/CAMquery32Bframe/cache48B/oneS32C1Inoretry, all12corrected31.615s. Freshfullinterrupted286pass19.24s/exit2 awaiting exactadditionalsharedguardgrant; notfinalproof/failurequota. Root verified accepted sensor TryGuard has byteCASbackedges0x55→0x41/0x66→0x2d inT13aPlusobject, so bounded sensor-snapshot callee also requires minimal32CASguard. Worker03 writingquiescentcheckpoint now. AfterT09bmerge, amend sameM16 only src/sensors/service.cpp TryGuard/fourlockdefinitions plus testsinsidealreadyownednewproviderfile; no drivers/scheduling/publicAPI or otheratomics sweeps. T13a ownGuard also needs sameownerfixafterproviderresume (budget+3B); recordmandatoryin itscard. No newcard.

## M16 guard amendment approved before T09b gate

Root finishedT09b rebase (3inspectedstatus-onlyconflicts/all9filesbyteidentical), then received M16 explicitquiescence4a2ad9 and approvedonly additional sensor TryGuard/fourlockdefinitions. M16must rootrebase/resume before T09bgate starts; no needwaitnetworkmerge. T13aownGuard correctionrecordedforlaterresumption. Mainnotyetgatefrozen duringthisamendment. Afterbothrebases start T09brootgate/holdmainfixed; M16canwork disjointownedsource.

## Resumed after accidental interruption

Root completed all inspected M16 rebase conflicts, preserving seven non-card files byte-identical to4a2ad9; resumed worker03 at677f86d/base73b33e7 with approved seventh sensor guard path. T13a remains quiescent. T09b root rebase to latest main then independent fullhost/all12 gate is next; hold main fixed through merge. No submitted failure quota consumed.
