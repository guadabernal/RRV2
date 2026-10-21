from dataclasses import replace

import pytest

from rrv2.navigation.coordination import (
    Authorization, CentralCoordinator, CoordinatorIdentity, CoordinatorLimits,
    Envelope, FakeCoordinator, IntentKey, OccupancyEvidence, ReservationIntent, ReservationSpace,
)
from rrv2.protocol.types import Code, Identity, Ok, Revision, Stamp
from rrv2.navigation.planning_values import OriginScope


SPACE = ReservationSpace('world', b'w' * 32, 8, 8)


def envelope(*cells):
    result = bytearray(64)
    for index in cells:
        result[index] = 1
    return Envelope(SPACE, bytes(result))


def evidence(source, cells, *, now=100, acquisition=1, stopped=True, valid_until=10000):
    stamp = Stamp(source, 'state', acquisition, acquisition, 0, now, None, None,
                  Revision(1, 1, b'h' * 32), 1)
    return OccupancyEvidence(stamp, envelope(*cells), stopped, now - 1, valid_until, b'e' * 32)


def authorize(owner, robot, cells, *, now=100, generation=1, available=('path', 'tof')):
    source = Identity(robot, 2, 3)
    origin = OriginScope(b'r' * 16, 1, 3, 2, 1, Revision(1, 1, b'h' * 32))
    authorization = Authorization(owner.identity, source, origin, generation, bytes([robot]) * 16)
    assert type(owner.authorize(authorization, evidence(source, cells, now=now), available, now)) is Ok
    return authorization


def intent(authorization, operation, corridor=(9, 10), holding=(11,), *, priority=1,
           expires=1000, wait=1000, required=()):
    return ReservationIntent(IntentKey(authorization, bytes([operation]) * 16), b'c' * 32,
        envelope(*corridor), envelope(*holding), priority, expires, wait, required)


@pytest.fixture(params=(CentralCoordinator, FakeCoordinator))
def owner(request):
    return request.param(CoordinatorIdentity(b'i' * 16, 1), SPACE)


def test_reserves_full_corridor_and_holding_area_atomically(owner):
    one, two, three = (authorize(owner, 1, (0,)), authorize(owner, 2, (63,)), authorize(owner, 3, (56,)))
    first = owner.request(intent(one, 1), 100).value
    assert first.phase == 'granted'
    assert first.grant.envelope == envelope(9, 10, 11)
    blocked = owner.request(intent(two, 2, corridor=(11, 12), holding=(20,)), 100).value
    assert blocked.phase == 'waiting'
    assert blocked.blocked_by == (1,)
    unrelated = owner.request(intent(three, 3, corridor=(20,), holding=(21,)), 100).value
    assert unrelated.phase == 'granted'
    assert owner.inventory['grants'] == 2


def test_crossing_and_heterogeneous_envelopes_conflict(owner):
    one, two = authorize(owner, 1, (0,)), authorize(owner, 2, (63,))
    diagonal = intent(one, 1, corridor=(18, 19, 26, 27), holding=(28,))
    crossing = intent(two, 2, corridor=(19, 20, 26, 27), holding=(35,))
    assert owner.request(diagonal, 100).value.phase == 'granted'
    assert owner.request(crossing, 100).value.phase == 'waiting'
    assert owner.cancel(crossing.key, 101).value.phase == 'cancelled'
    wide = intent(two, 3, corridor=(28, 29, 36, 37), holding=(38,))
    assert owner.request(wide, 101).value.phase == 'waiting'


def test_expiry_and_cancel_retain_occupancy_until_new_stopped_proof(owner):
    one, two = authorize(owner, 1, (0,)), authorize(owner, 2, (63,))
    first = owner.request(intent(one, 1, expires=500), 100).value
    waiting = intent(two, 2, expires=1500, wait=1500)
    assert owner.request(waiting, 100).value.phase == 'waiting'
    assert owner.release(first.grant.key, 200).value.phase == 'cancelled'
    assert owner.inventory['grants'] == 0
    assert owner.advance(250).value[0].phase == 'waiting'
    early = evidence(one.source, (0,), now=300, acquisition=2)
    assert type(owner.observe(one, early, 300)) is Ok
    assert owner.advance(300).value[0].phase == 'waiting'
    fresh = evidence(one.source, (0,), now=600, acquisition=3)
    assert type(owner.observe(one, fresh, 600)) is Ok
    assert owner.advance(600).value[0].phase == 'granted'
    assert owner.status(waiting.key, 600).value.grant.expires_ns == 1500


