#!/usr/bin/env python3
"""M2 command-set contract tests, driven end-to-end through link.Link against
the synthetic device (the executable spec of the firmware).

Covers: ACK routing per verb, ERR on out-of-range args, the config read-back
path into frame headers, LED duty-memory semantics, the conservative
led_transition rule, blink behaviour, STOP/START, TAG case preservation, and
the one-ERR-per-overlong-line rule. Runnable standalone or under pytest.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serial_stub import ensure_serial
ensure_serial()

import link as linkmod
from synth_device import SynthDevice


def mklink(**kwargs):
    lk = linkmod.Link(transport=SynthDevice(**kwargs), print_logs=False)
    lk.wait_banner(timeout=5)
    return lk


def expect_err(lk, cmd, must_contain):
    try:
        reply = lk.command(cmd, timeout=5)
    except linkmod.LinkError as e:
        assert must_contain in str(e), (cmd, must_contain, str(e))
        return
    raise AssertionError(f"{cmd!r} unexpectedly succeeded: {reply!r}")


def test_ping_cfg_and_cmd_seq():
    lk = mklink()
    assert lk.command("PING") == "ACK PONG"
    cfg1 = lk.command("CFG")
    assert cfg1.startswith("ACK CFG ") and "res=64" in cfg1 and "freq=10" in cfg1
    assert "duty=255" in cfg1  # default commanded duty
    seq1 = int(cfg1.split("cmd_seq=")[1])
    cfg2 = lk.command("CFG")
    seq2 = int(cfg2.split("cmd_seq=")[1])
    assert seq2 > seq1  # accepted commands advance cmd_seq monotonically


def test_led_duty_memory():
    lk = mklink()
    assert lk.command("LED DUTY 128") == "ACK LED DUTY 128"
    assert lk.command("LED OFF") == "ACK LED OFF"          # does NOT clobber duty
    assert lk.command("LED ON") == "ACK LED ON"            # drives remembered duty
    cfg = lk.command("CFG")
    assert "duty=128" in cfg and "led=on" in cfg
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.led_duty == 128 and f.led_state == 1
    expect_err(lk, "LED DUTY 300", "0-255")
    expect_err(lk, "LED FLASH", "ON|OFF|DUTY")


def test_led_transition_conservative_rule():
    lk = mklink()
    frames = lk.read_frames(2, timeout=5, fresh=False)
    assert all(f.led_transition == 0 for f in frames)  # no LED change since boot
    lk.command("LED ON")
    frames = lk.read_frames(3, timeout=5, fresh=False)
    assert frames[0].led_transition == 1               # first frame after the change
    assert [f.led_transition for f in frames[1:]] == [0, 0]
    assert all(f.led_state == 1 for f in frames)


def test_led_blink_alternates_and_marks():
    lk = mklink()
    lk.command("LED BLINK 1")
    frames = lk.read_frames(6, timeout=5, fresh=False)
    states = [f.led_state for f in frames]
    # drive flips after each emitted frame -> strict alternation
    assert all(states[i] != states[i + 1] for i in range(len(states) - 1)), states
    # every frame after the first flip carries the conservative mark
    assert all(f.led_transition == 1 for f in frames[1:]), \
        [f.led_transition for f in frames]
    lk.command("LED BLINK 0")
    lk.read_frames(1, timeout=5, fresh=False)          # swallow the restore-transition frame
    frames = lk.read_frames(2, timeout=5, fresh=False)
    assert all(f.led_state == 0 for f in frames)       # steady state (never LED ON'd) restored


def test_config_dance_readback_reaches_headers():
    lk = mklink()
    assert lk.command("SHARP 20") == "ACK SHARP 20"
    assert lk.command("ORDER CLOSEST") == "ACK ORDER CLOSEST"
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.sharpener == 20 and f.target_order == 0
    expect_err(lk, "SHARP 100", "0-99")
    expect_err(lk, "ORDER SIDEWAYS", "CLOSEST|STRONGEST")


def test_integ_requires_auto_and_ceiling():
    lk = mklink()
    expect_err(lk, "INTEG 12", "MODE AUTO")            # rejected in continuous mode
    assert lk.command("MODE AUTO") == "ACK MODE AUTO"
    assert lk.command("INTEG 12") == "ACK INTEG 12"
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.ranging_mode == 1 and f.integration_ms == 12
    expect_err(lk, "INTEG 50", "2-24")                 # (1000/10 - 1) / 4 = 24
    assert lk.command("MODE CONT") == "ACK MODE CONT"
    expect_err(lk, "INTEG 12", "MODE AUTO")


def test_res_freq_ceilings_and_clamp():
    lk = mklink()
    expect_err(lk, "FREQ 30", "1-15")                  # 8x8 ceiling
    assert lk.command("RES 16") == "ACK RES 16 freq=10"
    assert lk.command("FREQ 30") == "ACK FREQ 30"
    reply = lk.command("RES 64")
    assert reply == "ACK RES 64 freq=15 (clamped from 30)", reply
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.resolution == 64 and f.ranging_freq == 15
    expect_err(lk, "RES 32", "16|64")


def test_tag_case_and_clear():
    lk = mklink()
    assert lk.command("TAG Tape_S3 covered") == "ACK TAG Tape_S3 covered"
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.tag == "Tape_S3 covered"                  # case + inner spaces preserved
    expect_err(lk, "TAG " + "x" * 33, "max 32")
    assert lk.command("TAG") == "ACK TAG (cleared)"
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.tag == ""


def test_stop_start():
    lk = mklink()
    assert lk.command("STOP") == "ACK STOP"
    try:
        lk.read_frames(1, timeout=0.3, fresh=False)
        raise AssertionError("frames arrived while STOPped")
    except linkmod.LinkError:
        pass
    assert lk.command("START") == "ACK START"
    assert len(lk.read_frames(2, timeout=5, fresh=False)) == 2


def test_overlong_line_single_err():
    lk = mklink()
    lk.ser.write(b"X" * 200 + b"\n")
    lk.drain(0.05)
    errs = [a for a in lk._acks if "too long" in a]
    assert len(errs) == 1, list(lk._acks)
    assert len(lk._acks) == 1, list(lk._acks)          # the line's tail produced nothing
    lk._acks.clear()
    assert lk.command("PING") == "ACK PONG"            # parser state fully recovered


def test_unknown_command():
    lk = mklink()
    expect_err(lk, "WARP 9", "unknown")


def test_malformed_numeric_tokens_rejected():
    # firmware parseLong requires strtol to consume the whole token; Python's
    # int() must not be more permissive (underscores are valid Python literals)
    lk = mklink()
    expect_err(lk, "SHARP 1_2", "0-99")
    expect_err(lk, "LED DUTY 2_55", "0-255")
    expect_err(lk, "SHARP twelve", "0-99")
    expect_err(lk, "FREQ 1 5", "1-15")


def test_integ_reclamped_on_freq_res_mode_changes():
    # PROTOCOL.md §4.3 must hold across FREQ/RES/MODE, not only at INTEG time
    lk = mklink()
    lk.command("MODE AUTO")
    lk.command("FREQ 2")
    assert lk.command("INTEG 100") == "ACK INTEG 100"   # legal at 2 Hz (ceiling 124)
    reply = lk.command("FREQ 15")
    assert reply == "ACK FREQ 15 integ=16 (clamped)", reply
    f = lk.read_frames(1, timeout=5, fresh=False)[0]
    assert f.integration_ms == 16 and f.ranging_freq == 15

    # RES path: current frequency is already 15 Hz; 4x4 keeps it and allows
    # integ up to 65, then RES 64 must re-clamp integration to 16.
    assert lk.command("RES 16") == "ACK RES 16 freq=15"
    assert lk.command("INTEG 60") == "ACK INTEG 60"
    reply = lk.command("RES 64")
    assert reply == "ACK RES 64 freq=15 integ=16 (clamped)", reply

    # MODE path: a stale large integ hidden by CONT is re-clamped on AUTO entry
    lk2 = mklink()
    lk2.command("MODE AUTO")
    lk2.command("FREQ 2")
    lk2.command("INTEG 100")
    lk2.command("MODE CONT")
    assert lk2.command("FREQ 15") == "ACK FREQ 15"      # no clamp in CONT
    reply = lk2.command("MODE AUTO")
    assert reply == "ACK MODE AUTO integ=16 (clamped)", reply


def test_integ_error_text_matches_resolution():
    # the rejection message must name the real period count (4 at 8x8, 1 at 4x4)
    lk = mklink()
    lk.command("MODE AUTO")
    expect_err(lk, "INTEG 50", "4 periods")
    lk.command("RES 16")
    lk.command("FREQ 30")
    expect_err(lk, "INTEG 40", "1 period")
    expect_err(lk, "INTEG 40", "2-32")                  # ceiling (1000/30-1)/1 = 32


if __name__ == "__main__":
    for fname, fn in sorted(globals().items()):
        if fname.startswith("test_"):
            fn()
    print("test_commands_offline: OK (ACK/ERR per verb, read-back into headers, "
          "LED duty memory, transition marking, blink, STOP/START, TAG, "
          "overlong-line discipline)")
