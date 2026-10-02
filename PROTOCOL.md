# RRV2 wire protocol — version 1 (marker_study lineage)

This file is the **authoritative** spec for the serial protocol between the
RRV2 firmware (`src/main.cpp`) and the host tools in `host/`. The protocol was
defined for the `marker_study` rig and is carried over unchanged; §6 lists the
additive RRV2 commands and §2 the banner values that differ on the robot.

`host/protocol.py`, `host/tests/synth_device.py` (the executable spec used by
the offline tests) and the firmware are all written against this document.
**Any change here bumps `PROTOCOL_VERSION` and updates all four
(this file, `src/main.cpp`, `protocol.py`, `synth_device.py`) in the same
commit.**

---

## 1. Transport

- USB CDC serial. Nominal baud 921600 (native USB CDC ignores the baud value,
  but both sides configure it anyway).
- The link is **asymmetric on purpose**:
  - **ESP32 → host:** binary frames, COBS-encoded, delimited by `0x00`.
  - **Host → ESP32:** plain ASCII lines terminated by `\n` (`\r` is tolerated
    and stripped). No framing — a human can type commands in a serial monitor.
- Host command lines are at most **96 characters**. Verbs are
  **case-insensitive**; arguments (only the `TAG` string) preserve case.

### 1.1 COBS framing (ESP32 → host)

Consistent Overhead Byte Stuffing. Properties relied on here:

- An encoded frame contains **no `0x00` bytes**; `0x00` appears only as the
  inter-frame delimiter.
- Overhead is at most `⌈len/254⌉` bytes plus the one delimiter.
- **Resync after corruption is trivial:** discard bytes until the next `0x00`,
  then resume. Decoders MUST tolerate undecodable blocks (count and drop them,
  never crash).

