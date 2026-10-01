# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. Physical validation remains pending separately.

## Accepted state

32 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a, T21c, T07a, T21d, T20b, T21e and T20c. Each passed independent acceptance review, rebase, full host suite, all 12 firmware builds and ownership before merge. Accepted trees are removed, leases released, branches retained. Canonical decisions through D188; questions Q001–Q011.

Recent accepted proofs:

- T12a source `0b2b50620d6e19e2c1cdd75b42e810689d077136`, tested main `27a54597038a70d3d06e2b0c7a53c63c1ef09a76`: 1,152 tests, 16 warnings, 138.64s; all12 builds/7-path ownership passed. Acceptance commit `2d27565`, proof `docs/plan/integration/T12a.json`. Tree removed/released. T12b is eligible.
- T04b source `63e9283109111976b57fb4fad5f3fa5e6af98bf5`, tested main `f89f6331f10be3a0eb87f57d994c433fe4e55ddf`: 1,091 tests,16 warnings,137.59s; all12 builds/20-path ownership and extra Plus mode1/CAM mode2 builds passed. Acceptance `82d463e`, proofs T04b.json and T04b-opt-in.json. Tree removed/released.
- T20a source `662ffe6219bd9eea5498a3a3cf8ceb34b004db07`, merge `54efcba622266b510d8931ffdb13ef689e1374c9`: 992 tests/all12/ownership7 passed. Acceptance `fcb8fa4`, proof T20a.json; tree removed/released.
- T21b source `435ef2d3b73f571f0a11feac2862cfa57af2313e`, merge `c32478e195de7fb4cda435ebf146d08635930c08`: 931 tests/all12/ownership29 and extra opt-in builds passed; proofs T21b.json/T21b-opt-in.json.

Foundation completed: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP, PHASE0-REPORT, merged cards and integration proofs retain earlier provenance.

## Immediate continuation

T20c just merged after independent gate47606:1427 tests/16 warnings156.53s, all12 firmware builds and ownership6 passed. Sourceba43099110e7f310d29ff6b3ae1f413d5d83722e, testedmainda41acf5698bcb7a6cefad8b7746379cd441ceca, merge3806e4bf0d49decdd58e7275bb5f5e234c47d66d; proof integration/T20c.json. Remove/release after this acceptance commit. Camera lane's five cards now complete as software/tooling; all96 physical cases remain pending. T21e already acceptedc29bf51/removed/released. No root integration gate running. Coordination30 last passed; all67 metadata/21 overlap rows valid (control/network67 afterT05a→T07b).

| Worker | Current task | Exact state |
|---|---|---|
| task_worker_t03b | T12b | BLOCKED/QUIESCENT0f8e173, source/request5c2757c, copiedmain238c778.50focusedpass/1provider-blocked deselection; full1438pass/6classificationfail, all12+coord30+ownership8 pass. Await M1 classification/lifecycle provider, then resume actual runtime tests/full gates. |
| task_worker_t06a | T16a | ACTIVE helper-created tree from5465206. T05a retained BLOCKED/QUIESCENT4713dce, source/request3f95df1, copiedmain5465206. REQ3 delayed-send/40-STOP coalescing tests pass; full final gates pending selected-context provider. |
| task_worker_t19a | T21d M1 | QUIESCENT4924e57/source7a23f12:1467fullpass/16warnings160.30s, all12+2optin+coord30+ownership21 passed. Root grants REQ-T12b-2 runtime classification and exact control fixture exception now, adds T04b dependency, then rebase/resume; not final review. |
| retained | T07b | BLOCKED/QUIESCENTbb308a2, request3eaf681. Main authoritative card/inbox+nativeconsumergrant+T05adependency83212df. No implementation. Rebase/resume after T21dM1 and T05a accepted; record resolutionSHAs. |

T21d M1 maintenance workflow is in INTEGRATION.md. No new cards. Initial proofs archivedT21d-initial.json andT21d-opt-in-initial.json; finishhelper maywrite currentT21d.json after freshgate. Append M1 acceptance and supplementalstatusdone. Ownedtransportexception only while T07bquiescent. Initialdone baseline does not resolve new requests. Mainstatus remainsdone so accepteddependents stayvalid; authorlocalin-progress/review expected.

