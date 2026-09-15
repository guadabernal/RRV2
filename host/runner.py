#!/usr/bin/env python3
"""Trial runner — phase state machine + live CSV writer.

A trial is metadata plus an ordered phase list loaded from
configs/trials/*.yaml (schema: README §"Trial YAML schema"). There is no hardcoded
tape path or LED path — they are the same machine with different phase lists.

Guarantees:
- CSV rows are appended and flushed per row; Ctrl-C or a LinkError mid-trial
  still closes the CSV cleanly and writes the meta.json sidecar (then exits
  non-zero for the error case).
- Config columns come from the FRAME HEADER (silicon truth), never from what
  the runner intended to set.
- CSVs carry raw zone indices; orientation is applied only at plot/analysis.
- After each capture the runner diffs against the most recent capture with a
  different scene_state and prints a one-line change summary — the substitute
  for a live view. No significant change on a scene-changing phase offers
  [r]etry / [c]ontinue / [a]bort before anything is written.
- Drift bracketing: a short capture before the first phase and (after a
  restore prompt) after the last; if they disagree beyond thresholds, every
  row's drift_flag is set to 1 in a post-pass — flagged, never discarded.

Usage:
  python runner.py ../configs/trials/tape_pilot.yaml [--port P] [--trial-id ID]
                   [--autopilot] [--force] [--synth]

--synth runs the whole trial against the synthetic device (tests/synth_device
.py) — prompts, countdowns, change summaries, CSV, sidecar, everything except
photons. The cheapest full rehearsal available before the hardware exists.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import yaml

import link as linkmod
import protocol

BASE_DIR = Path(__file__).resolve().parents[1]          # marker_study/
DATA_DIR = BASE_DIR / "data"
ORIENTATION_JSON = BASE_DIR / "configs" / "orientation.json"

ZONES = 64
TARGETS = 2

META_COLS = [
    "trial_id", "phase_name", "phase_index", "scene_state", "marker_type",
    "drift_flag", "led_state", "led_duty", "led_transition", "distance_m",
    "bearing", "yaw_deg", "lighting", "sharpener", "target_order",
    "ranging_mode", "integration_ms", "ranging_freq", "seq", "esp_ms",
    "host_ts", "silicon_temp", "tag",
]


def zone_cols() -> list[str]:
    cols = []
    for i in range(ZONES):
        cols += [f"z{i}_amb", f"z{i}_spads", f"z{i}_ntgt"]
    for i in range(ZONES):
        for j in range(TARGETS):
            cols += [f"z{i}_t{j}_sig", f"z{i}_t{j}_sigma", f"z{i}_t{j}_dist",
                     f"z{i}_t{j}_status", f"z{i}_t{j}_refl"]
    return cols


CSV_COLS = META_COLS + zone_cols()

VALID_SCENE_STATES = {"S0", "S1", "S2", "S3"}
VALID_PHASE_TYPES = {"manual", "led_on", "led_off", "set_config", "config_sweep"}

DEFAULTS = {"capture_frames": 30, "settle_s": 0.5, "countdown_s": 30}


class TrialConfigError(Exception):
    pass


# ---------------------------------------------------------------------------
# trial loading / validation / expansion
# ---------------------------------------------------------------------------

def load_trial(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or "trial" not in doc or "phases" not in doc:
        raise TrialConfigError(f"{path}: needs top-level 'trial' and 'phases'")

    trial = doc["trial"]
    trial.setdefault("marker_type", "none")
    for key in ("distance_m", "bearing_deg", "yaw_deg"):
        trial.setdefault(key, 0.0)
    trial.setdefault("lighting", "")

    defaults = dict(DEFAULTS, **doc.get("defaults", {}))
    doc["defaults"] = defaults
    doc.setdefault("setup_commands", [])
    if not isinstance(doc["setup_commands"], list) or not all(isinstance(x, str) for x in doc["setup_commands"]):
        raise TrialConfigError(f"{path}: setup_commands must be a list of command strings")
    doc.setdefault("quick_report", None)
    doc.setdefault("assert", {})
    doc["assert"].setdefault("sig_floor_kcps", 80.0)
    doc["assert"].setdefault("amb_floor_kcps", 10.0)

    if "drift" in doc and doc["drift"] is not None:
        d = doc["drift"]
        d.setdefault("frames", 10)
        d.setdefault("sig_threshold_kcps", doc["assert"]["sig_floor_kcps"])
        d.setdefault("amb_threshold_kcps", doc["assert"]["amb_floor_kcps"])
        d.setdefault("prompt_post",
                     "Restore the scene to how it was at trial start.")

    for i, ph in enumerate(doc["phases"]):
        where = f"{path} phase[{i}] ({ph.get('name', '?')})"
        if ph.get("type") not in VALID_PHASE_TYPES:
            raise TrialConfigError(f"{where}: type must be one of {sorted(VALID_PHASE_TYPES)}")
        if ph.get("scene_state") not in VALID_SCENE_STATES:
            raise TrialConfigError(f"{where}: scene_state must be one of {sorted(VALID_SCENE_STATES)}")
        if "name" not in ph or "tag" not in ph:
            raise TrialConfigError(f"{where}: needs 'name' and 'tag'")
        if ph["type"] == "set_config" and not ph.get("commands"):
            raise TrialConfigError(f"{where}: set_config needs 'commands'")
        if "expect" in ph and not isinstance(ph["expect"], dict):
            raise TrialConfigError(f"{where}: expect must be a mapping of frame-field names to values")
        if ph["type"] == "config_sweep":
            if not ph.get("variants"):
                raise TrialConfigError(f"{where}: config_sweep needs 'variants'")
            for v in ph["variants"]:
                if "suffix" not in v or not v.get("commands"):
                    raise TrialConfigError(f"{where}: each variant needs 'suffix' and 'commands'")
                _check_tag(f"{ph['tag']}-{v['suffix']}", where)
        else:
            _check_tag(ph["tag"], where)
    return doc


def _check_tag(tag: str, where: str):
    # Tags travel inside newline-delimited ASCII commands. Restrict them to a
    # portable printable subset so a tab/newline cannot become a second command.
    if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", tag):
        raise TrialConfigError(
            f"{where}: tag {tag!r} must match [A-Za-z0-9._-]+ (no spaces/control characters)")
    if len(tag.encode("ascii")) > protocol.TAG_MAX:
        raise TrialConfigError(f"{where}: tag {tag!r} exceeds {protocol.TAG_MAX} bytes")


def expand_phases(doc: dict) -> list[dict]:
    """Flatten config_sweep phases into concrete capture units."""
    out = []
    d = doc["defaults"]
    for ph in doc["phases"]:
        base = {
            "capture_frames": ph.get("capture_frames", d["capture_frames"]),
            "settle_s": ph.get("settle_s", d["settle_s"]),
            "countdown_s": ph.get("countdown_s", d["countdown_s"]),
            "scene_state": ph["scene_state"],
            "overrides": {k: ph[k] for k in ("distance_m", "bearing_deg", "yaw_deg", "lighting") if k in ph},
            "expect": dict(ph.get("expect", {})),
        }
        if ph["type"] == "config_sweep":
            n = len(ph["variants"])
            for k, v in enumerate(ph["variants"]):
                out.append(dict(base,
                                name=f"{ph['name']}[{v['suffix']}]",
                                type="set_config",
                                tag=f"{ph['tag']}-{v['suffix']}",
                                commands=list(v["commands"]),
                                sweep_member=True,
                                restore=list(ph.get("restore", [])) if k == n - 1 else []))
        else:
            out.append(dict(base, name=ph["name"], type=ph["type"], tag=ph["tag"],
                            commands=list(ph.get("commands", [])),
                            prompt=ph.get("prompt", ""), sweep_member=False,
                            restore=[]))
    return out


# ---------------------------------------------------------------------------
# interaction helpers
# ---------------------------------------------------------------------------

def _enter_or_timeout(seconds: float) -> None:
    """Countdown that Enter cuts short. Falls back to a plain input() prompt
    where non-blocking stdin isn't available."""
    if seconds <= 0:
        return
    if not (hasattr(sys.stdin, "isatty") and sys.stdin.isatty()):
        # Non-interactive stdin (piped or at EOF, e.g. an in-session `!` run):
        # Enter can never arrive, and select() reports an EOF fd as readable,
        # which would cut the countdown to zero and capture before the operator
        # has done the prompted action. Wait out the full window instead.
        print(f"  stdin is non-interactive: capturing in {seconds:.0f}s — do the prompted action NOW",
              flush=True)
        time.sleep(seconds)
        return
    try:
        if os.name == "posix":
            import select
            end = time.monotonic() + seconds
            while True:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    print()
                    return
                print(f"\r  capturing in {int(remaining) + 1:3d}s — Enter to start now ", end="", flush=True)
                r, _, _ = select.select([sys.stdin], [], [], min(1.0, remaining))
                if r:
                    if sys.stdin.readline() == "":
                        # stdin hit EOF mid-run: no Enter is coming — wait out
                        # the remaining window so the prompted action can happen.
                        print(f"\n  stdin closed: waiting the remaining {remaining:.0f}s", flush=True)
                        time.sleep(max(0.0, end - time.monotonic()))
                        return
                    print()
                    return
        else:
            import msvcrt
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                remaining = end - time.monotonic()
                print(f"\r  capturing in {int(remaining) + 1:3d}s — Enter to start now ", end="", flush=True)
                t0 = time.monotonic()
                while time.monotonic() - t0 < min(1.0, remaining):
                    if msvcrt.kbhit() and msvcrt.getwch() in "\r\n":
                        print()
                        return
                    time.sleep(0.05)
            print()
    except (OSError, ValueError):
        try:
            input(f"  (countdown unavailable) press Enter when ready [{seconds:.0f}s suggested]: ")
        except EOFError:
            print(f"\n  stdin unavailable: waiting {seconds:.0f}s instead", flush=True)
            time.sleep(seconds)


