import asyncio
from collections import OrderedDict, deque
from dataclasses import asdict, replace
import hashlib
from pathlib import Path
import sqlite3
import time

from rrv2.protocol.map_query import (Cost, CostQuery, MapQueryPort, Occupancy, Query,
                                     Readiness, Tile, TileRequest, robot_key)
from rrv2.protocol.types import Code, Error, Ok
from rrv2.storage.codec import decode, encode
from rrv2.storage.shared import read_revisions
from rrv2.storage.store import HistoryReader
from rrv2.workers import Worker
from .fusion import Build, Eligibility, materialize
from .graph import GraphRejected
from .shared_values import (Alignment, Limits, PAGE_BYTES, SharedRevision, Source, Workspace,
                            graph_plan)
from .values import STATE_BYTES


def workspace_read(value):
    return Workspace(**{**value, "sources": tuple(Source(**s) for s in value["sources"]),
                        "alignments": tuple(Alignment(**a) for a in value["alignments"])})


class SharedWorker:
    def __init__(self, options):
        self.limits = Limits(**options["limits"])
        self.revisions = OrderedDict()
        self.build = None
        self.eligibility = None
        self.validation = deque()
        self.eligibility_unavailable = False

    def __call__(self, raw):
        value = decode(raw, STATE_BYTES, 32768)
        try:
            kind = value["kind"]
            result = None
            if self.eligibility is not None and self.eligibility.result is False:
                rejected, self.eligibility = self.eligibility, None
                rejected.close()
            if kind == "recover":
                self.eligibility_unavailable = False
                self.recovery_workspace = workspace_read(value["workspace"])
                directory = self.recovery_workspace.directory
                self.recovery = deque()
                self.recovery_serial = 0
                if (Path(directory) / "capture.sqlite").exists():
                    revisions = read_revisions(directory, self.recovery_workspace.name)
                    with HistoryReader(directory) as history:
                        try:
                            serial = history.db.execute("SELECT max(number) FROM shared_revisions").fetchone()[0]
                            self.recovery_serial = int.from_bytes(serial, "big") if serial else 0
                        except sqlite3.OperationalError as error:
                            if "no such table" not in str(error):
                                raise
                    self.recovery.extend(r for r in revisions
                        if r.selection == self.recovery_workspace.selection
                        and all(source.watermark >= saved[2] for source, saved
                                in zip(self.recovery_workspace.sources, r.sources)))
            elif kind == "recover_advance":
                if self.eligibility is None and self.recovery:
                    self.eligibility = Eligibility(self.recovery_workspace, self.recovery.popleft())
                if self.eligibility is None:
                    if self.eligibility_unavailable:
                        return encode(dict(status="failed"))
                    result = dict(revision=None, serial=self.recovery_serial)
                else:
                    eligible = self.eligibility.advance()
                    if eligible is not None:
                        revision = self.eligibility.revision
                        if eligible:
                            self.eligibility.close()
                            self.eligibility = None
                            if not self.eligibility_unavailable:
                                self.revisions[revision.number] = revision
                                result = dict(revision=asdict(revision), serial=self.recovery_serial)
                        else:
                            result = dict(rejected=revision.number)
            elif kind in ("discard", "abort"):
                self.validation.clear()
                if self.eligibility is not None:
                    self.eligibility.close()
                    self.eligibility = None
                if self.build is not None:
                    self.build.close()
                    self.build = None
                (Path(self.recovery_workspace.directory) / ".shared-build.sqlite").unlink(missing_ok=True)
            elif kind == "validate":
                self.eligibility_unavailable = False
                if self.eligibility is not None:
                    self.eligibility.close()
                    self.eligibility = None
                self.validation_workspace = workspace_read(value["workspace"])
                self.revisions = OrderedDict((number, revision) for number, revision in self.revisions.items()
                                             if number in value["retained"])
                self.validation = deque(revision for revision in self.revisions.values() if revision.graph)
            elif kind == "validate_advance":
                if self.eligibility is None and self.validation:
                    self.eligibility = Eligibility(self.validation_workspace, self.validation.popleft())
                if self.eligibility is not None:
                    eligible = self.eligibility.advance()
                    if eligible is not None:
                        if not eligible:
                            return encode(dict(status="graph_rejected", reason="ineligible_publication"))
                        self.eligibility.close()
                        self.eligibility = None
                    return encode(dict(status="ok", value=None, work_phase="eligibility"))
                if self.eligibility_unavailable:
                    return encode(dict(status="failed"))
                result = True
            elif kind == "begin":
                if self.build is not None:
                    self.build.close()
                self.build = Build(workspace_read(value["workspace"]), value["number"], self.limits,
                                   scratch_bytes=value["scratch_bytes"])
            elif kind == "advance":
                revision = self.build.advance()
                if type(revision) is tuple:
                    result = dict(members=revision)
                elif revision is not None:
                    self.build.close()
                    self.build = None
                    self.revisions[revision.number] = revision
                    while len(self.revisions) > 3:
                        self.revisions.popitem(last=False)
                    result = dict(revision=asdict(revision))
            elif kind == "query":
                revision = self.revisions.get(value["number"])
                if revision is None:
                    return encode(dict(status="stale"))
                result = materialize(revision, value["query_kind"], value["request"])
                from rrv2.api.maps import result_value
                request = value["request"]
                if value["query_kind"] == "occupancy":
                    answer = Occupancy(Query(**request), result, revision.number)
                elif value["query_kind"] == "cost":
                    answer = Cost(CostQuery(**{**request, "query": Query(**request["query"])}),
                                  result, revision.number)
                else:
                    answer = Tile(TileRequest(**request), "image/png", result)
                result_value(answer)
            else:
                raise ValueError("invalid shared work")
            return encode(dict(status="ok", value=result,
                               work_phase=None if self.build is None else self.build.phase), STATE_BYTES, 32768)
        except GraphRejected as error:
            if self.build is not None:
                self.build.close()
                self.build = None
            return encode(dict(status="graph_rejected", reason=str(error)))
        except OverflowError:
            if kind != "query" and self.build is not None:
                self.build.close()
                self.build = None
            return encode(dict(status="full"))
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
            if kind != "query":
                if self.build is not None:
                    self.build.close()
                    self.build = None
                if self.eligibility is not None:
                    unavailable, self.eligibility = self.eligibility, None
                    try:
                        unavailable.close()
                    except (ValueError, OSError, sqlite3.Error):
                        if kind not in ("validate_advance", "recover_advance"):
                            raise
            if kind in ("validate_advance", "recover_advance"):
                self.eligibility_unavailable = True
                return encode(dict(status="ok", value=None, work_phase="eligibility"))
            return encode(dict(status="failed"))


