#!/usr/bin/env python3
"""One-command launcher for the short tape/LED feasibility tests.

Examples (run from host/):
  python quick_test.py tape
  python quick_test.py both --synth   # offline rehearsal, no hardware
  python quick_test.py led --port /dev/cu.usbmodemXXXX
  python quick_test.py both
  python quick_test.py tape --show

Each run writes raw CSV/meta plus the quick figures in data/<trial_id>/.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import link as linkmod
from orient import ORIENTATION_JSON, run_wizard, save_orientation
from quick_report import generate_quick_report
from runner import DATA_DIR, TrialConfigError, TrialRunner, load_trial

BASE_DIR = Path(__file__).resolve().parents[1]
TRIAL_CONFIGS = {
    "tape": BASE_DIR / "configs" / "trials" / "quick_tape.yaml",
    "led": BASE_DIR / "configs" / "trials" / "quick_led.yaml",
}


def _ensure_orientation(port: str | None, reorient: bool, allow_uncalibrated: bool) -> int:
    """Create the host-side raw-zone transform before a real direction test.

    The wizard adds only three short captures but prevents a physically useful
    left/right result from being mislabeled because the Rx image and breakout
    mounting are mirrored/rotated relative to the raw array.
    """
    if ORIENTATION_JSON.exists() and not reorient:
        print(f"[quick_test] using saved orientation: {ORIENTATION_JSON}")
        return 0
    if allow_uncalibrated:
        print("[quick_test] WARNING: continuing without orientation calibration; "
              "signed bearing and bearing error will be provisional.")
        return 0

    print("\n[quick_test] DIRECTION CALIBRATION (~1-2 minutes)")
    print("Use the tape square as the compact target. This is required once per "
          "unchanged sensor mounting.")
    try:
        with linkmod.Link(port) as lk:
            print(f"[quick_test] orientation port: {lk.port}")
            banner = lk.wait_banner()
            if banner.get("sensor_online") != "1":
                raise linkmod.LinkError("sensor offline during orientation preflight")
            # Put the sensor and LED in the same deterministic state used by the
            # quick trials before observing the two corners.
            for cmd in ("LED BLINK 0", "LED OFF", "RES 64", "FREQ 10",
                        "MODE CONT", "SHARP 5", "ORDER STRONGEST"):
                reply = lk.command(cmd)
                if not reply.startswith("ACK"):
                    raise linkmod.LinkError(f"orientation setup failed: {cmd} -> {reply}")
            detected, _ = run_wizard(lk, SimpleNamespace(frames=7))
        if detected is None:
            print("[quick_test] orientation was not established (ambiguous or "
                  "rejected); no marker trial was started.", file=sys.stderr)
            return 2
        save_orientation(detected, 7)
        return 0
    except linkmod.LinkError as e:
        print(f"[quick_test] orientation failed: {e}", file=sys.stderr)
        return 1


def _run_one(kind: str, port: str | None, synth: bool, show: bool,
             targets_per_zone: int) -> tuple[int, Path | None]:
    try:
        doc = load_trial(TRIAL_CONFIGS[kind])
    except (OSError, TrialConfigError) as e:
        print(f"[quick_test] could not load {kind} plan: {e}", file=sys.stderr)
        return 2, None

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    trial_id = f"quick_{kind}_{stamp}"
    out_dir = DATA_DIR / trial_id

    try:
        if synth:
            tests_dir = Path(__file__).resolve().parent / "tests"
            sys.path.insert(0, str(tests_dir))
            from synth_device import QUICK_SCENE_BY_TAG, SynthDevice
            transport = SynthDevice(scene_by_tag=QUICK_SCENE_BY_TAG,
                                    targets_per_zone=targets_per_zone)
            lk = linkmod.Link(transport=transport)
            print(f"\n[quick_test] SYNTHETIC {kind} run -> {out_dir}")
        else:
            lk = linkmod.Link(port)
            print(f"\n[quick_test] {kind} run on {lk.port} -> {out_dir}")

        with lk:
            code = TrialRunner(lk, doc, out_dir, trial_id,
                               autopilot=synth).run()
        if code != 0:
            print(f"[quick_test] {kind} capture failed with exit code {code}", file=sys.stderr)
            return code, out_dir
        generate_quick_report(out_dir, show=show)
        return 0, out_dir
    except linkmod.LinkError as e:
        print(f"[quick_test] {e}", file=sys.stderr)
        return 1, out_dir
    except Exception as e:
        print(f"[quick_test] report/capture error: {type(e).__name__}: {e}", file=sys.stderr)
        return 4, out_dir


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("marker", choices=["tape", "led", "both"])
    ap.add_argument("--port", help="serial port; default is auto-discovery")
    ap.add_argument("--show", action="store_true",
                    help="open plot windows after each marker (default: save only)")
    ap.add_argument("--no-show", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--reorient", action="store_true",
                    help="rerun the two-corner direction calibration before real captures")
    ap.add_argument("--allow-uncalibrated", action="store_true",
                    help="skip orientation preflight; visibility maps remain useful, signed bearing is provisional")
    ap.add_argument("--synth", action="store_true", help="offline rehearsal")
    ap.add_argument("--synth-targets", type=int, choices=[1, 2], default=1,
                    help="synthetic banner target count (default: stock-library-like 1)")
    args = ap.parse_args()

    if not args.synth:
        code = _ensure_orientation(args.port, args.reorient, args.allow_uncalibrated)
        if code != 0:
            return code

    kinds = ["tape", "led"] if args.marker == "both" else [args.marker]
    outputs = []
    for kind in kinds:
        code, out = _run_one(kind, args.port, args.synth,
                             bool(args.show and not args.no_show), args.synth_targets)
        if out is not None:
            outputs.append(out)
        if code != 0:
            return code

    print("\n[quick_test] COMPLETE")
    for out in outputs:
        print(f"  {out}")
        print(f"    summary: {out / 'quick_summary.txt'}")
        print(f"    maps:    {out / 'quick_maps.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
