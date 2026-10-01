# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and the active cards after compaction. Root is the sole integrator. Continue the authorized full run until nothing is runnable; do not end after one integration. No pushes, force-pushes, resets of main, secrets, hardware operation or new scaffold/prerequisite cards. Keep required acceptance; optional follow-ups go to QUESTIONS. Workers never merge or delegate. Runtime capacity is three child workers plus root.

## Accepted state

42/67 cards accepted, including all16 foundation; T21d M1–M14 and T11b M1 supplemental maintenance are independently accepted. Canonical decisions D001–D321; QUESTIONS Q001–Q015. All67/original21/zero-overlap validation passes. Current primary product count does not double-count maintenance.

Latest T21d M14 accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f: root2580/all12/ownership15. Latest T11b M1 mergeec1227bca1a780e4f81e675d4f968e23f71fc34c: root2632/all12/Plusmode1/CAMmode2/ownership10, source5c3f03e2bdbd562a2b5e2ab1024fc6eddc3c4292 on070486cc779f5e7caa52c919aefe59790f4c273f. Initial proofs remain archived. No physical validation claimed.

## Active and retained work

No root gate is running after M1 acceptance. T11b clean tree must be removed and control lease released. T09b worker_t06a is actively implementing full actual backpressure on retained322a54c; do not edit its card. It is auditing two compatibility failures: explicit absent submit_consumer fixture in contracts/test_backpressure_provider.py, and old8ordinary assertion in network/test_host_liveness.py (new STOP reserve admits7ordinary). Await exact committed request/quiescence, then route existing contracts M15/shared fixture or narrow serialized prior-network grant; no source fallback/newcard.

T13a retained tree2b36b553fae3e027ca374dee84c6c2748f7f69ac is QUIESCENT with real tested kernel. Both provider requests are now resolved on main; root must rebase preserving all source/inbox bytes and full card, then dispatch worker_t19a for full actual service scope. No startup/new tree. Worker_t03b is free/quiescent after M14; retained fullymerged T21d branch available for exact next maintenance. Preserve priority network/teleop prerequisites, continue until nothing runnable.


## Immediate scheduling

Finish M14 with author full checks, source review, quiescence, root rebase/full gate/all12/ownership, one merge and cleanup. It is a host-only provider: no new native opt-in claim. Resolve T09b requests with merge SHA, rebase and resume actual network adapters. Then integrate already-reviewed M1 against passing main, including both opt-in builds. Resolve T13a REQ1, rebase and resume actual configured native service integration/full gates. T13a enables T11c and T18 teleop. Keep network/control priorities; camera's five software/tooling cards are done, physical96-case matrix pending. No new cards.

M14 closed envelope direction: tuple ('mapping'|'service', canonical JSON bytes<=65536), fixed2048-byte metadata charge plus payload length, fixed callback slots/weak references and bounded scalars/digest. Public topic will be mapping:tof or service:<nonreused-u64-subscription>:<allowlisted-topic>, max43 ASCII bytes, matching payload. No network domain imports or private callback inspection. Group by captured generation and consumer ID, bound idle/subscription churn, call only after synchronous submit returns/guard arms (including eager task factories), retain charge through completion, preserve FIFO across mapping sensors because one global ordinal fences reuse. Network must reject retiring sessions before admission/delivery: retained connection_generation intentionally remains Ok during cleanup and is not permission.

Root draft reviews: existing connection_generation returns Ok(int)/Error, not int; worker correcting actual caller and testing negotiated transport. Validate per-target shape/numeric values before latest safety mutation, retain genuine bad measurements as unknown data. New deferred mapping uses actual bounded historical pose bracket, not old odom_at clamping. Mapping config/reset/in-place settings/generation/reuse fences remain mandatory. Optional critical HEALTH/control admission is inline before subscribers. No extra provider port needed per network read-only review.

M14/T09b deferred mapping covers legacy decoded ToF only. Typed mapping and Recorder stay inline; asyncio scheduling alone cannot isolate arbitrary synchronous CPU/disk work. Q015 and inactive T13b acceptance now require actual typed/legacy mapping processing isolation; T15a already requires slow-disk worker isolation. Preserve this limitation and complete it within those existing owners, requesting exact contracts changes if needed.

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

## Latest M14 author gate correction

Frozen12c4a119 passed514focused23.17s/all12 82.406s/coord30 32.878s/ownership14. Root and worker06 read-only review found no ABI blocker, but author self-review found old deadweakref incorrectly matching newNone in mapping context. Author will correct strict identity and geometry-removal regression, record interrupted fullhost (no failure marker), rerun fullhost/all12 finalfreeze. Not submittedgatefailure. Do not gate/merge12c4a119. T09b maincard now records original captured receipt forwarding through owned dispatch (current post-policy timestamp must not refresh deferredage), noextraAPI.

## M14 exact old fixture request granted

Author bc4c021d630e199b00f157cdc7170eab84565bd7 BLOCKED/QUIESCENT clean/noprocesses; source4becc1dbcbf97de2568d10c7e93b4ad9cf69cf17 fixes collectedweakgeometry removal/no fallback;515focused23.07s. Full interrupted677pass168.21s/exit2: sole old test_host_transport_migration.py fake lacks required command_op and waits enteredforever. Exact REQ-T21d-M14-2 now approved for only two fake keyword signatures/STOP assertions/forwarding; preserve all old cancellation/sequence/recorder cases. Rebase/resume, finalsource fullhost/all12/coord/ownership required. Initial12c4a11all12 82.406s remain historical, not finalsourceproof. No submittedfailurequota.

## M14 final review submitted

REVIEW/QUIESCENT9ec8693be7d4e751c7371b5ee42ab37c89b646a1, source02610c00d041448d7f56fbd3254655952f0da666/baseeac22107cde150a6d2382f1f810223e16c3511ac.2580host16warnings327.59s/609focused23.04s/all12 14.088s/coord30 20.594s/ownership15/diffclean. Both exactrequestsresolved; noauthorprocesses. Rootreviewed strictfakekeywordmigration and weakcontext correction, noadditionalblocker. Mirrorfullcardinitialdone/suppreview now, rebase, confirm sourcebyteidentity then independentgate. Holdmainfixed once rootgate starts throughmerge; host-only noopt-ins. T09b/M1/T13a retainedquiescent.

## M14 accepted: next actions supersede earlier gate notes

Accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f, root source88749e4/testedmainf01b6af,2580host16warnings384.25s/all12/ownership15 stableclean, all15filesbyteidentical. Finish called ONCE. D315–318. CurrentT21d.json=M14, nooptins. Commit acceptance then remove cleanT21d tree/releasecontractslease. T09brequests resolved/maincardfullscope resumed; rebase retained1b1c608/cardconflicts preservefullmainresolution and workerhandoff, dispatchworker06 actualnetwork integration. Then rebase retained M1reviewee85069 on currentmain and rootfullgate/+2optins; holdmainfixed duringgate. AfterM1accept resolveT13aREQ1/rebase/resumeactualservice. Native read-only audit found noadditional outsideport; default32KiB budget requires full accounting and eliminating/reusing large local temporaries. No rootgate currently.
