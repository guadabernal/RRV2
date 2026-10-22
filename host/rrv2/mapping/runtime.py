"""Mapping admission and immutable results for a bound service session."""
import asyncio
from collections import deque
from dataclasses import dataclass, replace
import time
import uuid

from rrv2.protocol.types import Code, Error, Ok, Identity
from rrv2.protocol.features import Sample, Estimate
from rrv2.storage.codec import encode, decode
from .values import ObservationId, Observation, Delivery, Submap, MapRevision, Checkpoint, CloseResult, STATE_BYTES
from .geometry import geometry_from_snapshot
from .submaps import geometry_value
from .time_frames import PoseHistory
from .worker import MapperWorker, decode_result


@dataclass(frozen=True, slots=True)
class PublishedMap:
    revision: MapRevision
    summary: bytes
    png: bytes

    def snapshot(self):
        return decode(self.summary)

    def render_png(self, *_, **__):
        return self.png

    @property
    def rays(self):
        return self.snapshot()["rays"]

    @property
    def frames(self):
        return self.snapshot()["frames"]


class RuntimeMapping:
    def current_coverage(self, envelope, certificate, policy, timing, origin, now_ns):
        from .navigation import current_coverage
        return current_coverage(self, envelope, certificate, policy, timing, origin, now_ns)

    def configure_runtime(self, slots, recorder):
        self._slots, self._recorder = slots, recorder
        self._worker = None
        self._binding = None
        self._fence = 0
        self._retired = False
        self._source = uuid.uuid4().hex
        self._ordinal = 0
        self._max_submap = self._max_revision = 0
        self._runtime_history = PoseHistory()
        self._runtime_latest = {}
        self._runtime_generation = None
        self._runtime_alignment_lost = False
        self._runtime_epoch_floor = 0
        self._legacy_poses = deque(maxlen=128)
        self._revision = self._history_revision = None
        self._runtime_losses = deque(maxlen=128)
        self._runtime_loss_count = 0
        self._checkpoint_complete = True
        self._projection_definition = None
        self._history_active = self._history_dirty = False
        self._history_operation = self._history_prefix = self._history_bundle = None
        self._geometry = geometry_value(geometry_from_snapshot(self.config_snapshot)) if self.config_snapshot else ()
        self.map = None

    def bind_runtime(self, identity, generation, current):
        if not hasattr(self, "_slots"):
            return Error(Code.NOT_READY)
        if self._retired:
            return Error(Code.CLOSED)
        binding = identity, generation
        if self._binding != binding:
            self._fence += 1
            if self._history_operation is not None:
                self._history_operation.finish("retired")
                self._history_operation = None
            self._binding = binding
            self._history_active = self._history_dirty = False
            self._runtime_history = PoseHistory()
            self._legacy_poses.clear()
        self._current = current
        return Ok(None) if current() else Error(Code.STALE)

    def _admit(self, observation, delivery):
        if self._retired or self._binding is None:
            return Error(Code.CLOSED)
        if not self._current():
            return Error(Code.STALE)
        fence = self._fence
        def committed(receipt):
            if receipt["status"] != "ok" and not self._retired and fence == self._fence:
                self._loss("storage_durable", observation.id.sequence)
            if (not self._retired and fence == self._fence and self._current()
                    and receipt.get("changed") and not receipt["inserted"]):
                self._start_history()
        durable = self._recorder.submit_observation(observation, delivery, committed,
                                                   geometry=self._geometry, calibration=self._calibration(observation.revision),
                                                   projection_definition=self._projection_definition)
        if type(durable) is Error:
            self._loss("storage_admission", observation.id.sequence)
        if self._worker is not None and self._worker.process.exitcode is not None:
            self._loss("worker_exit", self._ordinal)
            self._worker = None
        if self._worker is None:
            try:
                self._worker = self._slots.create(MapperWorker,
                    dict(ordinal=self._max_submap, number=self._max_revision), self._mapping_result)
            except (OSError, RuntimeError):
                self._worker = None
        if self._worker is None:
            self._loss("mapping_capacity", observation.id.sequence)
            return Error(Code.FULL)
        result = self._worker.submit(encode(dict(kind="observation", fence=self._fence,
            observation=observation.value(), geometry=self._geometry, watermark=0,
            source_ticket=durable.value if type(durable) is Ok else None)))
        if type(result) is Error:
            self._loss("mapping_admission", observation.id.sequence)
        return result

    def _loss(self, reason, sequence):
        self._runtime_loss_count += 1
        self._runtime_losses.append((reason, sequence))
        self._checkpoint_complete = False

    def receive_feature(self, sample, estimate):
        import fleet_protocol as wire
        if not hasattr(self, "_slots") or self._binding is None:
            return Error(Code.NOT_READY)
        if type(sample) is not Sample or sample.kind not in ("state", "tof"):
            return Error(Code.UNSUPPORTED)
        if sample.kind == "tof":
            frame = wire.unpack_tof(sample.payload)
            self._latest(frame, sample.stamp.received_ns)
        config = self.config_snapshot
        if config is None:
            return Error(Code.UNSUPPORTED)
        if config.readiness != "active" or type(estimate) is not Estimate or sample.stamp.acquired_us is None:
            return Error(Code.NOT_READY)
        stamp = sample.stamp
        if (type(stamp.identity) is not Identity or stamp.identity != estimate.stamp.identity
                or stamp.revision != config.revision or stamp.revision != estimate.stamp.revision
                or stamp.identity.robot_id != config.robot_id):
            return Error(Code.STALE)
        if estimate.odom_epoch <= self._runtime_epoch_floor:
            return Error(Code.STALE)
        generation = (stamp.identity.boot_id, stamp.revision, estimate.odom_epoch)
        if generation != self._runtime_generation:
            if self._runtime_generation is not None and estimate.odom_epoch <= self._runtime_generation[2]:
                return Error(Code.STALE)
            self._runtime_generation = generation
            self._runtime_history = PoseHistory()
            self._runtime_latest.clear()
            self._runtime_alignment_lost = False
            self._projection_definition = None
        previous = self._runtime_latest.get(stamp.stream)
        if previous is not None and previous.stamp.acquisition_id == stamp.acquisition_id:
            return (Ok(None) if (previous.payload, previous.stamp.acquired_us, previous.stamp.revision)
                    == (sample.payload, stamp.acquired_us, stamp.revision) else Error(Code.CONFLICT))
        if sample.kind == "state":
            if estimate.stamp != stamp or not self._runtime_history.add(estimate):
                return Error(Code.STALE)
            pose = estimate.pose
            self._runtime_alignment_lost |= estimate.status == "gap"
            self.record_position(pose.x_m, pose.y_m)
        else:
            pose = None if self._runtime_alignment_lost else self._runtime_history.at(stamp)
        self._runtime_latest[stamp.stream] = sample
        observation = Observation(ObservationId(stamp.identity.robot_id, stamp.identity.boot_id,
            stamp.stream, stamp.acquisition_id), (stamp.revision.config_epoch,
            stamp.revision.calibration_revision, stamp.revision.active_hash), None,
            f"odom/{self._source}/{estimate.odom_epoch}", stamp.acquired_us, stamp.serialized_ms,
            stamp.received_ns, None if pose is None else (pose.x_m, pose.y_m, pose.yaw_rad),
            sample.payload, sample.kind, self._runtime_alignment_lost,
            stamp.identity.session_id, stamp.utc_ns, stamp.uncertainty_us, native_epoch=stamp.native_epoch)
        if self._projection_definition is None and sample.kind == "state":
            from .projection import LIVE
            self._projection_definition = dict(algorithm=LIVE,
                origin=encode((observation.id.key, observation.acquired_us, observation.pose)),
                calibration=self._calibration(observation.revision), frame=observation.frame, parameters=())
        if self._projection_definition is not None:
            from .projection import name
            observation = replace(observation, projection=name(self._projection_definition))
        return self._admit(observation, Delivery(stamp.identity.session_id, self._binding[1],
                           stamp.received_ns or 0))

    def _latest(self, frame, received_ns):
        if received_ns is None:
            return
        now = received_ns / 1e9
        slot = frame["sensor"]
        if now < self.tof_at.get(slot, 0):
            return
        def mutable(value):
            if type(value) is tuple:
                return [mutable(item) for item in value]
            if type(value) is dict:
                return {key: mutable(item) for key, item in value.items()}
            return value
        detached = mutable(decode(encode(frame)))
        self.tofs[slot], self.tof_at[slot] = detached, now
        if slot == 0:
            self.tof = detached
        self.last_tof_at = max(self.last_tof_at, now)

    def observe_legacy_pose(self, uptime_ms, pose, received_ns):
        if self._binding is None:
            return Error(Code.NOT_READY)
        current = (uptime_ms, pose.x_m, pose.y_m, pose.heading_rad)
        if self._legacy_poses and uptime_ms <= self._legacy_poses[-1][0]:
            self._legacy_poses.clear()
            self._fence += 1
        self._legacy_poses.append(current)
        self.record_position(pose.x_m, pose.y_m)
        return self._legacy_observation("state", b"", uptime_ms, received_ns, current[1:])

    def admit_legacy_frame(self, frame, uptime_ms, received_ns, anchored):
        self._latest(frame, received_ns)
        pose = None
        at = frame.get("esp_millis", uptime_ms)
        if anchored:
            for left, right in zip(self._legacy_poses, tuple(self._legacy_poses)[1:]):
                if left[0] <= at <= right[0] and 0 < right[0] - left[0] <= 250:
                    fraction = (at - left[0]) / (right[0] - left[0])
                    import math
                    yaw = left[3] + fraction * math.atan2(math.sin(right[3] - left[3]), math.cos(right[3] - left[3]))
                    pose = (left[1] + fraction * (right[1] - left[1]),
                            left[2] + fraction * (right[2] - left[2]), yaw)
                    break
        return self._legacy_observation("tof", encode(frame), uptime_ms, received_ns,
                                        pose, frame["sensor"])

    def _legacy_observation(self, kind, payload, uptime_ms, received_ns, pose, sensor=0):
        if self._binding is None:
            return Error(Code.NOT_READY)
        self._ordinal += 1
        identity, generation = self._binding
        observation = Observation(ObservationId(identity.robot_id, None,
            f"tof:{sensor}" if kind == "tof" else kind, self._ordinal, self._source),
            None, None, f"legacy-odom/{self._source}/{self._fence}", None,
            uptime_ms, received_ns, pose, payload, kind)
        return self._admit(observation, Delivery(identity.session_id, generation, received_ns or 0))

    def _calibration(self, revision):
        config = self.config_snapshot
        if config is None or revision != (config.revision.config_epoch,
                config.revision.calibration_revision, config.revision.active_hash):
            return None
        from rrv2.protocol.types import thaw_json
        return dict(revision=revision, drive=thaw_json(config.resolved['calibration']['drive']), canonical=config.canonical)

    def receive_imu(self, sample):
        stamp = sample.stamp
        revision = (stamp.revision.config_epoch, stamp.revision.calibration_revision, stamp.revision.active_hash)
        observation = Observation(ObservationId(stamp.identity.robot_id, stamp.identity.boot_id,
            stamp.stream, stamp.acquisition_id), revision, None, None, stamp.acquired_us,
            stamp.serialized_ms, stamp.received_ns, None, sample.payload, sample.kind,
            origin_session=stamp.identity.session_id, native_epoch=stamp.native_epoch)
        return self._recorder.submit_observation(observation,
            Delivery(stamp.identity.session_id, self._binding[1], stamp.received_ns or 0),
            calibration=self._calibration(revision))

    def _start_history(self):
        if self._retired or self._binding is None or not self._current():
            return
        if self._worker is not None and (self._worker.failed or self._worker.process.exitcode is not None):
            self._loss("history_worker_exit", 0)
            if self._history_operation is not None:
                self._history_operation.finish("worker_exit")
                self._history_operation = None
            self._worker = None
            self._history_active = False
        if self._history_active:
            self._history_dirty = True
            return
        if self._worker is None:
            self._worker = self._slots.create(MapperWorker, {}, self._mapping_result)
        if self._worker is None:
            self._loss("history_capacity", 0)
            return
        fence = self._fence
        self._history_active = True
        self._history_dirty = False
        def current():
            return not self._retired and fence == self._fence and self._current()
        def completed(status, value, prefix, reference):
            if not current():
                return
            self._history_active = False
            self._history_operation = None
            if status == "ok":
                submap = None if value["submap"] is None else Submap(**value["submap"])
                self._history_revision = MapRevision(value["number"], submap, value["sealed_count"],
                    value["lost_sealed"], value["watermark"], value["root"], durable=True)
                self._history_prefix, self._history_bundle = prefix, reference
            elif status == "unknown":
                self._history_revision = self._history_prefix = self._history_bundle = None
            else:
                self._loss("history_" + status, 0)
            if self._history_dirty and status in ("ok", "unknown"):
                self._start_history()
        worker = self._worker
        def cancel(raw):
            if type(worker.submit(raw)) is Error:
                worker.retire()
        operation = self._recorder.reconstruct(self._binding[0].robot_id, fence,
            worker.submit, cancel, current, completed)
        if not operation.finished:
            self._history_operation = operation

    def receive_replay(self, observation, delivery):
        if (type(observation) is not Observation or type(delivery) is not Delivery
                or not delivery.historical):
            return Error(Code.INVALID)
        if self._retired or self._binding is None or not self._current():
            return Error(Code.STALE)
        if observation.id.robot != self._binding[0].robot_id:
            return Error(Code.INVALID)
        if (delivery.session != self._binding[0].session_id or delivery.generation != self._binding[1]):
            return Error(Code.STALE)
        fence = self._fence
        def committed(receipt):
            if not self._retired and fence == self._fence and self._current():
                if receipt["status"] != "ok":
                    self._loss("storage_durable", observation.id.sequence)
                if receipt.get("changed", receipt["inserted"]):
                    self._start_history()
        calibration = self._calibration(observation.revision)
        result = self._recorder.submit_observation(observation, delivery, committed,
            geometry=self._geometry if calibration is not None and observation.kind != 'imu' else (), calibration=calibration)
        if type(result) is Error:
            self._loss("storage_admission", observation.id.sequence)
        return Ok(None) if type(result) is Ok else result

    def _mapping_result(self, raw):
        value = decode_result(raw)
        if value.get("historical"):
            self._recorder.history_result(value)
            return
        if self._retired or value["fence"] != self._fence or not self._current():
            return
        self._max_submap = max(self._max_submap, value.get("ordinal", 0))
        self._max_revision = max(self._max_revision, value.get("number", 0))
        if "submap" not in value:
            return
        submap = None if value["submap"] is None else Submap(**value["submap"])
        revision = MapRevision(value["number"], submap, value["sealed_count"],
            value["lost_sealed"], value["watermark"], value["root"])
        self._revision = revision
        self.map = PublishedMap(revision, value["summary"], value["png"])
        self._checkpoint = Checkpoint(value["watermark"], value["checkpoint"], value["checksum"])
        if self._checkpoint_complete and value.get("source_ticket") is not None:
            fence, sealed = self._fence, value["sealed_ordinal"]
            def durable(receipt):
                if receipt["status"] != "ok" and not self._retired and fence == self._fence:
                    self._loss("checkpoint_durable", value["source_ticket"])
                if (receipt["status"] == "ok" and not self._retired and fence == self._fence
                        and self._worker is not None):
                    self._worker.submit(encode(dict(kind="ack", fence=fence, ordinal=sealed)))
            result = self._recorder.submit_checkpoint(self._binding[0].robot_id, self._checkpoint, durable,
                                                      source_ticket=value["source_ticket"])
            if type(result) is Error:
                self._loss("checkpoint_admission", value["source_ticket"])

    def revision(self, *, historical=False):
        value = self._history_revision if historical else self._revision
        if historical and not self._recorder.coverage.accepts(self._history_prefix):
            return Error(Code.NOT_READY)
        return Ok(value) if value is not None else Error(Code.NOT_READY)

    async def retire_origin(self):
        if not hasattr(self, "_slots"):
            return CloseResult(True)
        self._fence += 1
        if self._history_operation is not None:
            self._history_operation.finish("retired")
            self._history_operation = None
        self._history_active = self._history_dirty = False
        worker = self._worker
        if worker is None:
            return CloseResult(True)
        worker.retire()
        result = await worker.settle(time.monotonic() + 1)
        if result.settled:
            self._worker = None
        return result

    def retire_runtime(self):
        if not hasattr(self, "_slots"):
            return
        self._retired = True
        self._fence += 1
        if self._history_operation is not None:
            self._history_operation.finish("retired")
            self._history_operation = None
        if self._worker is not None:
            self._worker.retire()

    async def close_runtime(self):
        self.retire_runtime()
        if getattr(self, "_worker", None) is None:
            return CloseResult(True)
        if not hasattr(self, "_close_task"):
            deadline = self._slots.deadline or time.monotonic() + 1
            self._close_task = asyncio.create_task(self._worker.settle(deadline))
        return await asyncio.shield(self._close_task)
