"""Finite configuration attempts over one authenticated host API connection."""
import asyncio
import math
from pathlib import Path
import secrets
import time
import uuid

from rrv2.api.remote import connect
from rrv2.api.service import Endpoint
from rrv2.protocol.types import Code, Error, Ok
from .build_manifest import read_file, require, sha256
from .loader import parse_json
from .provision import CandidateStore, directory, publish_file, sync_directory
from .schema import canonical_bytes


def _uint(value, positive=False):
    require(type(value) is int or type(value) is str and value.isascii() and value.isdecimal(),
            "API: integer identity required")
    result = int(value)
    require(int(positive) <= result < 2**64, "API: integer identity out of range")
    return result


def _robot(result, robot_id):
    require(isinstance(result, Ok) and type(result.value) is list, "API: robot discovery unavailable")
    matches = [r for r in result.value if type(r) is dict and _uint(r.get("robot_id")) == robot_id]
    require(len(matches) == 1, "API: selected robot absent or ambiguous")
    return matches[0]


def _scope(robot, robot_id):
    identity = robot.get("identity")
    require(robot.get("connected") is True and type(identity) is dict
            and set(identity) == {"robot_id", "boot_id", "session_id"}
            and _uint(identity["robot_id"]) == robot_id, "API: authenticated v2 identity required")
    return dict(identity={k: str(_uint(v, True)) for k, v in identity.items()},
                generation=str(_uint(robot.get("generation"), True)))


def _matches(revision, digest, calibration):
    return (type(revision) is dict and set(revision) == {"config_epoch", "calibration_revision", "active_hash"}
            and _uint(revision["config_epoch"], True) > 0
            and _uint(revision["calibration_revision"]) == calibration
            and revision["active_hash"] == digest)


class AttemptJournal:
    def __init__(self, root, initial):
        root = directory(root)
        self.path = root / uuid.uuid4().hex
        self.path.mkdir(mode=0o700)
        self.serial = 0
        self.previous = None
        sync_directory(root)
        self.append(initial)

    def append(self, report):
        data = canonical_bytes(dict(format="rrv2.attempt.v1", sequence=self.serial,
                                    previous=self.previous, report=report))
        publish_file(self.path / f"{self.serial:04}.json", data)
        self.previous = sha256(data)
        self.serial += 1

    @staticmethod
    def read(path):
        path = Path(path).absolute()
        require(path.is_dir() and not path.is_symlink(), "attempt: directory required")
        files = sorted(file for file in path.iterdir() if not file.name.startswith(".pending-"))
        require(1 <= len(files) <= 16, "attempt: bounded journal required")
        previous, initial = None, None
        for serial, file in enumerate(files):
            require(file.name == f"{serial:04}.json", "attempt: incomplete journal")
            raw = read_file(file, 65536)
            value = parse_json(raw)
            require(canonical_bytes(value) == raw and type(value) is dict
                    and set(value) == {"format", "sequence", "previous", "report"}
                    and value["format"] == "rrv2.attempt.v1" and value["sequence"] == serial
                    and value["previous"] == previous, "attempt: invalid journal")
            report = value["report"]
            if initial is None:
                initial = report
            require(all(report[k] == initial[k] for k in (
                "candidate_sha256", "build_manifest_sha256", "calibration_revision", "robot_id",
                "caller_key", "bundle_id", "scope")),
                "attempt: identity changed")
            previous = sha256(raw)
        return report


