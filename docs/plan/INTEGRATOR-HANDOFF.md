# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. Physical validation remains pending separately.

## Accepted state

26 of67 cards done: all16 foundation plus T03b,T04a,T06a,T06b,T19a,T19b,T21b,T20a,T04b,T12a. All independently reviewed/rebased/full host suite/all12 firmware builds/ownership checked before merge. Canonical decisions throughD148.

Latest T12a source0b2b50620d6e19e2c1cdd75b42e810689d077136, testedmain27a54597038a70d3d06e2b0c7a53c63c1ef09a76, merge9d30201e43322241e6c7a59084b1041480ff0e3a:1152tests passed16warnings138.64s, all12builds/7-pathownership passed; proofT12a.json. Rootgate2768 exited0. Remove clean tree/release after this commit. T12b nowready but camera/network/control priorities continue first.

Prior T04b source63e9283109111976b57fb4fad5f3fa5e6af98bf5, testedmainf89f6331f10be3a0eb87f57d994c433fe4e55ddf, mergea024aeb86b7a9ea1f810769933aa11d626dd8aae:1091tests passed16warnings137.59s, all12builds/20-pathownership plus independent Plusmode1/CAMmode2 builds passed. Evidence T04b.json/T04b-opt-in.json. Root gates30703/11110 exited0; no root processes. Remove clean T04b tree/release after this commit, then assign ready T05a to its worker.

Prior T20a source662ffe6219bd9eea5498a3a3cf8ceb34b004db07, testedmain782fcd89c08ea44d7a87dfff3a2aef530dc76cb5, merge54efcba622266b510d8931ffdb13ef689e1374c9:992tests passed16warnings205.37s, all12builds and7-path ownership passed. Evidence docs/plan/integration/T20a.json. Root gate52064 exited0. Camera retries now probe every30s through same-boot five-minute outages;1–2fps bounded independent JPEG and lease safety. Q007 whole-device-boot freshness limitation remains explicit Play, not fabricated identity. No thermal claim.

Prior T21b source435ef2d3b73f571f0a11feac2862cfa57af2313e, mergec32478e195de7fb4cda435ebf146d08635930c08:931tests/all12 plus real Plusmode1/CAMmode2 builds passed; proofs T21b.json/T21b-opt-in.json. All prior provenance is in merged cards and docs/plan/integration.

Foundation sequence completed: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP and PHASE0-REPORT retain boundary proofs.

## Active and retained work

Runtime fits three child workers plus root. Reuse existing workers through followup_task; retained threads prevent fresh spawns. Workers never spawn children. Names do not identify current cards.

| Worker | Task/tree | State |
|---|---|---|
| task_worker_t03b | ../RRV2-T21c, task/T21c | Active packaging/CI plus exact shared deadline fixture provider. Basecc771c1; implementation/full checks underway. |
| task_worker_t06a | ../RRV2-T05a, task/T05a | Assigned from82d463e; T04b tree removed/released. |
| task_worker_t19a | ../RRV2-T20b, task/T20b | BLOCKED/QUIESCENT0f13df69, REQ1 camera.md provider; no implementation. T12a retained REVIEW/QUIESCENT70bcd216. |
| retained quiescent | ../RRV2-T07a, task/T07a | BLOCKED310aaa1, no production edits; REQ1 waits T21c exact shared fixture. |

T20a tree removed and lane released; branch retained. T20b created fromfcb8fa4 and assigned task_worker_t19a. T12a REVIEW/QUIESCENT70bcd2163426c8711c759ca474785089d20e4ee8:992tests/12builds/coord30/ownership7passed, no processes. T21c REVIEW/QUIESCENT0b8e6fedb9928476bbfffa59508a4c79b1a392be (935tests/all12/coord30/ownership13); exact action refs verified. T20b will request one exact camera.md clarification (identity passed into CaptureClient; separate host health semantics) through this existing contracts owner before integration. Grant/amend/rebase/resume T21c once request committed; no new card. Integrate T12a meanwhile, keeping main fixed during each gate. T05a follows T04b; T07a resumes after T21c. T12a/T12b/T13a are teleop prerequisites; other mapping/navigation wait behind camera/network/control goals. Never recreate retained worktrees or release unmerged leases.