Selected-context provider amendment approved after both authors quiesced: append default-zero native-only selected_features to FeatureRequest; NegotiatedState::dispatch copies and overwrites with actualselectedmask only after existing active/current/permission/freshness gates. RequestMeta/wire bytes/callback signature unchanged; native structure layout changes, no binary-ABI claim. Exact new shared path include/protocol/features.h is granted in this amendment. Tests prove forged input overwritten, masks0/3/15, decodeddefaultzero and no callbacks for rejected requests. T05a consumes it to emit STOP HEALTH only when selected; no guessing from priorgrant or privatepolicy reads. Request3f95df1 and provider quiescence1dd6f20 justify this narrow amendment.

Prioritize network resilience, camera and standalone teleop/control prerequisites. T20c camera thermal/recovery tooling is ready after T20b; assign next free slot after T21e acceptance, then retained T12b for teleop prerequisites. T16a ready but mapping/navigation waits until higher priorities advance. Physical evidence stays pending; no new cards/splits.

Recent independently accepted gates:

- T20b source087f6aa7d7c1502bb1c59d143818e85efde0f9db/main d4b52430c2c0b9d9e87c8d4c55e687b67e787b7c;1351tests/16warnings179.95s/all12/ownership14passed; merge57b8afdbc8010752dfa600d03867133bca566287, proof T20b.json.94focused camera cases, actual fleet/HTTP/eight viewers and Node recovery. Two initial author architecture failures fixed within owned layering; no submitted failure or shared assertion waiver.
- T21d sourced5e070fb05fdb19be7b192d24bd1a564ca72ffcd/main2430c7c01dbb883954e8261741b3c1f0bfd92b78;1257tests/16warnings152.17s/all12/ownership22 and independent Plusmode1/CAMmode2passed; merge65a9718cbc29fd110d01ffa2d062f8aed0f48138. Proofs T21d.json/T21d-opt-in.json. Acceptance1029c2e; tree removed/released.
- T07a source4b477d1c912325e481f43e08f2a7349da9b3f21a/main307726f98da4fcb313e3c2361a3f8248f13b2145;1223tests/16warnings151.49s/all12/ownership9passed; proof T07a.json. Acceptance749b13b; tree removed/released.
- T21c source682187134b131278ce6ad28b0cd726fffda9a546/maine3800b7;1179tests/16warnings137.97s/all12/ownership15passed; merge4cbb85125a25d3e9c6b50d90708d63ead4655d7a, proof T21c.json. Acceptance4f20ec2; tree removed/released. One correction used for new metadata characterization; no product assertion waived. Hosted CI not run because no push.

T05a early review feedback (not submitted gate failures): nullable motor hooks cannot bypass configured authority; actual production caller must bind before motion, legacy unconfigured behavior remains explicit. Old revision/session STATE observations must not survive eligibility across config/reset/session boundaries; use matching provenance or clear them, with tests. Honor active remote_lease_ms/state_freshness_ms stricter limits via control-owned Values/parser,350ms remains hard ceiling. Future T11a obstacle/speed policy not claimed. Test actual local/USB/OTA/network STOP/watchdog and late commands. Native production source/tests are still active; root never edits its card.

Accepted T21d resolves T05a sequence/Grant/HEALTH request and T12b minimal Record/ResetBarrier/reset/recording request. Assigned receipt follows actual sealing, is not delivery/authority, and fences captured connection. Cancellation after reservation fails closed only for opted-in assigned path; omitted callback remains compatible (optional Q011 for T07b). Frozen payloads/defaultmode/mask3 unchanged; authoritybit2 requires0|1|3. Native/Python ResetBarrier is inert; trusted control issues/proves, estimator consumes atomically. Initial/reset snapshot may beNone. Active configured legacy origin reset without proof rejects before mutation; staged/unconfigured cancellation preserved. Optional captured-session JSONL Record sink preserves original Stamp/revision/unknowns with flush-only success; no timestamp/carry hook. T12b explicit connection discontinuity remains required.

All21 lane-pair overlaps remain zero; contracts/mapping4 after T12b serialization. Canonical D001–D188, QUESTIONS Q001–Q011. All root sessions13595/87728/77247/23657/41009 completed. Coordination30 last passed; run validator for every coordination integration and tests when scripts change.

## Accepted behavior constraints

T04b:4608 canonical-byte native documents,32 non-evicting per-boot transactions,48KiB owner budget,20KiB NVS capacity model/six max updates. Dual exact-byte slots/checksummed selector/stopped barrier; invalid recovery disarms. Host16 peers/32 IDs each/8MiB logical charge. Correlated durable RESULT plus fresh matching raw STATE precede atomic Session/estimator/mapper publication; preactivation raw STATE has truthful zero revision. Actual mask3 callers tested; config does not grant authority. Explicit COMMIT retry/expiry/abort; valid NACK/not-ready keeps link. Reset/replacement fences proof, retains raw acquisition anchor and forbids stale raw→legacy fallback. Physical persistence/calibration remain pending.

