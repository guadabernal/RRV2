"""The emitter's schemes and its link, against the pretend Mega (rrv2/emitters/). python -m pytest tests"""
from __future__ import annotations

from pathlib import Path
import socket
import sys
import threading
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.emitters import link, schemes  # noqa: E402
from rrv2.sensing.beacons import Patterns  # noqa: E402


def test_schemes():
    sequence = schemes.build("sequence", range(4), on_ms=300, off_ms=200, flashes=3)
    assert len(sequence["steps"]) == 4 * 3 * 2 and sequence["cycle_ms"] == 4 * 3 * 500
    assert [mask for mask, _ in sequence["steps"][:8]] == [1, 0, 1, 0, 1, 0, 2, 0]
    codes = schemes.build("codes", [0, 2, 7])
    assert codes["codes"]["2"] == "111000001100000" and len(codes["steps"]) == 15      # as the Uno sketches of 2026-11-23 sent it
    for bit, (mask, ms) in enumerate(codes["steps"]):
        assert ms == 500 and [mask >> led & 1 for led in (0, 2, 7)] == [int(codes["codes"][str(led)][bit]) for led in (0, 2, 7)]
    every = schemes.frames(32)
    assert len(set(every)) == 32 and all("111" not in f[4:] and f.count("1") % 2 == 1 for f in every)
    assert schemes.dark_s(schemes.build("codes", range(5))) == 4.5
    for wrong in (dict(name="single", leds=[0, 1]), dict(name="sequence", leds=[0], on_ms=20), dict(name="codes", leds=[40]),
                  dict(name="sequence", leds=range(32), flashes=10), dict(name="nonsense", leds=[0]), dict(name="words", leds=[7], book=6)):
        with pytest.raises(ValueError):
            schemes.build(wrong.pop("name"), wrong.pop("leds"), **wrong)


def test_words_are_apart_at_every_turn():
    for count, least in ((6, 3), (32, 2)):
        book = schemes.words(count)
        assert len(book) == count and len(book[0]) == schemes.WORD_BITS and schemes.apart(book) >= least
        for word in book:
            twice = word * 2
            assert "1" * (schemes.WORD_LIT + 1) not in twice and "0" * (schemes.WORD_DARK + 1) not in twice and 2 * word.count("1") >= len(word)
    scheme = schemes.build("words", [0, 2, 5])
    assert scheme["params"] == dict(bit_ms=schemes.WORD_BIT_MS, bits=schemes.WORD_BITS, book=6, repeat=0) and scheme["cycle_ms"] == 3900
    assert schemes.book_of(scheme) == {str(led): word for led, word in enumerate(schemes.words(6))}
    patterns = Patterns.of_scheme(scheme)
    assert patterns.readable and patterns.in_step and not Patterns.of_scheme(schemes.build("sequence", range(4), flashes=3)).readable


def test_link_plays_and_records(monkeypatch, tmp_path):
    monkeypatch.setattr(link, "SETTINGS", tmp_path / "emitter.local.json")
    records = []
    emitter = link.Emitter(sink=lambda **r: records.append(r), log=False)
    emitter.connect("sim")
    try:
        assert emitter.leds == 20 and records[-1]["action"] == "snapshot"
        emitter.play(schemes.build("sequence", range(3), on_ms=200, off_ms=100, repeat=2))
        time.sleep(2.2)
        assert not emitter.running and emitter.status()["on"] == []
        states = [r for r in records if r["action"] == "state" and r["source"] == "sequence"]
        assert [r["on"] for r in states] == ([[0], [], [1], [], [2], []] * 2)[:len(states)] + [[]] * (len(states) > 12)
        times = [r["host_time"] for r in states[:12]]
        assert all(abs(b - a - want) < 0.02 for a, b, want in zip(times, times[1:], [0.2, 0.1] * 6))     # the Mega keeps the time
        assert all(-0.001 <= r["arrived"] - r["host_time"] < 0.05 for r in states)
        assert [r["action"] for r in records if r["action"] in ("scheme", "start", "stop")] == ["scheme", "start", "stop"]
        emitter.set([1, 3])
        time.sleep(0.1)
        assert emitter.status()["on"] == [1, 3]
        emitter.arm(schemes.build("together", range(5), on_ms=200, off_ms=200), 0.4)
        assert emitter.status()["on"] == [] and emitter.status()["armed"]
        time.sleep(1.0)
        assert emitter.running and emitter.status()["scheme"]["name"] == "together"
        emitter.run_ended()
        time.sleep(0.2)
        assert not emitter.running and emitter.status()["on"] == []
        with pytest.raises(link.EmitterError):
            emitter.play(schemes.build("single", [25]))
        emitter.setup(dict(kind="pins", pins=[22, 23, 24]))
        assert emitter.leds == 3
    finally:
        emitter.close()


def test_link_over_a_real_serial_stream(monkeypatch, tmp_path):
    """The same through pyserial (a socket:// port), the board's lines arriving a few bytes at a time, as a serial
    port hands them over: a line cut by the read's wait must still come out whole."""
    monkeypatch.setattr(link, "SETTINGS", tmp_path / "emitter.local.json")
    board, server = link.SimulatedMega(), socket.create_server(("127.0.0.1", 0))

    def bridge():
        peer, _ = server.accept()
        peer.settimeout(0.01)

        def down():
            while board.open:
                line = board.readline()
                for i in range(0, len(line), 7):        # in pieces, with the read's wait running out between some of them
                    peer.sendall(line[i:i + 7])
                    time.sleep(0.0005 if i % 14 else 0.12 * (len(line) > 30 and i == 14))
        threading.Thread(target=down, daemon=True).start()
        while board.open:
            try:
                data = peer.recv(256)
            except TimeoutError:
                continue
            except OSError:
                break
            if not data:
                break
            board.write(data)

    threading.Thread(target=bridge, daemon=True).start()
    records = []
    emitter = link.Emitter(sink=lambda **r: records.append(r), log=False)
    emitter.connect(f"socket://127.0.0.1:{server.getsockname()[1]}")
    try:
        assert emitter.firmware == "rrv2-emitter sim" and emitter.leds == 20
        emitter.play(schemes.build("sequence", range(4), on_ms=150, off_ms=100, repeat=2))
        time.sleep(2.6)
        states = [r["on"] for r in records if r["action"] == "state" and r["source"] == "sequence"]
        assert states[:16] == [[0], [], [1], [], [2], [], [3], []] * 2, states
        assert not emitter.running and emitter.error == ""
    finally:
        emitter.close()
        board.close()
        server.close()
