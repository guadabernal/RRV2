# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and the active cards after compaction. Root is the sole integrator. Continue the authorized full run until nothing is runnable; do not end after one integration. No pushes, force-pushes, resets of main, secrets, hardware operation or new scaffold/prerequisite cards. Keep required acceptance; optional follow-ups go to QUESTIONS. Workers never merge or delegate. Runtime capacity is three child workers plus root.

## Accepted state

42/67 cards accepted, including all16 foundation; T21d M1–M15 and T11b M1 supplemental maintenance are independently accepted. Canonical decisions D001–D323; QUESTIONS Q001–Q015. All67/original21/zero-overlap validation passes. Current primary product count does not double-count maintenance.

Latest T21d M14 accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f: root2580/all12/ownership15. Latest T11b M1 mergeec1227bca1a780e4f81e675d4f968e23f71fc34c: root2632/all12/Plusmode1/CAMmode2/ownership10, source5c3f03e2bdbd562a2b5e2ab1024fc6eddc3c4292 on070486cc779f5e7caa52c919aefe59790f4c273f. Initial proofs remain archived. No physical validation claimed.

## Active and retained work

M15 accepted merge5f0368bb758cdc787540411832ef6850cff5e675; root2632/all12/ownership6 sourcee453ed45 on356a0af, sixfilesbyteidentical. No gate running; remove cleanT21d tree/releasecontractslease, retainbranch. CurrentT21d.json=M15, M14archived. T09b REQ3 resolved onmain; retained abed8ad QUIESCENT with290networktests/ownership9 and complete implementation, awaitingrootrebase/finalfullhost/all12. No submittedfailurequota.

T13a e402b01e4647aa55c24d86d2925fe8fe5bff54e0 BLOCKED/QUIESCENT clean; source5218b324385ad06af2d74a58a979d8f260596048.276focusedpass/one retainedrequired immediateconfig→oldreadysnapshot regression. FirstPlusbuildonly195640RAM/996349flash; staticowner26208+lock1+6144stackreserve32353nativebytes, fulltransitivestackauditpending. Mainmirrorscompletecard/request. REQ3 proposes exactsixpathcontrolpublicationprovider; root route through existingT21dM16 after cleanup with temporary include/control/service.h +src/control/service.cpp grants, exactcontroldoc/estimationdoc/sharedGRID_UNAVAILABLEfixture/newcontractsprovider test. Control lane free/T11bM1accepted; T13a remainspauseduntilacceptedprovider.

## Immediate scheduling

AssignM16 exactscope/singleowner and resumeT09bfinalgates concurrently. Independentread-onlyreview supports MotorPublication.enter trylocking separatecache, unchangedproof on failedmotorenter, holdcachethroughtransaction so readersimmediatelyfalse, publish onlyfinalengine->active inleave aftercommit/rollback/recovery, releasecacheaftermotorbarrier. FullRevision40bytes(twoU32+hash32); no newcounter/wrapmechanism necessary. Reader never engine/parser/motor/driver, no blocking/retry/noordinaryfieldseqlock. Actualowner tests concurrent/contended/commit/rollback/recovery mandatory; no newcard.

T09benablesT10aradiotooling. M16enablesT13afinalservice, thenT11c/T18teleop. Camera fivecardsdone, physical96casespending. Othermapping/navigation followsuserpriority. M14/T09b cooperativelegacyToF/services only; typedmapping/Recorder stillinline, Q015/T13b/T15a requireactualCPU/diskisolation. Continueuntilnothingrunnable.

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