# ---------------------------------------------------------------------------
# the runner
# ---------------------------------------------------------------------------

class TrialAbort(Exception):
    pass


class TrialRunner:
    def __init__(self, lk: linkmod.Link, doc: dict, out_dir: Path,
                 trial_id: str, autopilot: bool = False):
        self.lk = lk
        self.doc = doc
        self.trial = doc["trial"]
        self.out_dir = out_dir
        self.trial_id = trial_id
        self.autopilot = autopilot

        self.csv_path = out_dir / "frames.csv"
        self.meta_path = out_dir / "meta.json"
        self._csv_file = None
        self._csv = None
        self._rows_written = 0
        # every accepted capture, in order: (scene_state, name, med_sig, med_amb)
        # — the change assertion diffs against the most recent entry with a
        # DIFFERENT scene state (and matching resolution)
        self._history: list[tuple] = []
        self._phase_summaries = []
        self._drift = {"evaluated": False, "flagged": False}
        self._status = "running"
        self._error = None
        self._integrity = {
            "captures_validated": 0,
            "sequence_gaps": 0,
            "duplicate_or_reversed_sequences": 0,
            "phase_state_errors": [],
            "transition_frames_discarded": 0,
        }

    # -- lifecycle -----------------------------------------------------------
    def run(self) -> int:
        """Returns a process exit code."""
        if self.out_dir.exists() and any(self.out_dir.iterdir()):
            print(f"[runner] REFUSING to overwrite non-empty output directory: {self.out_dir}",
                  file=sys.stderr)
            return 2
        self.out_dir.mkdir(parents=True, exist_ok=True)
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        banner = self.lk.wait_banner()
        linkmod.print_banner(banner)

        try:
            nbtgt = int(banner.get("nb_target_per_zone", "0"))
        except ValueError:
            nbtgt = 0
        if nbtgt not in (1, 2):
            print("[runner] REFUSING to run: firmware must report one or two targets per zone.",
                  file=sys.stderr)
            return 2
        if nbtgt == 1:
            print("[runner] quick-test mode: one target per zone; target-1 CSV columns will be blank.")
        if banner.get("sensor_online") != "1":
            print("[runner] REFUSING to run: sensor offline (banner sensor_online=0).",
                  file=sys.stderr)
            return 2
        has_led_phase = any(ph.get("type") in {"led_on", "led_off"} or
                            any(str(cmd).upper().startswith("LED ") for cmd in ph.get("commands", []))
                            for ph in self.doc["phases"])
        if has_led_phase and banner.get("led_pwm_ok") == "0":
            print("[runner] REFUSING LED trial: firmware reports led_pwm_ok=0.", file=sys.stderr)
            return 2

        self._open_csv()
        self._write_meta(banner, started, ended=None)  # partial sidecar up front

        exit_code = 0
        try:
            if self.doc.get("setup_commands"):
                print("\n[runner] applying deterministic trial setup:")
                self._run_commands(self.doc["setup_commands"])
            drift_cfg = self.doc.get("drift")
            pre = post = None
            if drift_cfg:
                print(f"\n[runner] drift bracket: capturing {drift_cfg['frames']} frames of the starting scene")
                pre = self._capture_simple("drift_pre", drift_cfg["frames"])

            for idx, ph in enumerate(expand_phases(self.doc)):
                self._run_phase(idx, ph)

            if drift_cfg:
                self._prompt(drift_cfg["prompt_post"], countdown_s=0 if self.autopilot else 15)
                post = self._capture_simple("drift_post", drift_cfg["frames"])
                self._evaluate_drift(drift_cfg, pre, post)

            self._status = "completed"
        except KeyboardInterrupt:
            self._status = "aborted_keyboard"
            print("\n[runner] interrupted — closing CSV and writing sidecar...")
            exit_code = 130
        except TrialAbort as e:
            self._status = "aborted_user"
            self._error = str(e)
            print(f"\n[runner] aborted: {e}")
            exit_code = 3
        except linkmod.LinkError as e:
            self._status = "aborted_link_error"
            self._error = str(e)
            print(f"\n[runner] LINK ERROR mid-trial: {e}", file=sys.stderr)
            exit_code = 1
        except Exception as e:  # anything unexpected: record it truthfully in the sidecar
            self._status = "aborted_error"
            self._error = f"{type(e).__name__}: {e}"
            import traceback
            traceback.print_exc()
            exit_code = 4
        finally:
            try:
                self._teardown_device()
            except BaseException:  # a second Ctrl-C here must not skip the CSV close + sidecar
                print("[runner] teardown interrupted — still closing CSV + sidecar",
                      file=sys.stderr)
            self._close_csv()
            ended = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._write_meta(banner, started, ended)
            print(f"[runner] {self._rows_written} rows -> {self.csv_path}")
            print(f"[runner] sidecar -> {self.meta_path}")
        return exit_code

    def _teardown_device(self):
        """Best-effort: never leave the LED lit or a stale tag behind."""
        for cmd in ("LED BLINK 0", "LED OFF", "TAG"):
            try:
                self.lk.command(cmd, timeout=1)
            except Exception:
                pass

    # -- phase machinery -----------------------------------------------------
    def _run_commands(self, commands: list[str]):
        for cmd in commands:
            print(f"[runner] {cmd} -> {self.lk.command(cmd)}")

    def _run_phase(self, idx: int, ph: dict):
        print(f"\n=== phase {idx}: '{ph['name']}' [{ph['scene_state']}] "
              f"type={ph['type']} tag={ph['tag']} ===")

        while True:  # retry loop
            if ph["type"] == "manual":
                self._prompt(ph.get("prompt") or "Arrange the scene.", ph["countdown_s"])
            elif ph["type"] == "led_on":
                print(f"[runner] LED ON -> {self.lk.command('LED ON')}")
            elif ph["type"] == "led_off":
                print(f"[runner] LED OFF -> {self.lk.command('LED OFF')}")
            elif ph["type"] == "set_config":
                self._run_commands(ph["commands"])

            frames = []
            if ph["capture_frames"] > 0:
                self.lk.command(f"TAG {ph['tag']}")
                if ph["settle_s"] > 0:
                    self.lk.drain(ph["settle_s"])
                frames = self._read_stable_frames(ph["capture_frames"])
                self._validate_frames(ph, frames)

            verdict = self._assert_change(ph, frames) if frames else "skip"
            if verdict == "retry":
                continue
            if verdict == "abort":
                raise TrialAbort(f"user aborted at phase '{ph['name']}'")
            break

        for f in frames:
            self._write_row(ph["name"], idx, ph["scene_state"], ph["overrides"], f)
        if ph.get("restore"):
            print("[runner] sweep restore:")
            self._run_commands(ph["restore"])

    def _read_stable_frames(self, n: int):
        """Return *n* non-transition frames, refilling after discarded rows.

        A real sensor may still deliver the conservative post-switch frame
        after the nominal settle delay.  It is known-contaminated data, not a
        reason to throw away the entire quick trial.
        """
        accepted = []
        first = True
        deadline = time.monotonic() + max(30.0, n * 0.75)
        while len(accepted) < n:
            remaining = n - len(accepted)
            timeout = max(0.2, deadline - time.monotonic())
            if timeout <= 0.2 and time.monotonic() >= deadline:
                raise linkmod.LinkError(
                    f"timed out collecting {n} stable frames; got {len(accepted)}")
            batch = self.lk.read_frames(remaining, timeout=timeout, fresh=first)
            first = False
            stable = [f for f in batch if not f.led_transition]
            dropped = len(batch) - len(stable)
            if dropped:
                self._integrity["transition_frames_discarded"] += dropped
                print(f"[runner] discarded {dropped} LED-transition frame(s); refilling")
            accepted.extend(stable)
        return accepted[:n]

    def _validate_frames(self, ph: dict, frames):
        """Abort rather than silently labelling frames with the wrong phase.

        The frame header is the authority. Tags, LED state, configuration
        stability, and within-capture sequence continuity are checked here.
        """
        if not frames:
            raise TrialAbort(f"phase '{ph['name']}' produced no frames")
        errors = []
        if any(f.tag != ph["tag"] for f in frames):
            got = sorted({f.tag for f in frames})
            errors.append(f"tag mismatch: expected {ph['tag']!r}, got {got}")
        transition_count = sum(bool(f.led_transition) for f in frames)
        if transition_count:
            errors.append(f"{transition_count} LED-transition frame(s) survived settling")

        expected = dict(ph.get("expect", {}))
        if ph["type"] == "led_on":
            expected.setdefault("led_state", 1)
        elif ph["type"] == "led_off":
            expected.setdefault("led_state", 0)
        allowed = {
            "protocol_version", "resolution", "targets_per_zone", "led_state",
            "led_duty", "sharpener", "target_order", "ranging_mode",
            "integration_ms", "ranging_freq",
        }
        unknown = set(expected) - allowed
        if unknown:
            errors.append(f"unknown expect field(s): {sorted(unknown)}")
        for key, want in expected.items():
            if key not in allowed:
                continue
            got = sorted({getattr(f, key) for f in frames})
            if got != [want]:
                errors.append(f"{key}: expected {want!r}, got {got!r}")

        stable_fields = ("resolution", "targets_per_zone", "led_state", "led_duty",
                         "sharpener", "target_order", "ranging_mode",
                         "integration_ms", "ranging_freq")
        for key in stable_fields:
            got = {getattr(f, key) for f in frames}
            if len(got) != 1:
                errors.append(f"{key} changed within capture: {sorted(got)}")

        seqs = [int(f.seq) for f in frames]
        for a, b in zip(seqs, seqs[1:]):
            if b <= a:
                self._integrity["duplicate_or_reversed_sequences"] += 1
                errors.append(f"sequence not increasing: {a} -> {b}")
            elif b != a + 1:
                self._integrity["sequence_gaps"] += b - a - 1
                errors.append(f"sequence gap inside capture: {a} -> {b}")

        if errors:
            self._integrity["phase_state_errors"].append(
                {"phase": ph["name"], "errors": errors})
            raise TrialAbort(f"phase '{ph['name']}' failed frame validation: " + "; ".join(errors))
        self._integrity["captures_validated"] += 1

    def _capture_simple(self, name: str, n: int):
        """Drift bracket: capture without prompts, written with scene_state DRIFT."""
        self.lk.command(f"TAG {name}")
        self.lk.drain(0.3)
        frames = self.lk.read_frames(n, timeout=max(20.0, n * 0.5))
        idx = -1 if name == "drift_pre" else 9999
        for f in frames:
            self._write_row(name, idx, "DRIFT", {}, f)
        med = _medians(frames)
        self._phase_summaries.append({"name": name, "frames": len(frames)})
        return med

    def _prompt(self, text: str, countdown_s: float):
        print(f"\n>>> {text}")
        if not self.autopilot:
            _enter_or_timeout(countdown_s)

    # -- change assertion ----------------------------------------------------
    def _assert_change(self, ph: dict, frames) -> str:
        """Print the one-line post-phase summary; return continue|retry|abort.

        Reference = the most recent accepted capture with a DIFFERENT scene
        state (per README §"Trial YAML schema"); captures at another resolution are skipped so a
        RES change mid-trial resets the baseline instead of crashing on a
        shape mismatch."""
        med_sig, med_amb = _medians(frames)
        a = self.doc["assert"]

        ref = next((h for h in reversed(self._history)
                    if h[0] != ph["scene_state"] and h[2].shape == med_sig.shape),
                   None)
        if ref is None:
            print(f"phase '{ph['name']}' [{ph['scene_state']}]: {len(frames)} frames "
                  f"— no prior capture with a different scene state at this "
                  f"resolution; reference for later phases")
            self._history.append((ph["scene_state"], ph["name"], med_sig, med_amb))
            self._record_summary(ph, frames, None, None, [])
            return "continue"

        ref_state, ref_name, ref_sig, ref_amb = ref
        d_sig = med_sig - ref_sig
        d_amb = med_amb - ref_amb
        changed = np.where((np.abs(d_sig) > a["sig_floor_kcps"]) |
                           (np.abs(d_amb) > a["amb_floor_kcps"]))[0]
        peak_sig = float(d_sig[np.argmax(np.abs(d_sig))])
        peak_amb = float(d_amb[np.argmax(np.abs(d_amb))])

        line = (f"phase '{ph['name']}' [{ph['scene_state']}]: {len(frames)} frames, "
                f"change in zones {sorted(changed.tolist())} vs '{ref_name}',\n"
                f"  peak d_signal {peak_sig:.0f} kcps/SPAD, "
                f"peak d_ambient {peak_amb:.1f} kcps/SPAD")
        self._record_summary(ph, frames, peak_sig, peak_amb, changed.tolist())

        scene_changing = ph["type"] in ("manual", "led_on", "led_off") and not ph["sweep_member"]
        if len(changed) > 0 or not scene_changing:
            print(line + "  -> OK" if len(changed) else line + "  (config-only phase)")
        else:
            print(line + "  -> !! NO SIGNIFICANT CHANGE — was the marker/object actually in frame?")
            if not self.autopilot:
                try:
                    ans = input("  [r]etry phase / [c]ontinue anyway / [a]bort trial? ").strip().lower()
                except EOFError:
                    print("\n  stdin is non-interactive: continuing anyway — the frames are "
                          "recorded; judge them in the report.", flush=True)
                    ans = "c"
                if ans == "r":
                    return "retry"
                if ans == "a":
                    return "abort"

        self._history.append((ph["scene_state"], ph["name"], med_sig, med_amb))
        return "continue"

    def _record_summary(self, ph, frames, peak_sig, peak_amb, changed):
        self._phase_summaries.append({
            "name": ph["name"], "tag": ph["tag"], "scene_state": ph["scene_state"],
            "frames": len(frames), "peak_d_signal_kcps": peak_sig,
            "peak_d_ambient_kcps": peak_amb, "changed_zones": changed,
        })

    # -- drift ---------------------------------------------------------------
    def _evaluate_drift(self, cfg, pre, post):
        pre_sig, pre_amb = pre
        post_sig, post_amb = post
        if pre_sig.shape != post_sig.shape:
            self._drift = {"evaluated": False, "flagged": False,
                           "note": "resolution changed between brackets — not comparable"}
            print("[runner] drift check SKIPPED: resolution changed between brackets")
            return
        d_sig = float(np.max(np.abs(post_sig - pre_sig)))
        d_amb = float(np.max(np.abs(post_amb - pre_amb)))
        flagged = d_sig > cfg["sig_threshold_kcps"] or d_amb > cfg["amb_threshold_kcps"]
        self._drift = {"evaluated": True, "flagged": bool(flagged),
                       "max_d_signal_kcps": d_sig, "max_d_ambient_kcps": d_amb,
                       "sig_threshold_kcps": cfg["sig_threshold_kcps"],
                       "amb_threshold_kcps": cfg["amb_threshold_kcps"]}
        if flagged:
            print(f"[runner] !! DRIFT: pre/post brackets disagree "
                  f"(d_sig {d_sig:.0f}, d_amb {d_amb:.1f} kcps/SPAD) — "
                  f"setting drift_flag=1 on every row")
            self._flag_all_rows()
        else:
            print(f"[runner] drift check OK (d_sig {d_sig:.0f}, d_amb {d_amb:.1f} kcps/SPAD)")

    def _flag_all_rows(self):
        """Post-pass: rewrite frames.csv with drift_flag=1. The original stays
        on disk until the replacement is complete."""
        self._close_csv()
        tmp = self.csv_path.with_suffix(".csv.tmp")
        col = CSV_COLS.index("drift_flag")
        with open(self.csv_path, newline="", encoding="utf-8") as src, \
             open(tmp, "w", newline="", encoding="utf-8") as dst:
            reader = csv.reader(src)
            writer = csv.writer(dst)
            writer.writerow(next(reader))  # header
            for row in reader:
                row[col] = "1"
                writer.writerow(row)
        os.replace(tmp, self.csv_path)

    # -- CSV -----------------------------------------------------------------
    def _open_csv(self):
        self._csv_file = open(self.csv_path, "w", newline="", encoding="utf-8")
        self._csv = csv.writer(self._csv_file)
        self._csv.writerow(CSV_COLS)
        self._csv_file.flush()

    def _close_csv(self):
        if self._csv_file and not self._csv_file.closed:
            self._csv_file.close()

    def _write_row(self, phase_name, phase_index, scene_state, overrides, f):
        t = self.trial
        row = [
            self.trial_id, phase_name, phase_index, scene_state,
            t["marker_type"], 0,
            f.led_state, f.led_duty, f.led_transition,
            overrides.get("distance_m", t["distance_m"]),
            overrides.get("bearing_deg", t["bearing_deg"]),
            overrides.get("yaw_deg", t["yaw_deg"]),
            overrides.get("lighting", t["lighting"]),
            f.sharpener, f.target_order, f.ranging_mode, f.integration_ms,
            f.ranging_freq, f.seq, f.esp_millis,
            getattr(f, "host_ts", time.time()), f.silicon_temp, f.tag,
        ]
        z = f.resolution
        for i in range(ZONES):
            if i < z:
                row += [int(f.amb[i]), int(f.spads[i]), int(f.ntgt[i])]
            else:
                row += ["", "", ""]  # 4x4 capture: zones 16..63 don't exist
        for i in range(ZONES):
            for j in range(TARGETS):
                if i < z and j < f.targets_per_zone:
                    row += [int(f.sig[i, j]), int(f.sigma[i, j]), int(f.dist[i, j]),
                            int(f.status[i, j]), int(f.refl[i, j])]
                else:
                    row += ["", "", "", "", ""]
        self._csv.writerow(row)
        self._csv_file.flush()
        self._rows_written += 1

    # -- sidecar -------------------------------------------------------------
    def _write_meta(self, banner, started, ended):
        orientation = None
        if ORIENTATION_JSON.exists():
            with open(ORIENTATION_JSON, encoding="utf-8") as f:
                orientation = json.load(f)
        meta = {
            "trial_id": self.trial_id,
            "status": self._status,
            "error": self._error,
            "trial": self.doc["trial"],
            "defaults": self.doc["defaults"],
            "setup_commands": self.doc.get("setup_commands", []),
            "quick_report": self.doc.get("quick_report"),
            "assert": self.doc["assert"],
            "drift_config": self.doc.get("drift"),
            "phases_as_configured": self.doc["phases"],
            "banner": banner,
            "orientation": orientation,
            "git_commit": _git_commit(),
            "host": {"platform": platform.platform(),
                     "python": sys.version.split()[0]},
            "link_stats": self.lk.stats() if hasattr(self.lk, "stats") else None,
            "protocol_version": protocol.PROTOCOL_VERSION,
            "started_utc": started,
            "ended_utc": ended,
            "rows_written": self._rows_written,
            "drift": self._drift,
            "integrity": self._integrity,
            "phase_summaries": self._phase_summaries,
        }
        with open(self.meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, default=str)
            f.write("\n")


