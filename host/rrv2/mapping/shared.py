import asyncio
from collections import OrderedDict, deque
from dataclasses import asdict, dataclass, replace
import hashlib
import os
from pathlib import Path
import sqlite3
import time

from rrv2.protocol.map_query import (Cost, CostQuery, MapQueryPort, Occupancy, Query,
                                     Readiness, Tile, TileRequest, robot_key)
from rrv2.protocol.types import Code, Error, Ok
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import Prefix
from rrv2.storage.publication import Preparation, dependencies, object_id, read_envelope
from rrv2.storage.shared_evidence import Selection, source_stamp
from rrv2.storage.shared import read_revisions
from rrv2.storage.store import HistoryReader
from rrv2.storage.accounting import Budget
from rrv2.storage.source_authority import SourceAuthority, SourceFact
from rrv2.workers import Worker
from .fusion import Build, Eligibility, materialize
from .graph import GraphRejected
from .shared_values import (Alignment, Limits, PAGE_BYTES, SharedRevision, Source, Workspace,
                            graph_plan)
from .values import STATE_BYTES


def workspace_read(value):
    return Workspace(**{**value, "sources": tuple(Source(**s) for s in value["sources"]),
                        "alignments": tuple(Alignment(**a) for a in value["alignments"])})


@dataclass(frozen=True)
class BuildAttempt:
    workspace: Workspace
    prefixes: tuple[Prefix, ...]


class QueryLease:
    def __init__(self, owner, revision, key, deadline):
        self.worker, self.revision, self.key = owner.worker, revision, key
        self.generation = owner.generation
        self.deadline = deadline
        self.operation = os.urandom(16)
        self.prefixes = owner.grants[revision.number][1]
        workspace = replace(owner.workspace, sources=tuple(replace(source, watermark=saved[2])
            for source, saved in zip(owner.workspace.sources, revision.sources)))
        facts = tuple(SourceFact(*fact) for fact in revision.source_facts)
        self.sources = SourceAuthority(self.operation, workspace, revision, facts, None,
                                       self.deadline, prefixes=self.prefixes)
        self.sources.leases_only = True
        self.sources.bind_references(facts, owner.grants[revision.number][0])
        self.binding = dict(operation=self.operation, incarnation=self.worker.source_incarnation,
            generation=self.generation, revision=revision.digest, selection=revision.selection,
            deadline=self.deadline, facts=revision.source_facts, workspace=asdict(workspace),
            prefixes=tuple(prefix.value() for prefix in self.prefixes),
            dependencies=owner.grants[revision.number][0])
        self.binding_digest = hashlib.sha256(encode(self.binding, STATE_BYTES, 32768)).digest()
        self.state = 'barrier'
        self.pending = self.child_pending = False
        self.budget = None

    def phase(self):
        self.budget = Budget(terminal=1)
        if self.state == 'draining':
            self.sources.cancel('query result released')
            self.sources.drain(self.budget)
        elif self.state == 'acquiring':
            self.sources.advance(self.operation, self.budget)
            if self.sources.state == 'complete':
                self.state = 'proving'
            elif self.sources.state == 'refused_draining':
                self.state = 'draining'
        self.budget.receipt()

    def cancel(self):
        self.state = 'cancel_child' if self.child_pending else 'draining'


