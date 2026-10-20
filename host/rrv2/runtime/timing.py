"""Source-bound intervals for the native acquisition clock, using exact arithmetic."""
from collections import deque
from dataclasses import dataclass
from fractions import Fraction

from rrv2.protocol.types import Code, Error, Identity, Ok, Stamp, uint, require


@dataclass(frozen=True, slots=True)
class Source:
    runtime: str
    generation: int
    identity: Identity

    def __post_init__(self):
        require(type(self.runtime) is str and len(self.runtime) == 32)
        require(len(bytes.fromhex(self.runtime)) == 16)
        uint(self.generation, 64)
        require(self.generation > 0 and type(self.identity) is Identity)


@dataclass(frozen=True, slots=True)
class TimingPolicy:
    """Explicit evidence bounds. Rates are host nanoseconds per device microsecond."""
    evidence: str
    min_rate: Fraction
    max_rate: Fraction
    horizon_ns: int
    quantization_us: int
    capture_uncertainty_us: int
    scheduling_margin_ns: int | None = None

    def __post_init__(self):
        require(type(self.evidence) is str and 0 < len(self.evidence) <= 128)
        require(type(self.min_rate) is Fraction and type(self.max_rate) is Fraction)
        require(0 < self.min_rate <= self.max_rate)
        for rate in (self.min_rate, self.max_rate):
            uint(rate.numerator, 64); uint(rate.denominator, 64)
        for n in (self.horizon_ns, self.quantization_us, self.capture_uncertainty_us):
            uint(n, 64)
        require(self.horizon_ns > 0)
        if self.scheduling_margin_ns is not None:
            uint(self.scheduling_margin_ns, 64)


@dataclass(frozen=True, slots=True)
class Anchor:
    sent_ns: int
    received_ns: int
    received_us: int
    admitted_us: int


def floor(value):
    return value.numerator // value.denominator


