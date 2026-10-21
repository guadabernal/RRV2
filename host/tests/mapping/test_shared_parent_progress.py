"""Parent callback contracts with controlled recorder and mapper boundaries."""
import asyncio
from dataclasses import replace
import hashlib
from types import SimpleNamespace

import pytest

from rrv2.mapping import shared as module
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, PAGE_BYTES, SharedRevision, Source, Workspace
from rrv2.mapping.values import CloseResult, STATE_BYTES
from rrv2.protocol.types import Code, Error, Ok
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import Coverage, Prefix
from rrv2.storage.publication import object_id


class Recorder:
    def __init__(self, prefix):
        self.coverage_changed = None
        self.coverage = Coverage(lambda: None)
        self.coverage.opened(dict(prefix=prefix.value(), healthy=True))
        self.worker = SimpleNamespace(failed=False)
        self.closed = False
        self.calls = []
        self.refuse = False

    def submit(self, value, callback, *, limit=65536):
        self.calls.append((value, callback, limit))
        return Error(Code.FULL) if self.refuse else Ok(None)


class Mapper:
    def __init__(self):
        self.calls = []
        self.ready = True
        self.failed = False
        self.process = SimpleNamespace(exitcode=None)
        self.retired = False
        self.deadlines = []
        self.entered = self.release = None

    def submit(self, raw):
        self.calls.append(decode(raw, STATE_BYTES, 32768))
        return Ok(None)

    def retire(self):
        self.retired = True

    async def settle(self, deadline):
        self.deadlines.append(deadline)
        if self.entered is not None:
            self.entered.set()
            await self.release.wait()
        self.process.exitcode = 0
        return CloseResult(True)


class Pending:
    def __init__(self, owner, kind):
        self.owner, self.kind = owner, kind
        self.members = ((b"key", b"d" * 32, "integrated", b"segment", 1,
                         (0., 0., 0.), b"g" * 32),)
        self.page = (owner.serial, hashlib.sha256(encode(self.members, PAGE_BYTES)).digest())
        self.revision = SharedRevision("progress", 1, owner.workspace.selection, "relative/progress",
            (0., 0., 1, 1, .1), (("source", "a" * 32, 1, "open", 0, 0),),
            ((1, "odom/source", "relative/progress", (0., 0., 0.), "fixture"),),
            (), 0, b"\xff", b"\x00", b"\x00", ())

    def start(self):
        owner = self.owner
        if self.kind == "membership":
            owner.phase = "building"
            owner.job = ("advance", owner.generation, None)
            owner._received(encode(dict(status="ok", value=dict(members=self.members))))
            self.members = owner.recorder.calls[-1][0]["members"]
        else:
            owner.candidate = self.revision
            owner._prepared("ok", None)

    def terminal(self):
        return dict(status="ok", digest=self.page[1] if self.kind == "membership" else self.revision.digest)

    def assert_pending(self):
        owner = self.owner
        assert owner.phase == ("staging" if self.kind == "membership" else "committing")
        if self.kind == "membership":
            assert owner.pending_page == self.page
            assert owner.recorder.calls[-1][0]["members"] is self.members
        else:
            assert owner.candidate is self.revision
        assert owner.job is None

    def assert_no_authority(self):
        owner = self.owner
        assert owner.published is None and owner.previous is None
        assert owner.publications == 0 and owner.grants == {}
        assert owner.worker.calls == []


