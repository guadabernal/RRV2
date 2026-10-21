"""Committed callbacks retain the original deadline and candidate fence."""
import pytest
from test_shared_parent_progress import pending


def committed(pending, progress=False):
    return dict(status="ok", committed=True, digest=pending.revision.digest,
                prefixes=tuple(prefix.value() for prefix in pending.owner.prefixes), progress=progress)


@pytest.mark.parametrize("pending", ["revision"], indirect=True)
def test_committed_drain_keeps_deadline_and_acknowledges_once(pending):
    owner = pending.owner
    owner.recorder.calls[-1][1](committed(pending, True))
    assert owner.phase == "draining" and owner.commit_started == 100.
    callback = owner.recorder.calls[-1][1]
    callback(committed(pending))
    assert owner.phase == "published"
    callback(committed(pending))
    assert len(owner.recorder.calls) == 2


@pytest.mark.parametrize("pending", ["revision"], indirect=True)
def test_late_committed_cleanup_cannot_acknowledge(pending):
    owner = pending.owner
    pending.clock[0] = 131.
    owner.recorder.calls[-1][1](committed(pending, True))
    assert owner.phase == "committed_timeout" and owner.error == "committed_timeout"
    assert owner.commit_started == 100. and len(owner.recorder.calls) == 2
    owner.recorder.calls[-1][1](committed(pending))
    assert owner.phase == "aborting" and owner.error == "committed_timeout"
    pending.assert_no_authority()


@pytest.mark.parametrize("pending", ["revision"], indirect=True)
@pytest.mark.parametrize("fence", ["generation", "closed", "candidate"])
def test_stale_committed_callback_only_requests_cleanup(pending, fence):
    owner = pending.owner
    value = committed(pending, True)
    if fence == "generation":
        owner.generation += 1
    elif fence == "closed":
        owner.closed = True
    else:
        owner.candidate = None
    owner.recorder.calls[-1][1](value)
    assert owner.reconcile_needed and len(owner.recorder.calls) == 1
    pending.assert_no_authority()


@pytest.mark.parametrize("pending", ["revision"], indirect=True)
def test_drain_queue_refusal_retains_committed_outcome(pending):
    owner = pending.owner
    owner.recorder.refuse = True
    owner.recorder.calls[-1][1](committed(pending, True))
    assert owner.phase == "committed_timeout" and owner.error == "committed_unacknowledged"
    assert owner.reconcile_needed
    pending.assert_no_authority()
