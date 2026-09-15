> **Reference copy (2026-09-15)** from the quick-test rig. On RRV2 there is no marker LED (GPIO13 is on the SPI bus), so the LED half of this plan fails by design; the tape half works unchanged. Paths in this document are the rig's: `marker_study/host` is `RRV2/host`, and the firmware is `src/main.cpp` flashed with `pio run -t upload` rather than the Arduino IDE.

# 20-minute VL53L5CX marker feasibility test

This is the shortest useful test for the question:

> Can one forward-facing VL53L5CX recover a coarse bearing to either the 3M
> Scotchlite 03456 tape or one of the generic 940 nm emitters, and does the
> tape also retain a useful ToF range?

It is deliberately **not** a full characterization. It uses five positions
per marker, 15 frames per state, one sensor configuration, and paired
reference/active captures. The generated figures are suitable for deciding
whether either hardware option deserves a larger experiment.

## 1. What the quick test measures

For the tape, the report uses the increase in target-0
`signal_per_spad` between a covered and exposed tape fixture. It also reports
the status-5 distance in the detected tape zones.

For the LED, the report uses the increase in `ambient_per_spad` between the
same physical emitter electrically off and on. It separately plots local
changes in `nb_spads_enabled`, target validity, active signal, and distance.
The LED does not create its own time-correlated ToF peak; any displayed
`distance_mm` is the scene/background range in that zone, not range to the
LED.

The quick report creates:

- `quick_maps.png` — paired spatial differences for every test position;
- `quick_bearing.png` — placed bearing versus the 8x8-grid centroid;
- `quick_strength.png` — marker-channel response across distance/duty;
- `quick_range.png` — tape only, placed versus measured range;
- `quick_blinding.png` — LED only, local ToF degradation;
- `quick_metrics.csv` and `quick_summary.txt` — numerical results and a
  restrained feasibility verdict.

## 2. Hardware you already have

### Tape fixture

Use the **3M Scotchlite Silver Reflective Tape 03456, 2 in x 36 in**.

1. Cut a **2 in x 2 in square**.
2. Stick it flat to a rigid card at least about 4 in x 4 in. Matte black or
   otherwise non-shiny card is preferable.
3. Add a hinged piece of matte card that lies flat over the tape. The fixture
   must stay fixed while you alternate covered/reference and exposed/active.
4. Keep the tape square facing the sensor for this quick test. Yaw tolerance
   belongs in the follow-up only if the marker is promising.

Do not use a mirror-like silver tape as a substitute; this test is specifically
for the supplied retroreflective tape.

### Which part in the LED kit to use

Use **one two-lead 940 nm emitter**, preferably the 5 mm part for the first
run. Do not use the three-pin parts marked 1738/1838/0038/1638: those are IR
receiver/demodulator parts, not emitters.

The emitter is invisible or only faintly visible to human eyes. Check it with
a phone camera before the experiment. Some phones filter 940 nm strongly, so
also try the front camera or another camera if necessary.

### Fastest LED wiring: direct GPIO drive

For this brief feasibility test, one conventional low-current emitter can be
run conservatively from GPIO13:

```text
GPIO13 ---- 220 ohm resistor ---- LED anode
GND    -------------------------- LED cathode
```

- Start with **220 ohm** and one LED.
- The longer lead is commonly the anode, but verify the package or test both
  orientations briefly; reverse polarity normally produces no light.
- Use a 2–3 m pair of wires if the ESP32/sensor stays at the robot position
  while the LED is moved to 2 m.
- Keep the LED aimed directly at the sensor. A narrow 5 mm package can vanish
  quickly when mis-aimed.

The firmware drives GPIO13 low before PWM is attached. Do not omit the series
resistor.

### Stronger optional LED wiring

Use the original low-side MOSFET circuit when available:

```text
GPIO13 -- 100 ohm -- MOSFET gate
                    gate -- 10 kohm -- GND
MOSFET source ------------------ GND
5 V -- 180 to 220 ohm -- LED anode
LED cathode -------------------- MOSFET drain
```

This is preferable if the direct-drive LED is visible at 0.5 m but not 1–2 m.
Do not change both LED current and marker geometry in the middle of one run;
start a new trial so the metadata remains meaningful.

### Sensor wiring

The SparkFun Qwiic-style VL53L5CX board is powered from regulated 3.3 V:

| VL53L5CX breakout | Waveshare ESP32-S3-Zero |
|---|---|
| 3V3 | 3V3 |
| GND | GND |
| SDA | GPIO8 |
| SCL | GPIO9 |
| INT | not connected |

The quick firmware uses 400 kHz I2C and 8x8 at 10 Hz for margin. Keep the I2C
connection short. No large bulk capacitor is required by the procedure; add
modest local bulk capacitance only if the real board resets or the 3.3 V rail
is measured to droop.

## 3. Flash the firmware

1. Install an Arduino-ESP32 2.x or 3.x core and the SparkFun VL53L5CX Arduino
   library.
2. Select **Waveshare ESP32-S3-Zero** or **ESP32S3 Dev Module**.
3. Enable **USB CDC On Boot**.
4. Open `firmware/marker_study/marker_study.ino` and flash it.
5. Close the Arduino Serial Monitor before running Python.

For this quick test, the stock SparkFun setting of **one target per zone is
accepted**. You do not need to edit `VL53L5CX_NB_TARGET_PER_ZONE`. A two-target
library build is also accepted. With one target, the target-1 CSV columns are
left blank.

Disabling the motion-indicator plugin in the library is optional for this
short run. The firmware warns if it is still compiled in, but the host does
not block the test.

At connection, verify the banner contains at least:

