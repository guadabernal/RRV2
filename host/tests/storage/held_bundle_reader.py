"""Continuously held child reader shared by focused snapshot tests."""
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time

from rrv2.storage.bundles import BundleReader, file_name
from rrv2.storage.codec import decode, encode


def save(path, value):
    Path(path).write_text(json.dumps(value, sort_keys=True, indent=2) + "\n")


def closure(reader):
    reader.checkpoint()
    for index in range(len(reader.value["pages"])):
        reader.page(index)
    pairs = [("descriptor", reader.reference.digest), ("checkpoint", reader.value["checkpoint"])]
    pairs.extend(("page", digest) for digest in reader.value["pages"])
    return {file_name(kind, digest): hashlib.sha256(
        (reader.history.directory / file_name(kind, digest)).read_bytes()).hexdigest()
        for kind, digest in pairs}


class HeldReader:
    def __init__(self, directory, reference, prefix, artifacts):
        self.artifacts = Path(artifacts)
        self.artifacts.mkdir()
        self.input = self.artifacts / "input.bin"
        self.input.write_bytes(encode(dict(directory=str(directory), reference=reference.value(), prefix=prefix)))
        self.stderr = (self.artifacts / "stderr.log").open("wb")
        self.process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()),
            "--held-reader", str(self.artifacts)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.stderr, start_new_session=False, bufsize=0)
        self.closed = False
        self.receipt = dict(pid=self.process.pid, pgid=os.getpgid(self.process.pid),
                            parent_pid=os.getpid(), deadline_seconds=3600)
        save(self.artifacts / "external-process.json", self.receipt)
        registry = Path(os.environ.get("RRV2_PUBLICATION_ARTIFACTS", self.artifacts.parent))
        registry.mkdir(exist_ok=True, parents=True)
        with (registry / "children.jsonl").open("a") as output:
            output.write(json.dumps(self.receipt) + "\n")
        assert self.receive() == b"ready\n"
        self.expected = json.loads((self.artifacts / "closure.json").read_text())

    def receive(self):
        deadline, result = time.monotonic() + 10, bytearray()
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.process.stdout], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            byte = os.read(self.process.stdout.fileno(), 1)
            assert byte, (self.process.poll(), bytes(result))
            result.extend(byte)
            assert len(result) <= 128
            if byte == b"\n":
                return bytes(result)
        raise AssertionError("reader control acknowledgement timed out")

    def verify(self):
        assert self.process.poll() is None
        self.process.stdin.write(b"verify\n")
        assert self.receive() == b"valid\n"

    def close(self):
        if self.closed:
            return
        self.closed = True
        cleanup = self.process.poll() is None
        try:
            if cleanup:
                self.process.stdin.write(b"close\n")
                assert self.receive() == b"closed\n"
            self.process.wait(timeout=2)
            cleanup = False
        finally:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=1)
            self.process.stdin.close()
            self.process.stdout.close()
            self.stderr.close()
            try:
                os.kill(self.process.pid, 0)
                present = True
            except ProcessLookupError:
                present = False
            save(self.artifacts / "external-settlement.json", dict(self.receipt,
                exit=self.process.returncode, present=present, required_cleanup=cleanup))
            assert not cleanup and not present and self.process.returncode == 0


def held_reader_main(artifacts):
    artifacts = Path(artifacts)
    signal.alarm(3600)
    value = decode((artifacts / "input.bin").read_bytes())
    with BundleReader(value["directory"], value["reference"], prefix=value["prefix"]) as reader:
        expected = closure(reader)
        save(artifacts / "closure.json", expected)
        print("ready", flush=True)
        for command in sys.stdin.buffer:
            assert len(command) <= 16
            if command == b"verify\n":
                assert closure(reader) == expected
                print("valid", flush=True)
            elif command == b"close\n":
                assert closure(reader) == expected
                break
            else:
                raise AssertionError("unexpected reader command")
        else:
            raise AssertionError("reader control closed without retirement")
    save(artifacts / "reader-settlement.json", dict(pid=os.getpid(), pgid=os.getpgrp(), closed=True))
    print("closed", flush=True)


if __name__ == "__main__":
    assert len(sys.argv) == 3 and sys.argv[1] == "--held-reader"
    held_reader_main(sys.argv[2])