T12a: strict snapshot-derived quaternion/translation/FOV/grid/range/floor geometry, at most64 first-target rays; absent/unknown sensor/grid mismatch rejects. Atomic config preflight/reset/carry avoids old geometry under new revisions. Explicit legacy-unverified no-snapshot compatibility remains; configured path never falls back. Planar base z=0 floor is documented, not physical terrain evidence.

T20a:1–2fps independent bounded JPEG delivery/lease safety; four short retries then30s automatic probes through five-minute same-boot outages. Last complete decoded browser frame retained. SDK calls cannot be preempted; completed late sends count served plus overrun. Optional single-buffer/on-demand settings carry no thermal claim; default PSRAM buffers unchanged. Q007 whole-device reboot freshness reset is explicit Play until trustworthy boot association exists.

T21b defaults remain legacy; explicit host per-instance PolicyOptions/native modes0/1/2 opt in. Fixed native state, final ACK drain budget, current immutable identity independent of diagnostic retention. Raw STATE control-first routing has before/after-await fences; successful raw admission never fabricates calibrated estimation. Typed active publication preserves no-arg legacy path and atomic domain preparation.

## Integrator commands and rules

No further scaffolding splits/prerequisite cards. Minimum complete acceptance; optional followups QUESTIONS; same card may span sessions. Narrow requests through existing owner with explicit author quiescence before metadata amendment/rebase. One retained branch per lane including blocked/review. Root edits ROADMAP only while authors active. A failed submitted gate gets one correction, then block on repeated failure. Never waive tests or physical evidence.

Use committed scripts/agent helpers, not /tmp:

1. Inspect acceptance/diff/inbox; require clean QUIESCENT author and no running author processes.
2. Publish ROADMAP review/commit, rebase task on main. Inspect dependent results; stop on conflicts. Preserve authoritative metadata and handoffs, never commit conflict markers.
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`. Exact pytest/all12/ownership, clean stable refs. **Hold main fixed until gate completes and merge finishes.**
4. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent`: one guarded merge, leaves coordination/proof uncommitted.
5. Append canonical decisions/handoff/questions, validate plan/diff, commit coordination. `git worktree remove ../RRV2-ID` without force, then `python3 scripts/agent/coordination.py release ID`; retain branch.
6. `scripts/agent/new-task.sh ID` serially creates/reserves from main; publish ROADMAP in-progress and dispatch. Never also direct-create. `rrv2-plan-status.py` lists ready/occupied; --card only quiescent.

Exact pytest/dummy flags/twelve environments in AGENTS. Fresh isolated Python3.12 and current declared dependencies; check private-header absence only, never copy private files/environments. Loopback permitted; old17 sandbox failures are not product defects. All hardware outcomes stay pending. Coordination suite30 tests; plan67 cards/all21 lane-pair overlaps zero. Q001–3 physical/GUI, Q004 firmware diagnostic delivery, Q005 optional route registration, Q006 client diagnostics, Q007 camera boot, Q008 timing projection, Q009 config client exposure, Q010 legacy mapping migration.

## Current development review notes

T05a new Authority._exchange originally wrapped assigned send in350ms wait_for, which triggers T21d captured-close on cancellation and recreates congestion disconnects. Worker is correcting intrinsic authority operation-vs-link separation, retaining short local validity and bounded outstanding operations/correlation. Also check repeated STOP superseding an outstanding drain cannot accumulate unbounded send tasks. These are early development observations, not submitted gate failures. Check actual3s delayed captured sends and no grant revival before acceptance.

T20c read-only review covered265-line explicit camera observation CLI and31fake tests: three100-interruption scenarios, truthful abort/recovery/missed-injection/stale-ID, bounded pacing/parsing, physical matrix96cases and header-only measurements. No acceptance concern identified; author full gates underway. It reuses public camera parsing; no production/provider changes. Physical values remainunknown.

## Incoming T12b/T16a findings (not submitted gate failures)

T12b initial _unknown_motion=True made actual runtime permanently uncertain because trusted reset callback is not bound there. Worker is fixing local relative readiness after valid STATE/IMU anchors, keeping unknown survey/world alignment separate from displacement lost across gaps and explicit boot/connection origins. New actual runtime progression/staged→active tests; old-epoch mapper fencing also added.

