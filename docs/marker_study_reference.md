# Legacy marker-study data reference

This describes the inherited serial study commands, CSV columns and trial YAML.
It is historical context for `host/runner.py` and the analysis scripts, not a
current hardware configuration. Use [PROTOCOL.md](../PROTOCOL.md) for the current
USB wire format and sensor limits. Older two-target study captures differ from
the default one-target robot acquisition.

## Command reference

Host→ESP32: ASCII lines, `\n`-terminated, ≤96 chars, case-insensitive verb
(TAG's argument keeps its case). Every command returns exactly one ACK frame:
`ACK <VERB> [detail]` or `ERR <reason>`. Wire format details: `PROTOCOL.md`.

| command | ACK | errors / notes |
|---|---|---|
| `PING` | `ACK PONG` | link check |
| `BANNER` | `ACK BANNER` | re-emits the banner (cached values) first |
| `CFG` | `ACK CFG res=.. freq=.. mode=.. sharp=.. order=.. integ=.. tag=.. led=.. duty=.. blink=.. stream=.. nbtgt=.. i2c_hz=.. cmd_seq=..` | one line, read-back values |
| `TAG <string>` | `ACK TAG <string>` | `ERR` if >32 bytes; **ASCII only** (command lines are ASCII — the runner validates this at YAML load); case + inner spaces preserved |
| `TAG` | `ACK TAG (cleared)` | |
| `LED ON` | `ACK LED ON` | drives the **remembered** duty (default 255) |
| `LED OFF` | `ACK LED OFF` | drives 0, keeps the remembered duty |
| `LED DUTY <0-255>` | `ACK LED DUTY <n>` | re-applies immediately if driven; `ERR` out of range |
| `LED BLINK <0\|1>` | `ACK LED BLINK <n>` | toggle per emitted frame; see LED transition rules in PROTOCOL.md |
| `SHARP <0-99>` | `ACK SHARP <n>` | config dance; ACK echoes silicon read-back |
| `ORDER CLOSEST\|STRONGEST` | `ACK ORDER <x>` | config dance |
| `MODE CONT\|AUTO` | `ACK MODE <x>[ integ=<n> (clamped)]` | config dance; entering AUTO re-clamps a stale integration time |
| `INTEG <ms>` | `ACK INTEG <n>` | `ERR` in CONT mode; `ERR` outside 2..ceiling, message names the ceiling (≈16 ms at 8x8/15 Hz); >255 ms rejected (header is uint8) |
| `FREQ <hz>` | `ACK FREQ <n>[ integ=<i> (clamped)]` | 1–15 at 8x8, 1–60 at 4x4; `ERR` names the ceiling; in AUTO, re-clamps integration to the new ceiling |
| `RES <16\|64>` | `ACK RES <n> freq=<f>[ (clamped from <old>)][ integ=<i> (clamped)]` | clamps frequency (and, in AUTO, integration) to the new ceilings and says so |
| `START` / `STOP` | `ACK START\|STOP` | frame streaming; sensor keeps ranging |
| anything else | `ERR unknown command: <verb>` | overlong line → exactly one `ERR`, rest discarded |

Config-touching commands run the **dance**: `stopRanging` → apply → read back
→ `startRanging` → ACK with read-back values. On failure ranging is restarted
anyway and the reply is `ERR`; if the restart itself fails the sensor is
marked offline (visible via `BANNER`, `sensor_online=0`). `cmd_seq` in the
banner counts accepted commands, so a lost ACK can be diagnosed after the fact.

## CSV column dictionary

One file per trial: `data/<trial_id>/frames.csv`, one row per frame, flushed
per row. **855 columns.** Sidecar `meta.json` holds the banner, resolved
trial YAML, orientation, git commit, host info, timestamps, drift verdict,
and per-phase summaries.

### Metadata columns (23, in order)

| column | type | source | meaning |
|---|---|---|---|
| `trial_id` | str | runner | `<yaml stem>_<YYYYmmdd_HHMMSS>` unless `--trial-id` |
| `phase_name` | str | runner | expanded phase, e.g. `s3_sweep[sh0-st]`; `drift_pre`/`drift_post` for brackets |
| `phase_index` | int | runner | index in the expanded phase list (−1 pre-bracket, 9999 post-bracket) |
| `scene_state` | str | YAML | `S0..S3`, or `DRIFT` for bracket rows |
| `marker_type` | str | YAML | `tape` / `led` / `none` |
| `drift_flag` | 0/1 | runner | 1 on **every** row if the pre/post brackets disagreed (post-pass) |
| `led_state` | 0/1 | frame header | actual drive during this frame |
| `led_duty` | 0–255 | frame header | commanded duty (remembered across `LED OFF`) |
| `led_transition` | 0/1 | frame header | conservative straddle mark — **filter these rows in any differencing** |
| `distance_m` | float | YAML (phase override) | ground-truth marker distance |
| `bearing` | float deg | YAML | ground-truth marker bearing (+right, looking out from behind the sensor) |
| `yaw_deg` | float deg | YAML | marker surface yaw vs boresight |
| `lighting` | str | YAML | free-text room lighting |
| `sharpener` | 0–99 | frame header | silicon truth, not runner intent |
| `target_order` | 0/1 | frame header | 0=closest 1=strongest |
| `ranging_mode` | 0/1 | frame header | 0=continuous 1=autonomous |
| `integration_ms` | int | frame header | meaningful in autonomous mode only |
| `ranging_freq` | Hz | frame header | |
| `seq` | uint32 | frame header | per-boot count of **emitted** frames; config dances pause emission but never skip `seq`, so a gap always means lost frames (torn USB writes — check `serial_short_writes`) |
| `esp_ms` | uint32 | frame header | `millis()` at frame read |
| `host_ts` | float | link.py | UNIX epoch seconds at host receive |
| `silicon_temp` | int | frame header | **always −128** (sentinel) |
| `tag` | str | frame header | in-band tag current at capture |

### Zone columns (raw indices, zone = row*8 + col, NO orientation applied)

| pattern | count | type | unit / meaning |
|---|---|---|---|
| `z{i}_amb` | 64 | uint32 | `ambient_per_spad`, kcps/SPAD — the LED channel |
| `z{i}_spads` | 64 | uint32 | `nb_spads_enabled` |
| `z{i}_ntgt` | 64 | uint8 | targets detected (0..2) |
| `z{i}_t{j}_sig` | 128 | uint32 | `signal_per_spad`, kcps/SPAD — the tape channel |
| `z{i}_t{j}_sigma` | 128 | uint16 | range sigma, mm |
| `z{i}_t{j}_dist` | 128 | int16 | distance, mm — **only meaningful where status is 5 (or 9)** |
| `z{i}_t{j}_status` | 128 | uint8 | ST UM2884: 5 = valid, 9 = 50%-confidence valid, else invalid |
| `z{i}_t{j}_refl` | 128 | uint8 | reflectance %, clips at 255 |

i = 0..63 (zone-major), j = 0..1 (target). In a 4x4 capture zones 16–63 are
empty cells. Nothing is downcast: tape signal can exceed 65535 and stays u32
end to end.

## Trial YAML schema

`configs/trials/*.yaml` — `tape_pilot.yaml` and `led_pilot.yaml` are fully
commented working examples implementing the S0–S3 stack.

```yaml
trial:                      # ground truth copied into every row
  marker_type: tape         # tape | led | none
  distance_m: 1.0           # phases may override distance_m/bearing_deg/yaw_deg/lighting
  bearing_deg: 0.0
  yaw_deg: 0.0
  lighting: "indoor, ceiling lights on"
defaults:                   # per-phase fallbacks
  capture_frames: 30        # ~2 s at 15 Hz
  settle_s: 0.5             # wait after commands/prompt before capture
  countdown_s: 30           # manual-phase countdown; Enter skips
drift:                      # optional; omit to skip bracketing
  frames: 10
  sig_threshold_kcps: 80    # pre/post bracket disagreement => drift_flag=1 on all rows
  amb_threshold_kcps: 10
  prompt_post: "Restore the starting scene."
assert:                     # post-phase change detection floors
  sig_floor_kcps: 80
  amb_floor_kcps: 10
phases:                     # ordered; five types
  - name: s3_tape           # manual: prompt + countdown, then capture
    type: manual            # led_on | led_off: send LED command, settle, capture
    scene_state: S3         # S0|S1|S2|S3
    tag: s3                 # stamps frames in-band; <=32 bytes
    prompt: "Uncover the tape."
    # optional: capture_frames, settle_s, countdown_s, distance_m, ...
  - name: cfg               # set_config: run commands, settle, capture
    type: set_config        # (capture_frames: 0 => commands only, no capture)
    scene_state: S3
    tag: cfg
    commands: ["MODE AUTO", "INTEG 12"]
  - name: s3_sweep          # config_sweep: expands into one capture per variant
    type: config_sweep      # marker placement is expensive; config is free and
    scene_state: S3         # unrecoverable in post — sweep while it's placed
    tag: s3sw               # variant tag = "<tag>-<suffix>"
    variants:
      - {suffix: sh0, commands: ["SHARP 0"]}
      - {suffix: sh20, commands: ["SHARP 20"]}
    restore: ["SHARP 5"]    # sent after the last variant
```

Runner behaviors: post-phase one-line change summary vs the most recent
capture with a *different* scene state (`[r]etry/[c]ontinue/[a]bort` when a
scene-changing phase shows no change); drift bracket before the first phase
and after a restore prompt at the end; Ctrl-C / `LinkError` still close the
CSV and write the sidecar; LED + blink + tag are cleared at teardown.
