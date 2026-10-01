# Goal and critical-zone readiness

`rrv2.navigation.planner.create_planner(config, query, *, catalog, policy, now_ns, acquisition_age_ns)`
creates one explicitly configured robot's readiness owner. `query` is the existing
immutable `MapQueryPort`; navigation receives no Session, socket, mutable map,
renderer or motor writer. The default runtime service remains inert. T15c supplies
numeric map behavior and T16b adds route search; `plan()` currently returns
`UNSUPPORTED`. Ready here means the goal admission checks passed, **not** that a
route, reservation, control grant or safe physical motion exists.

Use the navigation-owned `Goal` and `Zone` records with the exact fields in
`contracts/interfaces/navigation.md`. Goal and zone IDs are1–64 ASCII bytes;
revisions are nonzero uint64. Coordinates must be finite and within±1,000,000m;
goal tolerance is positive and at most1m. Zones have3–32 distinct vertices, nonzero
area and no self-intersection, overlapping edges or repeated closing vertex. Both
records are immutable. Priority is0–255, higher first. `ordered_goals` sorts goals
in critical zones by highest zone priority, then robot ID and goal ID. This is
scheduling preference only; it cannot override collision, localization or a future
reservation veto. Readiness checks every configured critical zone, highest priority
first with zone-ID ties; unrelated frames conservatively block this stage.

Create `GoalCatalog(explicit_path)` outside a network callback, then pass it to the
planner. `catalog.put(zone)` persists critical-zone policy; `planner.set_goal(goal)`
persists the chosen revision before selecting it. The parent directory must exist.
`catalog.snapshot()` returns immutable goals/zones in deterministic ID order.
There is no automatic startup file, transport command, background writer, deletion,
or capacity eviction. On restart, reopen the catalog and explicitly select a goal;
no mission resumes automatically and no localization evidence is persisted.

The catalog stores at most64 goal IDs,32 zone IDs and128KiB of versioned JSON.
Identical retries are idempotent; changed content at the same revision conflicts,
and older revisions are stale. Updating content requires a greater revision. Current
records and revision floors survive restart; no unbounded revision history is kept.
Writes use a same-directory temporary file, file flush/fsync, atomic replace and
directory fsync. Before replacement a failure leaves the prior committed catalog;
a post-replace durability failure fences the instance with FAILED until reopening
reveals the complete old/new outcome. Corrupt/oversized/duplicate-key catalogs fail
closed without repair. These guarantees assume a single owner and the local
filesystem's documented atomic replace/fsync behavior, not arbitrary network disks
or concurrent independent writers. Save calls perform synchronous disk I/O and
must not run in network reader callbacks.

Feed actual shared `Estimate` values through `planner.observe`. Readiness requires:

- Active matching configuration and explicitly validated calibration evidence;
  estimator status ready, known acquisition/receipt times and a matching
  configuration/calibration/hash. Host receipt age must fit configured STATE
  freshness, capped at350ms, but this alone cannot prove acquisition freshness.
  The explicit synchronous `acquisition_age_ns(stamp:Stamp, now_ns:MonoNs)`
  collaborator must return `Ok(conservative_unsigned_age_bound_ns)` or `Error`.
  Its bound must include device-to-host conversion uncertainty and any transport
  delay; navigation never infers this bound from `Stamp.uncertainty_us` or receipt
  time. Missing/unknown alignment returns NOT_READY. Bounds below receipt age are
  malformed, and bounds over the same freshness budget are stale. The callback is
  checked again before publishing readiness and may not await or reenter mutation.
- Position uncertainty (largest XY covariance eigenvalue) and yaw uncertainty
  within explicit `ReadinessPolicy` limits. Default standard-deviation ceilings
  are0.05m and0.2rad; they are conservative software policy, not physical validation.
- Goal frame exactly `odom/<canonical lowercase robot key>/<odom_epoch>` and goal
  reset epoch matching that odometry epoch. Named world/map goals remain valid
  persistent values but cannot become ready without a future public transform
  provider. No zero transform or boot/session continuity is invented. A replacement
  estimate identity invalidates this instance's evidence and requires an explicitly
  rebound planner. Duplicate samples do not republish invalidated evidence.
- Current numeric occupancy with a single map revision and consistent transform
  revision. Default map age ceiling is1000ms; no rendered pixels or mapping percentage
  is consulted. Final readiness rechecks map/catalog revisions and localization age
  after all callbacks, and rejects reentrant mutation.

Clearance is deliberately conservative at this stage: query the bounding squares
of the current pose and goal, and bounding boxes of every critical-zone polygon,
expanded by calibrated footprint radius, configured stop margin and position
uncertainty. The goal also includes its tolerance. Any cell at or above the default
50% occupied threshold blocks. Unknown cells block by default; explicit
`ReadinessPolicy(unknown_space='allow')` permits unknown endpoint cells, but unknown
critical zones always block. Bounding boxes can overreject corners/concave zones;
this is an admission check, not footprint-inflated path search. The unexamined
space between current pose and goal is never certified safe.

Queries use at most256×256 cells per region,32 critical-zone queries plus two
endpoint queries, and at most65536 cells total per readiness call. Oversized work
returns FULL before its query is allocated; no tiling loop or hidden allocation is
started. Missing/unsupported mapping remains not ready. Local tests provide public
fake ports; they do not activate mapping or assert physical calibration.


The current production runtime has no acquisition-age conversion provider and
preserves unknown `Stamp.uncertainty_us=None`; **T16a does not make it ready**.
Existing estimation/coordinator work (T12b time-domain evidence and T17a's required
bounded device-expiry conversion) must provide boot-scoped, generation-fenced
alignment with an explicit conservative age/error bound before real readiness can
be activated. If those owners lack an adequate public seam, that consumer must
request its exact shared amendment. No guessed zero uncertainty, wall-clock offset
or timestamp rewriting is an acceptable substitute. T16a tests explicitly inject a
synthetic converter with a known device1000us↔host NOW anchor; it is a test fact,
not a runtime inference. A fresh-receipt/old-acquisition test remains blocked even
when a Stamp contains a small nominal uncertainty.

Estimate admission keeps exactly one replay entry for each supported source stream,
STATE and IMU. Their acquisition IDs are independent: a newer IMU with ID2 can
follow STATE ID100, and equal IDs across streams do not imply duplicate content.
Within a stream, the latest identical Estimate is an idempotent replay and never
republishes its old pose/status; changed content under that ID conflicts, lower IDs
are stale, and advancing IDs require advancing device acquisition time. Other
stream names are unsupported rather than growing a source table without a budget.

Publication additionally requires acquisition time strictly newer than the last
published Estimate in the same retained identity. Equal-time cross-stream records
lack a total-order proof and return STALE without consuming that stream's ID; a
later properly timed record can still be accepted. Host receipt time never orders
device samples. Missing acquisition time returns NOT_READY and invalidates current
localization evidence without fabricating a clock or advancing replay/time floors.
A newer odometry epoch immediately invalidates the old origin, even if its time is
missing, older or tied; subsequent older epochs are stale. Boot-scoped replay/time
floors survive reset. An exact replay cannot restore readiness after invalidation,
and replacement identity still retires the planner until explicit reconstruction.
An admitted IMU Estimate marked uncertain conservatively blocks readiness until a
later ready Estimate; admitting an observation is not certifying its pose quality.