Encoding is the standard algorithm (Wikipedia "Consistent Overhead Byte
Stuffing"): each code byte gives the offset to the next zero, `0xFF` chains
runs of 254+ non-zero bytes.

The **first byte of the decoded payload is the frame type**:

| type | name | payload after the type byte |
|------|------|------------------------------|
| `0x01` | ranging frame | binary, §3 |
| `0x02` | log / debug text | UTF-8 text (one line, no trailing newline) |
| `0x03` | command ACK | UTF-8 text, §4.1 |

Hosts MUST print `0x02` payloads to stdout so firmware diagnostics are visible
during any run.

---

## 2. Boot banner

Emitted once at boot after sensor init, configuration, and the initial ranging-start attempt as a series of consecutive `0x02` log frames, and re-emitted on the
`BANNER` command:

```
MARKER_STUDY_BANNER
protocol_version=1
fw_build=<__DATE__ __TIME__>
nb_target_per_zone=1
motion_indicator=disabled
resolution=64
ranging_freq_hz=10
ranging_mode=continuous
sharpener_pct=4
target_order=strongest
integration_ms=10
led_gpio=-1
led_state=0
led_duty=255
led_blink=0
led_pwm_ok=0
i2c_sda=8
i2c_scl=7
i2c_hz=400000
wire_max_packet=128
serial_short_writes=0
silicon_temp=unavailable_sentinel_-128
cmd_seq=0
sensor_online=1
streaming=1
READY
```

- Starts with the literal line `MARKER_STUDY_BANNER`, then `key=value` lines,
  and ends with the literal line `READY`. The values above are what the RRV2
  robot actually reports (2026-07-30); the rig reported `led_gpio=13`,
  `led_pwm_ok=1`, `i2c_scl=9`.
- `sharpener_pct` is a **quantized read-back**: the ULD stores `pct*255/100`
  in one byte and reads back `reg*100/255`, so the firmware's default `SHARP 5`
  reports **4** (`SHARP 10` reports 9, `SHARP 20` reports 20). Hosts that
  validate frames against a plan (`expect:` blocks in `configs/trials/`) must
  use the read-back value; `host/tests/synth_device.py` models the same rounding.
- On RRV2 there is **no marker LED** (GPIO13 belongs to the SPI PLUS bus):
  `led_gpio=-1`, `led_pwm_ok=0`, and `LED ON` / `LED BLINK 1` answer
  `ERR LED PWM unavailable (banner led_pwm_ok=0)`. Plans with LED phases fail
  by design; tape and visibility captures are unaffected.
- Sensor-derived values (`resolution`, `ranging_freq_hz`, `sharpener_pct`,
  `target_order`, `ranging_mode`, `integration_ms`) are **read back from the
  sensor** after configuration, not echoed from intent — the banner shows what
  the silicon actually accepted.
- `nb_target_per_zone` is the **compiled** value of
  `VL53L5CX_NB_TARGET_PER_ZONE` from the installed library's `platform.h`.
  Wire protocol v1 supports **1 or 2**. The short feasibility test accepts the
  stock one-target build and leaves target-1 CSV fields blank; a later
  mixed-depth/secondary-return study should deliberately rebuild with 2.
- `motion_indicator` is `disabled` when `VL53L5CX_DISABLE_MOTION_INDICATOR`
  was defined at compile time, else `ENABLED_EDIT_PLATFORM_H`.
- `i2c_hz` is the bus clock **actually in use**. The quick-test firmware
  defaults to 400000 for margin; a faster build must still report the real
  configured value.
- `serial_short_writes` counts `Serial.write()` calls since boot that accepted
  fewer bytes than requested (the host stopped draining USB). Each one is a
  torn frame that the host's COBS resync silently discards — a nonzero value
  after a run means frames were lost. Re-query anytime with `BANNER`.
- `cmd_seq` is a monotonic count of successfully ACKed commands (including
  `PING`/`BANNER`/`CFG`) since boot — the host can confirm a command actually
  registered by watching it advance.
- `led_pwm_ok` is 1 only if LEDC attachment and the initial duty write
  succeeded. The controlled LED trial must refuse a banner value of 0.
- `led_state` is the **actual drive** right now; `led_duty` is the
  **commanded** duty, which `LED OFF` does not clobber (§4.4).
- The host waits for `READY` before sending any trial traffic. If the board
  did not reset on port-open (so no spontaneous banner appears), the host
  sends `BANNER\n` to request a re-print. The `BANNER` command replays
  **cached** values — it never touches the sensor (getters are illegal during
  ranging, §4.2).

---

## 3. Ranging frame (type `0x01`)

All multi-byte fields **little-endian**. No padding anywhere.

One frame is emitted per **new sensor frame** (gated on data-ready), never on
a timer. `seq` increments by 1 per **emitted** frame and never resets except
on reboot. A config dance pauses emission but does **not** skip `seq`.
Within one actively accepted capture, a gap therefore means a frame was lost
or discarded. Gaps between stored phase blocks can be intentional because the
host drains stale/transition frames before starting the next capture.

### 3.1 Header — 22 fixed bytes + tag

| offset | field | type | notes |
|-------:|-------|------|-------|
| 0 | frame_type | uint8 | `0x01` |
| 1 | protocol_version | uint8 | `1` |
| 2 | seq | uint32 | per-boot frame counter |
| 6 | esp_millis | uint32 | `millis()` at frame read |
| 10 | silicon_temp_degc | int8 | **always `-128` (sentinel: unavailable)** — the SparkFun library's bundled ST ULD predates the `silicon_temp_degc` results field, see §5 |
| 11 | resolution | uint8 | 16 or 64; **defines the zone count Z below** |
| 12 | targets_per_zone | uint8 | compiled `VL53L5CX_NB_TARGET_PER_ZONE`; **defines T below** |
| 13 | led_state | uint8 | 0 = off, 1 = on |
| 14 | led_duty | uint8 | configured duty 0–255; effective drive is `led_state ? led_duty : 0` |
| 15 | led_transition | uint8 | 1 if the LED switched during this frame's integration window (LED BLINK straddle) — such frames MUST be discarded in differencing analyses |
| 16 | sharpener_pct | uint8 | 0–99 |
| 17 | target_order | uint8 | 0 = closest, 1 = strongest |
| 18 | ranging_mode | uint8 | 0 = continuous, 1 = autonomous |
| 19 | integration_ms | uint8 | meaningful in autonomous mode only; continuous mode ignores it |
| 20 | ranging_freq_hz | uint8 | |
| 21 | tag_len | uint8 | 0–32 |
| 22 | tag | tag_len × uint8 | UTF-8, not NUL-terminated |

### 3.2 Zone block — Z records of 9 bytes, zone-index order 0..Z−1

| field | type | notes |
|-------|------|-------|
| ambient_per_spad | uint32 | kcps/SPAD, measured with the VCSEL **off** each frame — this is the passive channel where the IR LED appears |
| nb_spads_enabled | uint32 | |
| nb_target_detected | uint8 | 0..T |

### 3.3 Zone-target block — Z×T records of 10 bytes

**Zone-major, target-minor:** record index = `zone * T + target`. This matches
the ST ULD's own array layout.

| field | type | notes |
|-------|------|-------|
| signal_per_spad | uint32 | kcps/SPAD, active channel — retroreflective tape appears here. Can exceed 65535: **never downcast** |
| range_sigma_mm | uint16 | |
| distance_mm | int16 | |
| target_status | uint8 | ST UM2884: 5 = valid (100% confidence), 9 = valid (50% confidence), everything else invalid. This experiment's plotting rule masks `status != 5` |
| reflectance | uint8 | percent, clips at 255 in hardware |

### 3.4 Zone indexing and orientation

- Zone indices are the sensor's **native indices, raw and untransformed**.
  Firmware never reorders zones; CSVs always store raw indices.
- The raw display convention (used when printing an un-transformed grid) is
  `row = zone // 8`, `col = zone % 8` (or `// 4` at 4x4), zone 0 at top-left.
- The RX lens inverts the image relative to the SPAD array, so the raw grid
  is **not** scene orientation — and the inversion alone does not determine
  which of the 8 dihedral transforms corrects it. The transform is discovered
  empirically with `host/orient.py` (two-position protocol), stored in
  `configs/orientation.json`, and applied **on the host only, at
  plot/analysis time**.
- Scene directions anywhere in this project (docs, prompts, plots) are stated
  **from behind the sensor, looking out along its optical axis**.

### 3.5 Size and bandwidth

- Frame bytes = `22 + tag_len + Z*9 + Z*T*10`.
- Z=64, T=1, empty tag → **1238 bytes** (max tag → 1270).
- Z=64, T=2, empty tag → **1878 bytes** (max tag → 1910).
- COBS adds at most `⌈n/254⌉` bytes plus the delimiter.
- The quick default is 10 Hz. Even the T=2 frame remains comfortably below
  the throughput available at 921600 8N1 when the host continuously drains it.
- Nothing is compressed or downcast, deliberately.

---

## 4. Commands (host → ESP32)

ASCII line, `\n`-terminated, case-insensitive verb. **Every** command produces
exactly one `0x03` ACK frame.

All implemented as of M2.

| command | reply | notes |
|---------|-------|-------|
| `PING` | `ACK PONG` | link check |
| `BANNER` | `ACK BANNER` | re-emits the §2 banner (cached values) before the ACK |
| `CFG` | `ACK CFG <k=v ...>` | full current config on one line (read-back values) |
| `TAG <string>` | `ACK TAG <string>` | stamps subsequent frames; ≤32 bytes, **ASCII** (the command transport is ASCII lines, §1), case and inner spaces preserved |
| `TAG` (no arg) | `ACK TAG (cleared)` | clears the tag |
| `LED ON` / `LED OFF` | `ACK LED ON\|OFF` | duty-memory semantics §4.4; on RRV2 `LED ON` answers `ERR LED PWM unavailable` (§2) |
| `LED DUTY <0-255>` | `ACK LED DUTY <n>` | LEDC ~20 kHz, 8-bit; re-applied immediately if driven |
| `LED BLINK <0\|1>` | `ACK LED BLINK <n>` | toggle after every emitted frame; marking rule §5; on RRV2 `LED BLINK 1` answers `ERR` (§2) |
| `SHARP <0-99>` | `ACK SHARP <n>` | config dance §4.2; ACK echoes the quantized read-back (§2: `SHARP 5` → `ACK SHARP 4`) |
| `ORDER CLOSEST\|STRONGEST` | `ACK ORDER <x>` | config dance |
| `MODE CONT\|AUTO` | `ACK MODE <x>[ integ=<n> (clamped)]` | config dance; entering AUTO re-clamps a stale integration time (§4.3) |
| `INTEG <ms>` | `ACK INTEG <n>` | autonomous only; validation §4.3; `ERR` in CONT mode |
| `FREQ <hz>` | `ACK FREQ <n>[ integ=<i> (clamped)]` | 1–15 at 8x8, 1–60 at 4x4; `ERR` names the ceiling; re-clamps integration in AUTO (§4.3) |
| `RES <16\|64>` | `ACK RES <n> freq=<f>[ (clamped from <old>)][ integ=<i> (clamped)]` | clamps freq to the new ceiling and says so; re-applies freq/sharp/order/mode and re-clamps integration (§4.3) |
| `START` / `STOP` | `ACK START\|STOP` | frame streaming on/off (boot default: on). With `STOP`, or with no host holding the port, the sensors are stopped and put to sleep a second later |
| anything else | `ERR unknown ...` | one `ERR` per line, including overlong lines (rest of line discarded) |

### 4.1 ACK grammar

```
ACK <VERB>[ <detail>]     success — echoes what was actually applied
ERR <reason>              failure — human-readable reason
```

### 4.2 The config dance

The ULD's get/set functions **cannot be called during a ranging session**.
Every config-changing command (`SHARP ORDER MODE INTEG FREQ RES`) must:

1. `stopRanging()`
2. apply the setting, **read it back with the getter**
3. `startRanging()`
4. only then ACK (with the read-back value)

The ACK is the host's proof that the configuration transaction completed and ranging restarted. Expect a pause
in frames across the dance — but **no `seq` gap**: `seq` counts only emitted
frames and continues consecutively (a gap always means loss, §3). If
`stopRanging()` itself fails, firmware aborts before calling any setter and
replies `ERR`. Once ranging has stopped, a setter/read-back failure is still
followed by a restart attempt; the command replies `ERR` rather than claiming
the configuration succeeded.

### 4.3 INTEG validation

Library bound: 2–1000 ms. Additionally, at 8x8 a frame is composed of **four**
integration periods (one per quadrant/firing sequence); at 4x4 it is one.
Their sum plus ~1 ms overhead must fit the measurement period, or the sensor
silently drops the frame rate:

```
8x8:  4*integ + 1 ≤ 1000/freq     (at 15 Hz → integ ≤ 16 ms)
4x4:  integ  + 1 ≤ 1000/freq
```

Firmware rejects out-of-range values with `ERR` naming the computed ceiling,
and applies nothing. Two further hard bounds: the library accepts 2–1000 ms,
and the wire-v1 header carries `integration_ms` as uint8, so values above
255 ms are rejected outright rather than truncated.

This constraint holds **across config changes**, not only at `INTEG` time:
`FREQ`, `RES`, and `MODE AUTO` re-clamp the programmed integration time to
the ceiling implied by the new settings, and report it in the ACK
(`... integ=<n> (clamped)`). Otherwise a sequence of individually-valid
commands (`MODE AUTO; FREQ 2; INTEG 100; FREQ 15`) would leave the sensor
silently running below the commanded frame rate while the headers claim
otherwise.

### 4.4 LED duty-memory semantics

`LED ON` drives the **last commanded duty** (default 255 if never set).
`LED OFF` drives 0 but does **not** clobber the remembered duty. The frame
header always reports the commanded duty in `led_duty` and the actual drive
in `led_state`; effective output = `led_state ? led_duty : 0`. `LED DUTY`
while driven re-applies immediately (and marks a transition, §5); while off
it only updates the remembered value.

`LED BLINK 1` overlays the steady state: the drive toggles once per emitted
frame (flipped immediately after the frame is read out). `LED ON`/`LED OFF`
during blink update only the remembered steady state, which `LED BLINK 0`
restores.

---

## 5. Known deviations / sentinels

- **`silicon_temp_degc` is a sentinel.** The SparkFun library (checked against
  its GitHub source) bundles an ST ULD whose `VL53L5CX_ResultsData` has **no**
  `silicon_temp_degc` field — ST added it in a later ULD. The wire field is
  kept for layout stability and always carries `-128`. If silicon temperature
  ever matters, the fix is moving to ST's current ULD, not guessing.
- **`led_transition` uses a conservative approximation, not a guarantee.**
  The sensor pipelines: when frame N's data-ready fires, frame N+1's
  integration window may already be open. The firmware therefore marks **the
  first frame emitted after any LED level change** with `led_transition=1`.
  It cannot know how much of that frame's integration actually straddled the
  change — the marking is a conservative envelope. Consequence for
  `LED BLINK 1`: the drive flips after *every* frame, so **every blink-mode
  frame after the first flip carries `led_transition=1`**. Strict analyses that discard marked
  frames therefore cannot use blink data at all; blink-mode analysis must
  instead use each frame's `led_state` tag and accept a bounded contamination
  (roughly the readout latency divided by the 66 ms frame period, i.e. a few
  percent of the integration). Phase-based `LED ON`/`LED OFF` captures (the
  trial runner's approach) are the clean alternative and are what the starter
  trials use.
- **`PING` and `BANNER` existed from M1** even though the milestone plan said
  "no command handling" — `orient.py` needs `PING` to verify the ACK path,
  and `BANNER` covers the board-didn't-reset-on-open case.

## 6. RRV2 extensions (additive, wire format unchanged)

The RRV2 robot firmware adds motor commands under the §4 grammar. Ranging
frames, banner structure, and all v1 semantics are unchanged, so
`protocol_version` stays 1; hosts that don't send these commands are
unaffected.

| command | reply | notes |
|---------|-------|-------|
| `MOT L\|R <pct> <ms>` | `ACK MOT <side> <pct> <ms> enc L=<n> R=<n>` | timed run: pct −100..100, ms 50–10000; the firmware auto-coasts on deadline expiry and emits a `0x02` log line with encoder counts. A new MOT to the same side re-arms the deadline. |
| `MOT B <pctL> <pctR> <ms>` (or `MOT B <pct> <ms>`) | `ACK MOT B <pctL> <pctR> <ms> enc L=<n> R=<n>` | both motors in the same handler pass (sub-ms skew), independent per-side values. The sides are mirror-mounted: robot-forward is opposite signs (currently L<0, R>0). |
| `MOT STOP` | `ACK MOT STOP` | immediately coasts both motors and clears deadlines |
| `ENC` | `ACK ENC L=<n> R=<n>` | quadrature counts since boot (never reset) |

## 7. Version history

- **v1** — initial. 22-byte header + tag, 9-byte zone records, 10-byte
  zone-target records, PING/BANNER, command set as above.
- **v1 + RRV2 extensions (2026-07-30)** — `MOT` / `ENC` commands (§6); no
  marker LED on the robot (`led_gpio=-1`, LED drive commands answer `ERR`);
  I2C on GPIO8/GPIO7. Wire format and `protocol_version` unchanged.


## Optional local-control commands

`LOCAL START` requests an explicit native local start only when an implemented
control owner is bound at startup. The owner must check stopped/current configured
safety; boot, reconnect and configuration changes do not start motion. Success is
`ACK LOCAL START`; failure is `ERR LOCAL START code=N`, using the native Result
code (unsupported=2, busy=5, not_ready=7, failed=9). Unimplemented builds are
conservatively unsupported. No asynchronous start completion is accepted.

`LOCAL STOP` unconditionally stops motors and retires fleet ownership, replying
`ACK LOCAL STOP`, even if local control is unsupported or no host is connected.
It does not replace the existing `MOT STOP`. Plain `START`/`STOP` retains its
sensor-stream meaning. LOCAL accepts exactly START or STOP (case-insensitive,
ASCII spaces permitted); extra tokens/embedded NUL/invalid syntax are rejected.
The existing96-byte input bound and one-error overlong-line discard apply.
These optional commands and synthetic tests are software interfaces, not physical
local-safety, stopping-distance or cliff-response qualification.
