# Prepare and review physical qualification evidence

This procedure is for a supervisor who can observe and stop the robots. The
current fleet has no complete physical report. The CLI creates a pending plan and
checks the structure and hashes of a human-supplied report offline. A complete
validator result asks for human review. It does not authenticate observations or
certify safe motion.

## Prepare a pending plan

Run these commands from the repository root with the project Python 3.12
environment. Substitute the exact source commit under test. The four robot IDs
below are stable keys from the [recorded fleet inventory](../inventory/recorded-fleet.json), not
network addresses or a statement that the robots are ready.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validation/qualify.py plan \
  --output data/qualification/physical-plan-001 \
  --source-sha YOUR_40_HEX_GIT_COMMIT \
  --robot ccac39d9b4dc --robot 68b639d9b4dc \
  --robot f0b239d9b4dc --robot 70b48b0af6e8
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validation/qualify.py validate \
  --input data/qualification/physical-plan-001/plan.json \
  --evidence-root data/qualification/physical-plan-001
```

The first command creates its directory exclusively. Use a new name for each
attempt. `plan.json` lists the base stage metrics, units, missing reasons, and
required safety reference. The second command returns `pending`. Neither command
contacts a robot, starts a service, or modifies source evidence.
The plan groups robots into pairs and fours in the supplied order. Remaining
unpaired robots need a separately planned partner before advancing.

## Assemble a physical report

Put a `physical.json` report and redacted original evidence files in one new
directory under ignored `data/qualification/`. Keep the source files read-only.
Supply relative evidence paths and SHA-256 digests. Do not place tokens, private
configuration files, JPEG bodies, or credentials in the evidence directory.
Validation requires the report inside its selected bundle, a strict child of
this checkout's `data/qualification/`. The filesystem, home, project, and
`data/qualification/` directories themselves cannot be evidence roots.
The tool rejects traversal, symlink components, known credential directories
such as `.ssh`, `.aws`, and `.gnupg`, and known private names such as
`robot_local.h`, `fleet.local.json`, `.env`, and private-key filenames before
opening those files. Review every supplied file for redaction yourself.
An arbitrary renamed file can still contain secrets. Path checks and hashes
cannot authenticate its contents or prove that it is redacted.

Use `schema: "rrv2.qualification.v1"` and `kind: "physical"`. The root object
contains `run_id`, `source_sha`, `operator`, `created_utc`, and ordered `stages`.
Every stage record contains `id`, `stage`, `participants`, `identities`,
`predecessors`, `supervisor`, `stop_operator`, `started_utc`, `ended_utc`,
`stop_observation`, `command_budget_s`, `clear_area`, `measurements`,
`safety_refs`, `reported_outcome`, `supersedes`, and `repair`. Use `null` for an
unused `supersedes` or `repair`. A reported outcome is `pending`, `pass`, or
`fail`, attributed to the supplied operator. A reported pass is still subject to
the validator's evidence checks and human review.

For each participant, its `identities` entry uses the stable 12-digit robot key.
Supply `robot_id`, `source_sha`, `firmware_image`, `build_environment`, `protocol_mode`,
`board_variant`, `imu_variant`, `configuration_revision`,
`configuration_canonical`, `calibration`, `mount`, `repairs`, `activation`, and
`rollback_image`. The firmware image, calibration, mount, activation, rollback
image, and each repair are evidence references. A reference has exactly `path`
and `sha256`. The canonical configuration and evidence SHA-256 digests are 64
lowercase hex digits. The Git source SHA has 40 lowercase hex digits. The
report preserves the same exact identity in each eligible
predecessor. A new image, canonical configuration, calibration, or mount requires
new predecessor evidence for the affected robot.

Use these production build identities, including an optional `_ota` suffix on
the build environment. Protocol modes are strings. These fields describe the
actual opt-in image, not the default build. A hash does not prove that the image
was installed or that its declared build facts are true.

| Build environment | Board | IMU | Protocol mode |
| --- | --- | --- | --- |
| `rrv2` | `plus` | `bno085` | `"1"` |
| `rrv2_wt901` | `plus` | `wt901` | `"1"` |
| `rrv2_cam` | `cam` | `none` | `"2"` |
| `rrv2_cam_nocam` | `cam` | `none` | `"2"` |

Each metric has `unit`, `measurement`, `missing_reason`, `limit`, and
`limit_missing_reason`. Until observed, leave `measurement` and `limit` as
`null` and provide both reasons. A measurement has numeric `value` and
`uncertainty`, matching `unit`, `origin`, `instrument`, `method`, `operator`,
`observed_utc`, and a `raw` evidence reference. A limit has numeric `value`,
matching `unit`, `approved_by`, and a `source` evidence reference. When present,
set the corresponding missing reason to `null`. The validator compares the
measurement plus uncertainty to a maximum, or minus uncertainty to a minimum.
It does not decide whether the human chose a safe limit or a calibrated
instrument. Resource and radio metrics declare `origin: "device_diagnostic"`.
Stopping, cliff, temperature, and supply metrics declare
`origin: "physical_instrument"`. Software tests, compiler estimates, and
synthetic data are not physical measurement sources. The validator checks the
declared origin but cannot prove it is true. `safety_refs` has the exact names
listed in the plan. A stage marked
pass needs every reference and a command budget below 60 seconds.
For each stationary report, add `imu_acquisition_stack_high_water` and
`imu_acquisition_stack_provisioned` when an IMU is active. For `rrv2_cam`, add
`camera_task_stack_high_water` and `camera_task_stack_provisioned`. These four
conditional metrics use bytes and minimum limits. Do not add camera task metrics
for the driver-disabled `rrv2_cam_nocam` image. For group trials, document the
worst participant value in the method and retain each participant's raw results.
Stack high-water cannot exceed the corresponding provisioned stack, and minimum
heap cannot exceed current free heap. All these resource values use bytes.
Radio loss and its declared limit use percent in the range 0 through 100.
For each relationship, the tool checks the intervals defined by value plus or
minus uncertainty. Entirely contradictory intervals are invalid. Overlapping
intervals that cannot establish the relationship, or loss uncertainty extending
outside its domain, leave evidence incomplete. A relationship is established
when the lower metric's upper bound is at most the upper metric's lower bound.
These are consistency checks, not safe operating thresholds.

The stationary records come first, one per robot. Each one-robot record cites
that robot's eligible stationary ID. A two-robot record cites each participant's
eligible one-robot ID. A four-robot record cites eligible two-robot IDs covering
all four participants. Each pair retains its earlier prerequisites. Order trials
by time for each robot. Measurements belong within the trial's start and end,
and the report time follows every completed trial. Repeating a failed stage requires
`supersedes` with the failed record ID, a `repair` reference, and new attributed
measurements with new raw hashes after the failure. A pending or incomplete
replacement does not resolve a failure. A later failure revokes affected stages
at its level and above. Changed identity revokes all affected stages. Retain
every exact predecessor ID. Revocation also reaches stages that depend on a
revoked record, even when their participants omit the changed or failed robot.
New repair or identity evidence cannot revive those historical descendants.
Supply new trials citing the new eligible predecessor IDs. Retain
the failed record. The last recorded fleet state still
requires new robot 2 IMU mount evidence, robot 3 right encoder and IMU mount
evidence, and robot 4 signs, counts, and camera evidence. Do not infer repairs
from a historical note.

Validate the report with:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validation/qualify.py validate \
  --input data/qualification/physical-001/physical.json \
  --evidence-root data/qualification/physical-001
```

