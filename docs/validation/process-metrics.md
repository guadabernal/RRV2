# Owned process measurements

`rrv2.simulation.process_metrics.ProcessSampler` reads only the supplied
`OwnedProcess(pid, role)` inventory. It does not discover descendants, schedule
polling, create files, or manage children. The qualification runner owns those
operations and calls `collect` outside the measured event loop.

```python
sampler = ProcessSampler()
batch = sampler.collect(owned, expected_ns=next_sample_ns, deadline_ns=run_deadline_ns)
```

All timestamps use `time.monotonic_ns()`. `expected_ns` preserves the caller's
absolute schedule. `lateness_ns` measures start lateness. `collection_ns` includes
all process reads. Each reading includes its own start and finish interval.
The CPU wall interval uses the midpoint of each observation interval.
The deadline prevents new reads after expiry and flags reads that finish late.
It cannot interrupt a kernel call already in progress.

On macOS, `proc_pid_rusage` with `RUSAGE_INFO_V0` returns the process start tick,
user and system CPU ticks, and resident bytes in one call. Incarnation is the
pair of PID and `start_ticks`, scoped to the running machine boot.
`timebase_numer / timebase_denom` converts Mach absolute ticks to nanoseconds.
Raw counters and the ratio remain integers. The derived `cpu_fraction` is
`cpu_delta_ticks * timebase_numer / (timebase_denom * wall_delta_ns)`.
One fully occupied core is 1. Multiple occupied cores may exceed 1.
`rss_bytes` is current resident memory. Exited snapshots leave it absent.
Apple's [rusage implementation](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/osfmk/kern/bsd_kern.c#L1249)
and [task counters](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/osfmk/kern/task.c#L6811)
establish the CPU fields' Mach tick units.

First readings and changed incarnations have no CPU fraction. Counter regression,
overlapping or invalid intervals, and changed timebases also leave deltas absent
with `delta_error`. Failed reads discard the prior reading. Unsupported platforms,
missing processes, denied reads, expired deadlines, and exited processes have
explicit `error` values. No unavailable value becomes zero.

One batch contains at most 128 unique PIDs. Roles contain 1 to 64 ASCII letters,
digits, underscores, dots, colons, or hyphens. Inventory consumption stops at
129 entries and rejects an overflow. Retained state contains one reading per
successful process in the latest inventory. `collect([])` and `reset()` discard it.
Frozen dataclasses support `dataclasses.asdict` for detached evidence. JSON
consumers must preserve the raw integer values without JavaScript Number rounding.
