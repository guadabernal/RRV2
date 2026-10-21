"""One parent-owned barrier, derivation, installation and publication operation."""
import uuid

from rrv2.mapping.values import STATE_BYTES
from rrv2.protocol.types import Error
from .bundles import BundleRef, JOBS, PAGE_BYTES, SourceCut
from .codec import encode
from .coverage import Prefix


class HistoricalOperation:
    def __init__(self, recorder, robot, fence, dispatch, cancel, current, complete):
        self.recorder, self.robot, self.fence = recorder, robot, fence
        self.dispatch, self.cancel_mapper, self.current, self.complete = dispatch, cancel, current, complete
        self.job = uuid.uuid4().hex
        self.prefix = self.reference = self.result = None
        self.pages = 0
        self.phase = "barrier"
        self.finished = False

    def start(self):
        if len(self.recorder.histories) >= JOBS:
            self.finish("full")
            return
        self.recorder.histories[self.job] = self
        if type(self.recorder.history_barrier(self.barrier)) is Error:
            self.finish("barrier_refused")

    def valid(self):
        return (not self.finished and self.current() and
                (self.prefix is None or self.recorder.coverage.matches(self.prefix)))

    def checked(self, receipt):
        if not self.valid() or receipt.get("status") != "ok":
            self.finish("retired" if not self.valid() else receipt.get("status", "failed"))
            return False
        return True

    def request(self, kind, callback, *, limit=65536, **fields):
        if not self.valid():
            self.finish("retired")
            return
        result = self.recorder.submit(dict(kind=kind, job=self.job, **fields), callback, limit=limit)
        if type(result) is Error:
            self.finish(kind + "_refused")

    def barrier(self, receipt):
        if not self.checked(receipt):
            return
        self.prefix = Prefix.read(receipt["certificate"])
        if not self.valid():
            self.finish("retired")
            return
        self.phase = "collect"
        self.request("history_collect", self.collected)

    def collected(self, receipt):
        if not self.checked(receipt):
            return
        if receipt.get("progress"):
            self.request("history_collect", self.collected)
        else:
            self.phase = "begin"
            self.request("history_begin", self.begun, prefix=self.prefix.value(), robot=self.robot)

    def begun(self, receipt):
        if self.finished or self.phase != "begin":
            return
        if self.checked(receipt):
            if receipt.get("progress"):
                self.request("history_begin", self.begun, prefix=self.prefix.value(), robot=self.robot)
                return
            self.send_mapper(first=True)

    def send_mapper(self, *, first=False):
        self.phase = "mapper"
        value = dict(kind="history" if first else "history_next", fence=self.fence, history_job=self.job)
        if first:
            value.update(path=str(self.recorder.path), robot=self.robot, prefix=self.prefix.value())
        if type(self.dispatch(encode(value))) is Error:
            self.finish("mapper_refused")

    def mapped(self, value):
        if not self.valid() or self.phase != "mapper" or value.get("fence") != self.fence:
            self.finish("retired")
            return
        if value.get("status") not in ("history_pending", "replayed"):
            self.finish("invalid_mapper_result")
            return
        self.result = value
        rows = value.get("projections", ())
        if rows:
            self.phase = "page"
            self.request("history_page", self.staged, slot=self.pages,
                         page=dict(version=1, rows=rows), limit=PAGE_BYTES)
        else:
            self.after_page()

    def staged(self, receipt):
        if self.finished or self.phase != "page" or self.result is None:
            return
        if self.checked(receipt):
            if receipt.get("progress"):
                self.request("history_page", self.staged, slot=self.pages,
                             page=dict(version=1, rows=self.result["projections"]), limit=PAGE_BYTES)
                return
            self.pages += 1
            self.after_page()

    def after_page(self):
        if self.result["status"] == "history_pending":
            self.result = None
            self.send_mapper()
            return
        if self.result.get("watermark") != self.prefix.through:
            self.finish("wrong_mapper_prefix")
            return
        if not self.pages and self.result.get("submap") is None and not self.result.get("sealed_count"):
            self.finish("unknown")
            return
        self.phase = "checkpoint"
        self.request("history_checkpoint", self.checkpointed, checkpoint=dict(version=1,
            cut=SourceCut.from_prefix(self.prefix).value(), robot=self.robot,
            state=self.result["checkpoint"], checksum=self.result["checksum"]), limit=STATE_BYTES)

    def checkpointed(self, receipt):
        if self.finished or self.phase != "checkpoint" or self.result is None:
            return
        if self.checked(receipt):
            if receipt.get("progress"):
                self.request("history_checkpoint", self.checkpointed, checkpoint=dict(version=1,
                    cut=SourceCut.from_prefix(self.prefix).value(), robot=self.robot,
                    state=self.result["checkpoint"], checksum=self.result["checksum"]), limit=STATE_BYTES)
                return
            self.phase = "verify"
            self.request("history_verify", self.verified)

    def verified(self, receipt):
        if not self.checked(receipt):
            return
        if not receipt.get("verified"):
            self.request("history_verify", self.verified)
            return
        self.phase = "install"
        self.request("history_install", self.installed, root="output/" + str(self.robot))

    def installed(self, receipt):
        if self.finished or self.phase != "install":
            return
        if not self.checked(receipt):
            return
        if receipt.get("progress"):
            self.request("history_install", self.installed, root="output/" + str(self.robot))
            return
        self.reference = BundleRef.read(receipt["installed"])
        if self.reference.robot != self.robot or self.reference.source_cut != SourceCut.from_prefix(self.prefix):
            self.finish("wrong_installed_prefix")
            return
        self.phase = "release"
        self.pump()

    def pump(self):
        if not self.valid():
            self.finish("retired")
        elif self.phase == "release" and self.recorder.coverage.accepts(self.prefix):
            self.finish("ok")

    def finish(self, status):
        if self.finished:
            return
        self.finished = True
        self.recorder.histories.pop(self.job, None)
        if self.prefix is not None:
            self.cancel_mapper(encode(dict(kind="history_cancel", fence=self.fence, history_job=self.job)))
        if self.prefix is not None and self.reference is None and not self.recorder.closed:
            self.recorder.submit(dict(kind="history_cancel", job=self.job))
        self.complete(status, self.result, self.prefix, self.reference)
        self.result = None