## Provider and review details

T21b mergec32478e resolves T04b REQ1/2, T20a REQ2 and T12a REQ1; each resumed card annotated. Defaults remain legacy. Explicit per-instance host PolicyOptions and native RRV2_PROTOCOL_MODE0/1/2 enable negotiation; no owner bits advertised until implemented. Fixed native caller-owned state, final ACK drain budget, current immutable identity independent of diagnostic retention. Runtime raw STATE reaches control before estimation with before/after-await fences; Ok(None) admits, Unsupported falls through, other errors stop. No fabricated calibrated estimate. Typed activate_config(snapshot,identity) preserves no-arg adapter, enforces stopped/current/reentrancy and atomic estimator+mapper preparation.

T04b actual native/host caller integration now complete: mask3 BEGIN/CHUNK/COMMIT→durableRESULT+freshmatchingrawSTATE→identical Session/estimator/mapper snapshot. Selected config stays disarmed pendingT05a. Native4608exactbytes/32non-evictingperbootledger/48KiBownerbudget;20KiBNVS capacity model covers six max updates. Dual exact blobs+checksummed atomic selector; failed recovery inhibits motion. Host16peers/32IDs each/8MiBlogicalcharge, explicit COMMIT-only retry/operation expiry, valid NACK/publication-not-ready keeps transport alive. Reset retains raw acquisition anchor and forbids legacy fallback after raw observation; captures owner identity across awaits/replacements. Full author1030tests,16warnings195.01s;12builds75.826s; opt-in2builds13.711s;coord30/ownership20. Early source review completed; inspect final diff/card before gate and repeat opt-in builds independently. No failed submitted-review correction used.

T12a strict per-sensor quaternion/FOV/grid/range/floor geometry; bounded64 first-target zones. Reject absent/unknown sensors/grid mismatch; configured path never silently falls back. Explicit legacy-unverified no-snapshot adapter remains for shared compatibility. Atomic reset/carry/binding prevents old geometry under new revision. Earlier61geometry+37unchanged characterizations passed, former shared fixture blocker nowresolved; final checks underway. Preserve legacy distinction in canonical decisions on merge.

T07a proposed network defaults:5sconnect, independent5shandshake from TCP success,5s no-send-progress,10s peer silence. Honor activeconnect_timeout_ms projection. Only complete accepted framed/authenticated packets count liveness; no motor lease/freshness renewal. REQ1 exact shared native_network_binding.cpp provider inT21c: absent RRV2_NETWORK_DEADLINES_VERSION retains old1501/2001ms, version1 selects new boundaries/fixture4567ms, unknown rejects; all22scenarios preserved. T07a separately owns exact prior diagnostics_harness.cpp for27timing scenarios. Q008 distinguishes unprojected JSON write/idle/heartbeat settings from active runtime policy; laterT10a/T21d resolve without newcard.

T21c basecc771c1 has integrator grants in currentmain for exact shared fixture above, schema.py resource discovery only, docs/development.md. Original acceptance all required: reproducible package runtime/UI/analysis/test groups+uvlock, installed wheel offline authoritative schema bytes outside checkout, CLI smoke, Nodev26.5.0 onPATH, CI all12 dummy-onlybuilds/loopbacktests, Python3.12/Tk8.6+ documentation; preserve framework Arduino2.0.17/IDF4.4.7/platform7.0.1. No new cards.

## Persistent rules and commands

No further scaffolding splits/prerequisite cards. Minimum complete acceptance; optional followups QUESTIONS; continue same card across sessions. Narrow outside-path requests through existing owner, explicit author quiescence before metadata amendment/rebase. One retained branch per lane including blocked/review. Root edits ROADMAP only while authors active. Failed submitted gate: one correction then block on repeated failure, continue other work. T01a/T02m used one historical documentation correction; current submitted cards none.

Use committed helpers under scripts/agent, not /tmp:

