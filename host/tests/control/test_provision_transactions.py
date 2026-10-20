"""Use the actual RemoteClient against a strict authenticated loopback peer."""
import asyncio
import json
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "contracts"))
from test_provisioning import inputs
from rrv2.api import remote
from rrv2.api.framing import encode, read
from rrv2.config.provision import CandidateStore
from rrv2.config import transactions as tx


class Peer:
    def __init__(self, bundle, mode):
        self.bundle, self.mode = bundle, mode
        self.connections, self.operations, self.submissions = 0, [], []
        self.tasks = set()
        self.scope = dict(robot_id=1, boot_id=2**60 + 1, session_id=2**60 + 2)
        self.revision = dict(config_epoch=2**60 + 3, calibration_revision=1, active_hash=bundle.digest.hex())

    async def start(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def serve(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        self.connections += 1
        statuses = 0
        try:
            auth = await read(reader)
            assert auth["op"] == "auth" and auth["args"]["credential"] == "fixture-credential"
            writer.write(encode(dict(id=0, ok=True, value=dict(heartbeat_s=.6))))
            await writer.drain()
            while True:
                packet = await read(reader)
                op, args = packet["op"], packet["args"]
                if op == "heartbeat":
                    continue
                self.operations.append(op)
                assert op in {"list_robots", "configure", "configuration_result"}
                value, code = None, None
                if op == "list_robots":
                    value = [dict(robot_id=1, identity=self.scope, generation=2**60 + 4, connected=True,
                                  revision=self.revision if self.mode == "reconcile" else None)]
                elif op == "configure":
                    self.submissions.append(args)
                    assert bytes.fromhex(args["canonical"]) == self.bundle.canonical
                    assert args["hash"] == self.bundle.digest.hex()
                    assert args["robot_id"] == 1
                    if self.mode == "closed":
                        break
                    if self.mode == "silent":
                        continue
                    if self.mode == "configure_timeout" and len(self.submissions) == 1:
                        code = "timeout"
                    elif self.mode == "rejected":
                        code = "busy"
                    elif self.mode == "service_failed":
                        code = "failed"
                    else:
                        value = dict(ticket=args["transaction"], revision=self.revision)
                elif op == "configuration_result":
                    statuses += 1
                    assert args["ticket"] == self.submissions[0]["transaction"]
                    if self.mode == "status_timeout" and len(self.submissions) == 1:
                        code = "timeout"
                    elif self.mode == "stale":
                        code = "stale"
                    elif self.mode in ("pending", "cancel", "journal"):
                        pass
                    elif self.mode == "wrong_result":
                        value = dict(self.revision, active_hash="ff" * 32)
                    elif statuses >= 2:
                        value = self.revision
                writer.write(encode(dict(id=packet["id"], ok=code is None, value=value, code=code)))
                await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()
            await writer.wait_closed()
            self.tasks.remove(task)

    async def close(self):
        self.server.close()
        await self.server.wait_closed()
        if self.tasks:
            await asyncio.wait_for(asyncio.gather(*tuple(self.tasks)), 2)


def bundle_at(tmp_path):
    paths, _ = inputs(tmp_path)
    return CandidateStore(tmp_path / "store").create(*paths)


@pytest.mark.parametrize("mode,state,submissions", [
    ("complete", "activated", 1), ("configure_timeout", "activated", 2),
    ("status_timeout", "activated", 2), ("rejected", "rejected", 1),
    ("stale", "stale", 1), ("closed", "unknown", 1), ("silent", "unknown", 1),
    ("pending", "unknown", 1), ("wrong_result", "unknown", 1), ("service_failed", "unknown", 1),
])
def test_bounded_attempts_over_actual_remote_client(tmp_path, monkeypatch, mode, state, submissions):
    monkeypatch.setattr(remote, "CONFIG_TIMEOUT", .12)
    bundle = bundle_at(tmp_path)
    async def run():
        peer = await Peer(bundle, mode).start()
        try:
            result = await tx.apply_candidate(bundle.path, "000000000001", port=peer.port,
                                              credential="fixture-credential", wait_seconds=1)
            assert result["state"] == state
            assert peer.connections == 1
            assert len(peer.submissions) == submissions
            assert all(args == peer.submissions[0] for args in peer.submissions)
            if submissions == 2:
                commands = peer.operations[1:]
                second = commands.index("configure", 1)
                assert "configuration_result" in commands[1:second]
            if state == "activated":
                assert peer.operations.count("configuration_result") >= 2
            saved = tx.AttemptJournal.read(result["attempt"])
            assert saved["state"] == state
            assert saved["scope"]["identity"]["boot_id"] == str(2**60 + 1)
            assert saved["scope"]["generation"] == str(2**60 + 4)
            assert "fixture-credential" not in "".join(file.read_text() for file in Path(result["attempt"]).iterdir())
            if state == "unknown":
                before = {file.name: file.read_bytes() for file in Path(result["attempt"]).iterdir()}
                peer.mode = "reconcile"
                current = await tx.reconcile_candidate(result["attempt"], port=peer.port, credential="fixture-credential")
                assert current["active_matches"] is True
                assert current["transaction_outcome"] == "unchanged" and current["attempt_state"] == "unknown"
                assert peer.operations[-1] == "list_robots"
                assert len(peer.submissions) == submissions
                assert before == {file.name: file.read_bytes() for file in Path(result["attempt"]).iterdir()}
        finally:
            await peer.close()
    asyncio.run(run())


def test_cancellation_closes_connection_and_journals_unknown(tmp_path):
    bundle = bundle_at(tmp_path)
    async def run():
        peer = await Peer(bundle, "cancel").start()
        try:
            task = asyncio.create_task(tx.apply_candidate(bundle.path, "000000000001", port=peer.port,
                                        credential="fixture-credential", wait_seconds=30))
            for _ in range(100):
                if "configuration_result" in peer.operations:
                    break
                await asyncio.sleep(.005)
            assert peer.submissions
            task.cancel()
            result = await task
            assert result["state"] == "unknown"
            assert tx.AttemptJournal.read(result["attempt"])["state"] == "unknown"
        finally:
            await peer.close()
    asyncio.run(run())


def test_journal_failure_before_send_prevents_submission(tmp_path, monkeypatch):
    bundle = bundle_at(tmp_path)
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr(tx.AttemptJournal, "append", fail)
    async def run():
        peer = await Peer(bundle, "complete").start()
        try:
            result = await tx.apply_candidate(bundle.path, "000000000001", port=peer.port,
                                              credential="fixture-credential")
            assert result["state"] == "rejected"
            assert not peer.submissions
        finally:
            await peer.close()
    asyncio.run(run())


def test_journal_failure_after_send_keeps_unknown_and_readable_prepared_identity(tmp_path, monkeypatch):
    bundle = bundle_at(tmp_path)
    original = tx.AttemptJournal.append
    def fail(self, report):
        if self.serial >= 2:
            raise OSError("disk full")
        original(self, report)
    monkeypatch.setattr(tx.AttemptJournal, "append", fail)
    async def run():
        peer = await Peer(bundle, "complete").start()
        try:
            result = await tx.apply_candidate(bundle.path, "000000000001", port=peer.port,
                                              credential="fixture-credential")
            assert result["state"] == "unknown" and result["reason"] == "journal_write_failed"
            assert tx.AttemptJournal.read(result["attempt"])["state"] == "submitted"
        finally:
            await peer.close()
    asyncio.run(run())


def test_invalid_wait_draft_or_wrong_robot_never_connects(tmp_path):
    bundle = bundle_at(tmp_path)
    async def run():
        for kwargs in (dict(wait_seconds=float("nan")), dict(wait_seconds=56), dict(wait_seconds=0)):
            with pytest.raises(ValueError):
                await tx.apply_candidate(bundle.path, "000000000001", port=1, credential="fixture", **kwargs)
        with pytest.raises(ValueError):
            await tx.apply_candidate(bundle.path, "000000000002", port=1, credential="fixture")
        paths, _ = inputs(tmp_path / "draft", validated=False)
        draft = CandidateStore(tmp_path / "draft-store").create(*paths)
        with pytest.raises(ValueError, match="draft"):
            await tx.apply_candidate(draft.path, "000000000001", port=1, credential="fixture")
    asyncio.run(run())


def test_cli_apply_and_reconcile_use_the_same_public_implementation(tmp_path):
    bundle = bundle_at(tmp_path)
    async def run():
        peer = await Peer(bundle, "complete").start()
        async def command(*args):
            process = await asyncio.create_subprocess_exec(sys.executable, "-m", "rrv2.config", *map(str, args),
                env=dict(os.environ, RRV2_CLIENT_TOKEN="fixture-credential"),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await asyncio.wait_for(process.communicate(), 5)
            assert process.returncode == 0, stderr.decode() + stdout.decode()
            return json.loads(stdout)
        try:
            report = await command("apply", "--bundle", bundle.path, "--robot", "000000000001",
                                   "--port", peer.port, "--wait-seconds", 2)
            assert report["state"] == "activated"
            assert len(peer.submissions) == 1
            peer.mode = "reconcile"
            peer.scope["boot_id"] += 1
            current = await command("reconcile", "--attempt", report["attempt"], "--port", peer.port)
            assert current["active_matches"] is True and current["scope_changed"] is True
            assert len(peer.submissions) == 1
        finally:
            await peer.close()
    asyncio.run(run())
