# Standalone arrow-key teleop

This window connects to the existing persistent fleet API. It neither starts the
fleet service nor opens a robot connection. Closing it releases its captured
manual ownership; the fleet service, mapping, recording and other clients remain
running. Software tests use synthetic robot packets, not physical robots.

## Launch

Install the locked environment and start/configure the fleet service using
[persistent-client-api.md](persistent-client-api.md). Use actual operator-evidenced
canonical configuration; the checked-in examples are not calibration proof.
Firmware must have the implemented v2 control features enabled. Discovery or a
connected indicator alone is not permission to move.

In a separate terminal, supply the same separately provisioned API credential
without putting it in command history or a command argument:

```sh
read -r -s -p 'Client API credential: ' RRV2_CLIENT_TOKEN
printf '\n'
export RRV2_CLIENT_TOKEN
host/.venv/bin/python -m rrv2.clients.teleop --port 8765
```

The endpoint is always `127.0.0.1`. Python3.12 and Tk8.6 or later are required.
`--help` works without initializing a window. The standalone package needs no
extra dependency or installed command entry point. A disconnected/failed client
must be closed and launched again deliberately; there is no automatic reconnect,
configuration, takeover, arming or resumed motion.

## Operate

1. Select the intended robot in the dropdown. Its robot ID disambiguates names.
   Unconfigured/offline robots are visible but cannot be armed. Missing current
   canonical revision or negotiated boot identity also disables arming.
2. Choose a bounded requested speed:0.01–0.15m/s, default0.03m/s. Changing speed
   disarms. Firmware applies the actual calibrated limits and sensing vetoes; a
   UI value below0.15 is not necessarily allowed for that robot.
3. Click **Arm**, then hold an arrow. Arm transfers keyboard focus away from the
   dropdown. Up/down request positive/negative linear velocity; left/right request
   ±0.3rad/s. Up+left/right combine; opposing arrows cancel their respective axis.
   Repeated presses do not accumulate commands. With no nonzero input, arming
   alone does not acquire or renew motion ownership.
4. Releasing any held arrow ends that motion interval, clears all held arrows and
   disarms. Focus loss, robot selection change, **Stop / disarm**, close, stale UI,
   failed command and changed robot identity/configuration also stop/disarm.
   Explicitly Arm again for another interval; returning focus never resumes.

Front-only sensing can reject reverse and pivot requests. The window displays
that failure and stays disarmed; it does not mark unknown space free or bypass
safety. An accepted command is not a measurement of actual wheel movement.

Manual ownership is requested without takeover. Another owner's conflict is
shown as an error; the window never steals ownership. The UI requests the API's
nominal300ms lease. A robot with stricter configured authority limits may reject
that request; the window does not guess a replacement policy.

## Timing, switching and cleanup

Tk runs on the main thread, with one asynchronous API thread. Two bounded latest
value slots transfer input and status; there is no command backlog. Input pulses
are sent every20ms. A missing/future-dated pulse or command response older than
80ms latches disarmed state independently of the API's automatic heartbeat.
A healthy networking thread therefore cannot keep renewing a frozen UI's motion.

The controller attempts a drive every20ms and a grant renewal every100ms, with at
most one ordinary API operation in flight. Discovery is refreshed every500ms and
again after acquisition, before first drive. Delayed operations are allowed to
settle, never replayed in a catch-up burst. Native leases are authoritative:
T11c clips driving to the original pose acquisition plus the checked horizon,
normally100ms or less with pose age/configuration. Neither a requested300ms lease
nor these Python scheduling intervals guarantees continuous or real-time motion.
Congested links or a busy UI can deliberately stop the robot.

Each motion interval retains the exact immutable `ClientGrant`, including its
nonreused endpoint handle and complete grant evidence. Successful renewal replaces
that evidence. Local input generations and post-acquire discovery fence late
operations and connection/configuration changes, including reused wire IDs.

Automatic cleanup calls `Client.release(robot, captured_grant)`. The accepted
Authority owner validates that captured grant, invalidates authority, emits the
actual STOP and awaits its command acknowledgment. This provides STOP/release
without the grant-free `stop(robot_id)` operation, which could target a replacement
robot. No broad STOP is sent by stale cleanup. An in-flight request settles before
captured release; native short leases bound motion while transport is delayed.
A late successful acquisition/renewal is retained only to release its exact grant.

Switching waits for successful old-owner release before allowing a new Arm.
Arm clicks during cleanup are discarded. Failed or ambiguous cleanup closes the
client and keeps motion disabled; an arbitrary error is never labelled stopped
proof. The window stays open while closing collects the bounded client operation
and I/O thread. No assigned robot write is cancelled by the GUI.

## Validation and manual visual QA

Automated tests exercise input combinations, repeat/release timestamps, focus,
switch/close, stale UI/API heartbeat, delayed acquire/renew/drive, one-operation
bounds, failed cleanup, and actual separate I/O-thread liveness. Real authenticated
API/runtime tests use three synthetic robots. They verify old-owner STOP completion
before the next robot is armed, unchanged third-robot control, persistent viewer
acquisition, continued ToF mapping, and continued capture recording.

Live Tk visual QA is **pending**. On an operator-controlled nonmoving simulator
setup, check dropdown identity labels, unavailable/ownership/conflict messages,
Arm focus transfer on each target OS, normal and X11 autorepeat, release of either
key in a chord, alt-tab/focus loss, selection changes and close while a reply is
delayed. Verify that closing the window leaves the host and other clients alive.
Record Python/Tk/OS versions and observed outcomes. The author imported Tk9.0
without opening a window; that is not visual QA.

Physical calibration, stopping distance, cliff response, radio congestion and
stack/timing qualification remain pending. Follow the procedures in
[local-safety.md](local-safety.md) before any physical motion trial; this card does
not claim those results or implement deferred navigation/reservation tracking.
