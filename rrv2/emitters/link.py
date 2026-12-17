"""The PC's end of the IR emitter driver: an Arduino Mega 2560 on USB that switches the vine's IR LEDs.

The Mega (shape/transmitter/mega_emitter) plays a scheme's steps (rrv2/emitters/schemes.py) by its own clock
and says every change of its outputs with that clock's time. Emitter here sends it the scheme, keeps the two
clocks lined up, and writes what the LEDs did into the capture as it happens, each change at the PC time it
was made, so a run's capture holds the robots' frames and the LEDs' truth on one clock.

Records, all `event="emitter"` (the session's own log in shape/data/emitter/ gets them too, capture or not):
  action="snapshot"   what there is and what it is doing: written on connecting, on every change of the
                      wiring, and whenever a capture opens (`leds`, `driver`, `scheme`, `running`, `on`, `mask`)
  action="scheme"     the scheme about to play, whole (`scheme`)
  action="start" / "stop" / "armed" / "disarmed"     with `reason`; armed: the scheme starts `after_s` from now
  action="state"      the outputs changed, or a cycle began: `on` (the LEDs lit), `mask`, `step`, `cycle`,
                      `mega_ms` (the Mega's clock), `arrived` (when the PC heard). Its `host_time` is when the
                      outputs changed, in PC time.
  action="sync"       how the Mega's clock maps to the PC's (PC time = rate x Mega seconds + offset_s), when that
                      has moved by a millisecond or more
  action="lost"       the link went away (`reason`)

The clocks: every SYNC_S the PC asks the Mega its time and notes when it asked and when it heard. The Mega's
resonator runs up to half a percent off (the Uno of 2026-11-23 ran 0.13% fast), so a fixed offset would be out
by milliseconds within seconds: a line is fitted through the last two minutes' answers, the quick ones only.

The lines themselves are described in mega_emitter.ino. A lost or garbled line is asked again; steps carry
their index and RUN a checksum, so asking again cannot play something else.

`SimulatedMega` answers as the board does, with a clock that runs a little fast: `connect("sim")`, for trying
the page and the tests with no board. Needs pyserial for a real one.

    python rrv2/emitters/link.py [PORT] [--leds 20] [--pin 6]

checks a board with no server running: connects (PORT: as --emitter; default auto), says what answered and how
the clocks compare, lights each LED in turn for half a second, then flashes them all together three times,
printing every change the board reports. Nothing is written to shape/data/.
"""
from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import queue
import sys
import threading
import time

if __package__ in (None, ""):       # run as a script, to check a board
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.emitters import schemes
from rrv2.link.capture import ROOT, Capture, new_path

BAUD = 115200
MEGA_IDS = {(0x2341, 0x0042), (0x2341, 0x0010), (0x2341, 0x0242), (0x2341, 0x0210), (0x2A03, 0x0042)}     # USB vendor, product
SYNC_S = 2.0                # how often the clocks are compared
SYNC_KEPT = 60              # ...and how many comparisons the fit is over
REPLY_S = 0.5               # an answer takes a few milliseconds; after this long the line is sent again
TRIES = 3
PORTS_S = 3.0               # the list of serial ports is asked for no more often than this
BOOT_S = 4.0                # opening the port restarts the Mega: its bootloader waits before the sketch runs
SETTINGS = ROOT / "shape" / "data" / "emitter.local.json"       # the wiring and the port, kept from one session to the next
LOG_DIR = ROOT / "shape" / "data" / "emitter"
DEFAULT_DRIVER = dict(kind="ws", pin=6, count=20, khz=800, mirror=13)


class EmitterError(RuntimeError):
    pass


_ports = (0.0, [])          # when the ports were last listed, and the list: listing them is slow on Windows


