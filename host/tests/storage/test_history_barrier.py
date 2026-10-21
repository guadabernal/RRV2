import asyncio
from collections import deque
from dataclasses import replace
from types import SimpleNamespace

import pytest

from rrv2.protocol.types import Ok
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import Prefix
from rrv2.storage.recorder import Recorder
from rrv2.storage.store import HistoryReader, StoreWorker
from test_historical_bundles import Pipeline
from test_replay_enrichment import state
from test_storage_coverage import gap


@pytest.mark.parametrize('operation', [False, True])
def test_admitted_mutations_inside_barrier_start_reconstruction(tmp_path, operation):
    async def run():
        pipeline = Pipeline(tmp_path)
        try:
            await pipeline.start()
            recorder = pipeline.recorder
            completed = asyncio.get_running_loop().create_future()
            started = []
            def begin(_):
                if operation:
                    started.append(pipeline.begin())
                    completed.set_result(None)
                else:
                    assert type(recorder.history_barrier(completed.set_result)) is Ok
            assert type(recorder.offer_replay(state(2, origin=True), begin)) is Ok
            assert type(recorder.offer_replay(state(3, origin=True))) is Ok
            receipt = await asyncio.wait_for(completed, 2)
            if operation:
                history, result = started[0]
                status, _, prefix, reference = await asyncio.wait_for(result, 5)
                assert status == 'ok' and reference is not None and history.finished
            else:
                assert receipt['status'] == 'ok'
                prefix = Prefix.read(receipt['certificate'])
            assert prefix.revision == recorder.coverage.revision == 2
            assert prefix.mutation == recorder.coverage.head.mutation == 2
            assert recorder.coverage.accepts(prefix)
            with HistoryReader(recorder.path, prefix=prefix.value()) as reader:
                assert len(list(reader.events(canonical=True))) == 3
        finally:
            await pipeline.close()
    asyncio.run(run())


class QueuedWriter:
    ready = True
    failed = False
    process = SimpleNamespace(exitcode=None)

    def __init__(self, recorder):
        self.owner = StoreWorker(recorder.options)
        self.recorder = recorder
        self.requests = deque()

    def submit(self, raw):
        self.requests.append(raw)
        return Ok(None)

    def receive(self, change=lambda value: None):
        value = decode(self.owner(self.requests.popleft()))
        change(value)
        self.recorder._received(encode(value))
        return value


@pytest.fixture
def queued(tmp_path):
    recorder = Recorder(tmp_path)
    recorder.worker = writer = QueuedWriter(recorder)
    recorder._begin_open()
    writer.receive()
    recorder.offer_replay(state(1))
    writer.receive()
    yield recorder, writer
    writer.owner.store.close()


@pytest.mark.parametrize('field,value', [
    ('source', 'a' * 32), ('storage', (1, 2)), ('epoch', 'b' * 32),
    ('cut', 0), ('through', 0), ('mutation', 9), ('revision', 9),
])
def test_unmatched_writer_certificate_never_gets_parent_authority(queued, field, value):
    recorder, writer = queued
    results = []
    assert type(recorder.history_barrier(results.append)) is Ok
    writer.receive(lambda receipt: receipt['certificate'].__setitem__(field, value))
    assert results[0]['status'] == 'failed'


@pytest.mark.parametrize('fault', ['admission', 'writer', 'failed', 'missing', 'ticket', 'replaced'])
def test_bad_barrier_receipt_or_owner_never_starts_history(queued, fault):
    recorder, writer = queued
    completed, dispatched = [], []
    operation = recorder.reconstruct(1, 1, dispatched.append, dispatched.append,
                                     lambda: True, lambda *value: completed.append(value))
    if fault == 'admission':
        recorder.coverage.quarantine('source_admission_refused')
    def change(receipt):
        if fault == 'writer':
            receipt['coverage']['healthy'] = False
        elif fault == 'failed':
            receipt['status'] = 'failed'
        elif fault == 'missing':
            receipt.pop('certificate')
        elif fault == 'ticket':
            callback = recorder.pending[receipt['ticket']].callback
            recorder.pending[receipt['ticket']].callback = lambda value: callback(dict(value, ticket=999))
        elif fault == 'replaced':
            callback = recorder.pending[receipt['ticket']].callback
            def replace_source(value):
                recorder.coverage.head = replace(recorder.coverage.head, source='c' * 32)
                callback(value)
            recorder.pending[receipt['ticket']].callback = replace_source
    writer.receive(change)
    assert operation.finished and completed[0][0] == 'failed'
    assert not dispatched and operation.phase == 'barrier'


@pytest.mark.parametrize('change', ['mutation', 'gap', 'quarantine', 'binding'])
def test_change_after_acknowledged_cut_retires_operation(queued, change):
    recorder, writer = queued
    completed, dispatched, current = [], [], [True]
    operation = recorder.reconstruct(1, 1, dispatched.append, dispatched.append,
        lambda: current[0], lambda *value: completed.append(value))
    writer.receive()
    assert operation.phase == 'collect' and operation.valid()
    while writer.requests:
        writer.receive()
    assert operation.phase == 'mapper' and decode(dispatched[0])['kind'] == 'history'
    if change in ('mutation', 'gap'):
        recorder.offer_replay(state(1, origin=True) if change == 'mutation' else gap())
        writer.receive()
    elif change == 'quarantine':
        recorder.coverage.quarantine('source_admission_refused')
    else:
        current[0] = False
        operation.pump()
    assert operation.finished and completed[0][0] == 'retired'
    operation.barrier(dict(status='ok', certificate=operation.prefix.value()))
    assert len(completed) == 1 and operation.finished