```text
sensor_online=1
resolution=64
ranging_freq_hz=10
led_pwm_ok=1       # required for the controlled LED trial
nb_target_per_zone=1 or 2
```

## 4. Install the host software

From the project:

```bash
cd marker_study/host
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Install `pyserial`, not the unrelated package named `serial`.

## 5. Lay out the five positions

Place the sensor level, at approximately the intended robot height. Keep the
marker center at the same height as the sensor optical center. Ordinary indoor
clutter can remain, but avoid direct sun through a nearby window during this
first test.

Mark these positions on the floor/table:

| condition | range from sensor | horizontal offset | nominal bearing |
|---|---:|---:|---:|
| near centre | 0.50 m | 0 | 0 deg |
| left | 1.00 m | 0.27 m left | -15 deg |
| centre | 1.00 m | 0 | 0 deg |
| right | 1.00 m | 0.27 m right | +15 deg |
| far centre | 2.00 m | 0 | 0 deg |

Measure range along the sensor-to-marker line. The 27 cm offset at 1 m is an
adequate quick approximation to 15 degrees.

### Direction calibration (included in the one-command run)

Signed left/right bearings require the correct raw-zone transform. On the
first real `quick_test.py` run, the program automatically performs a short
three-capture wizard before starting the marker trials:

1. clear the field of view;
2. hold the tape square in the scene top-right;
3. move it to the scene top-left.

All directions are stated from behind the sensor, looking outward. The result
is saved in `configs/orientation.json` and reused while the sensor mounting is
unchanged. Use `--reorient` after rotating/remounting the breakout. The raw
CSV always stays in sensor zone order, so the transform can be changed later
without recapturing data.

Use `--allow-uncalibrated` only when you care about visibility maps but not
trustworthy signed bearings.

## 6. Run the complete test

With both fixtures ready:

```bash
python quick_test.py both
```

On the first run, the program performs the short direction-calibration wizard,
then runs the tape test first and the LED test second. It saves figures without
stopping to open plot windows. Press Enter at each prompt as soon as the fixture
is correctly placed; otherwise capture starts automatically after 45 seconds.

Separate runs are also available:

```bash
python quick_test.py tape
python quick_test.py led
```

Use an explicit port only if auto-discovery finds more than one board:

```bash
python quick_test.py both --port /dev/cu.usbmodemXXXX
```

The code refuses to overwrite an existing trial directory, checks every
captured frame against the expected tag/configuration/LED state, rejects LED
transition frames that survive the settling interval, and aborts on a sequence
gap inside a capture.

### Realistic timing

Once the sensor and marker fixtures are built:

- direction calibration: about 1–2 minutes on the first run;
- tape positions: about 6–8 minutes;
- LED positions and low/full centre duty: about 5–7 minutes;
- report generation: normally under a minute.

The hardware assembly is not included in the 20-minute estimate.

## 7. Read the figures

### Tape is promising when

- the exposed-minus-covered `signal_per_spad` map shows a compact positive
  blob at every 1 m left/centre/right position;
- the centroid moves monotonically left → centre → right;
- the status-5 range in the blob is close to the tape/card distance;
- the response is still visible at 2 m, or at least fails gradually rather
  than creating a frame-wide artifact.

### LED is promising when

- on-minus-off `ambient_per_spad` shows a compact positive blob;
- the centroid moves monotonically left → centre → right;
- the 25% centre-duty point is detectable, or full duty is strong without
  excessive spread;
- `quick_blinding.png` does not show unacceptable local loss of active ToF
  where the beacon sits.

For this quick screen, an angular error around one 8x8 column (roughly
5.6 degrees) is not automatically a failure. The more important question is
whether the response is localized and moves in the correct direction.

Do not treat the displayed maximum range as a formal range specification.
There are only two tested distances beyond the near point, no randomized
repetitions, and no calibrated false-alarm threshold.

## 8. Fast troubleshooting

| observation | most likely cause | immediate check |
|---|---|---|
| LED gives no ambient increase even at 0.5 m | receiver part used, reversed emitter, weak/direct drive, or poor aiming | use a two-lead emitter, phone-camera check, reverse it, aim directly, then try MOSFET drive |
| LED appears in most zones | room/surface bounce, sunlight, or saturation | dim nearby IR sources, avoid the window, lower PWM duty, add a short black tube around the emitter |
| tape gives little signal increase | wrong face/material, cover or fixture moved, extreme angle | use the adhesive tape's exposed retroreflective face, set yaw to 0, retry at 0.5 m |
| tape is bright but no valid range | active return saturated/blurred or target 0 selected unexpectedly | inspect status/sigma maps, reduce tape area or move farther; keep the raw trial |
| left/right plot is mirrored or vertical | orientation transform stale/wrong | run `python quick_test.py tape --reorient` for a new capture, or rerun `orient.py --save` and regenerate an existing report |
| run aborts on transition frame | settling interval too short on real silicon | change `settle_s` in the quick YAML from 0.40 to 0.70 s and rerun |
| `led_pwm_ok=0` | LEDC attach failed | use a supported Arduino-ESP32 core/board selection and reflash |
| no ranging frames | sensor offline or wrong USB firmware | inspect banner/logs; verify 3V3/GND/SDA8/SCL9 and USB CDC On Boot |

To regenerate figures after changing only an orientation transform or report
code:

```bash
python quick_report.py ../data/<trial_id> --no-show
```

## 9. Safety and data discipline

- Use a current-limiting resistor with every LED.
- Do not stare into an IR emitter at close range simply because it is not
  visibly bright.
- Keep the raw `frames.csv` and `meta.json`; plots can always be regenerated.
- Record which physical LED package was used, resistor value, drive circuit,
  room lighting, and any change made between trials in a lab note.
