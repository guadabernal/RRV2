# T20a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

## T20a proposal: independent bounded delivery and pressure feedback

Use the existing `/capture` endpoint for the default page, one outstanding
borrowed frame, one freshness discard/retry and strict newer driver timestamps.
Expose local observation/generation/acquisition/deadline metadata in HTTP headers;
do not invent fleet identity. Preserve the T19b lifetime and queued drain rules.
Rate starts at 2 fps, drops to 1 after three pressured requests and restores the
configured 1/2 fps ceiling after five healthy requests. Owner-local configuration
needs an off driver and introduces no unowned schema/app wiring. Browser retry
is capped at five failures and publishes only complete decoded responses.

Completed-late SDK sends remain delivered observations with separate deadline
counts, while partial/failed bodies never count served. Deadline checks cannot
preempt SDK calls. HTTPD header values remain caller-owned through send. Keep
default PSRAM count two; optional single-buffer/WHEN_EMPTY and per-attempt shutdown
are explicit evaluation modes, without thermal/workload claims from delivery fps.
Tests execute actual firmware and shipped JavaScript; Node is a test environment
prerequisite requested from integrator/T21c, not a camera package dependency.

## T20a correction: automatic cooldown probes (supersedes five-failure stop)

Early integrator review found the five-failure stop could precede the device's
30-second/five-minute lifecycle retry boundary. Keep four short delays at
1/2/4/4 seconds, then one automatic probe every30 seconds until recovery or
Pause/page exit. Saturate failure count at5 and retain one request/one timer;
there is no queued retry backlog. Success resets the streak and resumes normal
1–2fps. Actual-page tests cover30s/5min outages,64 sustained probes, pause during
cooldown and one response reader. No fake boot identity is introduced; local
frame identity across actual device reboot remains a documented explicit Play
freshness-window reset, with truthful boot-identity integration an optional
follow-up for the integrator's QUESTIONS list.
