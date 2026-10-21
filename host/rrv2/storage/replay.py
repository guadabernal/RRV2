"""Offline reconstruction. No live control or estimation owner is reachable."""
import zlib

from rrv2.mapping.historical import Historical
from rrv2.mapping.submaps import Submaps
from rrv2.mapping.values import Observation
from rrv2.protocol.replay import decode as decode_replay
from rrv2.protocol.types import Identity
from .interchange import import_jsonl, ImportFailure
from .store import HistoryReader
from .coverage import Prefix
from .evidence import raw_evidence


class ReplayJob:
    def __init__(self, directory, robot, *, canonical=True, use_checkpoint=True, prefix=None):
        self.prefix = Prefix.read(prefix) if type(prefix) is dict else prefix
        if self.prefix is not None and type(self.prefix) is not Prefix:
            raise ValueError('invalid historical source certificate')
        self.history = HistoryReader(directory, prefix=None if self.prefix is None else self.prefix.value())
        try:
            watermark, state = self.history.checkpoint(robot) if use_checkpoint and not canonical else (0, None)
            self.reconstruction = Historical(Submaps.restore(state) if state is not None else None)
            self.robot = robot
            self.coverage = None
            self.proof = None
            self.steps = None
            self.finishing = False
            order = 'e.segment,e.acquired,e.stream,e.sequence,e.ordinal' if canonical else 'e.ordinal'
            self.rows = self.history.db.execute(
                'SELECT e.ordinal,e.key,e.digest,e.segment,e.acquired,e.stream,e.sequence,'
                'EXISTS(SELECT 1 FROM conflicts WHERE key=e.key),c.hash,c.path,c.bytes '
                'FROM events e JOIN chunks c ON c.hash=e.chunk '
                "WHERE e.kind='observation' AND e.ordinal>? AND e.ordinal<=? ORDER BY " + order,
                (watermark, self.history.source_watermark))
            self.gaps = self.history.db.execute(
                'SELECT e.ordinal,c.hash,c.path,c.bytes FROM events e JOIN chunks c ON c.hash=e.chunk '
                "WHERE e.kind='retention_gap' AND e.ordinal>? AND e.ordinal<=? ORDER BY e.ordinal",
                (watermark, self.history.source_watermark))
            self.gap_phase = True
            self.done = False
        except Exception:
            self.history.close()
            raise

    def _begin_coverage(self):
        self.coverage = []
        for saved in self.reconstruction.gaps:
            gap = decode_replay(saved[0], Identity(**saved[1]))
            self.coverage.append([saved, gap, gap.first if gap.first_us is not None else None])
        if any(row[2] is not None for row in self.coverage):
            self.proof = self.history.db.execute(
                'SELECT e.ordinal,e.key,e.digest,e.segment,e.acquired,e.stream,e.sequence,'
                'EXISTS(SELECT 1 FROM conflicts WHERE key=e.key),c.hash,c.path,c.bytes '
                'FROM events e JOIN chunks c ON c.hash=e.chunk '
                "WHERE e.kind='observation' AND e.ordinal<=? ORDER BY e.sequence,e.ordinal",
                (self.history.source_watermark,))

    def _observation(self, row):
        ordinal, key, digest, segment, acquired, stream, sequence, conflict, *chunk = row
        value = self.history._read(*chunk)
        observation = Observation.read(value['observation'])
        if (value['kind'] != 'observation' or conflict or observation.id.key != key
                or observation.content_hash != digest or observation.source_segment != segment
                or (observation.acquired_us if observation.acquired_us is not None else
                    observation.id.sequence).to_bytes(8, 'big') != acquired
                or ('0' if observation.kind == 'state' else '1') + observation.id.stream != stream
                or observation.id.sequence.to_bytes(8, 'big') != sequence):
            raise ValueError('historical coverage index identity')
        if observation.id.boot is None:
            return observation, value
        kind = {'state': 2, 'imu': 7, 'tof': 3}[observation.kind]
        sensor = int(observation.id.stream[-1]) if observation.kind == 'tof' else 0
        if observation.id.stream != (f'tof:{sensor}' if kind == 3 else observation.kind):
            raise ValueError('historical coverage stream')
        from rrv2.protocol.feature_wire import validate_measurement
        validate_measurement(kind, observation.payload)
        if kind == 3 and observation.payload[0] != sensor:
            raise ValueError('historical coverage sensor')
        return observation, value

    def _prove(self, row):
        observation, _ = self._observation(row)
        if observation.id.boot is None or observation.acquired_us is None:
            return
        kind = {'state': 2, 'imu': 7, 'tof': 3}[observation.kind]
        sensor = int(observation.id.stream[-1]) if observation.kind == 'tof' else 0
        for proof in self.coverage:
            _, gap, expected = proof
            source = gap.source
            if (expected is None or observation.id.sequence != expected or expected > gap.last
                    or (source.robot, source.boot, source.kind, source.sensor) !=
                       (observation.id.robot, observation.id.boot, kind, sensor)
                    or not gap.first_us <= observation.acquired_us <= gap.last_us):
                continue
            revision = None if source.revision is None else (source.revision.config_epoch,
                source.revision.calibration_revision, source.revision.active_hash)
            if any(known is not None and known != actual for known, actual in
                   ((revision, observation.revision), (source.generation, observation.sensor_generation),
                    (source.native_epoch, observation.native_epoch))):
                continue
            proof[2] += 1

    def advance(self, limit=32):
        if type(limit) is not int or not 1 <= limit <= 32:
            raise ValueError('history work bound')
        projected = []
        if self.done:
            return ()
        for _ in range(limit):
            if self.steps is not None:
                try:
                    item = next(self.steps)
                    if item is not None:
                        projected.append(dict(ordinal=item['source_ordinal'], physical=item['physical'],
                            observation=item['observation'], geometry=item['geometry'],
                            definition=item['projection_definition']))
                except StopIteration:
                    self.steps = None
                continue
            if self.gap_phase:
                row = self.gaps.fetchone()
                if row is None:
                    self.gap_phase = False
                    self._begin_coverage()
                    continue
                ordinal, *chunk = row
                try:
                    self.reconstruction.add_gap(self.history._read(*chunk), self.robot)
                except (OSError, ValueError, TypeError, KeyError, zlib.error):
                    self.history._loss(ordinal, 'invalid_retention_gap')
                    self.reconstruction.coverage_unknown = True
                continue
            if self.proof is not None:
                row = self.proof.fetchone()
                if row is None:
                    self.proof.close()
                    self.proof = None
                    self.reconstruction.gaps = [saved for saved, gap, expected in self.coverage
                        if expected is None or expected <= gap.last]
                    self.coverage = None
                else:
                    try:
                        self._prove(row)
                    except (OSError, ValueError, TypeError, KeyError, zlib.error):
                        self.history._loss(row[0], 'invalid_retention_coverage')
                continue
            row = self.rows.fetchone()
            if row is None:
                if not self.finishing:
                    self.finishing = True
                    self.steps = self.reconstruction.finish_steps()
                    continue
                maps = self.reconstruction.maps
                maps.losses.extend(self.history.losses)
                maps.loss_count = min(2**64-1, maps.loss_count + self.history.loss_count)
                if self.prefix is None and self.history.completeness['state'] != 'complete':
                    maps.note_loss('capture_incomplete', self.history.completeness['state'])
                maps.watermark = self.history.source_watermark
                self.done = True
                self.close()
                break
            ordinal, conflict = row[0], row[7]
            if conflict:
                self.reconstruction.unknown = True
                self.reconstruction.maps.note_loss('historical_conflict', ordinal)
                continue
            try:
                original, value = self._observation(row)
                if value['observation']['id']['robot'] == self.robot:
                    value = dict(raw_evidence(value), physical=original.content_hash)
                    if self.prefix is None:
                        self.reconstruction.maps.apply(Observation.read(value['observation']), value['geometry'], ordinal)
                    else:
                        self.steps = self.reconstruction.consume_steps(ordinal, value)
            except (OSError, ValueError, TypeError, KeyError, zlib.error):
                self.history._loss(ordinal, 'invalid_historical_evidence')
                self.reconstruction.unknown = True
        self.reconstruction.maps.historical = self.reconstruction.state()
        return tuple(projected)

    def close(self):
        if self.steps is not None:
            self.steps.close()
            self.steps = None
        if self.history is not None:
            if self.proof is not None:
                self.proof.close()
                self.proof = None
            self.rows.close()
            self.gaps.close()
            self.history.close()
            self.history = None


def replay(directory, robot, *, canonical=False, use_checkpoint=True, prefix=None, bundle=None):
    if bundle is not None:
        from .bundles import BundleReader
        with BundleReader(directory, bundle, prefix=prefix) as reader:
            if reader.reference.robot != robot:
                raise ValueError('historical bundle robot')
            for index in range(len(reader.value['pages'])):
                reader.page(index)
            return Submaps.restore(reader.checkpoint())
    job = ReplayJob(directory, robot, canonical=canonical, use_checkpoint=use_checkpoint, prefix=prefix)
    try:
        while not job.done:
            job.advance()
        return job.reconstruction.maps
    finally:
        job.close()
