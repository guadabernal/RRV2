from dataclasses import asdict, astuple
import hashlib
import math
from pathlib import Path
import sqlite3
import struct
import zlib

import numpy as np

from rrv2.storage.codec import decode, encode
from rrv2.storage.store import HistoryReader
from rrv2.storage.shared import read_membership
from .shared_values import MAX_PAGES, PAGE_BYTES, PAGE_ROWS, SharedRevision, validate_membership
from .submaps import Submaps
from .values import Observation


def projection_hash(observation, geometry):
    return hashlib.sha256(encode((observation.pose, observation.frame,
                                 observation.gap, geometry))).digest()


class Eligibility:
    def __init__(self, workspace, revision):
        self.revision = revision
        self.readers = []
        self.members = (row for page in read_membership(workspace.directory, revision) for row in page)
        try:
            for source, saved in zip(workspace.sources, revision.sources):
                reader = HistoryReader(source.directory)
                self.readers.append((reader, saved[2], min(reader.watermark, source.watermark)))
                identity = reader.db.execute("SELECT source FROM capture_identity").fetchone()
                if identity != (source.capture,) or min(reader.watermark, source.watermark) < saved[2]:
                    raise ValueError("source identity or watermark unavailable")
        except Exception:
            self.close()
            raise

    def close(self):
        self.members.close()
        for reader, _, _ in self.readers:
            reader.close()
        self.readers.clear()

    def advance(self):
        for _ in range(8):
            member = next(self.members, None)
            if member is None:
                return True
            digest = projection = None
            outcome = None
            found = False
            for reader, contribution_watermark, conflict_watermark in self.readers:
                row = reader.db.execute(
                    "SELECT e.digest,c.hash,c.path,c.bytes,coalesce(f.count,0),e.ordinal "
                    "FROM events e JOIN chunks c ON c.hash=e.chunk "
                    "LEFT JOIN conflicts f ON f.key=e.key WHERE e.key=? AND e.ordinal<=?",
                    (member[0], conflict_watermark)).fetchone()
                if row is None:
                    continue
                found |= row[5] <= contribution_watermark
                value = reader._read(*row[1:4])
                candidate = projection_hash(Observation.read(value["observation"]), value["geometry"])
                if row[4] or digest is not None and digest != row[0]:
                    outcome = "conflict"
                elif projection is not None and projection != candidate and outcome != "conflict":
                    outcome = "projection_conflict"
                digest, projection = row[0], candidate
            if (not found or outcome is not None and member[2] != outcome
                    or outcome is None and digest != member[1]):
                return False
        return None