def _medians(frames):
    med_sig = np.median(np.stack([f.sig[:, 0] for f in frames]), axis=0)
    med_amb = np.median(np.stack([f.amb for f in frames]), axis=0)
    return med_sig, med_amb


def _git_commit():
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=BASE_DIR,
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except Exception:
        return None


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trial_yaml", type=Path)
    ap.add_argument("--port", help="serial port (default: auto-discover)")
    ap.add_argument("--trial-id", help="default: <yaml stem>_<timestamp>")
    ap.add_argument("--autopilot", action="store_true",
                    help="no prompts/countdowns; auto-continue on assertions (CI / synth runs)")
    ap.add_argument("--force", action="store_true",
                    help="legacy compatibility flag (one or two targets per zone are accepted)")
    ap.add_argument("--synth", action="store_true",
                    help="rehearse against the synthetic device — no hardware, no "
                         "pyserial needed; a demo tape/LED marker appears on 's3' tags")
    args = ap.parse_args()

    try:
        doc = load_trial(args.trial_yaml)
    except (TrialConfigError, OSError, yaml.YAMLError) as e:
        raise SystemExit(f"[runner] bad trial config: {e}")
    doc["force"] = args.force

    trial_id = args.trial_id or \
        f"{args.trial_yaml.stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    out_dir = DATA_DIR / trial_id

    try:
        if args.synth:
            sys.path.insert(0, str(Path(__file__).resolve().parent / "tests"))
            from synth_device import DEMO_SCENE_BY_TAG, SynthDevice
            lk = linkmod.Link(transport=SynthDevice(scene_by_tag=DEMO_SCENE_BY_TAG))
            print(f"[runner] SYNTHETIC device — full rehearsal, no hardware | trial: {trial_id}")
        else:
            lk = linkmod.Link(args.port)
            print(f"[runner] port: {lk.port} | trial: {trial_id}")
        with lk:
            runner = TrialRunner(lk, doc, out_dir, trial_id, autopilot=args.autopilot)
            sys.exit(runner.run())
    except linkmod.LinkError as e:
        raise SystemExit(f"[runner] {e}")


if __name__ == "__main__":
    main()
