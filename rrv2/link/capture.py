"""Run captures: one JSON record per line, every packet and command of a run. Both projects record and
read them the same way; each keeps its own in <project>/data/runs/. Python standard library only."""
from __future__ import annotations

from datetime import datetime
import gzip
import json
from pathlib import Path
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parents[2]      # the repository
PROJECTS = ("dust", "shape")


def code_version() -> str:
    """The code as `git describe` names it, "unknown" outside a checkout. Captures and replays record it."""
    try:
        return subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True,
                              text=True).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def runs_dir(project: str) -> Path:
    return ROOT / project / "data" / "runs"


def new_path(folder: Path, suffix: str) -> Path:
    """A new file in `folder` named by the local date and time, month_day_HHMM: 11_16_2140.jsonl.
    A second one in the same minute is 11_16_2140_2.jsonl, and so on."""
    now = datetime.now()
    stem = f"{now.month}_{now.day}_{now:%H%M}"
    folder.mkdir(parents=True, exist_ok=True)
    path, n = folder / f"{stem}{suffix}", 1
    while path.exists() or path.with_name(path.name + ".gz").exists():
        n += 1
        path = folder / f"{stem}_{n}{suffix}"
    return path


class Capture:
    """Writes a capture: the whole session with web/server.py --record, else one per Explore start (fleet.py)."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.file, self.lock = path, path.open("a", encoding="utf-8"), threading.Lock()

    def write(self, **record):
        """`host_time` is now, unless the record brings its own."""
        line = json.dumps({"host_time": time.time(), **record}, separators=(",", ":"))
        with self.lock:
            if self.file:           # closed: a link thread that still held this capture
                self.file.write(line + "\n")

    def flush(self):
        """Out to the file now, for records a stopped server must not lose (the Shape tab's trials)."""
        with self.lock:
            if self.file:
                self.file.flush()

    def close(self):
        with self.lock:
            if self.file:
                self.file.close()
            self.file = None


def load(path: Path):
    """The records of a capture, .jsonl or .jsonl.gz, in file order."""
    with (gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else path.open(encoding="utf-8")) as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)
