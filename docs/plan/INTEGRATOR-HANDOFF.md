# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and the active cards after compaction. Root is the sole integrator. Continue the authorized full run until nothing is runnable; do not end after one integration. No pushes, force-pushes, resets of main, secrets, hardware operation or new scaffold/prerequisite cards. Keep required acceptance; optional follow-ups go to QUESTIONS. Workers never merge or delegate. Runtime capacity is three child workers plus root.

## Accepted state

43/67 primary cards accepted, including all16 foundation and all5 camera cards. T21d M1–M16 and T11b M1 maintenance accepted separately. Canonical D001–D330; questions Q001–Q016. No physical outcomes claimed.

Latest T09b accepted merge c8b0125dd63e0a32817f1e0b34c40f89ea1d3526: independent 2696 passed/16 warnings/404.79s, all12 builds, ownership8 (review card already mirrored on main), stable clean source5d504012ecef28cb603cfad46774682e9b779d14 on main8e38de188fecde88d3b9a8af70aebf8915251831. All9 submitted file contents were byte-identical after rebase. Proof docs/plan/integration/T09b.json. No native opt-ins required for this host-only change. Finish helper already ran once; commit coordination then remove clean worktree/release network and launch T10a.

## Active and retained work

T21d M16 worker03 active in ../RRV2-T21d. Amended source69d75d5731c5cd9eee5f954797b1d332562812e3 on base73b33e7 after inspected rebase/resume677f86d. Exact six original provider paths plus src/sensors/service.cpp TryGuard/four-lock definitions, plus own notes; contracts lease held. Focused295/all12/Plus1/CAM2/coord30/ownership9 pass; final fullhost running. Main original T21d remains done, supplemental in-progress. No other native control/sensor author starts until accepted. Query cache48B, four sensor locks16B (+12); actual Plus/CAM one-CAS/no-retry evidence captured. Wait review/quiescence then rebase and independently gate on latest main.

T13a worker19 remains BLOCKED/QUIESCENT e402b01e4647aa55c24d86d2925fe8fe5bff54e0/source5218b324385ad06af2d74a58a979d8f260596048. Actual immediate-configuration snapshot failure awaits accepted M16 configurationMatches. Main card includes exact owned32CAS guard correction and resource audit; preserve all notes at rebase. Resume only after accepted M16 SHA; complete real consumer/readiness, final fullhost/all12/Plus1/CAM2 and resource evidence.

## Immediate scheduling

Start T10a radio tooling after T09b cleanup; worker06 available. Preserve hardware-unvalidated status. M16 review/gate next, then T13a resumption, then T11c→T18 teleop. Other mapping/navigation follow priority/dependencies. No new cards. Gate holds main frozen from root tests through merge; workers may proceed on disjoint source. Submitted failure quota unused.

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

## T10a assigned after T09b cleanup

T09b worktree removed clean and network lease released. Helper created ../RRV2-T10a task/T10a on base1b78ff442be289a7d7dca3f772a1c370ea661fe8; lane reserved/startup committed. Worker06 assigned full existing T10a scope, with physical outcomes pending. M16 final author suite nearly complete; independent root gate next after quiescence/rebase.

## M16 independent gate assignment

Author f726441c20ff1dedd414f3695e637bb6090b9be9 REVIEW/QUIESCENT, source69d75d5 on73b33e7. Final2649host/416.48s, focused295, all12/Plus1/CAM2, coord30/ownership9; exact complete-pytest.log and target resource logs retained in card. Root acceptance source reviewed; rebase onto current main including accepted T09b, verify nine submitted file bytes, then independent fullhost/all12/+2/ownership. Keep main frozen until integration; T10a may work disjoint paths. No need mirror author card before clean rebase; original main T21d remains done. M15 proof already archived in T21d-M15.json.

## M16 accepted; T13a final resumption

M16 accepted merge 980697edc5b51a9a3c30227001ce88e9af50253a, root sourcebaa1320f2ec16290d47918d8667badbab9706038/testedmain28df5c5b6158ca944ab6dd33e83a69d615ec8ccb. Independent2713/336.03s/all12/ownership9; Plus1 7.02s/CAM2 7.21s, stable clean refs. All9 files byte-identical after clean rebase; target disassembly independently confirms one-CAS/no backedge across acquisition in query and sensor snapshot. Proofs T21d-M16.json/T21d-opt-in-M16.json archived; current T21d.json nowM16. Finish already ran once. Commit coordination, remove clean tree and release contracts before any later M17 request.