def ceil(value):
    return -((-value.numerator) // value.denominator)


class Timing:
    def __init__(self, source, policy, current):
        require(type(source) is Source and (policy is None or type(policy) is TimingPolicy))
        self.source, self.policy, self.current = source, policy, current
        self.anchors = deque(maxlen=4)
        self.revision = self.epoch = None
        self.last_now = 0
        self.failed = False

    def reset(self, revision, epoch):
        self.anchors.clear()
        self.revision, self.epoch = revision, epoch
        self.failed = False

    def invalidate(self):
        self.anchors.clear()
        self.failed = True

    def _bounds(self, anchor, lo_us, hi_us):
        p = self.policy
        lower_delta = lo_us - anchor.received_us - p.quantization_us
        upper_delta = hi_us - anchor.admitted_us + p.quantization_us
        lo = anchor.sent_ns + floor(min(lower_delta*p.min_rate, lower_delta*p.max_rate))
        hi = anchor.received_ns + ceil(max(upper_delta*p.min_rate, upper_delta*p.max_rate))
        return lo, hi

    def add(self, sent_ns, received_ns, received_us, admitted_us, epoch):
        try:
            for n in (sent_ns, received_ns, received_us, admitted_us, epoch): uint(n, 64)
            require(sent_ns <= received_ns and 0 < received_us <= admitted_us)
            if not self.current() or epoch != self.epoch:
                return Error(Code.STALE)
            if self.policy is None:
                return Error(Code.NOT_READY)
            if self.failed:
                return Error(Code.NOT_READY)
            if received_ns - sent_ns > self.policy.horizon_ns:
                return Error(Code.STALE)
            candidate = Anchor(sent_ns, received_ns, received_us, admitted_us)
            if self.anchors:
                prior = self.anchors[-1]
                require(sent_ns >= prior.sent_ns and received_ns >= prior.received_ns
                        and received_us >= prior.admitted_us)
                lo, hi = self._bounds(prior, received_us, admitted_us)
                require(lo <= received_ns and hi >= sent_ns)
            lo, hi = self._bounds(candidate, received_us, received_us)
            require(lo <= hi)
            self.anchors.append(candidate)
            self.last_now = max(self.last_now, received_ns)
            return Ok(None)
        except (ValueError, TypeError, OverflowError):
            self.invalidate()
            return Error(Code.INVALID)

    def interval(self, acquired_us, now_ns, *, uncertainty_us=0, receipt_ns=None):
        try:
            for n in (acquired_us, now_ns, uncertainty_us): uint(n, 64)
            if not self.current(): return Error(Code.STALE)
            if self.policy is None or self.failed or not self.anchors: return Error(Code.NOT_READY)
            if now_ns < self.last_now:
                self.invalidate()
                return Error(Code.STALE)
            self.last_now = now_ns
            p = self.policy
            active = [a for a in self.anchors if now_ns - a.received_ns <= p.horizon_ns]
            if not active: return Error(Code.STALE)
            uncertainty = uncertainty_us + p.capture_uncertainty_us
            lower, upper = acquired_us-uncertainty, acquired_us+uncertainty
            uint(lower, 64); uint(upper, 64)
            bounds = [self._bounds(a, lower, upper) for a in active]
            lo, hi = max(v[0] for v in bounds), min(v[1] for v in bounds)
            if receipt_ns is not None:
                uint(receipt_ns, 64)
                require(receipt_ns <= now_ns)
                hi = min(hi, receipt_ns)
            uint(lo, 64); uint(hi, 64)
            require(lo <= hi)
            if any(max(abs(lo-a.received_ns), abs(hi-a.received_ns)) > p.horizon_ns for a in active):
                return Error(Code.STALE)
            return Ok((lo, hi))
        except (ValueError, TypeError, OverflowError):
            return Error(Code.INVALID)

    def acquisition_age_ns(self, stamp, now_ns):
        if (type(stamp) is not Stamp or stamp.identity != self.source.identity
                or stamp.revision != self.revision or stamp.native_epoch != self.epoch):
            return Error(Code.STALE)
        if stamp.acquired_us is None or stamp.received_ns is None:
            return Error(Code.NOT_READY)
        result = self.interval(stamp.acquired_us, now_ns,
            uncertainty_us=stamp.uncertainty_us or 0, receipt_ns=stamp.received_ns)
        if type(result) is Error: return result
        age = max(now_ns-result.value[0], now_ns-stamp.received_ns)
        try: uint(age, 64)
        except ValueError: return Error(Code.INVALID)
        return Ok(age)

    def native_expiry_ns(self, expires_us, now_ns):
        if self.policy is None or self.policy.scheduling_margin_ns is None:
            return Error(Code.NOT_READY)
        result = self.interval(expires_us, now_ns)
        if type(result) is Error: return result
        expiry = result.value[0] - self.policy.scheduling_margin_ns
        return Ok(expiry) if expiry > now_ns else Error(Code.STALE)

    def device_deadline_us(self, host_deadline_ns, now_ns):
        try: uint(host_deadline_ns, 64); uint(now_ns, 64)
        except ValueError: return Error(Code.INVALID)
        p = self.policy
        if p is None or p.scheduling_margin_ns is None: return Error(Code.NOT_READY)
        target = host_deadline_ns-p.scheduling_margin_ns
        if not now_ns < target <= now_ns+p.horizon_ns: return Error(Code.STALE)
        if not self.anchors: return Error(Code.NOT_READY)
        a = self.anchors[-1]
        # Monotone upper endpoint permits a bounded 64-step integer search.
        low, high = 0, 2**64-1
        while low < high:
            mid = (low+high+1)//2
            _, upper = self._bounds(a, mid, mid)
            if upper <= target: low = mid
            else: high = mid-1
        result = self.interval(low, now_ns)
        if type(result) is Error: return result
        return Ok(low) if now_ns < result.value[0] and result.value[1] <= target else Error(Code.NOT_READY)
