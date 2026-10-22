from dataclasses import asdict, replace

import pytest

from rrv2.protocol.lifecycle import LifecycleEvent, ResetEvidence
from rrv2.protocol.lifecycle_wire import encode_event
from rrv2.protocol.types import Identity, Revision
from rrv2.storage.domains import NativeOrigin, ProducerLaunch, TrustedNativeBuild
from rrv2.storage.store import StoreWorker
from test_historical_bundles import request
from test_historical_work_bounds import Work


def origin(source):
    identity = Identity(1, 2, 3)
    event = LifecycleEvent(identity, "epoch", result=ResetEvidence(None, 1, 10, 20,
        Revision(1, 1, b"r" * 32)), current_epoch=1, phase="complete")
    producer = ProducerLaunch("bno085", b"b" * 32, b"m" * 32, 123, 100, 200)
    return NativeOrigin(source, identity, "e" * 32, 1, 300, encode_event(event), producer)


def persist(owner, value):
    for _ in range(64):
        result = request(owner, dict(kind="history_origin", origin=asdict(value)))
        if result["status"] != "ok" or not result.get("progress"):
            return result
    raise AssertionError("native origin preparation did not settle")


@pytest.mark.parametrize("fault", [None, "unknown_build", "wrong_source"])
def test_native_origin_requires_provisioned_build_and_capture(tmp_path, monkeypatch, fault):
    work = Work(monkeypatch, source_io=True)
    trusted = TrustedNativeBuild("bno085", b"b" * 32, b"m" * 32)
    owner = StoreWorker(dict(directory=tmp_path / "capture", native_builds=() if fault == "unknown_build" else (asdict(trusted),)))
    try:
        value = origin(owner.store.source)
        if fault == "wrong_source":
            value = replace(value, source="f" * 32)
        result = persist(owner, value)
        assert result["status"] == ("ok" if fault is None else "failed")
        if fault is None:
            assert persist(owner, value)["origin"] == result["origin"]
            assert persist(owner, replace(value, runtime="a" * 32))["status"] == "failed"
        assert owner.store.db.execute("SELECT count(*) FROM historical_native_origin").fetchone() == (int(fault is None),)
        assert max(item["total"] for item in work.requests) <= 32
    finally:
        owner.store.close()


def test_native_origin_refuses_missing_cutoff_and_unrecorded_launch():
    value = origin("c" * 32)
    event = LifecycleEvent(value.identity, "epoch")
    with pytest.raises(ValueError):
        replace(value, wire=encode_event(event))
    with pytest.raises(ValueError):
        replace(value.producer, prelaunch_ns=201)
    with pytest.raises(ValueError):
        replace(value, received_ns=199)


def test_native_origin_extends_existing_historical_schema(tmp_path, monkeypatch):
    from test_historical_bundle_inventory import seed
    from test_historical_bundles import staged

    work = Work(monkeypatch, source_io=True)
    trusted = TrustedNativeBuild("bno085", b"b" * 32, b"m" * 32)
    owner = StoreWorker(dict(directory=tmp_path / "capture", native_builds=(asdict(trusted),)))
    try:
        seed(owner)
        job, _, _, _ = staged(owner)
        assert owner.store.db.execute("SELECT state FROM historical_jobs WHERE id=?", (job,)).fetchone() == ("verified",)
        assert persist(owner, origin(owner.store.source))["status"] == "ok"
        assert owner.store.db.execute("SELECT state FROM historical_jobs WHERE id=?", (job,)).fetchone() == ("verified",)
        assert owner.store.db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert max(item["total"] for item in work.requests) <= 32
    finally:
        owner.store.close()


@pytest.mark.parametrize("mutation_delta", [-1, 0, 1])
@pytest.mark.parametrize("predecessor", [None, ("f" * 32, b"x" * 32, 1)])
def test_native_domain_authenticates_initial_mutation(tmp_path, monkeypatch, mutation_delta, predecessor):
    from rrv2.mapping.values import ObservationId
    from rrv2.storage.codec import decode, encode
    from test_storage_coverage import gap

    work = Work(monkeypatch, source_io=True)
    trusted = TrustedNativeBuild("bno085", b"b" * 32, b"m" * 32)
    owner = StoreWorker(dict(directory=tmp_path / "capture", native_builds=(asdict(trusted),)))
    try:
        assert request(owner, gap())["status"] == "ok"
        saved = persist(owner, origin(owner.store.source))
        actual = owner.store.coverage()["prefix"]
        assert actual["mutation"] > 0
        submitted = dict(actual, mutation=actual["mutation"] + mutation_delta)
        lanes = tuple(dict(lane=lane, start_us=start, end_us=300000,
                           lower_us=start - 1, upper_us=300001, first_id=1, last_id=3)
                      for lane, start in (("state", 200000), ("imu", 80000), ("tof:1", 300000)))
        domain = dict(origin=saved["origin"], target=ObservationId(1, 2, "tof:1", 2).key,
                      target_us=300000, seed=ObservationId(1, 2, "state", 2).key,
                      seed_us=200000, state_end_us=300000,
                      segment=encode((1, 2, (1, 1, b"r" * 32), 1)), sensor_generation=1, lanes=lanes)
        value = dict(kind="history_certify", job="1" * 32, prefix=submitted, robot=1,
                     domain=domain, predecessor=predecessor)
        result = request(owner, value)
        admitted = mutation_delta == 0 and predecessor is None
        assert result["status"] == ("ok" if admitted else "failed")
        for table in ("historical_jobs", "historical_domains"):
            assert owner.store.db.execute(f"SELECT count(*) FROM {table}").fetchone() == (int(admitted),)
        assert owner.store.db.execute("SELECT count(*) FROM historical_dependencies").fetchone() == (0,)
        if admitted:
            metadata = decode(owner.store.db.execute("SELECT metadata FROM historical_domains").fetchone()[0])
            assert metadata["prefix"] == submitted and metadata["spec"] == domain
            assert request(owner, dict(value, prefix=dict(submitted, mutation=submitted["mutation"] + 1)))["status"] == "failed"
        assert owner.store.coverage()["prefix"] == actual
        assert owner.store.db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert max(item["total"] for item in work.requests) <= 32
    finally:
        owner.store.close()