def test_expiry_never_claims_physical_vacancy(owner):
    one, two = authorize(owner, 1, (0,)), authorize(owner, 2, (63,))
    first = intent(one, 1, expires=500)
    owner.request(first, 100)
    waiting = intent(two, 2, expires=1500, wait=1500)
    owner.request(waiting, 100)
    assert owner.status(first.key, 600).value.reason == 'expired'
    assert owner.advance(600).value[0].phase == 'waiting'
    assert owner.status(waiting.key, 600).value.blocked_by == (1,)
    assert owner.advance(1500).value[0].reason == 'wait_limit'
    assert owner.inventory['occupied_cells'] >= 5


def test_changed_duplicate_conflicts_and_exact_retry_never_extends_expiry(owner):
    one = authorize(owner, 1, (0,))
    original = intent(one, 1, expires=500)
    first = owner.request(original, 100).value
    assert owner.request(original, 200).value == first
    assert owner.request(replace(original, expires_ns=800), 200).code == Code.CONFLICT
    assert owner.request(original, 500).value.reason == 'expired'
    assert owner.inventory['grants'] == 0


def test_old_cancellation_cannot_stop_a_successor(owner):
    one = authorize(owner, 1, (0,))
    first = owner.request(intent(one, 1, expires=200), 100).value
    owner.release(first.grant.key, 150)
    fresh = evidence(one.source, (0,), now=300, acquisition=2)
    owner.observe(one, fresh, 300)
    successor = owner.request(intent(one, 2, expires=600), 300).value
    assert successor.phase == 'granted'
    assert owner.release(first.grant.key, 301).code == Code.STALE
    assert owner.status(successor.key, 301).value.phase == 'granted'


def test_fencing_preserves_space_and_healing_requires_explicit_authorization(owner):
    one, two = authorize(owner, 1, (0,)), authorize(owner, 2, (63,))
    first = intent(one, 1, expires=500)
    owner.request(first, 100)
    old = owner.identity
    before = owner.inventory['occupied_cells']
    owner.fence(200)
    assert owner.identity.instance == old.instance
    assert owner.identity.epoch == old.epoch + 1
    assert owner.inventory['occupied_cells'] == before
    assert owner.request(intent(two, 2), 201).code == Code.STALE
    replacement = replace(two, coordinator=owner.identity, generation=2)
    assert type(owner.authorize(replacement, evidence(two.source, (63,), now=300, acquisition=2), ('path',), 300)) is Ok
    assert owner.request(intent(replacement, 2, expires=1500), 300).value.phase == 'waiting'
    assert owner.authorize(replace(one, coordinator=owner.identity, generation=2),
        evidence(one.source, (0,), now=300, acquisition=2), ('path',), 300).code == Code.NOT_READY
    recovered = replace(one, coordinator=owner.identity, generation=2)
    assert type(owner.authorize(recovered, evidence(one.source, (0,), now=600, acquisition=3), ('path',), 600)) is Ok
    assert owner.advance(600).value[0].phase == 'granted'


def test_different_coordinator_instance_and_time_regression_fence(owner):
    one = authorize(owner, 1, (0,))
    foreign = replace(one, coordinator=CoordinatorIdentity(b'j' * 16, 1))
    assert owner.request(intent(foreign, 1), 100).code == Code.STALE
    original = owner.request(intent(one, 1), 100).value
    assert owner.advance(99).code == Code.STALE
    assert owner.inventory['grants'] == 0
    assert owner.status(original.key, 100).value.reason == 'coordinator_replaced'


def test_fake_partition_healing_does_not_reauthorize():
    owner = FakeCoordinator(CoordinatorIdentity(b'i' * 16, 1), SPACE)
    one = authorize(owner, 1, (0,))
    row = intent(one, 1)
    owner.request(row, 100)
    owner.partition(200)
    assert owner.status(row.key, 201).code == Code.STALE
    owner.heal()
    assert owner.status(row.key, 201).value.phase == 'held'
    assert owner.request(row, 201).code == Code.STALE


