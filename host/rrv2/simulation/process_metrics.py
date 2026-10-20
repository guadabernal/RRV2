"""Bounded measurements of explicitly supplied owned processes on macOS."""
import ctypes
from dataclasses import dataclass, replace
import errno
from itertools import islice
import re
import sys
import time


MAX_PROCESSES = 128


@dataclass(frozen=True)
class OwnedProcess:
    pid: int
    role: str

    def __post_init__(self):
        if type(self.pid) is not int or not 0 < self.pid < 2**31:
            raise ValueError('PID must be a positive signed 32-bit integer')
        if not isinstance(self.role, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', self.role):
            raise ValueError('role must contain 1 to 64 ASCII label characters')


@dataclass(frozen=True)
class ProcessCounters:
    start_ticks: int
    user_ticks: int
    system_ticks: int
    rss_bytes: int | None
    timebase_numer: int
    timebase_denom: int
    exit_ticks: int

    @property
    def cpu_ticks(self):
        return self.user_ticks + self.system_ticks


@dataclass(frozen=True)
class ProcessReading:
    process: OwnedProcess
    started_ns: int
    finished_ns: int
    counters: ProcessCounters | None = None
    error: str | None = None
    error_number: int | None = None
    cpu_delta_ticks: int | None = None
    wall_delta_ns: int | None = None
    cpu_fraction: float | None = None
    delta_error: str | None = None

    @property
    def observed_ns(self):
        return (self.started_ns + self.finished_ns) // 2


@dataclass(frozen=True)
class ProcessBatch:
    started_ns: int
    finished_ns: int
    expected_ns: int | None
    lateness_ns: int | None
    readings: tuple[ProcessReading, ...]

    @property
    def collection_ns(self):
        return self.finished_ns - self.started_ns


class _RusageInfoV0(ctypes.Structure):
    _fields_ = [('ri_uuid', ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64) for name in (
            'ri_user_time', 'ri_system_time', 'ri_pkg_idle_wkups',
            'ri_interrupt_wkups', 'ri_pageins', 'ri_wired_size',
            'ri_resident_size', 'ri_phys_footprint',
            'ri_proc_start_abstime', 'ri_proc_exit_abstime',
        )
    ]


class _Timebase(ctypes.Structure):
    _fields_ = [('numer', ctypes.c_uint32), ('denom', ctypes.c_uint32)]


def _darwin_reader():
    library = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    rusage = library.proc_pid_rusage
    rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    rusage.restype = ctypes.c_int
    system = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    get_timebase = system.mach_timebase_info
    get_timebase.argtypes = [ctypes.POINTER(_Timebase)]
    get_timebase.restype = ctypes.c_int
    timebase = _Timebase()
    if get_timebase(ctypes.byref(timebase)) or not timebase.numer or not timebase.denom:
        raise OSError(errno.ENOTSUP, 'Mach timebase unavailable')

    def read(pid):
        info = _RusageInfoV0()
        ctypes.set_errno(0)
        if rusage(pid, 0, ctypes.byref(info)) != 0:
            raise OSError(ctypes.get_errno(), 'proc_pid_rusage failed')
        return ProcessCounters(
            info.ri_proc_start_abstime, info.ri_user_time, info.ri_system_time,
            info.ri_resident_size, timebase.numer, timebase.denom,
            info.ri_proc_exit_abstime,
        )

    return read


def _delta(current, previous):
    if previous is None:
        return replace(current, delta_error='first_sample')
    before, after = previous.counters, current.counters
    if before.start_ticks != after.start_ticks:
        return replace(current, delta_error='incarnation_changed')
    if (before.timebase_numer, before.timebase_denom) != (after.timebase_numer, after.timebase_denom):
        return replace(current, delta_error='timebase_changed')
    wall_ns = current.observed_ns - previous.observed_ns
    if wall_ns <= 0 or current.started_ns < previous.finished_ns:
        return replace(current, delta_error='invalid_interval')
    if after.user_ticks < before.user_ticks or after.system_ticks < before.system_ticks:
        return replace(current, delta_error='counter_regression')
    ticks = after.cpu_ticks - before.cpu_ticks
    return replace(current, cpu_delta_ticks=ticks, wall_delta_ns=wall_ns,
                   cpu_fraction=ticks * after.timebase_numer / (after.timebase_denom * wall_ns))


class ProcessSampler:
    """Collect synchronously outside the measured event loop. One caller at a time."""

    def __init__(self):
        self._previous = {}
        self._read = None
        self._unavailable_errno = None
        if sys.platform == 'darwin':
            try:
                self._read = _darwin_reader()
            except (OSError, AttributeError) as error:
                self._unavailable_errno = getattr(error, 'errno', None)

    def reset(self):
        self._previous.clear()

    def collect(self, owned, *, expected_ns=None, deadline_ns=None):
        inventory = tuple(islice(owned, MAX_PROCESSES + 1))
        if len(inventory) > MAX_PROCESSES:
            raise ValueError('owned process inventory exceeds limit')
        if any(not isinstance(process, OwnedProcess) for process in inventory):
            raise ValueError('inventory requires OwnedProcess values')
        if len({process.pid for process in inventory}) != len(inventory):
            raise ValueError('duplicate owned PID')
        for stamp in (expected_ns, deadline_ns):
            if stamp is not None and (type(stamp) is not int or stamp < 0):
                raise ValueError('timestamps must be nonnegative monotonic nanoseconds')
        started = time.monotonic_ns()
        readings, previous = [], self._previous
        self._previous = {}
        for process in inventory:
            start = time.monotonic_ns()
            counters, error, number = None, None, None
            if deadline_ns is not None and start >= deadline_ns:
                error = 'deadline'
            elif self._read is None:
                error, number = 'unavailable', self._unavailable_errno
            else:
                try:
                    counters = self._read(process.pid)
                    if not counters.start_ticks:
                        error = 'incarnation_unavailable'
                        counters = None
                    elif counters.exit_ticks:
                        error = 'exited'
                        counters = replace(counters, rss_bytes=None)
                except OSError as failure:
                    number = failure.errno
                    error = 'absent' if number == errno.ESRCH else 'read_failed'
            finished = time.monotonic_ns()
            if error is None and deadline_ns is not None and finished > deadline_ns:
                error = 'deadline'
            reading = ProcessReading(process, start, finished, counters, error, number)
            if error is None:
                reading = _delta(reading, previous.get(process.pid))
                self._previous[process.pid] = reading
            readings.append(reading)
        return ProcessBatch(started, time.monotonic_ns(), expected_ns,
                            None if expected_ns is None else max(0, started - expected_ns),
                            tuple(readings))