@pytest.fixture(params=("membership", "revision"))
def pending(request, tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    prefix = Prefix("a" * 32, object_id(str(source)), "b" * 32, 1, 0, 1, 0)
    recorder = Recorder(prefix)
    workspace = Workspace("progress", str(tmp_path / "shared"),
        (Source("source", str(source), prefix.source, 1),),
        (Alignment(1, "odom/source", "relative/progress", (0., 0., 0.), "fixture"),),
        "relative/progress", width=1, height=1, resolution_m=.1)
    owner = SharedMaps(recorder, workspace)
    owner.worker = Mapper()
    owner.dependencies = (dict(directory=str(source), capture=prefix.source,
                               storage=prefix.storage, bundles=()),)
    owner.prefixes = (prefix,)
    owner.serial = 1
    owner.build_started = 100.
    owner.reconcile_needed = False
    clock = [100.]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    value = Pending(owner, request.param)
    value.clock = clock
    value.start()
    return value


def test_repeated_progress_retains_inputs_and_has_one_terminal_acknowledgement(pending):
    owner, recorder = pending.owner, pending.owner.recorder
    first, prefixes = recorder.calls[0], owner.prefixes
    for index, now in enumerate((101., 110., 129., 130.), 1):
        pending.clock[0] = now
        recorder.calls[-1][1](dict(status="ok", progress=True, digest=b"wrong"))
        assert len(recorder.calls) == index + 1
        assert recorder.calls[-1][0] == first[0]
        assert recorder.calls[-1][2] == first[2] == (PAGE_BYTES + 512 if pending.kind == "membership" else STATE_BYTES)
        assert len(encode(recorder.calls[-1][0], first[2], 32768)) <= first[2]
        assert owner.commit_started == 100. and owner.generation == 0
        assert owner.prefixes is prefixes
        pending.assert_pending()
        pending.assert_no_authority()
    callback = recorder.calls[-1][1]
    callback(pending.terminal())
    assert owner.phase == ("building" if pending.kind == "membership" else "published")
    assert owner.pending_page is None
    pending.assert_no_authority()
    callback(pending.terminal())
    assert len(recorder.calls) == 5
    asyncio.run(owner._tick())
    assert [value["kind"] for value in owner.worker.calls] == (["advance"] if pending.kind == "membership" else ["published"])
    if pending.kind == "revision":
        owner._received(encode(dict(status="ok", value=None)))
        assert owner.published is pending.revision and owner.publications == 1
        assert set(owner.grants) == {pending.revision.number}


@pytest.mark.parametrize("outcome", ("progress", "terminal"))
def test_callback_after_original_deadline_cannot_resubmit_or_acknowledge(pending, outcome):
    owner = pending.owner
    pending.clock[0] = 130.000001
    owner.recorder.calls[-1][1](dict(status="ok", progress=True) if outcome == "progress" else pending.terminal())
    assert len(owner.recorder.calls) == 1
    assert owner.phase == ("aborting" if pending.kind == "membership" else "commit_timeout")
    assert owner.error == ("durability_failed" if pending.kind == "membership" else "commit_outcome_unknown")
    assert owner.commit_started == 100.
    assert owner.failures == (1 if pending.kind == "membership" else 0)
    assert owner.pending_page is None
    pending.assert_no_authority()


@pytest.mark.parametrize("replacement", ("owner", "prefix", "captured_prefix"))
def test_source_replacement_fences_pending_callbacks(pending, replacement, tmp_path):
    owner = pending.owner
    callback = owner.recorder.calls[-1][1]
    if replacement == "owner":
        source = tmp_path / "source"
        source.rename(tmp_path / "retained-source")
        source.mkdir()
    elif replacement == "prefix":
        owner.recorder.coverage.head = replace(owner.recorder.coverage.head, epoch="c" * 32)
    else:
        if pending.kind == "membership":
            owner.recorder.coverage.quarantine("test_replacement")
        else:
            owner.prefixes = (replace(owner.prefixes[0], cut=2),)
    callback(dict(status="ok", progress=True))
    callback(pending.terminal())
    assert len(owner.recorder.calls) == 1
    assert owner.phase == ("idle" if pending.kind == "membership" else "aborting")
    assert owner.dirty
    pending.assert_no_authority()


@pytest.mark.parametrize("stage", ("first", "progress"))
def test_queue_refusal_aborts_without_retry_or_publication(pending, stage):
    owner = pending.owner
    owner.recorder.refuse = True
    if stage == "first":
        owner.recorder.calls.clear()
        pending.start()
    else:
        owner.recorder.calls[-1][1](dict(status="ok", progress=True))
    count = 1 if stage == "first" else 2
    assert len(owner.recorder.calls) == count
    assert owner.phase == "aborting" and owner.error == Code.FULL.value
    assert owner.failures == 1 and owner.pending_page is None
    assert owner.commit_started == 100.
    owner.recorder.calls[-1][1](dict(status="ok", progress=True))
    assert len(owner.recorder.calls) == count
    pending.assert_no_authority()


def test_older_generation_same_value_callback_cannot_clear_new_pending_state(pending):
    owner = pending.owner
    old_callback = owner.recorder.calls[-1][1]
    owner.generation += 1
    pending.start()
    current_callback = owner.recorder.calls[-1][1]
    current_page, current_candidate = owner.pending_page, owner.candidate
    old_callback(dict(status="ok", progress=True))
    old_callback(pending.terminal())
    assert len(owner.recorder.calls) == 2
    assert owner.pending_page is current_page and owner.candidate is current_candidate
    pending.assert_pending()
    pending.assert_no_authority()
    current_callback(pending.terminal())
    assert owner.phase == ("building" if pending.kind == "membership" else "published")


def test_equal_value_replacement_revision_rejects_older_object_callback(pending):
    if pending.kind == "membership":
        owner = pending.owner
        callback = owner.recorder.calls[-1][1]
        newer = (owner.serial + 1, pending.page[1])
        owner.pending_page = newer
        callback(dict(status="ok", progress=True))
        callback(pending.terminal())
        assert owner.pending_page is newer and owner.phase == "staging"
    else:
        owner = pending.owner
        callback = owner.recorder.calls[-1][1]
        newer = replace(pending.revision)
        assert newer == pending.revision and newer is not pending.revision
        owner.candidate = newer
        callback(dict(status="ok", progress=True))
        callback(pending.terminal())
        assert owner.candidate is newer and owner.phase == "committing"
    assert len(owner.recorder.calls) == 1
    pending.assert_no_authority()


def test_retirement_fences_delayed_progress_and_terminal_callbacks(pending):
    owner = pending.owner
    callback = owner.recorder.calls[-1][1]
    owner.retire()
    callback(dict(status="ok", progress=True))
    callback(pending.terminal())
    assert owner.closed and owner.worker.retired
    assert len(owner.recorder.calls) == 1
    assert owner.commit_started == 100.
    pending.assert_no_authority()


def test_failed_writer_cannot_continue_progress(pending):
    owner = pending.owner
    owner.recorder.worker.failed = True
    owner.recorder.calls[-1][1](dict(status="ok", progress=True))
    assert len(owner.recorder.calls) == 1
    if pending.kind == "membership":
        assert owner.phase == "aborting" and owner.error == "durability_failed"
        assert owner.failures == 1
    else:
        assert owner.phase == "commit_timeout" and owner.error == "commit_outcome_unknown"
        assert owner.candidate is pending.revision and owner.failures == 0
    assert owner.pending_page is None
    assert owner.commit_started == 100.
    pending.assert_no_authority()


def test_cancelled_close_still_settles_and_fences_callbacks(pending):
    owner = pending.owner
    callback = owner.recorder.calls[-1][1]

    async def scenario():
        owner.worker.entered, owner.worker.release = asyncio.Event(), asyncio.Event()
        owner.task = asyncio.create_task(asyncio.Event().wait())
        closing = asyncio.create_task(owner.close())
        await asyncio.wait_for(owner.worker.entered.wait(), .5)
        closing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closing
        callback(dict(status="ok", progress=True))
        callback(pending.terminal())
        assert len(owner.recorder.calls) == 1 and owner.worker.retired
        pending.assert_no_authority()
        owner.worker.release.set()
        result = await asyncio.wait_for(owner.close(), .5)
        assert result.settled and owner.task.done()
        assert owner.worker.deadlines == [101.]
        assert owner.worker.process.exitcode == 0
        assert owner.closed and owner.commit_started == 100.

    asyncio.run(scenario())
