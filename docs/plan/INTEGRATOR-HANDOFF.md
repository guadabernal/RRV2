# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and the active cards after compaction. Root is the sole integrator. Continue the authorized full run until nothing is runnable; do not end after one integration. No pushes, force-pushes, resets of main, secrets, hardware operation or new scaffold/prerequisite cards. Keep required acceptance; optional follow-ups go to QUESTIONS. Workers never merge or delegate. Runtime capacity is three child workers plus root.

## Accepted state

42/67 cards accepted, including all16 foundation; T21d M1–M14 and T11b M1 supplemental maintenance are independently accepted. Canonical decisions D001–D321; QUESTIONS Q001–Q015. All67/original21/zero-overlap validation passes. Current primary product count does not double-count maintenance.

Latest T21d M14 accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f: root2580/all12/ownership15. Latest T11b M1 mergeec1227bca1a780e4f81e675d4f968e23f71fc34c: root2632/all12/Plusmode1/CAMmode2/ownership10, source5c3f03e2bdbd562a2b5e2ab1024fc6eddc3c4292 on070486cc779f5e7caa52c919aefe59790f4c273f. Initial proofs remain archived. No physical validation claimed.

## Active and retained work

No root gate running. T11b M1 tree removed/controllease released, retained branch fully merged. T13a worker_t19a ACTIVE full actual native service in ../RRV2-T13a, task/T13a resume022ba46 based21d6bc6; both providers resolved. Default32KiB total resource accounting, prepared genuine stopped/configured reset, actual new odometry and coherent fresh sensor provenance remain required. Early root draft review requested explicit snapshot odometry freshness if loop stalls; worker testing. No outside blocker yet.

T21d M15 worker_t03b ACTIVE in ../RRV2-T21d, task/T21d startup5bc06d94d9eace9c2ca9c4785424d2291bb4ee82 frommain342d5bafb4654563e774f24309d95f119145b36c. Fullymerged retainedbranch reattached/ff-onlymain, contractslease reserved. Exact four shared test setups in finalcardsection add public submit_consumer=None; all existing assertions retained. No product/runtime/mapping/network edits. M14 proof archived T21d-M14.json; current T21d.json remains M14 until M15acceptance. Fullhost/all12/coord/ownership required, hostfixtureonly no newopt-in claim.

T09b worker_t06a ACTIVE independent owned completion in ../RRV2-T09b, task/T09b resumea109eff7d062d824eb149023970c2753bd4542ae based342d5ba. Root verified all source/tests/inbox byte-identical after one inspected cardconflict fromcheckpoint5b7dcd367fc19e3f6687ea8a53671c54ae1b010b/sourcefe26887e224d7f74d695fd92e27e834da85ca777. REQ4 narrow prior-network grant approved342d5ba: exactly two counts12→13rejections/8→7ordinary in test_bounded_contenders_cancel_before_reservation_and_replacement. REQ3 waits acceptedM15; no unmergedprovider import/sharededit/fullacceptance yet. Latest41focused/coord30/ownership8 passed. Historical fullaudit2611pass6fixturefail338.05s was before callback-accounting fix and beforeM1; not finalgate. Worker03review found dropped queued callbacks briefly outliving removedcharge; fixedwith synchronous prune retainingactivecallback, regressioncovered. No submittedgatefailurequota used. Ledger8fa1bc2 in-progress, requester ownedge tests proceed disjointM15.

## Immediate scheduling

Integrate M15 after authorquiescence/rootrebase/fullhost/all12/ownership on fixedmain; hostfixtureonly no newopt-ins. Resolve T09bREQ3; quiesce/rebase/resume finalnetworkgates, then integrateT09b and dispatchT10aradiotooling. Continue fullT13a, independent nativegate additionallyPlus1/CAM2; T13aenablesT11c thenT18teleop. Camera fivecardsdone/physical96casespending. Othermapping/navigation follows userpriority. Continue untilnothingrunnable, no newcards.

Accepted M14 optional envelope tuple ('mapping'|'service', canonical JSON bytes<=65536), fixed2048-byte metadata+payload throughcompletion, weak boundedcallbacks. Publictopic mapping:tof or service:<nonreused-u64-subscription>:<allowlisted-topic>, max43ASCII. Per-generation/consumer contexts, boundedidle/churn, mappingFIFOacrosssensors, no callbackbefore submitreturns includingeagerfactories. connection_generation returnsOk(int)/Error; retainedgeneration neverauthorizesretiringdelivery. Originalsocketreceipt survives asyncpolicy. Preservecriticalownerinline whileoptionalSTATE/HEALTHcoalesce.

M14/T09b defer legacyToF/services cooperatively. Typedmapping/Recorderremaininline; schedulingisnot arbitraryCPU/diskisolation. Q015/T13b requireactualtyped/legacyprocessingisolation andT15a slowdiskworker. Completeexistingcardswithoutnewscaffolding or overstatingpresentcapabilities.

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

## Latest T09b checkpoint supersedes active author note

T09b abed8adcec25a34cbd85fe53bf96a5ba5978efa8 BLOCKED/QUIESCENT, tests c36be52827a399bb5491fe02f5a638d0b3710254.290network48.83s, ownership9/diff/planpass; exactREQ4two-countmigrationcomplete. REQ3stillawaitsM15. Root mirrored fullcard/blockedledger; noauthorprocesses. Worker06 now boundedread-onlyT13a lifecycleaudit only, noedits. M15authorfullhoststillrunning/all12+coordpassed, source77dc82ff67e04c15894ddf3afcf32d1dc60fc1d4 exact4fixturelines. Rootreviewverifieddiff. T13a99native tests/firstPlusbuild, auditingfullstack/static<=32KiB beforefinalgates.

## M15 root integration window

Author1d87fc96a250e5e65cbc217c240cbdd9f82f5c66 REVIEW/QUIESCENT, source77dc82ff67e04c15894ddf3afcf32d1dc60fc1d4/base342d5ba.2632host440.57s/all12/coord30/ownership6; rootreviewfourfixturelinesretainsallassertions. Mirrorreview thenrootrebase/fullgate; holdmainfixed throughmerge, hostfixtureonly noopt-ins. T09bquiescentabed8ad waitsM15. T13aactive discovered immediateactiveconfig→oldreadysnapshotwindow; investigatingexactoutside-safe-revisionprovider, nofinishedrequestyet. Queueanyamendmentuntilcurrentrootgateends.