def ports(fresh: bool = False) -> list[dict]:
    """The serial ports there are, the likely Megas first. The page asks often: the list is kept for PORTS_S."""
    global _ports
    if not fresh and time.monotonic() - _ports[0] < PORTS_S:
        return _ports[1]
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    found = [dict(device=p.device, description=p.description or "", mega=(p.vid, p.pid) in MEGA_IDS) for p in list_ports.comports()]
    _ports = (time.monotonic(), sorted(found, key=lambda p: (not p["mega"], p["device"])))
    return _ports[1]


class SimulatedMega:
    """What the board does, in a thread, behind the two calls of a serial port that the link uses."""

    def __init__(self, drift: float = 0.002):
        self.lock, self.out, self.open = threading.Lock(), queue.Queue(), True
        self.born, self.drift = time.monotonic() - 1.0, drift
        self.chain, self.count, self.pin, self.shown = True, 20, 6, 0
        self.gate = (1 << schemes.MAX_LEDS) - 1
        self.steps, self.running, self.index, self.cycle, self.repeats, self.start = {}, False, 0, 0, 0, 0
        self.out.put("R rrv2-emitter sim")
        threading.Thread(target=self._play, daemon=True).start()

    def ms(self) -> int:
        return int(1000 * (time.monotonic() - self.born) * (1 + self.drift))

    def _show(self, mask: int, at: int, always: bool):
        mask &= (1 << self.count) - 1
        if always or mask != self.shown:
            self.shown = mask
            self.out.put(f"E {at} {mask:X} {self.index} {self.cycle}")

    def _end(self):
        self.running, self.index, self.cycle = False, 0, 0

    def _play(self):
        while self.open:
            with self.lock:
                while self.running and self.ms() - self.start >= self.steps[self.index][1]:
                    self.start += self.steps[self.index][1]
                    self.index += 1
                    if self.index >= self.length:
                        self.index, self.cycle = 0, self.cycle + 1
                        if self.repeats and self.cycle >= self.repeats:
                            cycles = self.cycle
                            self._end()
                            self._show(0, self.start, True)
                            self.out.put(f"D {self.start} {cycles}")
                            break
                    self._show(self.steps[self.index][0] & self.gate, self.start, self.index == 0)
            time.sleep(0.004)

    def write(self, data: bytes):
        for line in data.decode("ascii", "replace").splitlines():
            n, _, rest = line.partition(" ")
            if n.isdigit():
                with self.lock:
                    try:
                        self.out.put(f"{n} ok{self._command(rest.split())}")
                    except (ValueError, IndexError, KeyError) as error:
                        self.out.put(f"{n} err {error}")

    def _command(self, words: list) -> str:
        name, args = words[0], words[1:]
        if name == "ID":
            return f" rrv2-emitter sim leds={self.count} drv={'ws' if self.chain else 'pins'} pin={self.pin} steps={schemes.MAX_STEPS} ms={self.ms()}"
        if name == "T":
            return f" {self.ms()}"
        if name in ("WS", "PINS"):
            self._end()
            self.chain = name == "WS"
            self.pin, self.count = int(args[0]), int(args[1]) if self.chain else len(args)
            if not 1 <= self.count <= schemes.MAX_LEDS:
                raise ValueError("1 to 32 LEDs")
            self._show(0, self.ms(), True)
        elif name == "MIRROR":
            int(args[0])
        elif name == "SET":
            self._end()
            self._show(int(args[0], 16), self.ms(), True)
        elif name == "GATE":
            self.gate = int(args[0], 16)
            if self.running:
                self._show(self.steps[self.index][0] & self.gate, self.ms(), False)
        elif name in ("CLR", "STOP"):
            self._end()
            if name == "CLR":
                self.steps = {}
            self._show(0, self.ms(), True)
        elif name == "S":
            if self.running:
                raise ValueError("a sequence is running")
            self.steps[int(args[0])] = (int(args[1], 16), int(args[2]))
        elif name == "RUN":
            repeats, length, total = (int(a) for a in args)
            if sum((m & 0xffff) + (m >> 16) + (ms & 0xffff) for m, ms in (self.steps[i] for i in range(length))) & 0xffff != total:
                raise ValueError("the steps do not add up: send them again")
            self.repeats, self.length, self.index, self.cycle, self.running, self.start = repeats, length, 0, 0, True, self.ms()
            self._show(self.steps[0][0] & self.gate, self.start, True)
            return f" {self.start}"
        else:
            raise ValueError("unknown command")
        return ""

    def readline(self) -> bytes:
        try:
            return (self.out.get(timeout=0.1) + "\n").encode()
        except queue.Empty:
            return b""

    def close(self):
        self.open = False