class SharedWorker:
    def __init__(self, options):
        self.limits = Limits(**options["limits"])
        self.revisions = OrderedDict()
        self.build = None
        self.eligibility = None
        self.validation = deque()
        self.eligibility_unavailable = False
        self.selection = None
        self.publications = {}
        self.query_authority = None
        self.query_binding = self.query_request = None
        self.private_query = False
        self.last_source_budget = None

    def source_call(self, raw, binding, incarnation):
        digest = hashlib.sha256(encode(binding, STATE_BYTES, 32768)).digest()
        def response(**value):
            return encode(dict(value, source_binding=digest), STATE_BYTES, 32768)
        try:
            value = decode(raw, STATE_BYTES, 32768)
            cancelling = value['kind'] == 'source_cancel'
            if binding['incarnation'] != incarnation:
                raise ValueError('conditional proof worker changed')
            if self.query_authority is None:
                if cancelling:
                    return response(status='ok', value=None, source_cancelled=True)
                if any(operation is not None and operation.authority.state != 'closed'
                       for operation in (self.selection, self.build, self.eligibility)):
                    raise ValueError('source content operation still owns leases')
                revision = self.revisions.get(value['number'])
                if (revision is None or revision.digest != binding['revision']
                        or revision.selection != binding['selection'] or revision.source_facts != binding['facts']):
                    raise ValueError('conditional proof revision changed')
                workspace = workspace_read(binding['workspace'])
                facts = tuple(SourceFact(*fact) for fact in binding['facts'])
                proof = SourceAuthority.conditional(binding['operation'], workspace,
                    revision, facts, None, binding['deadline'],
                    prefixes=tuple(Prefix.read(prefix) for prefix in binding['prefixes']))
                proof.bind_references(facts, binding['dependencies'])
                self.query_authority = proof
                self.query_binding, self.query_request = binding, raw
            proof = self.query_authority
            if binding != self.query_binding or not cancelling and raw != self.query_request:
                return response(status='failed', value=None)
            if cancelling:
                proof.cancel('parent query cancelled')
            if proof.state != 'complete':
                self.last_source_budget = Budget(terminal=1)
                if proof.state in ('refused_draining', 'committed_draining', 'closed'):
                    proof.drain(self.last_source_budget)
                else:
                    proof.advance(binding['operation'], self.last_source_budget)
                self.last_source_budget.receipt()
                if proof.state == 'closed':
                    self.query_authority = None
                    self.query_binding = self.query_request = None
                    return response(status='ok' if cancelling else 'failed', value=None,
                                    source_cancelled=cancelling)
                return response(status='ok', value=None, source_progress=True)
            if cancelling:
                raise ValueError('conditional proof cancellation state')
            self.private_query = True
            try:
                result = proof.consume(binding['operation'], lambda: decode(self(raw), STATE_BYTES, 32768)
                    if value['kind'] == 'query' else dict(status='ok', value=None))
            finally:
                self.private_query = False
            self.query_authority = None
            self.query_binding = self.query_request = None
            return response(**result, source_proven=True)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, OverflowError):
            if self.query_authority is not None:
                self.query_authority.cancel('conditional source refusal')
                return response(status='ok', value=None, source_progress=True)
            return response(status='failed', value=None)

    def __call__(self, raw):
        value = decode(raw, STATE_BYTES, 32768)
        try:
            kind = value["kind"]
            result = None
            if kind in ('select', 'begin', 'validate', 'recover', 'discard', 'abort'):
                for operation in (self.selection, self.build, self.eligibility):
                    if operation is not None and operation.authority.state != 'closed':
                        operation.authority.cancel('source operation replaced')
                        operation.close()
                        return encode(dict(status='ok', value=None, source_progress=True,
                                           work_phase='source_drain'))
            if self.eligibility is not None and self.eligibility.result is False:
                rejected, self.eligibility = self.eligibility, None
                rejected.close()
            if kind in ('recover', 'validate', 'begin') and self.build is not None:
                self.build.close()
                self.build = None
            if kind in ('recover', 'begin') and self.eligibility is not None:
                self.eligibility.close()
                self.eligibility = None
            if kind == "select":
                if self.selection is not None:
                    self.selection.close()
                self.selection = Selection(workspace_read(value["workspace"]), value["prefixes"])
            elif kind == "select_advance":
                result = self.selection.advance()
                if result is not None:
                    self.selection.close()
                    self.selection = None
            elif kind == "recover":
                self.scratch_bytes = value.get('scratch_bytes', self.limits.scratch_bytes)
                self.eligibility_unavailable = False
                self.prefixes = tuple(Prefix.read(p) for p in value.get("prefixes", ()))
                self.recovery_workspace = workspace_read(value["workspace"])
                directory = self.recovery_workspace.directory
                self.recovery = deque()
                self.recovery_serial = 0
                if (Path(directory) / "capture.sqlite").exists():
                    revisions = read_revisions(directory, self.recovery_workspace.name, allow_rebuild=True)
                    with HistoryReader(directory) as history:
                        self.publications = {revision.number: read_envelope(history, revision) for revision in revisions}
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
                    revision = self.recovery.popleft()
                    publication = self.publications.get(revision.number)
                    self.eligibility = Eligibility(self.recovery_workspace, revision,
                        dependencies=() if publication is None else publication["dependencies"], prefixes=self.prefixes,
                        limits=self.limits, scratch_bytes=self.scratch_bytes)
                if self.eligibility is None:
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
                                result = dict(revision=asdict(revision), serial=self.recovery_serial,
                                              publication=self.publications.get(revision.number))
                        else:
                            result = dict(rejected=revision.number)
            elif kind in ("discard", "abort"):
                if self.selection is not None:
                    self.selection.close()
                    self.selection = None
                self.validation.clear()
                if self.eligibility is not None:
                    self.eligibility.close()
                    self.eligibility = None
                if self.build is not None:
                    self.build.close()
                    self.build = None
                (Path(self.recovery_workspace.directory) / ".shared-build.sqlite").unlink(missing_ok=True)
            elif kind == "validate":
                self.scratch_bytes = value.get('scratch_bytes', self.limits.scratch_bytes)
                self.eligibility_unavailable = False
                self.prefixes = tuple(Prefix.read(p) for p in value.get("prefixes", ()))
                self.publications = {number: publication for number, publication in self.publications.items()
                                     if number in value["retained"]}
                if self.eligibility is not None:
                    self.eligibility.close()
                    self.eligibility = None
                self.validation_workspace = workspace_read(value["workspace"])
                self.revisions = OrderedDict((number, revision) for number, revision in self.revisions.items()
                                             if number in value["retained"])
                self.validation = deque(self.revisions.values())
            elif kind == "validate_advance":
                if self.eligibility is None and self.validation:
                    revision = self.validation.popleft()
                    publication = self.publications.get(revision.number)
                    self.eligibility = Eligibility(self.validation_workspace, revision,
                        dependencies=() if publication is None else publication["dependencies"], prefixes=self.prefixes,
                        limits=self.limits, scratch_bytes=self.scratch_bytes)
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
                    scratch_bytes=value["scratch_bytes"], dependencies=dependencies(value.get("dependencies", ())),
                    prefixes=tuple(Prefix.read(p) for p in value.get("prefixes", ())))
            elif kind == "published":
                self.publications[value["number"]] = value["publication"]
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
                if not self.private_query:
                    raise ValueError('query requires the private parent source channel')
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
                if self.selection is not None:
                    self.selection.close()
                    self.selection = None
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
        self.commit_receipt = None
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
        self.prefixes = ()
        self.attempt = BuildAttempt(workspace, ())
        self.dependencies = ()
        self.stamps = {}
        self.grants = {}
        self.query_lease = None
        self.query_turn = False
        self.graph_request = None
        self.graph_deadline = 0.
        self.deferred_abandon = deque(maxlen=2)
        self.selection_publication = None
        self.candidate_publication = None
        self.preparation = None
        self.refresh_pending = False
        self.refreshed = False
        self.reconcile_pending = False
        self.reconcile_needed = True
        self.coverage_callback = recorder.coverage_changed
        recorder.coverage_changed = self._coverage_changed
        self.port = MapQueryPort(self.readiness,
            lambda key, q: self.query("occupancy", key, q),
            lambda key, q: self.query("tile", key, q),
            lambda key, q: self.query("cost", key, q))

    def start(self):
        if self.task is None and not self.closed:
            self.task = asyncio.create_task(self._run())

    def _retract(self):
        if self.query_lease is not None:
            self.query_lease.cancel()
        self.generation += 1
        self.restore_allowed = False
        self.published = self.previous = None
        self.cache.clear()
        self.cache_bytes = 0
        self.queries.clear()
        self.grants.clear()
        self.graph_request = None

    def _coverage_changed(self):
        if self.coverage_callback is not None:
            self.coverage_callback()
        head = self.recorder.coverage.head
        if head is None:
            return
        affected = any((source["capture"], source["storage"]) == (head.source, head.storage)
                       for source in self.dependencies)
        affected |= any(any((source["capture"], source["storage"]) == (head.source, head.storage)
                            for source in grant[0]) for grant in self.grants.values())
        if affected:
            self._retract()
            self.dirty = True
            self.refreshed = False

    def _permits(self, sources, prefixes, stamps):
        head = self.recorder.coverage.head
        try:
            for source in sources:
                storage = object_id(source["directory"])
                if storage != source["storage"]:
                    return False
                key = source["capture"], storage
                if head is not None and key == (head.source, head.storage):
                    prefix = next((p for p in prefixes if (p.source, p.storage) == key), None)
                    if prefix is None or not self.recorder.coverage.accepts(prefix):
                        return False
                elif stamps.get(key) != source_stamp(source["directory"]):
                    return False
            return True
        except OSError:
            return False

    def _current(self):
        return not self.closed and self._permits(self.dependencies, self.prefixes, self.stamps)

    def _revision_current(self, revision):
        if revision is None:
            return False
        grant = self.grants.get(revision.number)
        return (not self.closed and grant is not None and revision.selection == self.workspace.selection
                and all(self.recorder.coverage.accepts(prefix) for prefix in grant[1]))

    def _lease_current(self, lease):
        worker = lease.worker
        return (not self.closed and self.query_lease is lease and self.worker is worker
                and not worker.failed and not worker.retired and worker.process.exitcode is None
                and worker.source_incarnation == lease.binding['incarnation']
                and lease.generation == self.generation and time.monotonic() < lease.deadline
                and lease.revision in (self.published, self.previous)
                and lease.revision.selection == self.workspace.selection
                and lease.revision.source_facts == lease.binding['facts']
                and all(self.recorder.coverage.accepts(prefix) for prefix in lease.prefixes))

    def _release_source(self, key, revision):
        lease = self.query_lease
        if lease is None or lease.key != key or lease.revision is not revision or lease.state != 'ready':
            return False
        if (not self._lease_current(lease) or lease.sources.state != 'complete'
                or len(lease.sources.locks) != len(lease.sources.sources)
                or any(owner.fd is None or not owner.shared for owner in lease.sources.locks)):
            lease.cancel()
            return False
        lease.state = 'draining'
        return True

    def _graph_authority(self, purpose, revision):
        key = purpose, revision.number
        if self._release_source(key, revision):
            return True
        if self.graph_request is None:
            self.graph_request = key
            self.graph_deadline = time.monotonic() + 30
        return False

    def _refresh(self):
        if self.refresh_pending:
            return False
        if self.refreshed:
            return True
        head = self.recorder.coverage.head
        local = False
        try:
            local = head is not None and any((source.capture, object_id(source.directory)) ==
                                            (head.source, head.storage) for source in self.workspace.sources)
        except OSError:
            pass
        if local and self.recorder.coverage.state == "healthy":
            self.refresh_pending = True
            generation = self.generation
            workspace = self.workspace
            def received(value):
                self.refresh_pending = False
                if self.closed or generation != self.generation:
                    return
                if value.get("status") != "ok":
                    self.error = "source_barrier_failed"
                    return
                prefix = Prefix.read(value["certificate"])
                if self.recorder.coverage.accepts(prefix):
                    self.prefixes = (prefix,)
                    self.attempt = BuildAttempt(workspace, self.prefixes)
                    self._stamp_sources()
                    self.refreshed = True
            result = self.recorder.history_barrier(received)
            if type(result) is Error:
                self.refresh_pending = False
            return False
        self.prefixes = ()
        self.attempt = BuildAttempt(self.workspace, ())
        self._stamp_sources()
        self.refreshed = True
        return True

    def _stamp_sources(self):
        self.stamps = {}
        for source in self.workspace.sources:
            try:
                self.stamps[source.capture, object_id(source.directory)] = source_stamp(source.directory)
            except OSError:
                pass

    def _abandon(self, publication):
        if self.query_lease is not None and publication is not None:
            if publication not in self.deferred_abandon:
                if len(self.deferred_abandon) == self.deferred_abandon.maxlen:
                    raise ValueError('shared abandonment inventory full')
                self.deferred_abandon.append(publication)
            self.query_lease.cancel()
            return
        if publication is not None and not self.recorder.closed:
            self.recorder.submit(dict(kind="shared_abandon", directory=self.workspace.directory,
                                     attempt=publication["attempt"]), self._abandoned)

    def _abandoned(self, value):
        if value.get("status") == "ok":
            self.reconcile_needed = True

    def _reconcile(self):
        if self.query_lease is not None or self.reconcile_pending or not self.reconcile_needed:
            return
        self.reconcile_pending = True
        def received(value):
            self.reconcile_pending = False
            self.reconcile_needed = value.get("status") == "ok" and value.get("progress", False)
        result = self.recorder.submit(dict(kind="shared_reconcile", directory=self.workspace.directory), received)
        if type(result) is Error:
            self.reconcile_pending = False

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
        self.refreshed = False
        return Ok(None)

    def graph_catalog(self):
        if self.closed:
            return Error(Code.CLOSED)
        revision = self.published
        if not self._revision_current(revision):
            return Error(Code.NOT_READY)
        if not revision.nodes:
            return Error(Code.FULL)
        if not self._graph_authority('graph', revision):
            return Error(Code.NOT_READY)
        return Ok(dict(source=revision.graph_source, generation=self.generation, nodes=revision.nodes))

    def optimize(self, snapshot, pairs=()):
        from .graph import Snapshot
        if self.closed:
            return Error(Code.CLOSED)
        try:
            if type(snapshot) is not Snapshot or type(pairs) is not tuple:
                return Error(Code.INVALID)
            revision = self.published
            if (not self._revision_current(revision) or snapshot.source != revision.graph_source
                    or snapshot.generation != self.generation):
                return Error(Code.STALE)
            if not self._graph_authority('optimize', revision):
                return Error(Code.NOT_READY)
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
        if not self._revision_current(revision) or key not in revision.robots:
            if revision is not None:
                self.refreshed = False
                self.dirty = True
            return Error(Code.NOT_READY)
        return Ok(Readiness(False, Code.NOT_READY, revision.number, revision.frame,
                            2**32 - 1, available=True, historical=True))

    def planning_capture(self, key, policy, now_ns):
        from .navigation import planning_capture
        return planning_capture(self, key, policy, now_ns)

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
        if not self._revision_current(revision):
            self.refreshed = False
            self.dirty = True
            return Error(Code.NOT_READY)
        if key not in revision.robots or query.frame != revision.frame:
            return Error(Code.NOT_READY)
        cache_key = (kind, request)
        if cache_key in self.cache:
            value = self.cache[cache_key][0]
            if type(value) is Error or self._release_source(cache_key, revision):
                self.cache.move_to_end(cache_key)
                return value
        if cache_key not in self.queries:
            if len(self.queries) >= self.limits.pending_queries:
                return Error(Code.FULL)
            self.queries[cache_key] = self.generation, time.monotonic() + 30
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
        lease = self.query_lease
        if lease is not None:
            if not self._lease_current(lease):
                lease.cancel()
            if lease.child_pending and (time.monotonic() >= lease.deadline or lease.worker.failed
                    or lease.worker.process.exitcode is not None or self.worker is not lease.worker):
                lease.worker.retire()
                settled = await lease.worker.settle(time.monotonic() + .3)
                if not settled.settled:
                    self.error = 'unsettled_source_worker'
                    return
                self.job = None
                lease.child_pending = False
                lease.cancel()
            self._query_step(lease)
            return
        if self.commit_receipt is not None:
            value, generation, revision, prefixes = self.commit_receipt
            self.commit_receipt = None
            if generation != self.generation or self.candidate is not revision:
                self.reconcile_needed = True
                self.phase, self.dirty = "aborting", True
            else:
                if value is None:
                    self._commit_step(generation, revision, prefixes)
                else:
                    self._committed(value, generation, revision, prefixes)
            return
        while self.deferred_abandon:
            self._abandon(self.deferred_abandon.popleft())
        self._reconcile()
        if self.reconcile_pending or self.reconcile_needed:
            return
        if self.worker is not None and (self.worker.failed or self.worker.process.exitcode is not None):
            self.worker.retire()
            result = await self.worker.settle(now + .3)
            if not result.settled:
                self.error = "unsettled_worker"
                return
            self.worker = None
            self._abandon(self.selection_publication)
            self._abandon(self.candidate_publication)
            self.selection_publication = self.candidate_publication = None
            self.dependencies = ()
            self.refreshed = False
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
                                 entries=1, byte_limit=STATE_BYTES + 4, timeout=self.limits.slice_timeout,
                                 source_channel=True)
            self.worker.result = lambda raw, worker=self.worker: self._received(raw, worker)
        if self.job is not None or not self.worker.ready:
            return
        if self.phase == 'idle' and (not self.dirty or self.query_turn) and (self.queries or self.graph_request is not None):
            key = next(iter(self.queries)) if self.queries else self.graph_request
            deadline = self.queries[key][1] if key in self.queries else self.graph_deadline
            if key[0] in ('graph', 'optimize'):
                number = key[1]
            else:
                query = key[1].query if key[0] == 'cost' else key[1]
                number = query.revision
            revision = next((revision for revision in (self.published, self.previous)
                             if revision is not None and revision.number == number), None)
            grant = self.grants.get(number)
            if (revision is not None and revision.selection == self.workspace.selection
                    and grant is not None and grant[1] and now < deadline
                    and all(self.recorder.coverage.matches(prefix) for prefix in grant[1])
                    and any(item.source for item in self.recorder.coverage.pending.values())):
                return
            self.query_turn = False
            try:
                if revision is None or not self._revision_current(revision) or time.monotonic() >= deadline:
                    raise ValueError('query revision is unavailable')
                self.query_lease = QueryLease(self, revision, key, deadline)
            except (ValueError, TypeError, KeyError):
                self.queries.pop(key, None)
                if self.graph_request == key:
                    self.graph_request = None
                self.error = 'source_manifest_unavailable'
                self.dirty = True
                return
            self._query_step(self.query_lease)
            return
        if self.phase in ("committing", "staging", "budget") and (self.recorder.worker.failed
                or now - self.commit_started > 30):
            self.pending_page = None
            if self.phase == "committing":
                self.phase, self.error = "commit_timeout", "commit_outcome_unknown"
            else:
                self.candidate = None
                self.phase, self.error = "aborting", "durability_failed"
            self.failures += 1
        if self.phase in ("draining", "committed_timeout") and now - self.commit_started > 30:
            self.phase, self.error = "committed_timeout", "committed_timeout"
        if self.phase in ("building", "staging", "recovering", "validating", "select", "selecting",
                          "selection_pins", "publication_pins", "published") and now - self.build_started > self.limits.build_timeout:
            self.worker.retire()
            self.worker.process.terminate()
            self.error = "build_timeout"
            return
        if self.phase == "recover":
            if not self._refresh():
                return
            self.build_started = now
            self._reserve_scratch('recover_ready')
        elif self.phase == 'recover_ready':
            self._submit("recover", workspace=asdict(self.attempt.workspace), prefixes=tuple(p.value() for p in self.attempt.prefixes),
                         scratch_bytes=self.scratch_bytes)
        elif self.phase == "recovering":
            self._submit("recover_advance")
        elif self.phase == "idle" and self.dirty:
            if self.dependencies or self.selection_publication is not None:
                self.phase = "aborting"
                return
            if not self._refresh():
                return
            self.serial += 1
            self.dirty = self.workspace != self.attempt.workspace
            self.build_started = now
            self._reserve_scratch('validate_ready')
        elif self.phase == 'validate_ready':
            self.phase = 'validating'
            self._submit("validate", workspace=asdict(self.attempt.workspace),
                         prefixes=tuple(p.value() for p in self.attempt.prefixes),
                         scratch_bytes=self.scratch_bytes,
                         retained=tuple(r.number for r in (self.published, self.previous) if r is not None))
        elif self.phase in ("preparing", "recovered"):
            self._submit("discard")
        elif self.phase == "aborting":
            self._submit("abort")
        elif self.phase == "begin":
            if not self._current():
                self.phase, self.dirty, self.refreshed = "aborting", True, False
                return
            self.phase = "building"
            self._submit("begin", workspace=asdict(self.attempt.workspace), number=self.serial,
                         scratch_bytes=self.scratch_bytes, dependencies=self.dependencies,
                         prefixes=tuple(p.value() for p in self.prefixes))
        elif self.phase == "select":
            self._submit("select", workspace=asdict(self.attempt.workspace), prefixes=tuple(p.value() for p in self.attempt.prefixes))
        elif self.phase == "selecting":
            self._submit("select_advance")
        elif self.phase == "published":
            self._submit("published", number=self.candidate.number, publication=self.candidate_publication)
        elif self.phase in ("building", "validating"):
            self._submit("advance" if self.phase == "building" else "validate_advance")
            self.build_turns += 1

    def _query_step(self, lease):
        if lease.pending or self.job is not None or lease.state == 'ready':
            return
        if lease.state == 'barrier':
            cut = self.recorder.count
            lease.pending = True
            def received(value):
                lease.pending = False
                if self.query_lease is not lease:
                    return
                if (not self._lease_current(lease) or value.get('status') != 'ok'
                        or value.get('barrier') != cut):
                    lease.cancel()
                elif not value.get('progress'):
                    lease.state = 'acquiring'
            receipt = self.recorder.submit(dict(kind='shared_barrier', directory=self.workspace.directory,
                                               cut=cut), received)
            if type(receipt) is Error:
                lease.pending = False
                lease.cancel()
            return
        if lease.state in ('acquiring', 'draining'):
            lease.phase()
            if lease.sources.state == 'closed':
                if self.queries.get(lease.key) == (lease.generation, lease.deadline):
                    self.queries.pop(lease.key, None)
                if self.graph_request == lease.key and self.graph_deadline == lease.deadline:
                    self.graph_request = None
                self.query_lease = None
            return
        if lease.state == 'cancel_child':
            value = dict(kind='source_cancel')
            kind = 'source_cancel'
        else:
            kind = 'source_query'
            if lease.key[0] in ('graph', 'optimize'):
                value = dict(kind='source_check', number=lease.revision.number)
            else:
                operation, request = lease.key
                value = dict(kind='query', number=lease.revision.number, query_kind=operation,
                             request=asdict(request))
        result = lease.worker.submit_source(encode(value, STATE_BYTES, 32768), lease.binding)
        if type(result) is Ok:
            lease.child_pending = True
            self.job = kind, lease.generation, lease.key
        else:
            lease.cancel()

    def _source_received(self, result, kind, sender):
        lease = self.query_lease
        if lease is None:
            return
        if sender is not lease.worker or result.get('source_binding') != lease.binding_digest:
            lease.cancel()
            return
        if kind == 'source_cancel':
            if result.get('source_cancelled'):
                lease.child_pending = False
                lease.state = 'draining'
            else:
                lease.cancel()
            return
        terminal = result.get('source_proven') or result.get('status') != 'ok'
        if terminal:
            lease.child_pending = False
        if not self._lease_current(lease):
            lease.cancel()
            return
        if result.get('status') != 'ok':
            self.error = 'source_proof_failed'
            self.queries.pop(lease.key, None)
            lease.cancel()
            return
        if result.get('source_progress'):
            return
        if not result.get('source_proven'):
            lease.cancel()
            return
        if lease.key[0] in ('graph', 'optimize'):
            self.graph_request = None
        else:
            operation, request = lease.key
            raw = result['value']
            if operation == 'occupancy':
                answer = Occupancy(request, raw, request.revision)
            elif operation == 'cost':
                answer = Cost(request, raw, request.query.revision)
            else:
                answer = Tile(request, 'image/png', raw)
            self._cache(lease.key, Ok(answer), len(raw) + 1024)
            self.queries.pop(lease.key, None)
        lease.state = 'ready'

    def _submit(self, kind, *, cache_key=None, **value):
        result = self.worker.submit(encode(dict(kind=kind, **value), STATE_BYTES, 32768))
        if type(result) is Ok:
            self.job = (kind, self.generation, cache_key)

    def _received(self, raw, sender=None):
        if self.job is None:
            return
        kind, generation, cache_key = self.job
        self.job = None
        result = decode(raw, STATE_BYTES, 32768)
        if kind in ('source_query', 'source_cancel'):
            self._source_received(result, kind, sender)
            return
        self.work_phase = result.get("work_phase")
        if generation != self.generation:
            if self.phase not in ("committing", "staging", "budget"):
                self.phase, self.dirty = "idle", True
            return
        if result.get('source_progress'):
            return
        if kind not in ("recover", "recover_advance", "select", "select_advance", "discard", "abort"):
            current = self._current()
            if kind == "query":
                request = cache_key[1].query if cache_key[0] == "cost" else cache_key[1]
                revision = next((r for r in (self.published, self.previous)
                                 if r is not None and r.number == request.revision), None)
                current = self._revision_current(revision)
            if not current:
                self.refreshed = False
                self.dirty = True
                if cache_key is not None:
                    self.queries.pop(cache_key, None)
                elif self.phase not in ("committing", "staging", "budget"):
                    self.phase = "aborting"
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
                if kind == 'validate_advance':
                    self._retract()
                    self.dirty = True
                if result["status"] == "graph_rejected":
                    if result["reason"] == "graph_node_set_changed":
                        self.select(replace(self.workspace, graph_plan=b"",
                                            graph_reason="graph_node_set_changed"))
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
                            publication = result["value"].get("publication")
                            sources = () if publication is None else publication["dependencies"]
                            if not self._permits(sources, self.prefixes, self.stamps):
                                self.dirty = True
                                return
                            self._publish(revision, sources)
                        self.dirty = any((s.name, s.capture, s.watermark) != saved[:3]
                                         for s, saved in zip(self.workspace.sources, revision.sources))
                        if self.workspace.graph_plan:
                            evidence = decode(revision.graph, 512 * 1024, 32768) if revision.graph else None
                            self.dirty |= (evidence is None
                                or evidence["plan"] != hashlib.sha256(self.workspace.graph_plan).digest())
        elif kind == "abort":
            self._abandon(self.candidate_publication)
            self.candidate_publication = None
            self._abandon(self.selection_publication)
            self.selection_publication = None
            self.dependencies = ()
            self.phase = "idle"
        elif kind == "validate_advance" and result["value"] is not None:
            self.phase = "preparing"
        elif kind == "discard":
            if self.phase == "recovered":
                self.phase = "idle"
                return
            self.phase = "select"
        elif kind == "select":
            self.phase = "selecting"
        elif kind == "select_advance" and result["value"] is not None:
            sources = dependencies(result["value"])
            if sources != self.dependencies:
                self._abandon(self.selection_publication)
                self.selection_publication = None
            self.dependencies = sources
            self.phase = "selection_pins"
            if self.selection_publication is None:
                self._prepare(self._selected)
            else:
                self._selected("ok", self.selection_publication)
        elif kind == "published":
            revision, self.candidate = self.candidate, None
            self.phase = "idle"
            self.restore_allowed = True
            self._publish(revision, self.dependencies)
            self.candidate_publication = None
            self.reconcile_needed = True
        elif kind == "advance" and result["value"] is not None:
            if "members" in result["value"]:
                members = result["value"]["members"]
                page = (self.serial, hashlib.sha256(encode(members, PAGE_BYTES)).digest())
                self.pending_page = page
                self.phase = "staging"
                self.commit_started = time.monotonic()
                self._stage_step(generation, page, members)
                return
            revision = SharedRevision(**result["value"]["revision"])
            self.candidate = revision
            self.phase = "publication_pins"
            self._prepare(self._prepared)

    def _prepare(self, complete):
        generation = self.generation
        self.preparation = Preparation(self.recorder, self.workspace.directory, self.dependencies, self.prefixes,
            lambda: generation == self.generation and self._current(), complete)
        self.preparation.start()

    def _selected(self, status, publication):
        self.preparation = None
        if status != "ok" or not self._current():
            self._abandon(publication)
            self.phase, self.dirty, self.refreshed = "aborting", True, False
            return
        self.selection_publication = publication
        self._reserve_scratch('begin')

    def _reserve_scratch(self, next_phase):
        self.scratch_next = next_phase
        self.phase = "budget"
        self.commit_started = time.monotonic()
        self._scratch_step()

    def _scratch_step(self):
        generation = self.generation
        receipt = self.recorder.submit(dict(kind="shared_budget", directory=self.workspace.directory,
            scratch_bytes=self.limits.scratch_bytes),
            lambda value, serial=self.serial: self._budget(value, generation, serial))
        if type(receipt) is Error:
            self.phase, self.error = "aborting", receipt.code.value
            self.failures += 1

    def _prepared(self, status, publication):
        self.preparation = None
        if status != "ok" or not self._current() or self.candidate is None:
            self._abandon(publication)
            self.phase, self.dirty, self.refreshed = "aborting", True, False
            return
        self.candidate_publication = publication
        self.phase = "committing"
        self.commit_started = time.monotonic()
        generation, revision = self.generation, self.candidate
        self._commit_step(generation, revision, self.prefixes)

    def _commit_step(self, generation, revision, prefixes):
        if time.monotonic() - self.commit_started > 30:
            self.reconcile_needed |= self.phase in ("draining", "committed_timeout")
            self.phase, self.error = "aborting", "commit_deadline"
            self.failures += 1
            return
        if (not self.recorder.worker.failed and prefixes
                and all(self.recorder.coverage.matches(prefix) for prefix in prefixes)
                and any(item.source for item in self.recorder.coverage.pending.values())):
            self.commit_receipt = (None, generation, revision, prefixes)
            return
        receipt = self.recorder.submit(dict(kind="shared_revision", directory=self.workspace.directory,
            revision=asdict(revision), publication=self.candidate_publication,
            workspace=asdict(self.attempt.workspace), deadline=self.commit_started + 30,
            prefixes=tuple(prefix.value() for prefix in prefixes)),
            lambda value: self._committed(value, generation, revision, prefixes), limit=STATE_BYTES)
        if type(receipt) is Error:
            if self.phase in ("draining", "committed_timeout"):
                self.phase, self.error = "committed_timeout", "committed_unacknowledged"
                self.reconcile_needed = True
            else:
                self.phase, self.error = "aborting", receipt.code.value
            self.failures += 1

    def _budget(self, value, generation, serial):
        if self.closed or self.phase != "budget" or serial != self.serial:
            return
        if generation != self.generation or not self._current():
            self.phase, self.dirty = "idle", True
        elif value.get('progress'):
            self._scratch_step()
        elif value["status"] != "ok":
            self.phase, self.error = "idle", value["status"]
            self.failures += 1
        else:
            self.scratch_bytes = value["scratch_bytes"]
            self.phase = self.scratch_next

    def _stage_step(self, generation, page, members):
        receipt = self.recorder.submit(dict(kind="shared_membership",
            directory=self.workspace.directory, members=members),
            lambda value: self._staged(value, generation, page, members), limit=PAGE_BYTES + 512)
        if type(receipt) is Error:
            self.pending_page = None
            self.phase, self.error = "aborting", receipt.code.value
            self.failures += 1

    def _staged(self, value, generation, page, members):
        if (self.closed or generation != self.generation
                or self.phase != "staging" or self.pending_page != page):
            return
        if not self._current():
            self.pending_page = None
            self.phase, self.dirty = "idle", True
            return
        if self.recorder.worker.failed or time.monotonic() - self.commit_started > 30:
            self.pending_page = None
            self.phase, self.error = "aborting", "durability_failed"
            self.failures += 1
            return
        if value.get("status") == "ok" and value.get("progress"):
            self._stage_step(generation, page, members)
            return
        self.pending_page = None
        if value["status"] != "ok" or value.get("digest") != page[1]:
            self.phase, self.error = "aborting", "full" if value["status"] == "full" else "durability_failed"
            self.failures += 1
        else:
            self.phase = "building"

    def _committed(self, value, generation, revision, prefixes=None):
        committed = (value.get("committed") is True and value.get("digest") == getattr(revision, "digest", None)
                     and value.get("prefixes") == tuple(prefix.value() for prefix in (prefixes or ())))
        if (self.closed or generation != self.generation
                or self.phase not in ("committing", "draining", "commit_timeout", "committed_timeout")
                or self.candidate is not revision or revision is None):
            if committed:
                self.reconcile_needed = True
            return
        expired = (time.monotonic() - self.commit_started > 30
                   or self.phase in ("commit_timeout", "committed_timeout"))
        if (not expired and not self.recorder.worker.failed
                and prefixes and all(self.recorder.coverage.matches(prefix) for prefix in prefixes)
                and any(item.source for item in self.recorder.coverage.pending.values())):
            self.commit_receipt = (dict(value), generation, revision, prefixes)
            if committed:
                self.phase = "draining"
            return
        current = self._current() and (prefixes is None or prefixes == self.prefixes)
        if committed:
            self.phase = "committed_timeout" if expired else "draining"
            if expired:
                self.error = "committed_timeout"
            if expired or not current:
                self.phase, self.dirty = "aborting", True
                self.error = "committed_timeout" if expired else "committed_stale"
                self.reconcile_needed = True
                return
            if value.get("progress"):
                self._commit_step(generation, revision, self.prefixes if prefixes is None else prefixes)
                return
        elif self.phase in ("draining", "committed_timeout"):
            self.phase, self.error = "committed_timeout", "committed_unacknowledged"
            self.reconcile_needed = True
            return
        elif expired or self.recorder.worker.failed:
            self.phase, self.error = "commit_timeout", "commit_outcome_unknown"
            return
        elif not current:
            self.phase, self.dirty = "aborting", True
            return
        if value.get("status") == "ok" and value.get("progress"):
            self._commit_step(generation, revision, self.prefixes if prefixes is None else prefixes)
            return
        if value["status"] != "ok" or value.get("digest") != revision.digest:
            self.error = "full" if value["status"] == "full" else "durability_failed"
            self.failures += 1
            self.phase = "aborting"
            return
        self.phase = "published"

    def _publish(self, revision, sources=()):
        if not self._permits(sources, self.prefixes, self.stamps):
            return
        self.grants[revision.number] = (sources, self.prefixes, dict(self.stamps))
        self.previous, self.published = self.published, revision
        self.query_turn = True
        if self.graph_request is not None and self.graph_request[1] != revision.number:
            self.graph_request = None
        self.publications += 1
        self.error = None
        retained = {r.number for r in (self.published, self.previous) if r is not None}
        self.grants = {number: grant for number, grant in self.grants.items() if number in retained}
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
        self.commit_receipt = None
        if self.query_lease is not None:
            self.query_lease.cancel()
        if self.recorder.coverage_changed == self._coverage_changed:
            self.recorder.coverage_changed = self.coverage_callback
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
            result = CloseResult(True)
        else:
            result = await self.worker.settle(time.monotonic() + 1)
        if result.settled:
            if self.query_lease is not None:
                lease = self.query_lease
                lease.child_pending = False
                lease.cancel()
                while lease.sources.state != 'closed':
                    lease.phase()
                    await asyncio.sleep(0)
                self.query_lease = None
            while self.deferred_abandon:
                self._abandon(self.deferred_abandon.popleft())
            self._abandon(self.selection_publication)
            self._abandon(self.candidate_publication)
            self.selection_publication = self.candidate_publication = None
        return result
