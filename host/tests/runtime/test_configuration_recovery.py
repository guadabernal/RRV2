from dataclasses import replace

import pytest

from test_origin_publication import fixture, sample
from rrv2.control.configuration import ConfigTransactions
from rrv2.protocol.lifecycle import LifecycleEvent, RequestId, ZERO_ID
from rrv2.protocol.types import Code, Error, Ok


def setup():
    _, peer, session, evidence = fixture()
    now = [1_000_000_000]
    published = []
    transactions = ConfigTransactions(current=lambda i: i == peer.source.identity,
        publish=lambda snapshot, identity: published.append(snapshot) or Ok(None),
        now_ns=lambda: now[0])
    state = sample(peer, evidence.revision, 1, 1100)
    state = replace(state, stamp=replace(state.stamp, received_ns=now[0]))
    assert transactions.observe(state) == Ok(None)
    current = LifecycleEvent(peer.source.identity, 'status', RequestId(b'c'*16), ZERO_ID,
        result=evidence, current_epoch=evidence.epoch, phase='complete', received_ns=now[0])
    return transactions, peer.source.identity, session.config_snapshot, current, state, published, now


def test_recovery_is_distinct_from_an_activation_transaction():
    transactions, identity, config, current, _, published, _ = setup()
    assert transactions.recover(identity, config, current) == Ok(None)
    assert published == [config]
    assert transactions.status(identity) == Ok(config)
    assert transactions.status(identity, 123) == Error(Code.NOT_READY)
    assert transactions._peers[1].transaction is None
    assert transactions.matches(identity, config)
    transactions.invalidate(identity)
    assert not transactions.matches(identity, config)
    assert transactions.status(identity) == Error(Code.NOT_READY)


@pytest.mark.parametrize('fault', ['lookup', 'identity', 'epoch', 'revision', 'pending',
                                  'stale', 'state_before_status', 'pre_origin', 'moving', 'binding'])
def test_recovery_requires_current_matching_stopped_evidence(fault):
    transactions, identity, config, current, state, published, now = setup()
    if fault == 'lookup': current = replace(current, lookup=RequestId(b'd'*16))
    if fault == 'identity': current = replace(current, identity=replace(identity, boot_id=99))
    if fault == 'epoch': current = replace(current, current_epoch=99)
    if fault == 'revision': current = replace(current, result=replace(current.result, revision=replace(config.revision, config_epoch=99)))
    if fault == 'pending': current = replace(current, phase='pending')
    if fault == 'stale': now[0] += 350_000_001
    if fault == 'state_before_status': current = replace(current, received_ns=now[0]+1)
    if fault == 'pre_origin':
        transactions._peers[1].evidence = replace(transactions._peers[1].evidence, acquired_us=current.result.completed_us)
    if fault == 'moving':
        transactions._peers[1].evidence = replace(transactions._peers[1].evidence, pwm_left=1)
    if fault == 'binding': transactions._current = lambda _: False
    assert type(transactions.recover(identity, config, current)) is Error
    assert not published and transactions._peers[1].recovered is None
