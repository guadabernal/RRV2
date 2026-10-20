from dataclasses import replace
from fractions import Fraction

import pytest

from rrv2.protocol.types import Code, Error, Identity, Ok, Revision, Stamp
from rrv2.runtime.timing import Source, Timing, TimingPolicy

IDENTITY = Identity(1, 2, 3)
REVISION = Revision(1, 1, bytes(32))
SOURCE = Source('a'*32, 1, IDENTITY)
# Synthetic clock assumptions. These do not qualify a physical oscillator.
POLICY = TimingPolicy('simulation-exact-clock', Fraction(1000), Fraction(1000),
                      1_000_000_000, 0, 0, 0)


def clock(policy=POLICY, current=lambda: True):
    value = Timing(SOURCE, policy, current)
    value.reset(REVISION, 1)
    return value


def stamp(acquired=1000, received=1_100_000):
    return Stamp(IDENTITY, 'state', 1, acquired, 0, received, None, None, REVISION, 1)


def test_asymmetric_delay_and_future_upper_bound_preserve_age():
    value = clock()
    assert value.add(900_000, 1_300_000, 1000, 1100, 1) == Ok(None)
    assert value.interval(1200, 1_300_000) == Ok((1_100_000, 1_400_000))
    assert value.acquisition_age_ns(stamp(1200, 1_250_000), 1_300_000) == Ok(200_000)
    assert value.interval(1200, 1_300_000, receipt_ns=1_050_000) == Error(Code.INVALID)


def test_fraction_rounding_and_uncertainty_are_outward():
    policy = replace(POLICY, min_rate=Fraction(2999, 3), max_rate=Fraction(3001, 3),
                     quantization_us=1, capture_uncertainty_us=2)
    value = clock(policy)
    assert value.add(10_000_000, 10_020_000, 1000, 1001, 1) == Ok(None)
    interval = value.interval(990, 10_020_000)
    assert interval == Ok((9_986_995, 10_012_003))
    assert value.acquisition_age_ns(stamp(990, 10_010_000), 10_020_000).value >= 10_000


def test_replaced_source_policy_expiry_and_rollback():
    current = [True]
    value = clock(current=lambda: current[0])
    assert value.add(1_000_000, 1_001_000, 1000, 1001, 1) == Ok(None)
    current[0] = False
    assert value.acquisition_age_ns(stamp(), 1_100_000) == Error(Code.STALE)
    current[0] = True
    assert value.interval(1000, 2_000_000_000) == Error(Code.STALE)
    assert value.interval(1000, 1_100_000) == Error(Code.STALE)
    assert not value.anchors
    assert clock(None).add(1, 2, 1, 2, 1) == Error(Code.NOT_READY)


def test_anchor_bound_and_contradictions():
    value = clock()
    for i in range(10):
        assert value.add(1_000_000+i*100_000, 1_010_000+i*100_000,
                         1000+i*100, 1005+i*100, 1) == Ok(None)
    assert len(value.anchors) == 4
    assert value.add(3_000_000, 3_010_000, 2000, 2005, 1) == Error(Code.INVALID)
    assert value.acquisition_age_ns(stamp(), 3_010_000) == Error(Code.NOT_READY)


def test_both_deadlines_share_evidence_and_require_margin():
    value = clock()
    assert value.add(1_000_000, 1_010_000, 1000, 1005, 1) == Ok(None)
    assert value.native_expiry_ns(1200, 1_020_000) == Ok(1_200_000)
    assert value.device_deadline_us(1_205_000, 1_020_000) == Ok(1200)
    uncertain = clock(replace(POLICY, scheduling_margin_ns=None))
    assert uncertain.native_expiry_ns(1200, 1_020_000) == Error(Code.NOT_READY)
    assert uncertain.device_deadline_us(1_205_000, 1_020_000) == Error(Code.NOT_READY)


@pytest.mark.parametrize('changes', [dict(identity=Identity(1, 2, 4)), dict(native_epoch=2),
    dict(revision=Revision(2, 1, bytes(32))), dict(acquired_us=None), dict(received_ns=None)])
def test_stamp_scope_and_absent_evidence(changes):
    value = clock()
    value.add(1_000_000, 1_010_000, 1000, 1005, 1)
    assert type(value.acquisition_age_ns(replace(stamp(), **changes), 1_100_000)) is Error


def test_unsigned_extrema_never_wrap():
    value = clock()
    assert value.add(2**64-100, 2**64-1, 1000, 1000, 1) == Ok(None)
    assert value.interval(1001, 2**64-1) == Error(Code.INVALID)
    assert value.device_deadline_us(2**64, 2**64-1) == Error(Code.INVALID)
    value = clock()
    value.add(0, 10, 1000, 1000, 1)
    assert value.interval(999, 10) == Error(Code.INVALID)


def test_preserved_reply_receipt_can_precede_latest_consumer_clock_read():
    value = clock()
    assert value.add(1_000_000, 1_010_000, 1000, 1005, 1) == Ok(None)
    assert type(value.interval(1200, 1_300_000)) is Ok
    assert value.add(1_200_000, 1_210_000, 1200, 1205, 1) == Ok(None)