Those tests found initial IMU has legitimate NOT_READY before first STATE and out-of-history ToF returns NOT_READY; runtime forwards both into transport's fatal domain-error handling. Root requested precise REQ-T12b-2 through existing T21d M1: narrowly classify Sample estimation/projection NOT_READY as nonfatal delivery without fabricated Estimate or integration success, preserve stale/malformed/failed errors and raw-control/current-session fences. Do not mislabel NOT_READY as UNSUPPORTED in owner adapters. Await committed requester/quiescence before amendment.

A related exact fixture request will cover six post-activation inert snapshot_estimate() is None assertions in control-owned test_config_activation.py. T21d temporary exception requires already-done T04b dependency to remove historical cross-lane overlap; T05a stays quiescent. Preserve all transaction/motion assertions and source lists. Version marker absent0 retains old None, version1 checks actual current STATE Estimate, unknown rejects. Do not yet grant outside edits until committed request/provider quiescence.

T16a draft wrongly treated Stamp.uncertainty_us as an acquisition-age bound. Worker is replacing that with an explicit synchronous immutable-Stamp/host-time age-bound collaborator, absent default fails NOT_READY; host receipt age remains independent rejection floor. No invented zero uncertainty or current runtime readiness claim. Later existing real navigation/coordinator integration must obtain actual boot-scoped bounded conversion evidence, not leave a fake collaborator in production. Track as required follow-up upon acceptance; no new card.

Current amendment: REQ-T12b-2 is committed on main; T21d owns the exact control fixture via T04b→T21d→T05a. After committing this amendment rebase/resume M1 (expect only card EOF conflicts; preserve both amendment and handoffs). No root gate running. T20c already removed/released after acceptancea3934a1, sourceba430991, testedmainda41acf,1427/all12/ownership6.

AGENTS238c778 now requires installed project via locked uv sync or editable install after exported requirements; M1 and T16a first CLI import failures were incomplete environment setup, not code regressions or submitted-gate quota. M1 corrected full1467 passes. T16a current source7a6d953 has explicit acquisition-age collaborator;62focused/all12/coord30/ownership6 passed, final exact-source full after environment fix running. Worker task_worker_t06a owns T16a now; next free worker should resume T05a as soon as M1 lands, then T07b/network priority. T12b also needs post-config/reset stale FrameSnapshot/history invalidation review on resume; author remains quiescent.

## Continuation checkpoint after interruption

- T16a rebased source6eae75a9661278295f29cbdb7f26fa01a0acf779 passed independent gate44691 against main e07f638:1489 tests/16warnings188.97s, all12 and ownership6. Not merged: final review found global acquisition-ID ordering across STATE/IMU streams. Author read-only assessment confirms; returning for bounded per-stream replay plus device acquisition-time/epoch fencing and tests, existing Owns only. No failed automated gate; require a fresh full gate on corrected source.
- T21d M1 resumed at07876ab after approved REQ-T12b-2 amendment, provider0d495898.141 focused tests passed. Author full gate identified two prior contracts-owned direct routing expectations for NOT_READY requiring exact migration to nonfatal receipt; author correcting and rerunning. Main initial done remains accepted baseline, supplemental maintenance still active.
- T05a4713dce and T12b0f8e173 remain blocked/quiescent; resume only after M1 accepted, prioritize T05a then T07b. T12b must also clear stale frame/history/config publication on reset/activation. Camera all complete software, physical pending. No root gate running at this checkpoint.

T21d M1 final author REVIEW/QUIESCENT1ec2fdd327390a4cd796b80d356675de99eaf09b (production0d495898, exact receipt expectations8aa69ff):1495fullpass/16warnings159.33s, all12/2optin/coord30/ownership28/diff passed. Independent rebase/gate next. T16a worker active stream/time correction; main held for M1 gate and merge.

T21d M1 ACCEPTED mergeef55489b4c1b3e677031f4752ea5b5318df9b4ff, source1d1fe08f7c391b7f68f84fdbbcb703a08dbe508a, testedmain3fd2ca1:1495/all12/ownership28 and2optin pass. CanonicalD189–D195; proofs archived/current separated. Remove/release T21d after this commit. T05a/T12b provider requests resolved in cards; rebase/resume both next. T07b remainsblocked onlyT05a. T16a correctedQUIESCENT3ea28b/source2e95fa7,1499author/all12/72focused; next rootgate after resumptions.