The CLI returns `invalid` for malformed or inconsistent evidence, `incomplete`
for missing measurements, limits, outcomes, or stages, and
`evidence_complete_for_human_review` only after its structural checks pass.
It never returns a physical pass. A separate reviewer checks the original data,
instrument calibration, procedure, limits, and physical outcome.
Exit 0 means a pending plan or structurally complete evidence. Exit 2 means
invalid or incomplete input. Software qualification remains a separately owned
extension. This CLI currently supports only `plan` and `validate`.

Each JSON input is at most 1 MiB, depth 12, and 12,000 values. A report has at
most 64 stage records and 16 distinct robots. Evidence admits 128 distinct
regular files, 64 MiB per file, and 512 MiB total, hashed in 64 KiB chunks.
The tool rejects duplicate keys, unknown keys, nonfinite values, numeric
booleans, traversal, symlink components, special files, and mismatched hashes.
Use real directory paths, including for the evidence root. It preserves partial
output after a write failure and refuses to reuse the output directory.

## Run supervised stages

1. Before any motion, select an approved image and configuration for each robot.
   Record actual board, IMU, camera, protocol, build, calibration, mount, repair,
   and activation evidence. Check battery and supply with instruments. Keep the
   actuator isolated or wheels raised. Confirm that the supervisor and STOP
   operator can identify the same robot. Verify the STOP path, power isolation,
   USB access, and known-good rollback image without flashing. Record main-loop
   and each active acquisition task's stack high-water and provisioned size,
   the word-to-byte conversion source, loop period, free and minimum heap under
   combined sensor, camera, and network load. Compiler stack estimates do not
   satisfy these fields.
