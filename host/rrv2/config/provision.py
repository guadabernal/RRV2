"""Immutable source revisions and independently inspectable candidate bundles."""
from dataclasses import dataclass
from contextlib import closing
import errno
import os
from pathlib import Path
import shutil
import sqlite3
import struct
import tempfile

from .build_manifest import read_file, require, sha256, validate_manifest
from .loader import ConfigLoader, parse_json
from .schema import MAX_DOCUMENT_BYTES, canonical_bytes, validate_document
from rrv2.control.configuration import MAX_DOCUMENT

KINDS = ("hardware", "robot", "experiment")
FILES = ("candidate.json", "build.json", *(f"{kind}.{form}.json"
         for kind in KINDS for form in ("raw", "canonical")))
LIMITS = ("Runtime capacities are declared from hardware evidence, not measured by this exporter.",
          "Native runtime validation and physical qualification remain required.")


def directory(path):
    path = Path(path).absolute()
    require(not any(p.is_symlink() for p in (path, *path.parents)), "store: symlink forbidden")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(path.is_dir(), "store: directory required")
    return path


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new(path, raw):
    with Path(path).open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())


def publish_file(path, raw):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        os.link(temp, path)
        sync_directory(path.parent)
    finally:
        temp.unlink()


def assess(raw_sources, build):
    documents = tuple(parse_json(raw) for raw in raw_sources)
    hardware, robot, _ = documents
    build = validate_manifest(build)
    validate_document(hardware, "hardware")
    facts = build["facts"]
    expected = {key: facts[key] for key in (
        "variant", "manifest_revision", "pin_map_revision", "flash_layout_revision",
        "imu_driver", "camera_driver", "internal_budget_bytes", "psram_budget_bytes", "sensors")}
    expected.update({key: hardware["compiled"][key] for key in ("flash_bytes", "psram_bytes")})
    resolution = ConfigLoader().resolve(*documents, compiled=expected)
    diagnostics = [d for d in resolution.diagnostics if not d.startswith("activation:")]
    doc = parse_json(resolution.snapshot.canonical)
    if hardware["compiled"]["flash_bytes"] != facts["configured_flash_bytes"]:
        diagnostics.append("compiled.flash_bytes: declaration differs from configured flash")
    if hardware["compiled"]["psram_bytes"] and not facts["psram_support"]:
        diagnostics.append("compiled.psram_bytes: capacity declared without compiled PSRAM support")
    if hardware["compiled"]["psram_bytes"] < facts["psram_budget_bytes"]:
        diagnostics.append("compiled.psram_bytes: declaration below native policy budget")
    policy = doc["policy"]
    if policy["motion"]["remote_lease_ms"] > 350:
        diagnostics.append("policy.motion.remote_lease_ms: native maximum is 350")
    if doc["calibration"]["drive"]["swap_sides"]:
        diagnostics.append("calibration.drive.swap_sides: native side swapping unsupported")
    for key, maximum in (("kff", 1), ("kp", 1), ("ki", 10)):
        if struct.unpack("<f", struct.pack("<f", policy["controller"][key]))[0] >= maximum:
            diagnostics.append(f"policy.controller.{key}: native gain limit")
    if len(resolution.snapshot.canonical) > MAX_DOCUMENT:
        diagnostics.append(f"candidate: exceeds {MAX_DOCUMENT} native bytes")
    return resolution, dict(
        disposition="draft" if diagnostics else "admissible", diagnostics=diagnostics,
        candidate_sha256=sha256(resolution.snapshot.canonical), candidate_bytes=len(resolution.snapshot.canonical),
        build_manifest_sha256=sha256(canonical_bytes(build)),
        robot_key=robot["identity"]["robot_key"], calibration_revision=robot["calibration"]["revision"],
        declared_capacity={key: hardware["compiled"][key] for key in ("flash_bytes", "psram_bytes")},
        declared_evidence=dict(resolution.calibration_status), limits=list(LIMITS))


@dataclass(frozen=True)
class CandidateBundle:
    path: Path
    canonical: bytes
    report: dict

    @property
    def digest(self):
        return bytes.fromhex(self.report["candidate_sha256"])

    def summary(self):
        return dict(self.report, bundle=str(self.path), bundle_id=self.path.name)