T13a REQ3 resolved by that merge; main card ready/ledger in-progress, retained e402b01e quiescent. Root rebase preserving six source/test files+inbox, resolve only inspected card-history conflicts using full approved main card, then branch-local in-progress resume. Worker19 completes actual query consumer/own32CAS guard/fullgates/resource evidence. Network worker06 T10a preparing exact radio provider request plus offline tooling, no new maintenance assignment yet.

## M17 exact radio provider approved

T13a resumed worker19 atd449636/basef7f48e5; consumer/own Guard frozen d6b066d, focused277 pass, final fullhost/all12/+2/resource gates active. T10a checkpoint1f68a3f04cda61baa7155f8a2325fb432bea9cd5 explicitly BLOCKED/QUIESCENT, offline23/coord30/ownership5, no native work. Main mirrors full card, grants REQ2 five network header-emission paths after provider acceptance, and assigns existing T21d M17 eleven exact provider paths+notes for REQ1. Native control lane reserved; estimation disjoint. After commit root reattaches fully merged retained T21d branch, ff-only main, reserves contracts/startup local in-progress; worker03 implements independent provider. No gate currently running; no new card.

## Current integration window: T13a review

T13a author0328dcae59244d5d3201dec1cda130aeb0a71b90/source d6b066da011855c74f68c0b56ca51bcf910afbde REVIEW/QUIESCENT onf7f48e5. Final2818host/438.45s, focused277/all12/+2/coord30/ownership8; allrequestresolved. Worker06 bounded read-only lifecycle/snapshot/test review found no concrete blocker; root kernel/resource review concurs. Native budget32363B inclState26208+lock4+padding7+reserve6144; physical/library uncertaintyQ016 remains. Root rebase current main, verifyall8filebytes, independentfullhost/all12/+2/ownership; holdmainfixed throughmerge.

M17 worker03 active ../RRV2-T21d/taskT21d startup402af81/base242f39ec8bd99d545815b2bbcbf696f5f112177f, exact11providerpaths+notes. T10a root rebasec82d27e on242f39e preservedfournoncardfilesbyteidentical1f68a3f; REQ2approved, REQ1awaitM17, remainsblocked/quiescent. No othercontrol/sensortask launches untilM17accepted; T11c also waitsT13a. Currentmain43/67primarydone/M1–M16+T11bM1 accepted/D331.

## T13a accepted; processing-isolation scheduling

T13a accepted merge 5a4397ad1d1a7c6809654b3b4824d1114aa7aead; independent2818/354.08s/all12/ownership8, Plus1 9.65s/CAM2 15.78s on frozen2a47c4f7431a1e66c95d34b24c9ca1413f84e577/main2cdefd623711aa3bfeeeebe6de52378bd7293005. Eightfilebytes unchanged at rebase, explicit quiescence, root+read-onlyworkerreview. State26208/guard4 target symbols and exactlyoneCAS atbegin/service/snapshot independently confirmed; proofT13a.json+opt-in. Finish already ran once. Commitcoord/remove clean tree/release mapping. Primary44/67 done, D001–D335, Q001–Q016.

M17 worker03 frozen d34fbc5, expanded200+provider49 passed, fullhost/all12 inprogress; later independentrootrebase/gate required. T10a c82d27e remainsblocked/quiescent awaitingacceptedM17. T11c ready but nativecontrol helduntilM17. Root explicitly authorizes serialized direct T13b startup afterT13acleanup for requiredQ015 network processing isolation: effectiveM17elevenpaths excludeallmappinghistoricalgrants, so zero actualassignedpathoverlap. Rootwillreservemapping/startup/publishledger and assignworker19; no broadT21downershippermission, no newcard.

T13b serialized direct startup completed after effective13-path(M17 eleven+notes)/T13b symbolic intersection check: empty. Mapping lease held, branch task/T13b/tree ../RRV2-T13b on0ed64c5; worker19 assigned. No helper bypass of actual ownership; scope explicitly authorized in main BOUNDARIES/D335. MainT13bcardready/ledgerin-progress.
