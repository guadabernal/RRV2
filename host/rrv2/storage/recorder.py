"""Synchronous legacy JSONL capture writer; each event is flushed inline."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import uuid


class Recorder:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = directory / f"fleet_{stamp}_{uuid.uuid4().hex[:8]}.jsonl"
        self.file = self.path.open("x", encoding="utf-8")
        self.count = 0

    def write(self, robot_id: str, event: str, **data):
        record = dict(host_time=time.time(), robot_id=robot_id, event=event, **data)
        self.file.write(json.dumps(record, allow_nan=False, separators=(",", ":")) + "\n")
        self.file.flush()
        self.count += 1

    def close(self):
        self.file.close()

    async def aclose(self):
        self.close()
