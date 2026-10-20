"""Synthetic declarations exercise disk admission, never physical calibration."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys

import pytest

from rrv2.config import build_manifest as bm
from rrv2.config import provision as p
from rrv2.config.loader import ConfigLoader, parse_json
from rrv2.config.schema import ConfigValidationError, canonical_bytes

ROOT = Path(__file__).resolve().parents[3]


def fixture_manifest():
    entries = [
        bm.PARTITION.pack(0x50aa, 1, 2, 0x9000, 0x6000, b"nvs", 0),
        bm.PARTITION.pack(0x50aa, 0, 16, 0x10000, 0x600000, b"app0", 0),
    ]
    table = b"".join(entries)
    table += b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(table).digest()
    table = table.ljust(3072, b"\xff")
    descriptor = bm.DESCRIPTOR.pack(
        b"RRV2BLD", 1, 996, b"plus", b"rrv2_wt901", b"rrv2-control-v1", b"wt901", b"none", b"decoder",
        65536, 0, 3, 0, 1, 16777216, b"dio", b"80m", b"16MB", b"qio_opi",
        hashlib.sha256(table).digest(), 1) + bm.PIN.pack(b"fixture_pin", 42) + bytes(31 * bm.PIN.size)
    return bm._manifest(descriptor, table, dict(elf_sha256="01" * 32, image_sha256="02" * 32,
                                                partitions_sha256=bm.sha256(table)))


def fixture_layers(manifest, *, validated=True):
    values = [json.loads((ROOT / path).read_bytes()) for path in (
        "configs/hardware/plus-wt901.example.json", "configs/robots/examples/plus-wt901.json",
        "configs/experiments/examples/plus-wt901.json")]
    h, _, _ = values
    h["compiled"].update({key: manifest["facts"][key] for key in h["compiled"]
                          if key not in ("flash_bytes", "psram_bytes")})
    def evidence(value):
        if type(value) is dict:
            if set(value) == {"status", "reference"}:
                value.update(status="validated" if validated else "unvalidated", reference="test-fixture-only")
            for child in value.values():
                evidence(child)
        elif type(value) is list:
            for child in value:
                evidence(child)
    evidence(values)
    return values


def inputs(tmp_path, *, validated=True, change=None):
    tmp_path.mkdir(exist_ok=True)
    manifest = fixture_manifest()
    docs = fixture_layers(manifest, validated=validated)
    if change:
        change(docs)
    paths = []
    for kind, doc in zip(p.KINDS, docs):
        path = tmp_path / f"{kind}.json"
        path.write_text(json.dumps(doc, indent=2) + "\n")
        paths.append(path)
    path = tmp_path / "build.json"
    path.write_bytes(canonical_bytes(manifest))
    return (*paths, path), docs


def cli(*args):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "host"), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-m", "rrv2.config", *map(str, args)], cwd=ROOT,
                          env=env, capture_output=True, text=True, timeout=20)


def command(paths, store):
    return [arg for pair in zip(("--hardware", "--robot", "--experiment", "--build", "--store"),
                               (*paths, store)) for arg in pair]


def test_cli_retains_exact_bytes_and_idempotent_canonical_revisions(tmp_path):
    paths, docs = inputs(tmp_path)
    originals = [path.read_bytes() for path in paths]
    store = tmp_path / "store"
    first = cli("candidate", *command(paths, store))
    assert first.returncode == 0, first.stdout + first.stderr
    report = json.loads(first.stdout)
    bundle = p.CandidateStore.read(report["bundle"])
    assert bundle.canonical == ConfigLoader().resolve(*docs).snapshot.canonical
    assert report["candidate_sha256"] == hashlib.sha256(bundle.canonical).hexdigest()
    for kind, raw in zip(p.KINDS, originals):
        assert (bundle.path / f"{kind}.raw.json").read_bytes() == raw
        assert (bundle.path / f"{kind}.canonical.json").read_bytes() == canonical_bytes(parse_json(raw))
    assert cli("candidate", *command(paths, store)).stdout == first.stdout
    assert cli("inspect", "--bundle", bundle.path).returncode == 0
    paths[0].write_bytes(canonical_bytes(docs[0]))
    equivalent = cli("candidate", *command(paths, store))
    assert equivalent.returncode == 0
    assert json.loads(equivalent.stdout)["bundle"] != report["bundle"]
    assert json.loads(equivalent.stdout)["candidate_sha256"] == report["candidate_sha256"]
    assert [path.read_bytes() for path in paths[1:]] == originals[1:]
    docs[0]["defaults"]["fleet"]["capacity"] = 8
    paths[0].write_bytes(canonical_bytes(docs[0]))
    assert "revision content conflict" in cli("candidate", *command(paths, store)).stdout
    docs[0]["revision"] = 2
    docs[1]["hardware"]["revision"] = docs[2]["hardware"]["revision"] = 2
    docs[1]["revision"] = docs[2]["revision"] = 2
    docs[2]["robot"]["revision"] = 2
    for path, doc in zip(paths, docs):
        path.write_bytes(canonical_bytes(doc))
    assert cli("candidate", *command(paths, store)).returncode == 0


@pytest.mark.parametrize("change,diagnostic", [
    (lambda ds: ds[0]["evidence"].update(status="unvalidated"), "hardware: evidence unvalidated"),
    (lambda ds: ds[0]["compiled"].update(pin_map_revision="different"), "compiled: manifest mismatch"),
    (lambda ds: ds[0]["defaults"]["motion"].update(remote_lease_ms=400), "remote_lease_ms"),
    (lambda ds: ds[1]["calibration"]["drive"].update(swap_sides=True), "swap_sides"),
    (lambda ds: ds[0]["defaults"]["controller"].update(kff=.999999999), "controller.kff"),
    (lambda ds: ds[0]["compiled"].update(flash_bytes=8388608), "configured flash"),
])
def test_native_diagnostics_are_retained_drafts(tmp_path, change, diagnostic):
    paths, _ = inputs(tmp_path, change=change)
    result = cli("candidate", *command(paths, tmp_path / "store"))
    assert result.returncode == 2, result.stdout
    report = json.loads(result.stdout)
    assert any(diagnostic in item for item in report["diagnostics"])
    refused = cli("apply", "--bundle", report["bundle"], "--robot", report["robot_key"])
    assert refused.returncode == 1


@pytest.mark.parametrize("length,disposition", [(4608, "admissible"), (4609, "draft")])
def test_exact_native_size_boundary(tmp_path, length, disposition):
    paths, docs = inputs(tmp_path)
    initial = ConfigLoader().resolve(*docs).snapshot.canonical
    remaining = length - len(initial)
    references = [docs[0]["evidence"], docs[1]["calibration"]["evidence"],
                  *(sensor["evidence"] for sensor in docs[1]["calibration"]["sensors"])]
    for evidence in references:
        extra = min(remaining, 64 - len(evidence["reference"]))
        evidence["reference"] += "x" * extra
        remaining -= extra
    assert remaining == 0
    for path, doc in zip(paths, docs):
        path.write_bytes(canonical_bytes(doc))
    result = p.CandidateStore(tmp_path / "store").create(*paths)
    assert len(result.canonical) == length
    assert result.report["disposition"] == disposition


@pytest.mark.parametrize("conflicting", [False, True])
def test_concurrent_processes_serialize_revision_claims_and_publication(tmp_path, conflicting):
    first, _ = inputs(tmp_path / "first")
    second, _ = inputs(tmp_path / "second",
                       change=lambda ds: ds[0]["defaults"]["fleet"].update(capacity=8 if conflicting else 4))
    store = tmp_path / "store"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "host"), PYTHONDONTWRITEBYTECODE="1")
    workers = [subprocess.Popen([sys.executable, "-m", "rrv2.config", "candidate", *map(str, command(paths, store))],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
               for paths in (first, second)]
    outputs = [worker.communicate(timeout=20) for worker in workers]
    assert sorted(worker.returncode for worker in workers) == ([0, 1] if conflicting else [0, 0]), outputs
    assert sum("revision content conflict" in output[0] for output in outputs) == int(conflicting)
    if not conflicting:
        assert outputs[0][0] == outputs[1][0]
    with sqlite3.connect(store / "catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 3


def test_publication_crash_leaves_only_immutable_reservation(tmp_path):
    paths, docs = inputs(tmp_path)
    store = tmp_path / "store"
    script = ("import os,sys;from rrv2.config.provision import CandidateStore;"
              "old=CandidateStore._reserve;"
              "defunct=None\n"
              "def crash(self,sources):\n old(self,sources)\n os._exit(71)\n"
              "CandidateStore._reserve=crash\n"
              "CandidateStore(sys.argv[1]).create(*sys.argv[2:])")
    result = subprocess.run([sys.executable, "-c", script, str(store), *map(str, paths)],
                            env=dict(os.environ, PYTHONPATH=str(ROOT / "host")), timeout=20)
    assert result.returncode == 71
    assert not (store / "candidates").exists()
    docs[0]["defaults"]["fleet"]["capacity"] = 8
    paths[0].write_bytes(canonical_bytes(docs[0]))
    assert "revision content conflict" in cli("candidate", *command(paths, store)).stdout
    paths, _ = inputs(tmp_path)
    assert cli("candidate", *command(paths, store)).returncode == 0


def test_crash_with_partial_staging_never_advertises_a_candidate(tmp_path):
    paths, _ = inputs(tmp_path)
    store = tmp_path / "store"
    script = ("import os,sys;import rrv2.config.provision as p;old=p.write_new\n"
              "def crash(path,raw):\n old(path,raw)\n os._exit(73)\n"
              "p.write_new=crash\n"
              "p.CandidateStore(sys.argv[1]).create(*sys.argv[2:])")
    result = subprocess.run([sys.executable, "-c", script, str(store), *map(str, paths)],
                            env=dict(os.environ, PYTHONPATH=str(ROOT / "host")), timeout=20)
    assert result.returncode == 73
    pending, = (store / "candidates").iterdir()
    assert pending.name.startswith(".pending-") and not (pending / "bundle.json").exists()
    report = cli("candidate", *command(paths, store))
    assert report.returncode == 0, report.stdout
    bundle = p.CandidateStore.read(json.loads(report.stdout)["bundle"])
    assert bundle.report["disposition"] == "admissible"


def test_quota_tamper_symlink_and_corrupt_catalog_fail_closed(tmp_path, monkeypatch):
    paths, _ = inputs(tmp_path)
    store = p.CandidateStore(tmp_path / "store")
    old = p.write_new
    def full(*args):
        raise OSError("disk full")
    monkeypatch.setattr(p, "write_new", full)
    with pytest.raises(OSError):
        store.create(*paths)
    assert not list((store.path / "candidates").iterdir())
    monkeypatch.setattr(p, "write_new", old)
    bundle = store.create(*paths)
    (bundle.path / "candidate.json").write_bytes(bundle.canonical + b" ")
    assert cli("inspect", "--bundle", bundle.path).returncode == 1
    assert cli("candidate", *command(paths, store.path)).returncode == 1
    alias = tmp_path / "alias"
    alias.symlink_to(paths[0])
    assert cli("candidate", *command((alias, *paths[1:]), tmp_path / "other")).returncode == 1
    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "catalog.sqlite3").write_bytes(b"not sqlite")
    assert cli("candidate", *command(paths, corrupt)).returncode == 1


def test_malformed_sources_and_manifest_do_not_publish(tmp_path):
    paths, _ = inputs(tmp_path)
    for raw in (b'{"kind":"hardware","kind":"hardware"}', b"\xff", b"[]" , b"{" * 35):
        paths[0].write_bytes(raw)
        result = cli("candidate", *command(paths, tmp_path / "store"))
        assert result.returncode == 1
    assert not (tmp_path / "store" / "candidates").exists()
    manifest = fixture_manifest()
    manifest["facts"]["pins"][0]["value"] = 43
    with pytest.raises(ConfigValidationError):
        bm.validate_manifest(manifest)


def test_partition_parser_rejects_overlap_duplicate_and_changed_checksum():
    manifest = fixture_manifest()
    raw = bytes.fromhex(manifest["partitions_hex"])
    assert bm.partition_facts(raw, 16777216)[1].startswith("layout-v1-")
    for offset, value in ((4, 0x10000), (12, b"app0".ljust(16, b"\0"))):
        changed = bytearray(raw)
        if type(value) is int:
            struct.pack_into("<I", changed, offset, value)
        else:
            changed[offset:offset + len(value)] = value
        changed[80:96] = hashlib.md5(changed[:64]).digest()
        with pytest.raises(ConfigValidationError):
            bm.partition_facts(bytes(changed), 16777216)
    with pytest.raises(ConfigValidationError):
        bm.partition_facts(raw[:-1] + b"\0", 16777216)
    with pytest.raises(ConfigValidationError):
        bm._manifest(bytes.fromhex(manifest["descriptor_hex"]), raw[:-1] + b"\0", manifest["artifacts"])