class CandidateStore:
    def __init__(self, path):
        self.path = directory(path)

    def _reserve(self, sources):
        catalog = self.path / "catalog.sqlite3"
        require(not any(Path(str(catalog) + suffix).is_symlink()
                        for suffix in ("", "-journal", "-wal", "-shm")), "catalog: symlink forbidden")
        with closing(sqlite3.connect(catalog, timeout=5)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS sources "
                       "(kind TEXT, id TEXT, revision INTEGER, canonical BLOB NOT NULL, "
                       "PRIMARY KEY(kind,id,revision))")
            for kind, raw in zip(KINDS, sources):
                doc = parse_json(raw)
                key = (kind, doc["id"], doc["revision"])
                existing = db.execute("SELECT canonical FROM sources WHERE kind=? AND id=? AND revision=?", key).fetchone()
                require(existing is None or existing[0] == raw, "sources: revision content conflict")
                if existing is None:
                    db.execute("INSERT INTO sources VALUES (?,?,?,?)", (*key, raw))
        sync_directory(self.path)

    def create(self, hardware_path, robot_path, experiment_path, build_path):
        paths = tuple(Path(p).absolute() for p in (hardware_path, robot_path, experiment_path, build_path))
        require(all(p != self.path / "catalog.sqlite3" and self.path / "candidates" not in p.parents
                    and self.path / "attempts" not in p.parents for p in paths), "sources: store artifact alias")
        raws = tuple(read_file(p, MAX_DOCUMENT_BYTES) for p in paths[:3])
        build_raw = read_file(paths[3], MAX_DOCUMENT_BYTES)
        build = parse_json(build_raw)
        resolution, report = assess(raws, build)
        files = {"candidate.json": resolution.snapshot.canonical, "build.json": canonical_bytes(build)}
        for kind, raw, canonical in zip(KINDS, raws, resolution.sources):
            files[f"{kind}.raw.json"] = raw
            files[f"{kind}.canonical.json"] = canonical
        metadata = canonical_bytes(dict(format="rrv2.candidate.v1", report=report,
                                        files={name: sha256(raw) for name, raw in files.items()}))
        self._reserve(resolution.sources)
        candidates = directory(self.path / "candidates")
        target = candidates / sha256(metadata)
        if target.exists() or target.is_symlink():
            return self.read(target)
        temp = Path(tempfile.mkdtemp(prefix=".pending-", dir=candidates))
        try:
            for name, raw in files.items():
                write_new(temp / name, raw)
            write_new(temp / "bundle.json", metadata)
            sync_directory(temp)
            try:
                os.rename(temp, target)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
                self.read(target)
            sync_directory(candidates)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
        return self.read(target)

    @staticmethod
    def read(path):
        path = Path(path).absolute()
        raw = read_file(path / "bundle.json", MAX_DOCUMENT_BYTES)
        metadata = parse_json(raw)
        require(sha256(raw) == path.name and canonical_bytes(metadata) == raw
                and type(metadata) is dict and set(metadata) == {"format", "report", "files"}
                and metadata["format"] == "rrv2.candidate.v1"
                and type(metadata["files"]) is dict and set(metadata["files"]) == set(FILES),
                "bundle: invalid content identity")
        require(set(p.name for p in path.iterdir()) == {*FILES, "bundle.json"}, "bundle: unexpected files")
        files = {name: read_file(path / name, MAX_DOCUMENT_BYTES) for name in FILES}
        require(all(sha256(data) == metadata["files"][name] for name, data in files.items()),
                "bundle: file hash mismatch")
        resolution, report = assess(tuple(files[f"{kind}.raw.json"] for kind in KINDS),
                                    parse_json(files["build.json"]))
        require(metadata["report"] == report and files["candidate.json"] == resolution.snapshot.canonical
                and all(files[f"{kind}.canonical.json"] == canonical
                        for kind, canonical in zip(KINDS, resolution.sources)),
                "bundle: resolution mismatch")
        return CandidateBundle(path, files["candidate.json"], report)
