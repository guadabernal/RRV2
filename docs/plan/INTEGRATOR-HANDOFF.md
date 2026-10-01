# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and the active cards after compaction. Root is the sole integrator. Continue the authorized full run until nothing is runnable; do not end after one integration. No pushes, force-pushes, resets of main, secrets, hardware operation or new scaffold/prerequisite cards. Keep required acceptance; optional follow-ups go to QUESTIONS. Workers never merge or delegate. Runtime capacity is three child workers plus root.

## Accepted state

42/67 cards accepted, including all16 foundation; T21d M1–M14 and T11b M1 supplemental maintenance are independently accepted. Canonical decisions D001–D321; QUESTIONS Q001–Q015. All67/original21/zero-overlap validation passes. Current primary product count does not double-count maintenance.

Latest T21d M14 accepted merge55fa8a2e03225c7c95f98334643c9a59d166300f: root2580/all12/ownership15. Latest T11b M1 mergeec1227bca1a780e4f81e675d4f968e23f71fc34c: root2632/all12/Plusmode1/CAMmode2/ownership10, source5c3f03e2bdbd562a2b5e2ab1024fc6eddc3c4292 on070486cc779f5e7caa52c919aefe59790f4c273f. Initial proofs remain archived. No physical validation claimed.

## Active and retained work

No root gate running. T11b M1 tree removed and control lease released; retained branch fully merged. T13a worker_t19a ACTIVE full actual service implementation in retained ../RRV2-T13a, task/T13a, resume022ba46 based21d6bc6. One inspected card-only rebase conflict preserved full provider resolution; all4 kernel paths/inbox byte-identical to2b36b55. Main70b440e synchronized card/ROADMAP in-progress. Both requests resolved; final card section supersedes historical limited scope. Default32KiB resource accounting and actual stopped/configured/provenance integration remain required. No newcard.

T09b worker_t06a ACTIVE actual backpressure in ../RRV2-T09b based322a54c on070486c. Latest37focused actual integration tests pass: real4/8/16 admissions/extra rejection, independent peers under blocked drain, STOP ordering and7+1 ACK reserve, subscriptions/churn, detached mapping admission and original receipt. Full compatibility audit running. Known required fixture migrations: explicit absent submit_consumer branch in contracts/test_backpressure_provider.py and narrow old8ordinary assertion in network/test_host_liveness.py (now7ordinary/13BUSYof20). Await precise committed request and quiescence; do not edit active card or shared tests. Contracts worker_t03b is performing bounded read-only independent integration review; no edits. Retained fullymerged T21d branch available for next exact M15 shared fixture maintenance after request/amendment. Prior network fixture can receive narrow serialized T09b grant after quiescence. No submitted gate failure quota used.

## Immediate scheduling

Continue full T13a implementation and network audit. Process exact T09b requests through existing owner maintenance, then resume complete T09b. Integrate one frozen submission at a time with rebase/fullhost/all12/ownership; native changes also actualPlus1/CAM2. T09b enables radio-tooling T10a; T13a enables T11c then T18 teleop. Camera’s five software/tooling cards are done, physical96-case matrix pending. Other mapping/navigation work follows user-facing priorities. Continue until nothing runnable.

Accepted M14 optional envelope is tuple ('mapping'|'service', canonical JSON bytes<=65536), fixed2048-byte metadata charge plus payload through completion, fixed callback slots/weakrefs/bounded scalars/digest. Public topic mapping:tof or service:<nonreused-u64-subscription>:<allowlisted-topic>, max43 ASCII. Per captured generation/consumer context, bounded idle/churn, mapping FIFO across sensors, no callback before submit returns/guard arms including eager factories. connection_generation returns Ok(int)/Error; retained generation alone never authorizes retiring-session delivery. Original captured receipt must survive asynchronous policy handling.

M14/T09b defer legacy ToF and optional service callbacks cooperatively. Typed mapping and Recorder remain inline; scheduling is not arbitrary CPU/disk isolation. Q015/T13b require actual typed/legacy mapping processing isolation and T15a requires slow-disk worker isolation. Complete those existing cards without new scaffolding or overstating present capabilities.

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