def test_capability_assignment_and_request_refusal_are_explicit(owner):
    one, two = authorize(owner, 1, (0,), available=('path',)), authorize(owner, 2, (63,), available=('path', 'thermal'))
    assert owner.assign((two.source, one.source), ('path',), 100).value == one.source
    assert owner.assign((one.source, two.source), ('thermal',), 100).value == two.source
    assert owner.assign((one.source,), ('thermal',), 100).code == Code.NOT_READY
    assert owner.request(intent(one, 1, required=('thermal',)), 100).code == Code.UNSUPPORTED
    assert owner.inventory['requests'] == 0


def test_new_occupancy_revokes_permission_without_clearing_envelopes(owner):
    one, two = authorize(owner, 1, (0,)), authorize(owner, 2, (63,))
    first = owner.request(intent(one, 1), 100).value
    assert type(owner.observe(two, evidence(two.source, (10, 63), now=200, acquisition=2, stopped=False), 200)) is Ok
    assert owner.status(first.key, 200).value.reason == 'occupancy_changed'
    assert owner.inventory['grants'] == 0
    assert owner.inventory['occupied_cells'] >= 6


@pytest.mark.parametrize('adapter', (CentralCoordinator, FakeCoordinator))
def test_inventory_refusal_is_atomic(adapter):
    owner = adapter(CoordinatorIdentity(b'i' * 16, 1), SPACE, limits=CoordinatorLimits(requests=1))
    one, two = authorize(owner, 1, (0,)), authorize(owner, 2, (63,))
    owner.request(intent(one, 1), 100)
    before = owner.inventory
    assert owner.request(intent(two, 2, corridor=(30,), holding=(31,)), 100).code == Code.FULL
    assert owner.inventory == before


@pytest.mark.parametrize('adapter', (CentralCoordinator, FakeCoordinator))
def test_finite_overtakes_protect_an_older_waiter(adapter):
    owner = adapter(CoordinatorIdentity(b'i' * 16, 1), SPACE, limits=CoordinatorLimits(overtakes=1))
    one, two, three, four = (authorize(owner, n, (cell,)) for n, cell in ((1, 0), (2, 63), (3, 56), (4, 7)))
    owner.request(intent(one, 1, expires=500), 100)
    low = intent(two, 2, priority=1, expires=1900, wait=1900)
    high = intent(three, 3, priority=9, expires=900, wait=1900)
    owner.request(low, 100)
    owner.request(high, 100)
    owner.observe(one, evidence(one.source, (0,), now=600, acquisition=2), 600)
    owner.advance(600)
    assert owner.status(high.key, 600).value.phase == 'granted'
    newcomer = intent(four, 4, priority=20, expires=1900, wait=1900)
    owner.request(newcomer, 800)
    owner.observe(three, evidence(three.source, (56,), now=1000, acquisition=2), 1000)
    owner.advance(1000)
    assert owner.status(low.key, 1000).value.phase == 'granted'
    assert owner.status(newcomer.key, 1000).value.phase == 'waiting'


def test_two_way_corridor_deadlock_holds_without_releasing_occupancy(owner):
    one, two = authorize(owner, 1, (9,)), authorize(owner, 2, (11,))
    first, second = intent(one, 1, corridor=(10, 11), holding=(12,)), intent(two, 2, corridor=(9, 10), holding=(8,))
    owner.request(first, 100)
    owner.request(second, 100)
    assert owner.status(first.key, 100).value.reason == 'deadlock'
    assert owner.status(second.key, 100).value.reason == 'deadlock'
    assert owner.inventory['grants'] == 0
    assert owner.inventory['occupied_cells'] == 2


def test_whole_workspace_exclusion_blocks_unconstrained_exploration_overlap(owner):
    one = authorize(owner, 1, tuple(range(64)))
    two = authorize(owner, 2, (63,))
    assert owner.request(intent(two, 2), 100).value.blocked_by == (one.source.robot_id,)