class SharedMaps:
    def __init__(self, recorder, workspace, *, limits=Limits()):
        if type(workspace) is not Workspace or type(limits) is not Limits:
            raise ValueError("invalid shared workspace")
        workspace.__post_init__()
        limits.__post_init__()
        self.recorder, self.workspace, self.limits = recorder, workspace, limits
        self.worker = None
        self.closed = False
        self.generation = self.serial = 0
        self.phase = "recover"
        self.job = None
        self.candidate = None
        self.pending_page = None
        self.published = None
        self.previous = None
        self.dirty = True
        self.restore_allowed = True
        self.cache = OrderedDict()
        self.cache_bytes = 0
        self.queries = OrderedDict()
        self.restarts = deque(maxlen=3)
        self.next_start = 0.
        self.build_started = 0.
        self.build_turns = 0
        self.error = None
        self.work_phase = None
        self.publications = self.failures = 0
        self.task = None
        self.port = MapQueryPort(self.readiness,
            lambda key, q: self.query("occupancy", key, q),
            lambda key, q: self.query("tile", key, q),
            lambda key, q: self.query("cost", key, q))

    def start(self):
        if self.task is None and not self.closed:
            self.task = asyncio.create_task(self._run())

    def _retract(self):
        self.generation += 1
        self.restore_allowed = False
        self.published = self.previous = None
        self.cache.clear()
        self.cache_bytes = 0
        self.queries.clear()

    def select(self, workspace):
        if self.closed:
            return Error(Code.CLOSED)
        if type(workspace) is not Workspace:
            return Error(Code.INVALID)
        workspace.__post_init__()
        if workspace.name != self.workspace.name or workspace.directory != self.workspace.directory:
            return Error(Code.INVALID)
        old_watermarks = {s.name: s.watermark for s in self.workspace.sources}
        if workspace.graph_plan != self.workspace.graph_plan:
            self.generation += 1
        if (workspace.selection != self.workspace.selection
                or any(s.watermark < old_watermarks.get(s.name, 0) for s in workspace.sources)):
            self._retract()
        self.workspace = workspace
        self.dirty = True
        return Ok(None)

    def graph_catalog(self):
        if self.closed:
            return Error(Code.CLOSED)
        revision = self.published
        if revision is None:
            return Error(Code.NOT_READY)
        if not revision.nodes:
            return Error(Code.FULL)
        return Ok(dict(source=revision.graph_source, generation=self.generation, nodes=revision.nodes))

    def optimize(self, snapshot, pairs=()):
        from .graph import Snapshot
        if self.closed:
            return Error(Code.CLOSED)
        try:
            if type(snapshot) is not Snapshot or type(pairs) is not tuple:
                return Error(Code.INVALID)
            revision = self.published
            if (revision is None or snapshot.source != revision.graph_source
                    or snapshot.generation != self.generation):
                return Error(Code.STALE)
            raw = graph_plan(snapshot, pairs, source_prefix=revision.sources)
            if self.phase != "idle" or self.dirty:
                return Error(Code.FULL)
            workspace = replace(self.workspace, graph_plan=raw, graph_reason=None, sources=tuple(
                replace(source, watermark=saved[2]) for source, saved
                in zip(self.workspace.sources, revision.sources)))
            return self.select(workspace)
        except (ValueError, TypeError, KeyError, AttributeError):
            return Error(Code.INVALID)

    def notice(self, source, watermark, *, retracted=False):
        if type(watermark) is not int or not 0 <= watermark < 2**64 or type(retracted) is not bool:
            return Error(Code.INVALID)
        found = next((s for s in self.workspace.sources if s.name == source), None)
        if found is None:
            return Error(Code.INVALID)
        if watermark < found.watermark:
            return Error(Code.STALE)
        if retracted:
            self._retract()
        if watermark == found.watermark and not retracted:
            return Ok(None)
        return self.select(replace(self.workspace, sources=tuple(
            replace(s, watermark=watermark) if s.name == source else s for s in self.workspace.sources)))

    @property
    def inventory(self):
        return dict(children=int(self.worker is not None and self.worker.process.exitcode is None),
                    worker={} if self.worker is None else self.worker.inventory,
                    pending_queries=len(self.queries), cache_entries=len(self.cache),
                    cache_bytes=self.cache_bytes, publications=self.publications,
                    failures=self.failures, phase=self.phase, error=self.error)

    def readiness(self, key):
        try:
            robot_key(key)
        except ValueError:
            return Error(Code.INVALID)
        if self.closed:
            return Error(Code.CLOSED)
        revision = self.published
        if revision is None or key not in revision.robots:
            return Error(Code.NOT_READY)
        return Ok(Readiness(False, Code.NOT_READY, revision.number, revision.frame,
                            2**32 - 1, available=True, historical=True))

    def query(self, kind, key, request):
        try:
            robot_key(key)
            if type(request) is not {"occupancy": Query, "cost": CostQuery, "tile": TileRequest}[kind]:
                return Error(Code.INVALID)
            request.__post_init__()
        except (ValueError, TypeError, AttributeError):
            return Error(Code.INVALID)
        if self.closed:
            return Error(Code.CLOSED)
        query = request.query if kind == "cost" else request
        if kind != "tile" and not .01 <= query.resolution_m <= 1:
            return Error(Code.INVALID)
        if kind == "cost" and not request.historical:
            return Error(Code.NOT_READY)
        revision = next((r for r in (self.published, self.previous)
                         if r is not None and r.number == query.revision), None)
        if revision is None:
            return Error(Code.STALE if self.published else Code.NOT_READY)
        if key not in revision.robots or query.frame != revision.frame:
            return Error(Code.NOT_READY)
        cache_key = (kind, request)
        if cache_key in self.cache:
            self.cache.move_to_end(cache_key)
            return self.cache[cache_key][0]
        if cache_key not in self.queries:
            if len(self.queries) >= self.limits.pending_queries:
                return Error(Code.FULL)
            self.queries[cache_key] = self.generation
        return Error(Code.NOT_READY)

    async def _run(self):
        try:
            while not self.closed:
                await self._tick()
                await asyncio.sleep(.005)
        except asyncio.CancelledError:
            pass

    async def _tick(self):
        now = time.monotonic()
        if self.worker is not None and (self.worker.failed or self.worker.process.exitcode is not None):
            self.worker.retire()
            result = await self.worker.settle(now + .3)
            if not result.settled:
                self.error = "unsettled_worker"
                return
            self.worker = None
            self.job = self.candidate = None
            self.pending_page = None
            self.queries.clear()
            self.phase, self.dirty = "recover", True
            self.failures += 1
            self.restarts.append(now)
            self.next_start = now + 2**(len(self.restarts) - 1)
        if self.worker is None:
            while self.restarts and now - self.restarts[0] > 60:
                self.restarts.popleft()
            if len(self.restarts) >= 3 or now < self.next_start:
                self.error = "restart_limit" if len(self.restarts) >= 3 else "restarting"
                return
            self.worker = Worker(SharedWorker, dict(limits=asdict(self.limits)), self._received,
                                 entries=1, byte_limit=STATE_BYTES + 4, timeout=self.limits.slice_timeout)
        if self.job is not None or not self.worker.ready:
            return
        if self.phase in ("committing", "staging", "budget") and (self.recorder.worker.failed
                or now - self.commit_started > 30):
            self.candidate = None
            self.pending_page = None
            self.phase, self.error = "aborting", "durability_failed"
            self.failures += 1
        if self.phase in ("building", "staging", "recovering", "validating") and now - self.build_started > self.limits.build_timeout:
            self.worker.retire()
            self.worker.process.terminate()
            self.error = "build_timeout"
            return
        if self.phase == "recover":
            self.build_started = now
            self._submit("recover", workspace=asdict(self.workspace))
        elif self.phase == "recovering":
            self._submit("recover_advance")
        elif self.phase == "idle" and self.dirty:
            self.serial += 1
            self.dirty = False
            self.build_started = now
            self.phase = "validating"
            self._submit("validate", workspace=asdict(self.workspace),
                         retained=tuple(r.number for r in (self.published, self.previous) if r is not None))
        elif self.phase in ("preparing", "recovered"):
            self._submit("discard")
        elif self.phase == "aborting":
            self._submit("abort")
        elif self.phase == "begin":
            self.phase = "building"
            self._submit("begin", workspace=asdict(self.workspace), number=self.serial,
                         scratch_bytes=self.scratch_bytes)
        elif self.queries and (self.build_turns >= 4 or self.phase not in ("building", "validating")):
            cache_key = next(iter(self.queries))
            kind, request = cache_key
            q = request.query if kind == "cost" else request
            self._submit("query", number=q.revision, query_kind=kind, request=asdict(request),
                         cache_key=cache_key)
            self.build_turns = 0
        elif self.phase in ("building", "validating"):
            self._submit("advance" if self.phase == "building" else "validate_advance")
            self.build_turns += 1

    def _submit(self, kind, *, cache_key=None, **value):
        result = self.worker.submit(encode(dict(kind=kind, **value), STATE_BYTES, 32768))
        if type(result) is Ok:
            self.job = (kind, self.generation, cache_key)

    def _received(self, raw):
        kind, generation, cache_key = self.job
        self.job = None
        result = decode(raw, STATE_BYTES, 32768)
        self.work_phase = result.get("work_phase")
        if generation != self.generation:
            if self.phase not in ("committing", "staging", "budget"):
                self.phase, self.dirty = "idle", True
            return
        if result["status"] != "ok":
            self.error = (result["reason"] if result["status"] == "graph_rejected" else result["status"])
            self.failures += 1
            if cache_key is not None:
                self.queries.pop(cache_key, None)
                code = {"full": Code.FULL, "stale": Code.STALE}.get(result["status"], Code.FAILED)
                self._cache(cache_key, Error(code), 256)
            else:
                self.phase = "idle"
                if result["status"] == "graph_rejected":
                    if result["reason"] == "graph_node_set_changed":
                        self.workspace = replace(self.workspace, graph_plan=b"",
                                                 graph_reason="graph_node_set_changed")
                        self.dirty = True
                    elif result["reason"] == "stale_graph_nodes":
                        self._retract()
                        self.dirty = False
                    elif result["reason"] == "ineligible_publication":
                        self._retract()
                        self.dirty = True
            return
        if kind == "query":
            self.queries.pop(cache_key, None)
            operation, request = cache_key
            raw = result["value"]
            if operation == "occupancy":
                answer = Occupancy(request, raw, request.revision)
            elif operation == "cost":
                answer = Cost(request, raw, request.query.revision)
            else:
                answer = Tile(request, "image/png", raw)
            self._cache(cache_key, Ok(answer), len(raw) + 1024)
        elif kind == "recover":
            self.phase = "recovering"
        elif kind == "recover_advance":
            if result["value"] is not None:
                if "rejected" in result["value"]:
                    if any(r is not None and r.number == result["value"]["rejected"]
                           for r in (self.published, self.previous)):
                        allowed = self.restore_allowed
                        self._retract()
                        self.restore_allowed = allowed
                    return
                self.phase = "recovered"
                self.serial = max(self.serial, result["value"]["serial"])
                recovered = result["value"]["revision"]
                if self.published is not None:
                    if recovered is None or recovered["number"] != self.published.number:
                        allowed = self.restore_allowed
                        self._retract()
                        self.restore_allowed = allowed
                    else:
                        self.previous = None
                        for key in tuple(self.cache):
                            q = key[1].query if key[0] == "cost" else key[1]
                            if q.revision != self.published.number:
                                _, size = self.cache.pop(key)
                                self.cache_bytes -= size
                if result["value"]["revision"] is not None:
                    revision = SharedRevision(**result["value"]["revision"])
                    if self.restore_allowed and revision.selection == self.workspace.selection:
                        if self.published is None or revision.number != self.published.number:
                            self._publish(revision)
                        self.dirty = any((s.name, s.capture, s.watermark) != saved[:3]
                                         for s, saved in zip(self.workspace.sources, revision.sources))
                        if self.workspace.graph_plan:
                            evidence = decode(revision.graph, 512 * 1024, 32768) if revision.graph else None
                            self.dirty |= (evidence is None
                                or evidence["plan"] != hashlib.sha256(self.workspace.graph_plan).digest())
        elif kind == "abort":
            self.phase = "idle"
        elif kind == "validate_advance" and result["value"] is not None:
            self.phase = "preparing"
        elif kind == "discard":
            if self.phase == "recovered":
                self.phase = "idle"
                return
            self.phase = "budget"
            self.commit_started = time.monotonic()
            receipt = self.recorder.submit(dict(kind="shared_budget", directory=self.workspace.directory,
                scratch_bytes=self.limits.scratch_bytes),
                lambda value, serial=self.serial: self._budget(value, generation, serial))
            if type(receipt) is Error:
                self.phase, self.error = "idle", receipt.code.value
                self.failures += 1
        elif kind == "advance" and result["value"] is not None:
            if "members" in result["value"]:
                members = result["value"]["members"]
                page = (self.serial, hashlib.sha256(encode(members, PAGE_BYTES)).digest())
                self.pending_page = page
                self.phase = "staging"
                self.commit_started = time.monotonic()
                receipt = self.recorder.submit(dict(kind="shared_membership",
                    directory=self.workspace.directory, members=members),
                    lambda value: self._staged(value, generation, page), limit=PAGE_BYTES + 512)
                if type(receipt) is Error:
                    self.pending_page = None
                    self.phase, self.error = "aborting", receipt.code.value
                    self.failures += 1
                return
            revision = SharedRevision(**result["value"]["revision"])
            self.candidate = revision
            self.phase = "committing"
            self.commit_started = time.monotonic()
            receipt = self.recorder.submit(dict(kind="shared_revision", directory=self.workspace.directory,
                revision=asdict(revision)), lambda value: self._committed(value, generation, revision), limit=STATE_BYTES)
            if type(receipt) is Error:
                self.phase = "idle"
                self.candidate = None
                self.error = receipt.code.value
                self.failures += 1

    def _budget(self, value, generation, serial):
        if self.closed or self.phase != "budget" or serial != self.serial:
            return
        if generation != self.generation:
            self.phase, self.dirty = "idle", True
        elif value["status"] != "ok":
            self.phase, self.error = "idle", value["status"]
            self.failures += 1
        else:
            self.scratch_bytes = value["scratch_bytes"]
            self.phase = "begin"

    def _staged(self, value, generation, page):
        if self.pending_page != page:
            return
        self.pending_page = None
        if self.closed:
            return
        if value["status"] != "ok" or value.get("digest") != page[1]:
            self.phase, self.error = "aborting", "full" if value["status"] == "full" else "durability_failed"
            self.failures += 1
        elif generation != self.generation:
            self.phase, self.dirty = "idle", True
        else:
            self.phase = "building"

    def _committed(self, value, generation, revision):
        if self.candidate is not revision:
            return
        self.candidate = None
        self.phase = "idle"
        if self.closed or revision is None:
            return
        if value["status"] != "ok" or value.get("digest") != revision.digest:
            self.error = "full" if value["status"] == "full" else "durability_failed"
            self.failures += 1
            return
        if generation == self.generation:
            self.restore_allowed = True
            self._publish(revision)
        else:
            self.dirty = True

    def _publish(self, revision):
        self.previous, self.published = self.published, revision
        self.publications += 1
        self.error = None
        retained = {r.number for r in (self.published, self.previous) if r is not None}
        for key in tuple(self.cache):
            q = key[1].query if key[0] == "cost" else key[1]
            if q.revision not in retained:
                _, size = self.cache.pop(key)
                self.cache_bytes -= size

    def _cache(self, key, value, size):
        if size > self.limits.cache_bytes:
            return
        while self.cache and (len(self.cache) >= self.limits.cache_entries
                              or self.cache_bytes + size > self.limits.cache_bytes):
            _, (_, charge) = self.cache.popitem(last=False)
            self.cache_bytes -= charge
        old = self.cache.pop(key, None)
        if old is not None:
            self.cache_bytes -= old[1]
        self.cache[key] = value, size
        self.cache_bytes += size

    def retire(self):
        self.closed = True
        self.queries.clear()
        self.cache.clear()
        self.cache_bytes = 0
        if self.worker is not None:
            self.worker.retire()

    async def close(self):
        self.retire()
        if not hasattr(self, "_close_task"):
            self._close_task = asyncio.create_task(self._close())
        return await asyncio.shield(self._close_task)

    async def _close(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.worker is None:
            from .values import CloseResult
            return CloseResult(True)
        return await self.worker.settle(time.monotonic() + 1)