class Emitter:
    def __init__(self, sink=None, log: bool = True):
        self.sink = sink                # called with each record's fields: the server's fleet.write
        self.keep_log = log
        self.session: Capture | None = None     # this session's own log, opened on the first connection
        self.lock = threading.RLock()   # one line and its answer at a time
        self.serial, self.port, self.firmware = None, None, None
        self.driver = dict(DEFAULT_DRIVER)
        self.leds = 0
        self.scheme, self.running, self.mask = None, False, 0
        self.out = None                 # how many LEDs have left the vine's tip, and may light: the first this many; None: all
        self.replies, self.asked = {}, 0
        self.samples = deque(maxlen=SYNC_KEPT)      # (PC time, Mega ms, round trip s)
        self.rate, self.offset, self.rtt = 1.0, None, None
        self.said_offset = None
        self.timer, self.armed = None, None         # a scheme waiting to start: (scheme, PC time it starts)
        self.by_arm = False             # what is playing was started by a Start's timer, and ends with its run
        self.error = ""
        try:
            saved = json.loads(SETTINGS.read_text(encoding="utf-8"))
            self.driver.update({k: v for k, v in saved.get("driver", {}).items() if k in ("kind", "pin", "count", "khz", "pins", "mirror")})
            self.last_port = saved.get("port")
        except (OSError, ValueError):
            self.last_port = None

    # ---- records ----
    def _write(self, action: str, **fields):
        record = dict(event="emitter", action=action, **fields)
        if self.sink:
            self.sink(**record)
        if self.session:
            self.session.write(**record)
            self.session.flush()

    def snapshot(self):
        """What there is and what it is doing, into the capture: at the top of every run."""
        if self.serial is not None:
            self._write("snapshot", port=self.port, firmware=self.firmware, leds=self.leds, driver=dict(self.driver),
                        scheme=self.scheme, running=self.running, on=self._on(self.mask), mask=self.mask, out=self.out,
                        offset_s=self.offset, rate=self.rate, rtt_ms=self.rtt and round(1000 * self.rtt, 2))

    @staticmethod
    def _on(mask: int) -> list[int]:
        return [i for i in range(schemes.MAX_LEDS) if mask >> i & 1]

    # ---- the link ----
    def connect(self, port: str = "auto"):
        """Open the Mega on `port` ("auto": the one that looks like a Mega, or the one used last; "sim": none,
        a simulated one), and set its wiring as it was last set. An EmitterError says what went wrong."""
        self.disconnect("reconnecting")
        if port == "sim":
            link = SimulatedMega()
        else:
            try:
                import serial
            except ImportError:
                raise EmitterError("pyserial is not installed: pip install pyserial")
            if port in ("auto", "", None):
                there = ports(fresh=True)
                port = next((p["device"] for p in there if p["mega"]), None) \
                    or next((p["device"] for p in there if p["device"] == self.last_port), None)
                if port is None:
                    raise EmitterError("no Arduino Mega found: plug it in, or pick its port ("
                                       + (", ".join(p["device"] for p in there) or "there are no serial ports") + ")")
            try:
                link = serial.serial_for_url(port, BAUD, timeout=0.1)       # a port's name, or a pyserial URL
            except (OSError, ValueError) as error:
                raise EmitterError(f"cannot open {port}: {error}")
        with self.lock:
            self.serial, self.port, self.replies, self.samples = link, port, {}, deque(maxlen=SYNC_KEPT)
            self.offset, self.rate, self.said_offset, self.error = None, 1.0, None, ""
            self.booted = threading.Event()
            threading.Thread(target=self._read, args=(link,), daemon=True).start()
            self.booted.wait(BOOT_S)        # the sketch's first line; a board that was not restarted says nothing
            try:
                self._greet()
            except EmitterError as error:
                self.disconnect(str(error))
                raise EmitterError(f"{port} does not answer as the emitter driver ({error}): is mega_emitter flashed?")
            if self.keep_log and self.session is None:
                self.session = Capture(new_path(LOG_DIR, ".jsonl"))
            self._save()
            self.snapshot()
        threading.Thread(target=self._keep_time, args=(link,), daemon=True).start()

    def _greet(self):
        """Who answers, clocks lined up, wiring set, everything dark."""
        words = self._ask("ID").split()
        if not words or words[0] != "rrv2-emitter":
            raise EmitterError("it is something else")
        self.firmware = " ".join(words[:2])
        for _ in range(5):
            self._sync()
        self._wire()

    def _wire(self):
        d = self.driver
        if d["kind"] == "ws":
            self._ask(f"WS {int(d['pin'])} {int(d['count'])} {int(d.get('khz', 800))}")
            self.leds = int(d["count"])
        else:
            self._ask("PINS " + " ".join(str(int(p)) for p in d["pins"]))
            self.leds = len(d["pins"])
        self._ask(f"MIRROR {int(d.get('mirror', 255))}")
        self.scheme, self.running = None, False

    def disconnect(self, reason: str = "disconnected"):
        self.disarm()
        with self.lock:
            link, self.serial = self.serial, None
            if link is not None:
                self._write("lost", reason=reason)
                try:
                    link.close()
                except OSError:
                    pass
            self.running, self.mask = False, 0

    def close(self):
        """The server is closing: LEDs dark, port closed, log closed."""
        try:
            if self.serial is not None:
                self.stop("server closed")
        except EmitterError:
            pass
        self.disconnect("server closed")
        if self.session:
            self.session.close()

    def _save(self):
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps(dict(driver=self.driver, port=self.port), indent=1), encoding="utf-8")
        except OSError:
            pass

    def _read(self, link):
        """Every line the Mega sends: answers to the one who asked, changes into the capture."""
        part = b""
        try:
            while link is self.serial:
                raw = link.readline()
                arrived = time.time()
                if raw and not raw.endswith(b"\n"):        # the wait ran out in the middle of a line: the rest is coming
                    part += raw
                    continue
                text, part = (part + raw).decode("ascii", "replace").strip(), b""
                if not text:
                    continue
                head, _, rest = text.partition(" ")
                if head.isdigit():
                    waiting = self.replies.get(int(head))
                    if waiting:
                        waiting[1] = rest
                        waiting[0].set()
                elif head == "E":
                    self._changed(rest.split(), arrived)
                elif head == "D":
                    self.running, self.by_arm = False, False
                    self._write("stop", reason="the scheme played all its repeats")
                elif head == "R":
                    if self.booted.is_set() and link is self.serial:    # it restarted under us: its wiring is forgotten
                        threading.Thread(target=self._again, daemon=True).start()
                    self.booted.set()
        except (OSError, ValueError, TypeError, AttributeError) as error:     # unplugged, or closed under the read
            if link is self.serial:
                self.error = f"link lost: {error}"
                self.disconnect(self.error)

    def _again(self):
        try:
            with self.lock:
                self.samples.clear()
                self._greet()
                self._write("lost", reason="the Mega restarted: wiring set again, LEDs dark")
                self.snapshot()
        except EmitterError as error:
            self.error = str(error)

    def _ask(self, line: str, tries: int = TRIES) -> str:
        """Send one line and return what follows `ok`; an EmitterError if it is refused or not answered."""
        with self.lock:
            link = self.serial
            if link is None:
                raise EmitterError("the emitter is not connected")
            why = "no answer"
            for _ in range(tries):
                self.asked += 1
                n, waiting = self.asked, [threading.Event(), None]
                self.replies[n] = waiting
                try:
                    link.write(f"{n} {line}\n".encode("ascii"))
                    heard = waiting[0].wait(REPLY_S)
                except (OSError, ValueError) as error:
                    raise EmitterError(f"link lost: {error}")
                finally:
                    self.replies.pop(n, None)
                if heard:
                    verdict, _, rest = waiting[1].partition(" ")
                    if verdict == "ok":
                        return rest
                    why = rest or "refused"
                    if "unknown command" not in why and "add up" not in why:      # a garbled line reads as an unknown command
                        break
            raise EmitterError(f"{line.split()[0]}: {why}")

    # ---- the clocks ----
    def _sync(self):
        asked = time.time()
        ms = int(self._ask("T", tries=1))
        heard = time.time()
        self.samples.append(((asked + heard) / 2, ms, heard - asked))
        quick = min(s[2] for s in self.samples)
        good = [s for s in self.samples if s[2] <= 2 * quick + 0.001]
        self.rtt = quick
        t = [s[1] / 1000 for s in good]
        mean_t, mean_pc = sum(t) / len(t), sum(s[0] for s in good) / len(good)
        spread = sum((v - mean_t) ** 2 for v in t)
        rate = 1.0
        if len(good) >= 5 and spread > 25.0:        # ten seconds of answers or more: the rate shows
            rate = sum((v - mean_t) * (s[0] - mean_pc) for v, s in zip(t, good)) / spread
            rate = min(1.01, max(0.99, rate))
        self.rate, self.offset = rate, mean_pc - rate * mean_t
        said = self.said_offset         # the line last written: say so again only when the new one is a millisecond from it now
        if said is None or abs(self._pc(ms) - (said[0] * ms / 1000 + said[1])) >= 0.001:
            self.said_offset = (self.rate, self.offset)
            self._write("sync", offset_s=self.offset, rate=self.rate, rtt_ms=round(1000 * quick, 2), mega_ms=ms)

    def _pc(self, mega_ms: int) -> float:
        return self.rate * mega_ms / 1000 + self.offset

    def _keep_time(self, link):
        while link is self.serial:
            time.sleep(SYNC_S)
            try:
                if link is self.serial:
                    self._sync()
            except (EmitterError, ValueError):
                pass        # one comparison missed: the next will do

    def _changed(self, words: list, arrived: float):
        try:
            ms, mask, step, cycle = int(words[0]), int(words[1], 16), int(words[2]), int(words[3])
        except (ValueError, IndexError):
            return
        at = arrived if self.offset is None else min(arrived, self._pc(ms))     # it cannot have changed after the PC heard
        self.mask = mask
        self._write("state", host_time=at, on=self._on(mask), mask=mask, step=step, cycle=cycle, mega_ms=ms, arrived=arrived,
                    source="sequence" if self.running else "manual")

    # ---- what the page and a Start ask for ----
    def setup(self, driver: dict):
        """The wiring: {"kind": "ws", "pin": 6, "count": 20, "khz": 800} for a chain of WS2811F nodes, or
        {"kind": "pins", "pins": [22, 23, ...]} for one LED a pin; "mirror": the indicator pin (255: none)."""
        new = dict(self.driver, **{k: v for k, v in driver.items() if k in ("kind", "pin", "count", "khz", "pins", "mirror")})
        if new["kind"] not in ("ws", "pins"):
            raise EmitterError("the wiring is ws (a chain) or pins (one LED a pin)")
        if new["kind"] == "ws" and new.get("khz", 800) not in (800, 400):
            raise EmitterError("a chain's rate is 800 or 400 kbit/s")
        try:
            count = int(new["count"]) if new["kind"] == "ws" else len([int(p) for p in new.get("pins") or []])
            int(new.get("pin", 0)), int(new.get("mirror", 255))
        except (TypeError, ValueError):
            raise EmitterError("pins and counts are whole numbers")
        if not 1 <= count <= schemes.MAX_LEDS:
            raise EmitterError(f"1 to {schemes.MAX_LEDS} LEDs")
        with self.lock:
            self.disarm()
            self.driver = new
            if self.serial is not None:
                self._wire()
            self._save()
            self.snapshot()

    def play(self, scheme: dict, reason: str = "from the page", by_arm: bool = False):
        """Send the scheme and start it now."""
        with self.lock:
            if self.serial is None:
                raise EmitterError("the emitter is not connected")
            if max(scheme["leds"]) >= self.leds:
                raise EmitterError(f"the scheme uses LED {max(scheme['leds'])}, and there are {self.leds} (0 to {self.leds - 1})")
            steps = scheme["steps"]
            self._ask("CLR")
            self.running, self.scheme, self.by_arm = False, scheme, by_arm
            self._write("scheme", scheme=scheme)
            self._write("start", scheme=scheme["name"], reason=reason)
            if len(steps) == 1 and not scheme["repeat"]:        # nothing changes: no sequence to play
                self._ask(f"SET {steps[0][0]:X}")
                return
            for attempt in range(2):
                for i, (mask, ms) in enumerate(steps):
                    self._ask(f"S {i} {mask:X} {ms}")
                total = sum((mask & 0xffff) + (mask >> 16) + (ms & 0xffff) for mask, ms in steps) & 0xffff
                self.running = True     # the first change is heard before RUN is answered
                try:
                    self._ask(f"RUN {scheme['repeat']} {len(steps)} {total}")
                    return
                except EmitterError:
                    self.running = False
                    if attempt:
                        raise

    def stop(self, reason: str = "from the page"):
        """Everything dark, and nothing waiting to start."""
        self.disarm()
        with self.lock:
            if self.serial is None:
                return
            self.running, self.by_arm = False, False
            self._ask("STOP")
            self._write("stop", reason=reason)

    def set(self, on):
        """These LEDs on, the rest off, now, by hand."""
        mask = schemes.mask_of(int(led) for led in on)
        with self.lock:
            if mask >> max(self.leds, 1):
                raise EmitterError(f"there are {self.leds} LEDs (0 to {self.leds - 1})")
            self.disarm()
            self.running, self.by_arm, self.scheme = False, False, None
            self._ask(f"SET {mask:X}")

    def let_out(self, count: int | None):
        """A growing vine: only its first `count` LEDs, those that have left the tip, light from now on (None: all).
        What plays keeps its time, so an LED let out joins the others in step."""
        with self.lock:
            if self.serial is None:
                raise EmitterError("the emitter is not connected")
            if count is not None and not 0 <= count <= self.leds:
                raise EmitterError(f"there are {self.leds} LEDs")
            mask = (1 << (schemes.MAX_LEDS if count is None else count)) - 1
            try:
                self._ask(f"GATE {mask:X}")
            except EmitterError as error:
                if "unknown command" in str(error):
                    raise EmitterError("the Mega runs an older sketch, which lights every LED: upload shape/transmitter/mega_emitter again") from error
                raise
            self.out = count
            self._write("out", count=count, leds=self.leds)

    def arm(self, scheme: dict, after_s: float, reason: str = ""):
        """Start the scheme `after_s` from now (a Start's "map first, then flash"); everything dark until then."""
        after_s = max(0.0, float(after_s))
        with self.lock:
            if self.serial is None:
                raise EmitterError("the emitter is not connected")
            if max(scheme["leds"]) >= self.leds:
                raise EmitterError(f"the scheme uses LED {max(scheme['leds'])}, and there are {self.leds} (0 to {self.leds - 1})")
            self.stop("armed: dark until the scheme starts")
            timer = threading.Timer(after_s, self._fire)
            timer.daemon = True
            self.timer, self.armed = timer, (scheme, time.time() + after_s)
            self._write("armed", scheme=scheme, after_s=after_s, reason=reason)
            timer.start()

    def _fire(self):
        with self.lock:
            if self.armed is None or threading.current_thread() is not self.timer:
                return
            scheme, _ = self.armed
            self.timer = self.armed = None
            try:
                self.play(scheme, "the wait after Start is over", by_arm=True)
            except EmitterError as error:
                self.error = f"the armed scheme did not start: {error}"
                self._write("stop", reason=self.error)

    def disarm(self):
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = self.armed = None
                self._write("disarmed")

    def run_ended(self):
        """A run's capture is closing: what a Start armed or started ends with it."""
        try:
            if self.armed or (self.by_arm and self.running):
                self.stop("the run ended")
        except EmitterError as error:
            self.error = str(error)

    def status(self) -> dict:
        now = time.time()
        return dict(connected=self.serial is not None, port=self.port, firmware=self.firmware, leds=self.leds,
                    driver=self.driver, running=self.running, on=self._on(self.mask), out=self.out,
                    scheme=self.scheme and dict(name=self.scheme["name"], params=self.scheme["params"], leds=self.scheme["leds"],
                                                cycle_ms=self.scheme["cycle_ms"], text=schemes.describe(self.scheme)),
                    armed=self.armed and dict(text=schemes.describe(self.armed[0]), in_s=round(max(0.0, self.armed[1] - now), 1)),
                    clock=dict(offset_s=self.offset, rate=self.rate, rtt_ms=self.rtt and round(1000 * self.rtt, 2)),
                    log=self.session and self.session.path.relative_to(ROOT).as_posix(), error=self.error, ports=ports())


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?", default="auto", help="the Mega's serial port, auto (the default) or sim")
    ap.add_argument("--leds", type=int, help="how many LEDs are on the chain (default: as set last, or 20)")
    ap.add_argument("--pin", type=int, help="the chain's data pin (default: as set last, or 6)")
    a = ap.parse_args()
    began = time.time()

    def say(**record):
        if record["action"] == "state":
            print(f"  {record['host_time'] - began:7.3f} s  on {record['on'] or 'none'}"
                  f"  (heard {1000 * (record['arrived'] - record['host_time']):.1f} ms after)")
        elif record["action"] in ("lost", "stop", "start"):
            print(f"  {record['action']}: {record.get('reason') or record.get('scheme', '')}")

    global SETTINGS
    SETTINGS = SETTINGS.with_name("emitter.check.json") if a.port == "sim" else SETTINGS       # a pretend board is not the wiring to keep
    emitter = Emitter(sink=say, log=False)
    try:
        emitter.connect(a.port)
        if a.leds or a.pin is not None:
            emitter.setup({k: v for k, v in (("kind", "ws"), ("count", a.leds), ("pin", a.pin)) if v is not None})
        status = emitter.status()
        print(f"{status['firmware']} on {status['port']}: {status['leds']} LEDs, wiring {status['driver']}")
        print(f"clocks: an answer takes {status['clock']['rtt_ms']} ms there and back")
        print("each LED in turn:")
        emitter.play(schemes.build("sequence", range(emitter.leds), on_ms=500, off_ms=100, repeat=1), "checking the board")
        time.sleep(0.6 * emitter.leds + 0.5)
        print("all together, three times:")
        emitter.play(schemes.build("together", range(emitter.leds), on_ms=500, off_ms=500, repeat=3), "checking the board")
        time.sleep(3.5)
        clock = emitter.status()["clock"]
        print(f"the Mega's clock runs {abs(1 / clock['rate'] - 1) * 100:.3f}% {'fast' if clock['rate'] < 1 else 'slow'} by the PC's")
    except EmitterError as error:
        raise SystemExit(f"emitter: {error}")
    finally:
        emitter.close()
        if a.port == "sim":
            SETTINGS.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
