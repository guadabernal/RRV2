"""Which IR emitters each ToF zone sees: pulse-period IDs from the ambient IR every ToF frame carries.

Each emitter of the shape project sends a pulse about one slot long every P slots; P is its ID. The
website's Shape tab runs this decoder live during a stand trial (web/server.py) and
shape/analysis/stand.py runs it again over the capture, on the same frames in the same order.

Streaming, spatially resolved ambient-IR pulse decoding.

One AmbientDecoder belongs to one (robot session, ToF sensor). ``feed`` consumes
every fresh raw frame, including frames with invalid depth. Times are unwrapped
device milliseconds; edge brackets describe sampling uncertainty, not a proved
optical timestamp accuracy. Range masks mark illumination, never clear space.

The code is an acquisition aid, not an error-correcting optical protocol. A P=2
source with alternate pulses erased is observationally identical to P=4. A
``confirmed`` result is therefore conditional on reliable OFF samples and the
configured independent-miss model. Erasure alternatives stay in the output.
``confidence`` is a normalized model-score margin, not a calibrated probability.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
import math
from typing import Any

import numpy as np


@dataclass(frozen=True)
class DecoderConfig:
    slot_ms: float = 300.0
    periods: tuple[int, ...] = tuple(range(2, 22))
    confirm_intervals: int = 3
    min_rise: float = 50.0
    timing_tolerance_ms: float | None = None
    history_s: float = 35.0
    noise_multiplier: float = 6.0
    warmup_frames: int = 5
    miss_probability: float = 0.1
    score_margin: float = 2.3
    max_missed_pulses: int = 64
    stale_periods: float = 2.5

    def __post_init__(self):
        for key in ("slot_ms", "min_rise", "history_s", "noise_multiplier", "score_margin", "stale_periods"):
            value = float(getattr(self, key))
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{key} must be finite and positive")
            object.__setattr__(self, key, value)
        if not 50 <= self.slot_ms <= 10000:
            raise ValueError("slot_ms must be between 50 and 10000")
        raw = tuple(self.periods)
        if not raw or any(isinstance(p, bool) or int(p) != p or not 2 <= int(p) <= 1000 for p in raw):
            raise ValueError("periods must contain integer slot counts of at least two")
        if len(set(raw)) != len(raw):
            raise ValueError("periods must be unique")
        object.__setattr__(self, "periods", tuple(sorted(int(p) for p in raw)))
        for key, lo, hi in (("confirm_intervals", 1, 12), ("warmup_frames", 2, 1000), ("max_missed_pulses", 1, 100)):
            value = getattr(self, key)
            if isinstance(value, bool) or int(value) != value or not lo <= int(value) <= hi:
                raise ValueError(f"{key} must be an integer in [{lo}, {hi}]")
            object.__setattr__(self, key, int(value))
        tolerance = .45 * self.slot_ms if self.timing_tolerance_ms is None else float(self.timing_tolerance_ms)
        if not math.isfinite(tolerance) or not 0 < tolerance < self.slot_ms / 2:
            raise ValueError("timing_tolerance_ms must be positive and strictly below half a slot")
        object.__setattr__(self, "timing_tolerance_ms", tolerance)
        probability = float(self.miss_probability)
        if not math.isfinite(probability) or not 0 < probability < .5:
            raise ValueError("miss_probability must be between zero and one half")
        object.__setattr__(self, "miss_probability", probability)
        if self.history_s * 1000 < (self.confirm_intervals + 1) * max(self.periods) * self.slot_ms:
            raise ValueError("history_s must cover the longest confirmation horizon plus one period")

    @classmethod
    def from_dict(cls, value: dict | None):
        return cls(**(value or {}))

    def to_dict(self):
        return asdict(self)


@dataclass
class _Zone:
    on: bool = False
    last_off_ms: float | None = None
    edges: deque = field(default_factory=deque)       # (midpoint, bracket start, bracket end)
    widths: deque = field(default_factory=deque)      # (midpoint, min width, max width)
    amplitudes: deque = field(default_factory=deque)
    locked_period: int | None = None
    quality: set = field(default_factory=set)
    last_summary: dict = field(default_factory=dict)


class AmbientDecoder:
    """A small hypothesis bank over per-zone pulse histories.

    Adjacent zones are combined only after their edge histories and current
    hypotheses agree. An unresolved mixture is kept as a mixed/ambiguous track.
    A broad illumination change can hold the robot but does not become a precise
    point-source bearing. Call reset() for a new session or deliberate new view.
    """

    def __init__(self, config: DecoderConfig | dict | None = None):
        self.config = config if isinstance(config, DecoderConfig) else DecoderConfig.from_dict(config)
        self.reset()

    def reset(self):
        self.zones = [_Zone() for _ in range(64)]
        self.samples: deque = deque()       # (unwrapped ms, ambient vector, ON mask, trustworthy)
        self.background_samples: deque = deque()
        self.baseline: np.ndarray | None = None
        self.noise = np.ones(64)
        self.last_raw_ms: int | None = None
        self.last_ms: float | None = None
        self.last_seq: int | None = None
        self.frames = 0
        self.missing_frames = 0
        self.rejected_frames = 0
        self.last_mask = [False] * 64
        self.last_tracks: list[dict] = []
        self.last_states: dict[str, tuple] = {}
        self.last_event_edges: dict[str, float] = {}
        self.nominal_ms = 100.0

    def _reject(self, reason: str) -> dict:
        self.rejected_frames += 1
        return dict(trigger=False, range_mask=[True] * 64, tracks=self.last_tracks, events=[],
                    quality=dict(accepted=False, reason=reason, rejected_frames=self.rejected_frames,
                                 missing_frames=self.missing_frames, confidence_is_probability=False))

    def feed(self, frame: dict) -> dict:
        try:
            values = np.asarray(frame["amb"], dtype=float)
            raw = int(frame["esp_millis"])
            seq = int(frame["seq"])
            hz = float(frame.get("ranging_hz") or 10)
        except (KeyError, TypeError, ValueError, OverflowError):
            return self._reject("invalid_frame")
        if values.shape != (64,) or not np.isfinite(values).all() or (values < 0).any():
            return self._reject("invalid_ambient")
        if raw < 0 or seq < 0 or not math.isfinite(hz) or not 0 < hz <= 1000:
            return self._reject("invalid_timestamp_or_rate")
        nominal = 1000.0 / hz
        raw32 = raw & 0xffffffff
        seq32 = seq & 0xffffffff
        gap = False
        if self.last_ms is None:
            now = float(raw)
            delta = nominal
        else:
            dseq = (seq32 - self.last_seq) & 0xffffffff
            dt = (raw32 - self.last_raw_ms) & 0xffffffff
            if dseq == 0:
                return self._reject("duplicate_sequence")
            if dseq >= 0x80000000 or dt >= 0x80000000:
                return self._reject("out_of_order_or_session_reset")
            if dt == 0:
                return self._reject("duplicate_timestamp")
            now, delta = self.last_ms + dt, float(dt)
            gap = dt > 1.8 * nominal or dseq > 1
            if gap:
                self.missing_frames += max(dseq - 1, max(0, int(round(dt / nominal)) - 1))
        previous_ms = self.last_ms
        self.last_ms, self.last_raw_ms, self.last_seq = now, raw32, seq32
        self.nominal_ms = nominal
        self.frames += 1

        # A robust lower distribution follows OFF light, never the brightest zone.
        self.background_samples.append((now, values.copy()))
        while self.background_samples and now - self.background_samples[0][0] > 6000:
            self.background_samples.popleft()
        hist = np.stack([v for _, v in self.background_samples])
        low = np.quantile(hist, .15, axis=0)
        if self.baseline is None:
            self.baseline = low
        else:
            self.baseline = np.where(low < self.baseline, low, .98 * self.baseline + .02 * low)
        lower_half = np.where(hist <= np.median(hist, axis=0), hist, np.nan)
        self.noise = np.maximum(1., 1.4826 * np.nanmedian(np.abs(lower_half - low), axis=0))
        threshold = np.maximum(self.config.min_rise, self.config.noise_multiplier * self.noise)
        excess = np.maximum(values - self.baseline, 0.)
        ready = self.frames >= self.config.warmup_frames
        on_mask = np.zeros(64, dtype=bool)
        edge_zones = set()
        cutoff = now - self.config.history_s * 1000
        for z, track in enumerate(self.zones):
            while track.edges and track.edges[0][0] < cutoff:
                track.edges.popleft()
            while track.widths and track.widths[0][0] < cutoff:
                track.widths.popleft()
            while track.amplitudes and track.amplitudes[0][0] < cutoff:
                track.amplitudes.popleft()
            if track.locked_period and track.edges and not track.on:
                if now - track.edges[-1][0] > self.config.stale_periods * track.locked_period * self.config.slot_ms:
                    # A later source in the same zone must be acquired afresh.
                    track.edges.clear(); track.widths.clear(); track.amplitudes.clear()
                    track.locked_period = None
                    track.quality = {"reacquired_after_stale"}
            is_on = bool(ready and excess[z] >= threshold[z] * (.35 if track.on else 1.0))
            if gap and track.edges:
                track.quality.add("sampling_gap")
            if is_on and not track.on:
                lo = track.last_off_ms if track.last_off_ms is not None else (previous_ms if previous_ms is not None else now)
                edge = (.5 * (lo + now), float(lo), float(now))
                track.edges.append(edge)
                if now - lo > 1.8 * nominal:
                    track.quality.add("uncertain_edge")
                if now - lo > self.config.timing_tolerance_ms:
                    # Even a regular low-rate stream may not meet the edge
                    # timing budget. Midpoints do not manufacture precision.
                    track.quality.add("edge_timing_budget_exceeded")
                edge_zones.add(z)
            elif not is_on and track.on and track.edges:
                start, a, b = track.edges[-1]
                last_on = previous_ms if previous_ms is not None else now
                track.widths.append((now, max(0., last_on - b), max(0., now - a)))
            if not is_on:
                track.last_off_ms = now
            else:
                track.amplitudes.append((now, float(excess[z])))
            track.on = is_on
            on_mask[z] = is_on

        self.samples.append((now, values.copy(), on_mask.copy(), not gap and ready))
        while self.samples and self.samples[0][0] < cutoff:
            self.samples.popleft()
        # Include pulse tails and partial edge samples, without changing raw ntgt.
        mask = ready & ((excess >= np.maximum(self.config.min_rise * .35, 2.5 * self.noise)) | on_mask)
        self.last_mask = [bool(x) for x in mask]
        summaries = {z: self._classify(z, now) for z, t in enumerate(self.zones) if t.edges}
        tracks = self._group(summaries, now)
        events = []
        for track in tracks:
            key = track["track_id"]
            state = (track["state"], track["period_slots"], tuple(track["candidate_periods"]))
            pulse = bool(set(track["zones"]) & edge_zones)
            if pulse or self.last_states.get(key) != state:
                events.append(dict(type="pulse" if pulse else "state", **track))
            self.last_states[key] = state
        for old in self.last_tracks:
            if not any(set(old["zones"]) & set(t["zones"]) for t in tracks):
                events.append(dict(type="state", **{**old, "state": "stale", "quality": sorted(set(old["quality"]) | {"no_recent_edges"})}))
        self.last_tracks = tracks
        return dict(trigger=bool(edge_zones), range_mask=self.last_mask, tracks=tracks, events=events,
                    quality=dict(accepted=True, background_ready=ready, frame_ms=now,
                                 interval_ms=delta, sampling_gap=gap, missing_frames=self.missing_frames,
                                 rejected_frames=self.rejected_frames, illuminated_zones=int(mask.sum()),
                                 broad_illumination=bool(mask.sum() > 32), confidence_is_probability=False,
                                 timestamp_kind="post_read_device_ms"))

    def _classify(self, zone: int, now: float) -> dict:
        track = self.zones[zone]
        edges = list(track.edges)
        times = np.array([x[0] for x in edges])
        intervals = np.diff(times)
        quality = set(track.quality) - {"uncertain_edge", "edge_timing_budget_exceeded"}
        if any(b-a > 1.8 * self.nominal_ms for _,a,b in edges):
            quality.add("uncertain_edge")
        if any(b-a > self.config.timing_tolerance_ms for _,a,b in edges):
            quality.add("edge_timing_budget_exceeded")
        widths_bad = sum(lo > 1.6 * self.config.slot_ms or hi < .4 * self.config.slot_ms for _, lo, hi in track.widths)
        if widths_bad:
            quality.add("pulse_width_mismatch")
        hypotheses = []
        if len(intervals):
            sample_t = np.array([s[0] for s in self.samples])
            sample_on = np.array([s[2][zone] for s in self.samples])
            sample_ok = np.array([s[3] for s in self.samples])
            for period in self.config.periods:
                T = period * self.config.slot_ms
                multiples = np.rint(intervals / T).astype(int)
                errors = intervals - multiples * T
                if (multiples < 1).any() or (multiples > self.config.max_missed_pulses + 1).any():
                    continue
                if (np.abs(errors) >= self.config.timing_tolerance_ms).any():
                    continue
                missing = int(np.sum(multiples - 1))
                trustworthy_missing = 0
                unobserved_missing = 0
                for i, count in enumerate(multiples):
                    for step in range(1, int(count)):
                        expected = times[i] + step * T
                        window = (sample_t >= expected + .15 * self.config.slot_ms) & (sample_t <= expected + .85 * self.config.slot_ms)
                        # At least two fresh OFF observations and coverage across
                        # the pulse's central window are required as negative evidence.
                        selected = sample_t[window & sample_ok]
                        observed = (len(selected) >= 2 and np.ptp(selected) >= .5 * self.nominal_ms
                                    and not sample_on[window].any() and sample_ok[window].all())
                        if observed:
                            trustworthy_missing += 1
                        else:
                            unobserved_missing += 1
                cost = float(np.sum((errors / self.config.timing_tolerance_ms) ** 2) / 2)
                cost += trustworthy_missing * -math.log(self.config.miss_probability)
                # Unknown windows are not observed darkness, so do not reward a
                # long period simply because a shorter pulse fell in a data gap.
                hypotheses.append(dict(period_slots=period, cost=cost, missed_pulses=missing,
                                       trustworthy_missing=trustworthy_missing, unobserved_missing=unobserved_missing))
        hypotheses.sort(key=lambda x: (x["cost"], x["missed_pulses"], x["period_slots"]))
        period = None
        score = 0.
        state = "candidate"
        aliases = []
        if not len(intervals):
            candidates = list(self.config.periods)
        elif not hypotheses:
            candidates = []
            state = "mixed"
            quality.add("inconsistent_intervals")
        else:
            candidates = [x["period_slots"] for x in hypotheses]
            best = hypotheses[0]
            margin = hypotheses[1]["cost"] - best["cost"] if len(hypotheses) > 1 else math.inf
            period = best["period_slots"]
            aliases = [x["period_slots"] for x in hypotheses[1:] if x["missed_pulses"]]
            score = float(1. - math.exp(-max(0., margin))) if math.isfinite(margin) else 1.
            if aliases:
                quality.add("erasure_alias_possible")
                score = min(score, .97)
            if best["missed_pulses"]:
                quality.add("missed_pulse_hypothesis")
            if len(intervals) >= self.config.confirm_intervals:
                if (margin >= self.config.score_margin and not widths_bad
                        and "uncertain_edge" not in quality and "edge_timing_budget_exceeded" not in quality):
                    state = "confirmed"
                    quality.add("conditional_on_observation_model")
                else:
                    state = "ambiguous"
            if best["missed_pulses"] and len(intervals) >= 2:
                # Mixed sources can mimic an initially short period then leave
                # irregular gaps. Preserve that hypothesis without confirming it.
                state = "ambiguous"
            if track.locked_period is not None and period != track.locked_period:
                state, period = "ambiguous", None
                quality.add("identity_conflict")
            elif state == "confirmed":
                track.locked_period = period
        if widths_bad:
            state = "mixed"
        horizon = (period or max(self.config.periods)) * self.config.slot_ms
        if now - times[-1] > self.config.stale_periods * horizon:
            state = "stale"
            quality.add("no_recent_edges")
        if now - times[-1] > 1.5 * horizon and state == "confirmed":
            state = "ambiguous"
            quality.add("expected_pulse_overdue")
        summary = dict(state=state, period_slots=period, candidate_periods=candidates,
                       intervals_ms=[float(x) for x in intervals], edge_count=len(edges),
                       last_edge_ms=float(times[-1]), edge_brackets_ms=[[float(a), float(b)] for _, a, b in edges],
                       pulse_width_brackets_ms=[[float(a), float(b)] for _, a, b in track.widths],
                       confidence=score, quality=sorted(quality), missed_pulse_alternatives=aliases,
                       hypotheses=hypotheses, locked_period=track.locked_period)
        track.last_summary = summary
        return summary

    def _compatible(self, a: int, b: int, summaries: dict) -> bool:
        sa, sb = summaries[a], summaries[b]
        if sa["period_slots"] != sb["period_slots"] or sa["state"] != sb["state"]:
            return False
        ea, eb = list(self.zones[a].edges), list(self.zones[b].edges)
        n = min(3, len(ea), len(eb))
        return bool(n and all(abs(ea[-k][0] - eb[-k][0]) <= 1.5 * self.nominal_ms for k in range(1, n + 1)))

    def _group(self, summaries: dict, now: float) -> list[dict]:
        remaining = set(summaries)
        output = []
        while remaining:
            seed = min(remaining)
            remaining.remove(seed)
            group, todo = [seed], [seed]
            while todo:
                z = todo.pop()
                row, col = divmod(z, 8)
                for rr, cc in ((row-1,col),(row+1,col),(row,col-1),(row,col+1)):
                    q = 8*rr+cc
                    if 0 <= rr < 8 and 0 <= cc < 8 and q in remaining and self._compatible(z,q,summaries):
                        remaining.remove(q); group.append(q); todo.append(q)
            # Choose the zone with strongest repeat evidence, not a time series
            # formed by switching between whichever zone is brightest each frame.
            representative = max(group, key=lambda z:(summaries[z]["edge_count"], len(self.zones[z].amplitudes)))
            result = dict(summaries[representative])
            footprint = np.zeros(64)
            for z in group:
                amplitude = [a for t,a in self.zones[z].amplitudes if now-t <= min(10000., self.config.history_s*1000)]
                if amplitude:
                    footprint[z] = float(np.median(amplitude))
            quality = set(result["quality"])
            if len(group) > 24:
                quality.add("broad_spatial_footprint")
                result["state"] = "mixed"
            if any(z//8 in (0,7) or z%8 in (0,7) for z in group):
                quality.add("field_edge")
            result.update(track_id=f"z{min(group)}", zones=sorted(group), bearing_footprint=footprint.tolist(),
                          quality=sorted(quality), confidence_is_probability=False)
            output.append(result)
        return output


def trial_config(slot_ms: float, periods, min_rise: float) -> DecoderConfig:
    """The decoder for a stand trial, its history long enough for the longest period to confirm."""
    periods = tuple(int(p) for p in periods)
    return DecoderConfig(slot_ms=float(slot_ms), periods=periods, min_rise=float(min_rise),
                         history_s=max(35.0, 5 * max(periods) * float(slot_ms) / 1000))
