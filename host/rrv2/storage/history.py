"""One parent-owned barrier, derivation, installation and publication operation."""
import uuid
import asyncio
import sqlite3

from rrv2.mapping.values import STATE_BYTES
from rrv2.protocol.types import Error
from .bundles import BundleRef, JOBS, PAGE_BYTES, SourceCut
from .codec import encode, decode
from .coverage import Prefix
from .domains import harmless, metadata_bytes, specification, resolve_path


class HistoricalOperation:
    def __init__(self, recorder, robot, fence, dispatch, cancel, current, complete, *, domain=None, predecessor=None):
        self.recorder, self.robot, self.fence = recorder, robot, fence
        self.dispatch, self.cancel_mapper, self.current, self.complete = dispatch, cancel, current, complete
        self.job = uuid.uuid4().hex
        self.prefix = self.reference = self.result = None
        self.pages = 0
        self.phase = "barrier"
        self.finished = False
        self.certified = domain is not None
        if domain is not None:
            specification(domain)
        self.target = recorder.coverage.head
        self.authority = None
        self.predecessor = None if predecessor is None else decode(encode(predecessor))
        self.publication = None
        self.domain = None if domain is None else decode(encode(domain))
        self.revoked = False
        self.metadata_charge = 0
        self.settlement = set()
        self.settlement_timer = None
        self.terminal = None
        self.completion_sent = False

    def start(self):
        if len(self.recorder.histories) >= JOBS:
            self.finish("full")
            return
        self.recorder.histories[self.job] = self
        if self.certified:
            if self.target is None or not self.charge():
                self.finish("certification_metadata_full")
                return
            self.phase = "certifying"
            self.request("history_certify", self.certified_result, prefix=self.target.value(), robot=self.robot,
                         domain=self.domain, predecessor=self.predecessor)
            return
        if type(self.recorder.history_barrier(self.barrier)) is Error:
            self.finish("barrier_refused")

    def valid(self):
        if self.certified:
            return not self.finished and self.binding_current()
        return (not self.finished and self.current() and
                (self.prefix is None or self.recorder.coverage.matches(self.prefix)))

    def binding_current(self):
        head = self.recorder.coverage.head
        return (not self.revoked and self.current() and self.recorder.coverage.state == "healthy" and
                head is not None and self.target is not None and
                (head.source, head.storage, head.epoch) ==
                (self.target.source, self.target.storage, self.target.epoch))

    def certified_result(self, receipt):
        if not self.checked(receipt):
            return
        if receipt.get("progress"):
            self.request("history_certify", self.certified_result, prefix=self.target.value(), robot=self.robot,
                         domain=self.domain, predecessor=self.predecessor)
            return
        self.prefix = Prefix.read(receipt["certificate"])
        self.authority = receipt["authority"]
        if self.prefix.through != self.target.through or self.authority[0] != self.job:
            self.finish("wrong_certification_target")
            return
        if not self.charge():
            self.finish("certification_metadata_full")
            return
        self.phase = "admission"
        self.admission_cursor = max(0, self.recorder.count - 256)
        self.admission_through = self.recorder.count
        self.classify_pending()

    def charge(self):
        if not self.certified:
            return True
        retained = (self.job, self.fence, self.domain, self.authority, self.predecessor, self.publication,
                    None if self.reference is None else self.reference.value(), self.result,
                    None if self.prefix is None else self.prefix.value())
        charge = metadata_bytes(retained) + len(encode(retained, STATE_BYTES, 32768)) + metadata_bytes(0)
        self.recorder.certificate_metadata += charge - self.metadata_charge
        self.metadata_charge = charge
        return (self.recorder.worker.queued_bytes + self.recorder.pending_metadata +
                self.recorder.certificate_metadata + self.recorder.native_metadata <= self.recorder.worker.byte_limit)

    def classify_pending(self):
        if not self.valid():
            self.finish("retired")
            return
        for _ in range(2):
            self.admission_cursor += 1
            item = self.recorder.pending.get(self.admission_cursor)
            if item is not None and item.effect and not harmless(item.effect, self.domain):
                self.revoked = True
            if self.admission_cursor >= self.admission_through:
                self.phase = "collect"
                self.request("history_collect", self.collected)
                return
        asyncio.get_running_loop().call_soon(self.classify_pending)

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
            if self.certified:
                self.send_mapper(first=True)
                return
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
            if self.authority is not None:
                value["authority"] = self.authority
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
        if not self.charge():
            self.finish("historical_reply_metadata_full")
            return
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
            self.charge()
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
        if receipt.get("status") == "ok" and "installed" in receipt and self.prefix is not None:
            reference = BundleRef.read(receipt["installed"])
            if reference.robot != self.robot or reference.source_cut != SourceCut.from_prefix(self.prefix):
                self.finish("wrong_installed_prefix")
                return
            self.reference = reference
            self.publication = receipt.get("publication")
            if self.terminal is not None:
                self.terminal = (*self.terminal[:3], reference)
            if self.certified and not self.charge():
                self.finish("certification_metadata_full")
                return
        if self.finished or self.phase != "install":
            return
        if not self.checked(receipt):
            return
        if receipt.get("progress"):
            self.request("history_install", self.installed, root="output/" + str(self.robot))
            return
        self.phase = "release"
        self.pump()

    def pump(self):
        if not self.valid():
            self.finish("retired")
        elif self.phase == "release" and (self.certified or self.recorder.coverage.accepts(self.prefix)):
            self.finish("ok")

    def finish(self, status):
        if self.finished:
            return
        self.finished = True
        if self.certified:
            self.terminal = status, self.result, self.prefix, self.reference
            if self.prefix is not None:
                self.settlement.add("mapper")
            if self.reference is None and not self.recorder.closed:
                self.settlement.add("writer")
            self.settlement_timer = asyncio.get_running_loop().call_later(.2, self.settlement_failed)
            if "mapper" in self.settlement:
                result = self.cancel_mapper(encode(dict(kind="history_cancel", fence=self.fence, history_job=self.job)))
                if type(result) is Error:
                    self.settlement_failed()
                    return
            if "writer" in self.settlement:
                result = self.recorder.submit(dict(kind="history_cancel", job=self.job),
                    lambda value: self.settled("writer") if value.get("status") == "ok" and
                        value.get("job") == self.job else self.settlement_failed())
                if type(result) is Error:
                    self.settlement_failed()
                    return
            self.settled(None)
            return
        self.recorder.histories.pop(self.job, None)
        if self.prefix is not None:
            self.cancel_mapper(encode(dict(kind="history_cancel", fence=self.fence, history_job=self.job)))
        if self.prefix is not None and self.reference is None and not self.recorder.closed:
            self.recorder.submit(dict(kind="history_cancel", job=self.job))
        self.complete(status, self.result, self.prefix, self.reference)
        self.result = None

    def settlement_failed(self):
        if self.terminal is None or self.completion_sent:
            return
        _, value, prefix, reference = self.terminal
        self.terminal = "settlement_failed", value, prefix, reference
        self.completion_sent = True
        self.complete(*self.terminal)

    def settled(self, owner):
        if self.terminal is None:
            return
        self.settlement.discard(owner)
        if self.settlement:
            return
        if self.settlement_timer is not None:
            self.settlement_timer.cancel()
        self.recorder.histories.pop(self.job, None)
        self.recorder.certificate_metadata -= self.metadata_charge
        self.metadata_charge = 0
        terminal, self.terminal = self.terminal, None
        self.result = None
        if not self.completion_sent:
            if terminal[0] == "ok":
                try:
                    if self.publication != self.authority or not self.binding_current():
                        raise ValueError("native writer receipt changed")
                    resolve_path(self.recorder.path, self.publication, current=True)
                except (ValueError, OSError, sqlite3.Error):
                    terminal = ("retired", *terminal[1:])
            self.completion_sent = True
            self.complete(*terminal)