class Build:
    def __init__(self, workspace, number, limits, *, scratch_bytes=None):
        self.workspace, self.number, self.limits = workspace, number, limits
        directory = Path(workspace.directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.scratch = directory / ".shared-build.sqlite"
        self.scratch.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.scratch)
        capacity = limits.scratch_bytes if scratch_bytes is None else min(limits.scratch_bytes, scratch_bytes)
        self.db.execute(f"PRAGMA max_page_count={max(1, capacity // 4096)}")
        self.db.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            PRAGMA cache_size=-2048;
            PRAGMA mmap_size=0;
            CREATE TABLE records (
                key BLOB PRIMARY KEY, value BLOB NOT NULL, digest BLOB NOT NULL,
                projection BLOB NOT NULL, segment BLOB NOT NULL, acquired BLOB NOT NULL,
                kind INTEGER NOT NULL, stream TEXT NOT NULL, sequence BLOB NOT NULL,
                member BLOB NOT NULL, rays BLOB);
            CREATE INDEX canonical ON records(segment,acquired,kind,stream,sequence,key);
        """)
        self.source_index = self.cursor = self.count = 0
        self.reader = self.maps = self.segment = None
        self.phase = "sources"
        self.replay_cursor = None
        self.project_cursor = self.member_cursor = b""
        self.pages, self.diagnostics, self.sources = [], [], []
        shape = (workspace.height, workspace.width)
        self.odds = np.zeros(shape, dtype=np.float64)
        self.free = np.zeros(shape, dtype=bool)
        self.hit = np.zeros(shape, dtype=bool)
        self.alignments = {(a.robot, a.source_frame): a for a in workspace.alignments}

    def close(self):
        if self.reader is not None:
            self.reader.close()
            self.reader = None
        if self.db is not None:
            self.db.close()
            self.db = None
            self.scratch.unlink(missing_ok=True)

    def advance(self):
        try:
            result = self._advance()
            self.db.commit()
            return result
        except sqlite3.OperationalError as error:
            if "full" in str(error):
                raise OverflowError("scratch inventory full") from error
            raise

    def _advance(self):
        if self.source_index < len(self.workspace.sources):
            self._page()
            return None
        if self.phase == "sources":
            self.phase = "replay"
        if self.phase == "replay":
            columns = "segment,acquired,kind,stream,sequence,key"
            where = "" if self.replay_cursor is None else f"WHERE ({columns})>(?,?,?,?,?,?)"
            rows = self.db.execute(f"SELECT {columns},value,member FROM records {where} "
                f"ORDER BY {columns} LIMIT 8", self.replay_cursor or ()).fetchall()
            for row in rows:
                self._replay(row[5], decode(row[6]), decode(row[7]))
                self.replay_cursor = row[:6]
            if rows:
                return None
            if self.maps is not None:
                self.maps.seal()
                self.maps = None
            self.phase = "project"
        if self.phase == "project":
            rows = self.db.execute("SELECT key,rays FROM records WHERE key>? "
                "ORDER BY key LIMIT 16", (self.project_cursor,)).fetchall()
            for key, raw in rows:
                if raw is not None:
                    self._project(np.frombuffer(raw, dtype="<f8").reshape(-1, 5))
                self.project_cursor = key
            if rows:
                return None
            self.phase = "membership"
        if self.phase == "membership":
            rows = self.db.execute("SELECT key,member FROM records WHERE key>? "
                "ORDER BY key LIMIT ?", (self.member_cursor, PAGE_ROWS)).fetchall()
            if rows:
                if len(self.pages) == MAX_PAGES:
                    raise OverflowError("membership page inventory full")
                members = tuple((key, *decode(member)) for key, member in rows)
                validate_membership(members)
                self.member_cursor = rows[-1][0]
                self.pages.append(hashlib.sha256(encode(members, PAGE_BYTES)).digest())
                return members
            self.phase = "complete"
        observed = self.free | self.hit
        cells = np.rint(100 / (1 + np.exp(-np.clip(self.odds, -8, 8)))).astype("u1")
        cells[~observed] = 255
        w = self.workspace
        return SharedRevision(w.name, self.number, w.selection, w.frame,
            (w.x0_m, w.y0_m, w.width, w.height, w.resolution_m), tuple(self.sources),
            tuple(astuple(a) for a in w.alignments), tuple(self.pages), self.count, cells.tobytes(),
            self.hit.astype("u1").tobytes(), (self.free & self.hit).astype("u1").tobytes(),
            tuple(self.diagnostics))

    def _page(self):
        source = self.workspace.sources[self.source_index]
        if self.reader is None:
            self.reader = HistoryReader(source.directory)
            identity = self.reader.db.execute("SELECT source FROM capture_identity").fetchone()
            if identity != (source.capture,) or source.watermark > self.reader.watermark:
                raise ValueError("source identity or watermark unavailable")
            self.sources.append((source.name, source.capture, source.watermark,
                                 self.reader.completeness["state"],
                                 self.reader.completeness["admission_loss"],
                                 self.reader.completeness["writer_loss"]))
            if self.reader.completeness["state"] != "complete":
                self.diagnostics.append(("capture_incomplete", source.name))
        cursor, page = self.reader.observation_page(after=self.cursor, through=source.watermark,
                                                    limit=self.limits.observations)
        if not page:
            self.reader.close()
            self.reader = None
            self.source_index += 1
            self.cursor = 0
            return
        used = 0
        for ordinal, value, conflicts in page:
            raw = encode(value)
            if used + len(raw) > self.limits.source_bytes:
                if used:
                    break
                raise OverflowError("source page full")
            used += len(raw)
            observation = Observation.read(value["observation"])
            key, geometry = observation.id.key, value["geometry"]
            if (type(geometry) is not tuple or len(geometry) > 3
                    or any(type(sensor.get("rows")) is not int or not 1 <= sensor["rows"] <= 8
                           for sensor in geometry)):
                raise ValueError("unbounded source geometry")
            projection = projection_hash(observation, geometry)
            digest = observation.content_hash
            geometry_hash = hashlib.sha256(encode(geometry)).digest()
            old = self.db.execute("SELECT digest,projection,member FROM records WHERE key=?", (key,)).fetchone()
            if old is not None:
                member = list(decode(old[2]))
                if old[0] != digest or conflicts:
                    member[1] = "conflict"
                elif old[1] != projection and member[1] != "conflict":
                    member[1] = "projection_conflict"
                if member[1] in ("conflict", "projection_conflict"):
                    retained = (member[0], member[2], member[5])
                    candidate = (digest, observation.segment, geometry_hash)
                    member[0], member[2], member[5] = min(retained, candidate)
                self.db.execute("UPDATE records SET member=? WHERE key=?", (encode(tuple(member)), key))
            else:
                member = (digest, "conflict" if conflicts else "unprojected",
                          observation.segment, 0, None, geometry_hash)
                self.db.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                    (key, encode((observation.value(), geometry)), digest, projection, observation.segment,
                     (observation.acquired_us if observation.acquired_us is not None else
                      observation.id.sequence).to_bytes(8, "big"), int(observation.kind != "state"),
                     observation.id.stream, observation.id.sequence.to_bytes(8, "big"), encode(member)))
                self.count += 1
            self.cursor = ordinal

    def _replay(self, key, value, member):
        observation, geometry = Observation.read(value[0]), value[1]
        if member[1] in ("conflict", "projection_conflict"):
            return
        if observation.kind == "tof" and not geometry:
            return
        if observation.segment != self.segment:
            if self.maps is not None:
                self.maps.seal()
            self.maps = Submaps(self._integrated)
            self.segment = observation.segment
        outcome = "non_occupancy" if observation.kind != "tof" else member[1]
        if (observation.id.robot, observation.frame) not in self.alignments:
            if observation.kind == "tof":
                outcome = "missing_alignment"
        else:
            result = self.maps.apply(observation, geometry)
            if result != "applied" and observation.kind == "tof":
                outcome = result
            elif observation.kind == "tof":
                return
        self.db.execute("UPDATE records SET member=? WHERE key=?",
                        (encode((member[0], outcome, *member[2:])), key))

    def _integrated(self, key, outcome, segment, ordinal, origin, pose, rays):
        value, raw_member = self.db.execute("SELECT value,member FROM records WHERE key=?", (key,)).fetchone()
        member = list(decode(raw_member))
        member[1:5] = [outcome, segment, ordinal, (pose[0] + origin[0], pose[1] + origin[1], pose[2])]
        raw = None
        if outcome == "integrated":
            observation = Observation.read(decode(value)[0])
            alignment = self.alignments[observation.id.robot, observation.frame]
            array = np.asarray(rays, dtype="<f8")
            if array.nbytes > self.limits.ray_bytes:
                raise OverflowError("ray page full")
            tx, ty, theta = alignment.pose
            c, s = math.cos(theta), math.sin(theta)
            for x, y in ((0, 1), (2, 3)):
                xx, yy = array[:, x] + origin[0], array[:, y] + origin[1]
                array[:, x], array[:, y] = c * xx - s * yy + tx, s * xx + c * yy + ty
            raw = array.tobytes()
        self.db.execute("UPDATE records SET member=?,rays=? WHERE key=?", (encode(tuple(member)), raw, key))

    def _project(self, rays):
        w = self.workspace
        for sx, sy, hx, hy, weight in rays:
            steps = max(1, math.ceil(math.hypot(hx - sx, hy - sy) / w.resolution_m))
            if steps > 1024:
                raise OverflowError("ray extent full")
            t = np.arange(steps) / steps
            ix = np.floor((sx + (hx - sx) * t - w.x0_m) / w.resolution_m).astype(np.int64)
            iy = np.floor((sy + (hy - sy) * t - w.y0_m) / w.resolution_m).astype(np.int64)
            valid = (ix >= 0) & (ix < w.width) & (iy >= 0) & (iy < w.height)
            indices = np.unique(iy[valid] * w.width + ix[valid])
            hit_x, hit_y = math.floor((hx - w.x0_m) / w.resolution_m), math.floor((hy - w.y0_m) / w.resolution_m)
            if 0 <= hit_x < w.width and 0 <= hit_y < w.height:
                indices = indices[indices != hit_y * w.width + hit_x]
                self.odds[hit_y, hit_x] += .9 * weight
                self.hit[hit_y, hit_x] = True
            self.odds.flat[indices] -= .15 * weight
            self.free.flat[indices] = True


def region(revision, x0, y0, width, height, resolution):
    if width * height > 1048576 or width > 1024 or height > 1024:
        raise OverflowError("query halo full")
    sx, sy, sw, sh, sr = revision.region
    source = np.frombuffer(revision.occupancy, dtype="u1").reshape(sh, sw)
    occupied = np.frombuffer(revision.occupied, dtype="u1").reshape(sh, sw)
    conflicts = np.frombuffer(revision.conflicts, dtype="u1").reshape(sh, sw)
    out = np.full((height, width), 255, dtype="u1")
    blocked = np.zeros((height, width), dtype=bool)
    ratio = sr / resolution
    if (ratio >= 1 and abs(ratio - round(ratio)) < 1e-8
            and abs((x0 - sx) / resolution - round((x0 - sx) / resolution)) < 1e-8
            and abs((y0 - sy) / resolution - round((y0 - sy) / resolution)) < 1e-8):
        xs = np.floor((x0 - sx + (np.arange(width) + .5) * resolution) / sr).astype(np.int64)
        ys = np.floor((y0 - sy + (np.arange(height) + .5) * resolution) / sr).astype(np.int64)
        vx, vy = (xs >= 0) & (xs < sw), (ys >= 0) & (ys < sh)
        out[np.ix_(vy, vx)] = source[np.ix_(ys[vy], xs[vx])]
        blocked[np.ix_(vy, vx)] = (occupied | conflicts)[np.ix_(ys[vy], xs[vx])] != 0
        return out, blocked
    work = 0
    for row in range(height):
        bottom, top = (y0 + row * resolution - sy) / sr, (y0 + (row + 1) * resolution - sy) / sr
        first_y, last_y = math.floor(bottom + 1e-9), math.ceil(top - 1e-9)
        for col in range(width):
            left, right = (x0 + col * resolution - sx) / sr, (x0 + (col + 1) * resolution - sx) / sr
            first_x, last_x = math.floor(left + 1e-9), math.ceil(right - 1e-9)
            work += max(0, last_x - first_x) * max(0, last_y - first_y)
            if work > 1048576:
                raise OverflowError("query source work full")
            if first_x < 0 or first_y < 0 or last_x > sw or last_y > sh:
                continue
            values = source[first_y:last_y, first_x:last_x]
            blocked[row, col] = bool(np.any(occupied[first_y:last_y, first_x:last_x])
                                     or np.any(conflicts[first_y:last_y, first_x:last_x]))
            if not values.size or np.any(values == 255):
                continue
            wx = np.minimum(np.arange(first_x, last_x) + 1, right) - np.maximum(np.arange(first_x, last_x), left)
            wy = np.minimum(np.arange(first_y, last_y) + 1, top) - np.maximum(np.arange(first_y, last_y), bottom)
            weights = wy[:, None] * wx
            out[row, col] = round(float(np.sum(values * weights) / np.sum(weights)))
    return out, blocked


def materialize(revision, kind, request):
    if kind == "tile":
        size = request["size_px"]
        resolution = revision.region[4] * 128 / size
        x, y = request["x"] * 128 * revision.region[4], request["y"] * 128 * revision.region[4]
        cells, _ = region(revision, x, y, size, size, resolution)
        pixels = np.where(cells == 255, 128, 255 - np.minimum(cells, 100).astype(np.uint16) * 255 // 100).astype("u1")
        raw = b"".join(b"\0" + row.tobytes() for row in pixels[::-1])
        def part(name, payload):
            return struct.pack(">I", len(payload)) + name + payload + struct.pack(">I", zlib.crc32(name + payload))
        png = (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0))
               + part(b"IDAT", zlib.compress(raw, 6)) + part(b"IEND", b""))
        if len(png) > 96 * 1024:
            raise OverflowError("PNG full")
        return png
    query = request["query"] if kind == "cost" else request
    x, y, width, height, resolution = (query[n] for n in ("x0_m", "y0_m", "width", "height", "resolution_m"))
    radius = request["inflation_m"] if kind == "cost" else 0
    halo = math.ceil(radius / resolution) + 1 if kind == "cost" else 0
    cells, blocked = region(revision, x - halo * resolution, y - halo * resolution,
                            width + 2 * halo, height + 2 * halo, resolution)
    if kind == "occupancy":
        return cells.tobytes()
    unknown = cells == 255
    obstacles = blocked | unknown | (cells >= request["occupied_percent"])
    cells_radius = math.ceil(radius / resolution) + 1
    padded = np.pad(obstacles, cells_radius, constant_values=True)
    sums = np.pad(padded.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    size = 2 * cells_radius + 1
    lethal = sums[size:, size:] - sums[:-size, size:] - sums[size:, :-size] + sums[:-size, :-size] > 0
    cost = np.where(lethal, 254, 0).astype("u1")
    cost[unknown] = 255
    return cost[halo:halo + height, halo:halo + width].tobytes()