2. For each robot that passes stationary checks, put a spotter at a clear,
   contained test area. Define a speed, floor, cliff geometry, supply range,
   stopping distance and time limits, uncertainty, and a command duration under
   one minute before arming. Use the [standalone teleop procedure](../control/standalone-teleop.md)
   and [local safety procedure](../control/local-safety.md) for the actual control
   path. Run one short watched sign and encoder trial, then separate forward,
   release, STOP, stale-sensing, lease-loss, and protected cliff trials. Record
   original logs and external stop and distance measurements for each trial.
   A command acceptance or synthetic test does not measure stopping.
3. Use two independently qualified robots for one bounded coordination trial.
   Record shared frame and map revision, takeover, interruption, reservation
   expiry, both STOP outcomes, and unaffected-robot progress. The motion owners
   must supply the final real client command after integration; this document
   does not invent one.
   Repeat for the second pair before a four-robot trial.
4. Use four individually qualified robots only after both pair trials and
   reviewed software result. Record radio route, AP and channel conditions,
   RSSI and loss, camera interruption and recovery, ambient, board and camera
   temperature, supply, heap, loop timing, and task stack data under the stated
   combined workload. Follow the [radio procedure](../network/conference-radio-procedure.md),
   [camera qualification procedure](../camera/qualification.md), and
   [performance measurement notes](../control/firmware-performance.md). Set
   duration, limits, sampling interval, abort conditions, and supervision before
   longer radio or thermal studies. A short capture does not establish thermal
   stability.

For every motion interval, set one absolute deadline below 60 seconds that
includes setup, command time, observed stop, and cleanup. Do not chain retries.
With the persistent service already available and its API credential supplied
as described in the teleop guide, the existing client command is:

```sh
PYTHONPATH="$PWD/host" PYTHONDONTWRITEBYTECODE=1 python3 -m rrv2.clients.teleop --port 8765
```

For one supervised interval, start a 55-second stopwatch before launch. Release
the keys, select **Stop / disarm**, and close the window by 45 seconds. Reserve
the last ten seconds to observe stopped wheels and isolate actuator power if
needed. If launch or readiness consumes the interval, close without arming and
record an incomplete attempt. This is a human-enforced deadline, not a timed
motion command supplied by the qualification CLI.

Each ordinary report record covers at most `command_budget_s` elapsed seconds.
Longer stationary or four-robot radio or thermal studies need a `study` object
with `kind` of `radio` or `thermal`, `duration_limit_s`, `approved_by`, and a
`source` evidence reference to explicit authorization, limits, and supervision.
The duration limit is positive and at most one day. The command budget remains
below 60 seconds. Study authorization never permits unattended motion.

The operator must remain able to release the controls and select **Stop / disarm**
in teleop. If STOP is unconfirmed, isolate actuator power at once. Keep the
failed and partial logs. Disconnect the battery and any separate motor supply
using the known isolation control. Verify that USB cannot energize the motor
rail before connecting it for recovery. Leave actuator power isolated.
Select the recorded board and approved known-good image and configuration hashes.
Flash only with separate authorization. After rollback, verify the stopped state
and exact identities, then restart at stationary qualification.
