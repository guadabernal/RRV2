from dataclasses import asdict, astuple, replace
import hashlib
import math
from pathlib import Path
import sqlite3
import struct
import zlib

import numpy as np

from rrv2.storage.codec import decode, encode
from rrv2.storage.shared import read_membership_evidence
from rrv2.storage.shared_evidence import (EvidenceStream, RawContribution, HistoricalContribution,
                                          UnavailableRawContribution, UnavailableHistoricalContribution,
                                          Complete, SourceReadOperation, source_step)
from .shared_values import MAX_PAGES, PAGE_BYTES, PAGE_ROWS, SharedRevision, read_plan, validate_membership
from .graph import (GRAPH_BYTES, Constraint, GTSAM, GraphRejected, Node, solve, wrap)
from .submaps import Submaps
from .values import Observation, enrich, merge_projections, projection_evidence


def projection_hash(observation, geometry):
    return hashlib.sha256(encode((observation.pose, observation.frame,
                                 observation.gap, geometry))).digest()


class FusionRecords:
    def __init__(self, directory, capacity, *, current=False):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.scratch = directory / ".shared-build.sqlite"
        self.scratch.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.scratch)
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
                member BLOB NOT NULL, rays BLOB, node TEXT, in_graph INTEGER NOT NULL);
            CREATE INDEX canonical ON records(segment,acquired,kind,stream,sequence,key);
            CREATE INDEX node_records ON records(node,key);
        """)
        if current:
            self.db.execute('CREATE TABLE current_evidence (key BLOB PRIMARY KEY, digest BLOB, '
                            'conflict INTEGER NOT NULL, different INTEGER NOT NULL, unavailable INTEGER NOT NULL)')
        self.count = 0

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
            self.scratch.unlink(missing_ok=True)

    def raw(self, value, conflicts, in_graph, budget):
        budget.take(4, 'physical record lookup, merge and scratch writes')
        observation = Observation.read(value["observation"])
        key, geometry = observation.id.key, value["geometry"]
        projections, projection_conflict = (), False
        for candidate in value.get("projections", (projection_evidence(observation, geometry),)):
            projections, contradiction = merge_projections(projections, candidate)
            projection_conflict |= contradiction
        if (type(geometry) is not tuple or len(geometry) > 3
                or any(type(sensor.get("rows")) is not int or not 1 <= sensor["rows"] <= 8
                       for sensor in geometry)):
            raise ValueError("unbounded source geometry")
        projection = projection_hash(observation, geometry)
        digest = observation.content_hash
        geometry_hash = hashlib.sha256(encode(geometry)).digest()
        old = self.db.execute("SELECT digest,projection,member,value FROM records WHERE key=?", (key,)).fetchone()
        if old is not None:
            member = list(decode(old[2]))
            retained = decode(old[3])
            prior = Observation.read(retained[0])
            try:
                merged = enrich(prior, observation)
            except ValueError:
                member[1] = "conflict"
            else:
                projections = retained[2]
                for candidate in value.get('projections', (projection_evidence(observation, geometry),)):
                    projections, contradiction = merge_projections(projections, candidate)
                    if contradiction and member[1] != 'conflict':
                        member[1] = 'projection_conflict'
                chosen_geometry = geometry if prior.pose is None and merged.pose is not None else retained[1]
                digest = merged.content_hash
                member[0], member[2], member[5] = digest, merged.segment, hashlib.sha256(encode(chosen_geometry)).digest()
                self.db.execute('UPDATE records SET value=?,digest=?,projection=?,segment=?,acquired=? WHERE key=?',
                    (encode((merged.value(), chosen_geometry, projections)), digest,
                     projection_hash(merged, chosen_geometry), merged.segment,
                     (merged.acquired_us if merged.acquired_us is not None else merged.id.sequence).to_bytes(8, 'big'), key))
            if projection_conflict and member[1] != "conflict":
                member[1] = "projection_conflict"
            if conflicts:
                member[1] = 'conflict'
            if member[1] in ("conflict", "projection_conflict"):
                retained = (member[0], member[2], member[5])
                candidate = (digest, observation.segment, geometry_hash)
                member[0], member[2], member[5] = min(retained, candidate)
            self.db.execute("UPDATE records SET member=?,in_graph=max(in_graph,?) WHERE key=?",
                            (encode(tuple(member)), in_graph, key))
        else:
            member = (digest, "conflict" if conflicts else "projection_conflict" if projection_conflict else "unprojected",
                      observation.segment, 0, None, geometry_hash)
            self.db.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,NULL,NULL,?)",
                (key, encode((observation.value(), geometry, value.get("projections", (projection_evidence(observation, geometry),)))), digest, projection, observation.segment,
                 (observation.acquired_us if observation.acquired_us is not None else
                  observation.id.sequence).to_bytes(8, "big"), int(observation.kind != "state"),
                 observation.id.stream, observation.id.sequence.to_bytes(8, "big"), encode(member), in_graph))
            self.count += 1

    def historical(self, row, budget):
        budget.take(4, 'historical physical join, reduction and scratch update')
        incoming = Observation.read(row['observation'])
        old = self.db.execute('SELECT value,member FROM records WHERE key=?',
                              (incoming.id.key,)).fetchone()
        if old is None:
            raise ValueError('historical row is outside raw contribution prefix')
        value, member = decode(old[0]), list(decode(old[1]))
        previous, geometry, projections = Observation.read(value[0]), value[1], value[2]
        if previous.content_hash != row['physical']:
            if member[1] == 'conflict':
                return
            raise ValueError('shared historical physical identity')
        raw_pose, historical = value[3] if len(value) == 4 else (previous.pose is not None, ())
        candidate = projection_evidence(incoming, row['geometry'])
        historical, contradiction = merge_projections(historical, candidate)
        historical = tuple(sorted(historical, key=encode))
        for retained in historical:
            if (retained[1:4] != candidate[1:4]
                    or retained[4] and candidate[4] and retained[4] != candidate[4]):
                contradiction = True
        projections, same_id_conflict = merge_projections(projections, candidate)
        projections = tuple(sorted(projections, key=encode))
        if (contradiction or same_id_conflict) and member[1] != 'conflict':
            member[1] = 'projection_conflict'
        if not raw_pose:
            chosen = min(historical, key=encode)
            previous = replace(previous, projection=chosen[0], pose=chosen[1],
                               frame=chosen[2], gap=chosen[3])
            geometry = chosen[4] or next((item[4] for item in historical if item[4]), ())
        member[0], member[2], member[5] = (previous.content_hash, previous.segment,
                                          hashlib.sha256(encode(geometry)).digest())
        self.db.execute('UPDATE records SET value=?,digest=?,projection=?,segment=?,member=? WHERE key=?',
            (encode((previous.value(), geometry, projections, (raw_pose, historical))),
             previous.content_hash, projection_hash(previous, geometry), previous.segment,
             encode(tuple(member)), previous.id.key))

    def unavailable(self, key, budget):
        budget.take(2, 'unavailable raw evidence marker')
        self.db.execute('INSERT INTO current_evidence VALUES (?,NULL,0,0,1) '
                        'ON CONFLICT(key) DO UPDATE SET unavailable=1', (key,))

    def current(self, key, digest, conflicts, later, budget):
        budget.take(6, 'current and contribution lookups, comparisons and scratch updates')
        prior = self.db.execute('SELECT member FROM records WHERE key=?', (key,)).fetchone()
        if prior is not None:
            member = list(decode(prior[0]))
            if conflicts or later and member[0] != digest:
                member[1] = 'conflict'
                self.db.execute('UPDATE records SET member=? WHERE key=?', (encode(tuple(member)), key))
        previous = self.db.execute('SELECT digest,conflict,different,unavailable FROM current_evidence '
                                   'WHERE key=?', (key,)).fetchone()
        different = unavailable = 0
        if previous is not None:
            old, conflict, different, unavailable = previous
            conflicts = conflicts or conflict
            different = different or old is not None and old != digest
            digest = digest if old is None else min(old, digest)
        self.db.execute('INSERT INTO current_evidence VALUES (?,?,?,?,?) ON CONFLICT(key) DO UPDATE '
                        'SET digest=excluded.digest,conflict=excluded.conflict,different=excluded.different',
                        (key, digest, int(bool(conflicts)), int(bool(different)), unavailable))


class Eligibility(SourceReadOperation):
    def __init__(self, workspace, revision, *, dependencies=(), prefixes=(), limits=None, scratch_bytes=None):
        from .shared_values import Limits
        limits = Limits() if limits is None else limits
        self.workspace, self.revision = workspace, revision
        selected = replace(workspace, sources=tuple(replace(source, watermark=saved[2])
            for source, saved in zip(workspace.sources, revision.sources)))
        self._source_init(selected, dependencies, prefixes, revision)
        capacity = limits.scratch_bytes if scratch_bytes is None else min(limits.scratch_bytes, scratch_bytes)
        self.records = FusionRecords(workspace.directory, capacity, current=True)
        self.evidence = EvidenceStream(selected, dependencies, prefixes, self.authority)
        self.pages = read_membership_evidence(workspace.directory, revision)
        self.members = iter(())
        self.result = None
        self.unavailable = False
        self.historical_unavailable = False
        self.phase = 'evidence'
        self.index = self.cursor = 0

    @property
    def readers(self):
        return self.evidence.readers

    def _source_finished(self, result):
        return result is not None

    def close(self):
        self.pages.close()
        self.members = iter(())
        self.evidence.close()
        return self._source_close(self.records.close if self.records.db is not None else None)

    @source_step
    def advance(self):
        if self.phase == 'evidence':
            while True:
                step = self.evidence.advance(self.source_budget)
                if isinstance(step, RawContribution):
                    self.records.raw(step.value, step.conflicts, 0, self.source_budget)
                    if self.evidence.readers[self.evidence.index].prefix is None and self.source_budget.remaining >= 13:
                        continue
                elif isinstance(step, HistoricalContribution):
                    self.records.historical(step.row, self.source_budget)
                elif isinstance(step, UnavailableRawContribution):
                    self.unavailable = True
                    self.records.unavailable(step.key, self.source_budget)
                elif isinstance(step, UnavailableHistoricalContribution):
                    self.unavailable = self.historical_unavailable = True
                    self.evidence.close()
                    self.phase = 'facts'
                elif isinstance(step, Complete):
                    self.phase = 'facts'
                self.source_budget.take(1, 'scratch contribution commit')
                self.records.db.commit()
                return None
        if self.phase == 'facts':
            self.source_budget.take(len(self.readers), 'saved source fact comparisons')
            for reader, saved in zip(self.readers, self.revision.source_facts):
                fact = astuple(reader.source_fact())
                if not (fact == saved if reader.prefix is None else
                        fact[:7] == saved[:7] and fact[7] >= saved[7]):
                    raise ValueError('eligibility source changed since build')
            self.phase = 'conflicts'
            return None
        if self.phase == 'conflicts':
            if self.index == len(self.readers):
                self.phase = 'members'
                return None
            reader = self.readers[self.index]
            reader.budget = self.source_budget
            through = min(reader.watermark, self.workspace.sources[self.index].watermark)
            with reader.content() as history:
                self.source_budget.take(3, 'current conflict row range')
                rows = history.db.execute(
                    "SELECT e.ordinal,e.key,e.digest,coalesce(f.count,0) FROM events e "
                    "LEFT JOIN conflicts f ON f.key=e.key WHERE e.kind='observation' "
                    "AND e.ordinal>? AND e.ordinal<=? ORDER BY e.ordinal LIMIT 3",
                    (self.cursor, through)).fetchall()
            for ordinal, key, digest, conflicts in rows:
                self.records.current(key, digest, conflicts, ordinal > reader.source.watermark, self.source_budget)
                self.cursor = ordinal
            if not rows:
                self.index += 1
                self.cursor = 0
            self.source_budget.take(1, 'scratch conflict commit')
            self.records.db.commit()
            return None
        for _ in range(8):
            member = next(self.members, None)
            if member is None:
                page = next(self.pages, ())
                if page is None:
                    self.unavailable = True
                elif page:
                    self.members = iter(page)
                else:
                    if self.unavailable:
                        raise ValueError('source evidence unavailable')
                    return True
                continue
            evidence = self.records.db.execute('SELECT conflict,different,unavailable FROM current_evidence '
                                               'WHERE key=?', (member[0],)).fetchone()
            if evidence is not None:
                if evidence[0]:
                    if member[2] != 'conflict':
                        return False
                    continue
                if evidence[1] and evidence[2] and member[2] not in ('conflict', 'projection_conflict'):
                    return False
            row = self.records.db.execute('SELECT member FROM records WHERE key=?', (member[0],)).fetchone()
            if row is None:
                if self.historical_unavailable or evidence is not None and evidence[2]:
                    continue
                return False
            current = decode(row[0])
            if current[1] in ('conflict', 'projection_conflict'):
                if current[1] != member[2]:
                    return False
            elif self.historical_unavailable or evidence is not None and evidence[2]:
                continue
            elif current[0] != member[1] or current[2] != member[3] or current[5] != member[6]:
                return False
        return None


class Build(SourceReadOperation):
    def __init__(self, workspace, number, limits, *, scratch_bytes=None, dependencies=(), prefixes=()):
        self.workspace, self.number, self.limits = workspace, number, limits
        self.dependencies, self.prefixes = dependencies, prefixes
        self._source_init(workspace, dependencies, prefixes)
        capacity = limits.scratch_bytes if scratch_bytes is None else min(limits.scratch_bytes, scratch_bytes)
        self.records = FusionRecords(workspace.directory, capacity)
        self.db, self.scratch = self.records.db, self.records.scratch
        self.evidence = EvidenceStream(workspace, dependencies, prefixes, self.authority)
        self.source_index = self.count = 0
        self.maps = self.segment = None
        self.phase = "sources"
        self.replay_cursor = None
        self.project_cursor = self.member_cursor = b""
        self.pages, self.diagnostics, self.sources, self.source_facts = [], [], [], []
        if workspace.graph_reason is not None:
            self.diagnostics.append(("graph_unresolved", workspace.graph_reason))
        shape = (workspace.height, workspace.width)
        self.odds = np.zeros(shape, dtype=np.float64)
        self.free = np.zeros(shape, dtype=bool)
        self.hit = np.zeros(shape, dtype=bool)
        self.alignments = {(a.robot, a.source_frame): a for a in workspace.alignments}
        self.graph_request, self.pairs, self.graph_prefix = (
            read_plan(workspace.graph_plan) if workspace.graph_plan else (None, (), ()))
        self.prefix = {source[0]: source for source in self.graph_prefix}
        self.graph_support = {node.key: [None, hashlib.sha256()]
                              for node in self.graph_request.nodes} if self.graph_request else {}
        if self.graph_prefix and (len(self.graph_prefix) != len(workspace.sources)
                or any(source.name not in self.prefix or self.prefix[source.name][1] != source.capture
                       or self.prefix[source.name][2] > source.watermark for source in workspace.sources)):
            self.close()
            raise GraphRejected("stale_graph_prefix")
        self.catalog = {}
        self.catalog_complete = True
        self.catalog_failure = ("graph_catalog_limit", "256")
        self.nodes = ()
        self.graph_evidence = b""
        self.solved = None
        self.catalog_cursor = b""
        self.pair_index = 0

    def close(self):
        self.evidence.close()
        self.db = None
        return self._source_close(self.records.close if self.records.db is not None else None)

    def _source_finished(self, result):
        return result is not None and type(result) is not tuple

    @source_step
    def advance(self):
        try:
            evidence_turn = self.phase == 'sources'
            result = self._advance()
            if evidence_turn:
                self.source_budget.take(1, 'scratch contribution commit')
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
            self.phase = "catalog"
        if self.phase == "catalog":
            rows = self.db.execute("SELECT key,member,node,in_graph FROM records WHERE key>? "
                "ORDER BY key LIMIT 128", (self.catalog_cursor,)).fetchall()
            for key, member, node, in_graph in rows:
                if node in self.graph_support and (in_graph or not self.graph_prefix):
                    self.graph_support[node][1].update(encode((key, decode(member))))
                if node is not None and self.catalog_complete:
                    raw = encode((key, decode(member)))
                    self.catalog[node][1].update(raw)
                self.catalog_cursor = key
            if rows:
                return None
            if self.catalog_complete:
                self.nodes = tuple(astuple(replace(node, revision=digest.digest()))
                    for _, (node, digest) in sorted(self.catalog.items()))
            else:
                self.diagnostics.append(self.catalog_failure)
            if self.graph_request is not None:
                if any(node is None for node, _ in self.graph_support.values()):
                    raise GraphRejected("stale_graph_nodes")
                supported = tuple(astuple(replace(node, revision=original.digest()))
                                  for _, (node, original) in sorted(self.graph_support.items()))
                source = hashlib.sha256(encode((self.workspace.selection,
                    self.graph_prefix or tuple(self.sources), supported))).digest()
                if self.graph_request.source != source or tuple(astuple(n) for n in self.graph_request.nodes) != supported:
                    raise GraphRejected("stale_graph_nodes")
                if not self.catalog_complete or {n.key for n in self.graph_request.nodes} != {n[0] for n in self.nodes}:
                    raise GraphRejected("graph_node_set_changed")
                self.phase = "register"
            else:
                self.phase = "project"
        if self.phase == "register":
            if self.pair_index < len(self.pairs):
                self._register(self.pairs[self.pair_index])
                self.pair_index += 1
                return None
            self.phase = "solve"
            return None
        if self.phase == "solve":
            result = solve(self.graph_request, GTSAM())
            if result.status != "ok":
                raise GraphRejected(result.status)
            self.graph_evidence = encode(dict(snapshot=asdict(self.graph_request), result=asdict(result),
                                         plan=hashlib.sha256(self.workspace.graph_plan).digest(),
                                         source_prefix=self.graph_prefix),
                                         GRAPH_BYTES, 32768)
            self.solved = {key: value for key, frame, value in result.poses if frame == self.workspace.frame}
            if len(self.solved) < len(self.nodes):
                self.diagnostics.append(("relative_components", str(len(self.nodes) - len(self.solved))))
            self.phase = "project"
            return None
        if self.phase == "project":
            rows = self.db.execute("SELECT key,rays,node,value FROM records WHERE key>? "
                "ORDER BY key LIMIT 16", (self.project_cursor,)).fetchall()
            for key, raw, node, value in rows:
                if raw is not None:
                    if self.solved is not None:
                        alignment = self.solved.get(node)
                    else:
                        observation = Observation.read(decode(value)[0])
                        alignment = self.alignments[observation.id.robot, observation.frame].pose
                    if alignment is not None:
                        array = np.frombuffer(raw, dtype="<f8").reshape(-1, 5).copy()
                        tx, ty, theta = alignment
                        c, s = math.cos(theta), math.sin(theta)
                        for x, y in ((0, 1), (2, 3)):
                            xx, yy = array[:, x].copy(), array[:, y].copy()
                            array[:, x], array[:, y] = c * xx - s * yy + tx, s * xx + c * yy + ty
                        self._project(array)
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
            tuple(self.diagnostics), nodes=self.nodes, graph=self.graph_evidence,
            source_facts=tuple(self.source_facts))

    def _page(self):
        step = self.evidence.advance(self.source_budget)
        if isinstance(step, Complete):
            self.source_index = len(self.workspace.sources)
            self.sources = self.evidence.sources
            self.source_facts = [astuple(fact) for fact in self.evidence.facts]
            self.diagnostics.extend(('capture_incomplete', source[0])
                for source in self.sources if source[3] != 'complete')
            self.phase = 'replay'
            return
        if isinstance(step, RawContribution):
            if len(encode(step.value)) > self.limits.source_bytes:
                raise OverflowError('source page full')
            in_graph = int(bool(self.graph_prefix) and step.ordinal <= self.prefix[step.source.name][2])
            self.records.raw(step.value, step.conflicts, in_graph, self.source_budget)
            self.count = self.records.count
        elif isinstance(step, HistoricalContribution):
            if len(encode(step.row)) > self.limits.source_bytes:
                raise OverflowError('source page full')
            self.records.historical(step.row, self.source_budget)
        elif isinstance(step, (UnavailableRawContribution, UnavailableHistoricalContribution)):
            raise step.error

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
        node_key = None
        if outcome == "integrated":
            observation = Observation.read(decode(value)[0])
            alignment = self.alignments[observation.id.robot, observation.frame]
            array = np.asarray(rays, dtype="<f8")
            if array.nbytes > self.limits.ray_bytes:
                raise OverflowError("ray page full")
            for x, y in ((0, 1), (2, 3)):
                array[:, x] += origin[0]
                array[:, y] += origin[1]
            raw = array.tobytes()
            node_key = hashlib.sha256(encode((segment, ordinal, origin))).hexdigest()
            node = None
            initial = (*alignment.pose[:2], wrap(alignment.pose[2]))
            if max(abs(initial[0]), abs(initial[1])) <= 1e6:
                node = Node(node_key, bytes(32), initial, observation.id.robot, observation.frame)
            else:
                self.catalog_complete = False
                self.catalog.clear()
                self.catalog_failure = ("graph_catalog_unavailable", "pose_extent")
            if node is not None and node_key in self.graph_support:
                self.graph_support[node_key][0] = node
            if self.catalog_complete and node_key not in self.catalog:
                if len(self.catalog) == 256:
                    self.catalog_complete = False
                    self.catalog.clear()
                else:
                    self.catalog[node_key] = (node, hashlib.sha256())
        self.db.execute("UPDATE records SET member=?,rays=?,node=? WHERE key=?",
                        (encode(tuple(member)), raw, node_key, key))

    def _register(self, pair):
        from .registration import register
        points = []
        free = []
        for key in (pair.a, pair.b):
            rows = self.db.execute("SELECT rays FROM records WHERE node=? AND rays IS NOT NULL "
                                   + ("AND in_graph=1 " if self.graph_prefix else "")
                                   + "ORDER BY key LIMIT 256", (key,))
            arrays = []
            for (raw,) in rows:
                rays = np.frombuffer(raw, dtype="<f8").reshape(-1, 5)
                selected = rays[np.linspace(0, len(rays) - 1, min(16, len(rays)), dtype=int)]
                arrays.append(selected[:, 2:4])
                if key == pair.a and len(free) < 256:
                    free.append((selected[0, :2] + selected[0, 2:4]) / 2)
            if not arrays:
                raise GraphRejected("missing_registration_points")
            points.append(np.concatenate(arrays))
        result = register(*points, pair.initial, pair.policy, free=free)
        if result.status != "accepted":
            raise GraphRejected(result.reason)
        nodes = {n.key: n for n in self.graph_request.nodes}
        edge = Constraint(pair.key, pair.a, pair.b, nodes[pair.a].revision, nodes[pair.b].revision,
                          result.transform, result.covariance, pair.policy.uncertainty,
                          support=result.support, ambiguity=result.ambiguity)
        self.graph_request = replace(self.graph_request,
                                     constraints=self.graph_request.constraints + (edge,))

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