1. Review acceptance/diff/inbox; require clean QUIESCENT author and no author processes.
2. Publish ROADMAP review/commit, rebase task on currentmain. Inspect every dependent result; stop on conflicts.
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`; exactpytest/all12/ownership/clean stable refs. **Do not advance main during gate.**
4. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent` performs one guarded merge, leaves card/ROADMAP/proof edits uncommitted.
5. Append canonicaldecisions/handoff/questions, validateplan/diff, commitcoordination. `git worktree remove ../RRV2-ID` noforce; `python3 scripts/agent/coordination.py release ID`; retainbranch.
6. `scripts/agent/new-task.sh ID` serialcreates/reservesfrommain; publish ROADMAP in-progress commit, dispatch. Never also directcreate. `rrv2-plan-status.py` shows ready/occupied; --card onlyquiescent.

Exactpytest/dummyflags/twelveenvironments inAGENTS. Freshisolated Python3.12env and current declareddeps; nevercopyprivatefiles/environments. Checkprivateheaderabsence only. Loopbackallowed; historical17sandboxfailuresnotproduct. Planvalidator67cards/all21lane-pairszerooverlap,coord30tests. Q001–3 physical/GUI, Q004T09adiagdelivery, Q005optionalHTTPregistration, Q006clientdiagnostics,Q007cameraboot,Q008policyprojection.

Current dispatch: T04b removed/released; T05a createdbase82d463e and assignedcontrolworker. T20b blockedQUIESCENT0f13df69. T21c exact camera.md grant+acceptance amended on main with author quiescent; rebase/resume existing T21c for this documentation-only provider, preserving original packaging acceptance. T12a rootrebase/gate next while provider proceeds. No root gate active at this edit.

Current continuation: T12a accepted, clean tree removal/release pending after this commit. T21c rebased/resumed4e76550, providerdocb0628a9, full author gates ongoing, no unresolved original request. Root early review of camera.md passed. T20b author resumed independent existing-contract JPEG/cache work only while REQ1 remains unresolved; changed capture signature/health/finalbinding must await provider merge. T05a author auditing a precise request bundle for assigned command sequence receipt, shared Grant, authority=>HEALTH capability dependency and absent-by-default app feature declaration. Prefer existing T21d provider after T21c to avoid delaying network/camera release again; await committed exact request before grants. No new card. All root gates exited; main may now move for coordination.

Latest dispatch: T12a tree removed and lane released, branch retained. T21c REVIEW/QUIESCENT71ea1e849c1fec6671d897a917fdf9b4bb00e692, implb0628a9/base27a5459:1095tests16warnings187.67s,all12builds100.277s,coord30/ownership14pass, no processes/blockers. Root rebase/gate next. T20b still independent owned work only until provider merges. T05a reviewing exact provider request; root suggested reuse existing control feature declaration rather than another app-only naming hook. No T21d grant yet; await committed request.

Authority request coordinated before next gate: T05a QUIESCENTadd3fe3, main card copied while author quiescent, REQ2 exact prior test link grant, REQ1 assigned existing T21d with exact6implementationpaths+fleet-v2.md and detailed acceptance. T05a and T07b now depend on T21d; regenerated symbolic overlap table remains zero. T21d may edit transport/server.py only receipt/correlation, not liveness; T07a firmware scope can run concurrently. After T21c merge, dispatch task_worker_t03b to resume T07a and task_worker_t06a to new T21d, leaving T05a retained blocked. T20b continues independent owned work until provider rebase/resolution. No new cards. Canonical decisions throughD150.

T21c independent review1 FAILED only test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims after integrator metadata43b38c6 added T21d exception. Source98256899820f6e9a9876002f32aaa9d5bdbe2a84/base43b38c6:1155pass1fail16warnings138.20s,all12builds/ownership14pass; gate89071 exited1, proofT21c-review1.json. One correction attempt is now assigned: main grants exact test_phase0_boundaries.py toT21c for strict exception characterization+negative tests. No implementation/packaging failures observed; full fresh gates remain required. T05a cleanretained0b27630 aftermetadata rebase, REQ2resolved43b38c6; still blockedREQ1. T20b independentcheckpointd58d57f(sourcee400ec7),58tests/coord30/ownership7pass, nofinalgates; blockedQUIESCENT awaitingcamera provider. No root processes active at this edit.