async def apply_candidate(bundle_path, robot_key, *, port, credential, wait_seconds=30):
    require(type(wait_seconds) in (int, float) and math.isfinite(wait_seconds) and 1 <= wait_seconds <= 55,
            "apply: wait must be between 1 and 55 seconds")
    require(type(port) is int and 1 <= port <= 65535, "apply: invalid API port")
    bundle = CandidateStore.read(bundle_path)
    require(bundle.report["disposition"] == "admissible", "apply: draft cannot be sent")
    require(robot_key == bundle.report["robot_key"], "apply: candidate robot mismatch")
    robot_id = int(robot_key, 16)
    caller_key = secrets.randbelow(2**64 - 1) + 1
    report = dict(state="prepared", candidate_sha256=bundle.digest.hex(),
                  build_manifest_sha256=bundle.report["build_manifest_sha256"],
                  calibration_revision=bundle.report["calibration_revision"], robot_id=str(robot_id),
                  caller_key=str(caller_key), bundle_id=bundle.path.name, scope=None,
                  reason=None, retry_count=0, started_ns=str(time.time_ns()))
    client, journal, possible_send = None, None, False
    try:
        async with asyncio.timeout(wait_seconds):
            connected = await connect(Endpoint("rrv2-json", f"127.0.0.1:{port}"), credential)
            require(isinstance(connected, Ok), "apply: API connection unavailable")
            client = connected.value
            report["scope"] = _scope(_robot(await client.list_robots(), robot_id), robot_id)
            journal = AttemptJournal(bundle.path.parent.parent / "attempts", report)
            report["state"] = "submitted"
            journal.append(report)
            possible_send = True
            result = await client.configure(robot_id, bundle.canonical, bundle.digest, transaction=caller_key)
            retry_allowed = isinstance(result, Error) and result.code == Code.TIMEOUT and not client.closed
            while True:
                if client.closed:
                    report.update(state="unknown", reason="connection_closed")
                    break
                if isinstance(result, Error) and result.code != Code.TIMEOUT:
                    state = ("unknown" if result.code in (Code.CLOSED, Code.FAILED)
                             else "stale" if result.code == Code.STALE else "rejected")
                    report.update(state=state, reason=result.code.value)
                    break
                report["state"] = "pending"
                result = await client.configuration_result(caller_key)
                if isinstance(result, Ok) and result.value is not None:
                    report.update(state="activated" if _matches(result.value, bundle.digest.hex(),
                                  report["calibration_revision"]) else "unknown", reason="configuration_result")
                    break
                unresolved = isinstance(result, Ok) or (
                    isinstance(result, Error) and result.code == Code.TIMEOUT and not client.closed)
                if unresolved and retry_allowed and report["retry_count"] == 0:
                    report["retry_count"] = 1
                    journal.append(report)
                    retry_allowed = False
                    result = await client.configure(robot_id, bundle.canonical, bundle.digest, transaction=caller_key)
                    continue
                if isinstance(result, Error):
                    if result.code == Code.TIMEOUT and not client.closed:
                        retry_allowed = report["retry_count"] == 0
                        await asyncio.sleep(.25)
                    continue
                await asyncio.sleep(.25)
    except (TimeoutError, asyncio.CancelledError):
        report.update(state="unknown" if possible_send else "rejected", reason="deadline_or_cancelled")
    except (ValueError, OSError, KeyError, TypeError):
        report.update(state="unknown" if possible_send else "rejected", reason="local_or_api_failure")
    finally:
        if client is not None:
            await client.close()
    if journal is not None:
        try:
            journal.append(report)
        except OSError:
            report.update(state="unknown" if possible_send else "rejected", reason="journal_write_failed")
        report["attempt"] = str(journal.path)
    return report


async def reconcile_candidate(attempt_path, *, port, credential):
    saved = AttemptJournal.read(attempt_path)
    require(type(port) is int and 1 <= port <= 65535, "reconcile: invalid API port")
    report = dict(attempt=str(Path(attempt_path).absolute()), attempt_state=saved["state"],
                  transaction_outcome="unchanged", active_matches=None, current_scope=None, scope_changed=None)
    client = None
    try:
        async with asyncio.timeout(10):
            result = await connect(Endpoint("rrv2-json", f"127.0.0.1:{port}"), credential)
            require(isinstance(result, Ok), "reconcile: API unavailable")
            client = result.value
            robot_id = _uint(saved["robot_id"], True)
            robot = _robot(await client.list_robots(), robot_id)
            report["current_scope"] = _scope(robot, robot_id)
            report["scope_changed"] = report["current_scope"] != saved["scope"]
            revision = robot.get("revision")
            if revision is not None:
                report["active_matches"] = _matches(revision, saved["candidate_sha256"],
                                                     saved["calibration_revision"])
    except (ValueError, KeyError, TypeError, OSError, TimeoutError):
        report["reason"] = "current_active_proof_unavailable"
    finally:
        if client is not None:
            await client.close()
    return report
