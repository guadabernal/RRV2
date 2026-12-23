# Shape detection

Robots move around a space and work out where a vine robot lies in it, from IR LEDs along the vine: which LED
each light is, and where each LED is. Every ToF packet carries each zone's ambient (kcps/SPAD) along with its
range, so this needs nothing from the firmware or the link that exploring does not.

- `beacons.md`: what the LEDs flash and how a robot reads them, with the reading and the trials behind the choice.
- `experiments.md`: the next runs, the conditions of each and what it has to show.
- `data/notes.md`: what each recording and run was, and what it showed. Figures are in `figures/`.
- Explore with **record to** shape keeps every ToF frame with the encoders, IMU, commands and the mission's
  decisions in `data/runs/`.
- Bench tests: **Start ToF recording** on the website's Test tab writes `data/tof/<run>.csv`; draw it with
  `python shape/analysis/tof.py`. `python shape/analysis/led.py` draws the LED bench tests of 2026-11-16
  (`archive/2026-11-16/`) as paper figures.

## The vine experiments

An inflated vine robot lies in the maze, fixed to the floor, with IR LEDs at fixed points along it. An Arduino
Mega flashes them. A robot explores, or drives a set route, or is driven by hand, and maps; it is told the LEDs'
code book and nothing of when they switch, since in the field the vine and the robot share no clock. The PC that
runs the robots also runs the Mega, and writes every change of an LED into the run's capture: that record is for
checking afterwards, and nothing a robot does uses it.

### The emitter driver

- **The board**: an Arduino Mega 2560 R3 on the PC's USB, running `transmitter/mega_emitter`. From that folder:
  `pio run -t upload` (add `--upload-port COM5` if it picks the wrong port), or open `mega_emitter.ino` in the
  Arduino IDE (board: Arduino Mega or Mega 2560; library: Adafruit NeoPixel). It ran the six LEDs of 2026-12-14.
- **The LEDs**: the IR_LED_Module boards, one WS2811F and one 940 nm LED each, chained 5V / DATA / GND, IN to OUT
  (the arrow on the back). The chain's 5 V comes from its own supply, never from the Mega: supply + to the first
  module's 5V pad, supply GND to its GND pad and to a GND pin of the Mega. Mega pin 6, through 330 to 470 ohm, to
  the first module's DATA. Each LED draws about 20 mA when lit. LED n is the n-th module from the Mega, counted
  from 0.
- **On or off, nothing between**: a lit LED's module is sent 255 on all three outputs and a dark one 0, so the
  chip never dims the LED.
- **The indicator**: pin 13 (the board's own LED) is high whenever any LED is on. A visible LED on that pin, in the
  phone's view, times a video against the capture, as the red LED did on 2026-11-23.
- Plain LEDs, one a pin, work too (wiring: one LED a pin, and the pins in order), each through a transistor.
- The Mega sends the chain its state again twice a second, so a chain powered up after the board, or a module that
  lost its state, does not stay lit unseen.

`python rrv2/emitters/link.py COM5 --leds 20` (or no port: it finds the Mega) checks the board with no server
running: what answered, each LED in turn for half a second, then all together three times, with every change the
board reports and how long after it the PC heard. `python rrv2/emitters/verify_led.py` (LED verification), left
running, blinks LEDs 0 to 7 every time the Mega is plugged in, the rate alternating along the chain (even LEDs 1 s on
and off, odd ones a quarter second; `--led` and `--ms` pick others), until Ctrl-C: plug in each LED board, or the
chain, in turn and watch it on a phone.

`python web/server.py` finds the Mega by itself (`--emitter COM5` names its port; `--emitter sim` is a pretend one,
for trying the page). On the **Shape** tab: set the wiring (how many LEDs), click each LED's button to see that it
lights (a phone camera shows 940 nm faintly) and that the buttons' order is the order along the vine, and fill in
the **vine layout**: each LED's `channel` (its place in the chain), `s_m` (how far along the vine it is), its `side`,
and `xy` if its place has been measured, in metres from the robot's start mark, x the way the robot faces at Start
and y to its left. The layout is kept in `data/vine.json` and written into every run.

### What the LEDs flash

| scheme | what the LEDs do | which LED is which |
| --- | --- | --- |
| `words` | every LED repeats its own 13-bit word, all the time, 300 ms a bit, all words starting together | read from any stretch of an LED's light a word long (3.9 s), with no clock shared: no turn of one word is near a turn of another |
| `codes` | every LED repeats its own 15-bit frame with a sync word (7.5 s at 500 ms a bit) | read from the light too, but a third of the bits say nothing of which LED, and a frame outlasts most views: kept to hold `words` against |
| `sequence` | one LED at a time, each flashing `flashes` times before the next | only by the emitter's own clock: for checking the chain |
| `together` | all on and off in step | nothing in the light says |
| `single` | one LED on and off | there is only one |
| `steady` | on, and left on | for the bench |

`words` is the scheme to run (`beacons.md` says why). Its book is set by how many words it holds (**book of**: at
least the vine's LEDs; a book of 6 is 3 bits apart at every turn, one of 32 is 2) and the words' length
(**of ... bits**: 13 unless set). `rrv2/emitters/schemes.py` makes the same book wherever it runs, so the emitter
and the robots hold the same one from those two numbers.

**A vine that grows** has LEDs still inside it, turned in on itself, until the tip reaches them. The emitter holds back
any LED said to be inside (`GATE` in the sketch, version 2): it keeps its place in the scheme and stays dark. On the Explore tab,
**LEDs out of the tip** says how many are out: press **+** as each comes out. That is written into the run (`out`).

The Mega keeps the time of a scheme and reports every change with its own clock; the PC lines the two clocks up
every two seconds (`rrv2/emitters/link.py`). Records in a capture, all `event: "emitter"`: `snapshot` (what there is
and what it is doing, at the top of every run), `scheme` (the scheme, whole), `state` (the LEDs lit from this moment:
`on`; its `host_time` is when they changed), `start`, `stop`, `armed`. The driver's own log, `data/emitter/<date>.jsonl`,
holds the same for the whole session, run or no run.

### What a robot does about them

- **Light that lasts** (`rrv2/explore/irhold.py`): a zone's ambient 1000 kcps/SPAD (**rise**) over its own
  background, along one bearing in two frames running, is a pulse. One frame of the robot's own ToF light off
  something shiny is not: every bit an LED sends is three frames.
- **Read the LEDs' words** (`rrv2/sensing/beacons.py`): each light is held on its bearing in the world as the robot
  turns and moves, and held against every word of the book at every turn. It is given an LED's name only when it
  follows that word well, and better than any other, over a word and two bits; otherwise it is not named, and the
  robot keeps listening. A light once read gives the emitter's clock, and later lights are read against it from
  8 bits. The book is that of the scheme set on the Shape tab: its words and bit time go into the run's first
  record (`beacons`), its timing goes nowhere.
- **Turn to centre it** (`rrv2/explore/runner.py`): a robot that sees a pulse turns on the spot until the light is
  straight ahead (within 4 degrees) and watches. With the words read it goes on once its LED has a name and it
  has stood there a whole word (4.1 s), which is what it takes to share the light out among LEDs flashing at once
  (**watch** seconds at most), leaves a light that follows no word once it has watched long enough to tell, and
  turns to an LED it has read again only along a bearing 40 degrees or more from those it watched it along:
  what places an LED is seeing it from different sides. With **approach to** set it also creeps forward until
  what is ahead is that near. Every track is in the capture (`ir_track`: start, centred, end, with the robot's
  pose, the LED read, and how far off it is by its brightness and by the range ahead).
- **Place them as it goes** (`rrv2/sensing/locate.py`, in a process of its own: `rrv2/explore/vinewatch.py`): with the
  words read, every 2 s the LEDs are placed on the map from what has been seen by then, and the page draws them. An
  LED is **observed** (a filled dot: it was seen, and what was seen leaves one place for it), **derived** (an open dot: never
  seen, but between two neighbours that were, at the vine's known spacing), or not placed. Nothing is drawn for one
  beyond the first or last seen, or for one whose place is still open. Every change goes into the capture (`leds`).
- **See the vine for what it is**: between neighbours that are placed, the cells the tube covers are occupied, and cells
  that hold only what was seen through the clear skin are unknown again, for the page and for the planning alike. It is laid over
  the map every 2 s, not written into it, so it follows the LEDs when they move.
- **Keep up with a vine that moves**: what appears on the map where it had been free is drawn in cyan, ringed where it
  is still advancing, and is planned round at once, but the robot does not find its place by it until it has stood
  there 20 s; what is gone is forgotten (`rrv2/sensing/mapping.py`). An LED stays where it was placed unless what is seen
  of it and of the LEDs beyond it, towards the tip, fits two places in turn much better than one: then only the later
  counts (`rrv2/sensing/leds.py` `since_moved`). The capture has both (`changes`, `leds`).
- **Join maps by them** (two robots or more): LEDs both robots have observed say where one map lies on the other; the pose
  graph looks there first, and takes it only if the ToF returns bear it out (`rrv2/sensing/slam.py`).
- **A zone's range while it is lit** is not to be trusted to exist: an LED's light costs the zones that look at
  it their range more than half the time, and the frame after (`beacons.md`). Nothing is biased by it.

### Running them

On the **Explore** tab, **vine experiment** sets up a run of each; change anything before Start. Write what is where
under **note**. Every run is a capture in `data/runs/`.

| vine experiment | what | settings |
| --- | --- | --- |
| pose check: explore and keep moving, LEDs dark | Whether one robot's map holds still, against the overhead video. | explore, nothing flashing; keep moving when the map is done |
| growing vine: robot standing still | Whether growth is seen, with nothing else moving. | drive: by hand, and nobody drives; `words` from Start; no LED let out yet |
| growing vine: explore and read | The whole thing with a vine that grows. | as "words: explore...", no LED let out yet |
| 1: map the vine, no LEDs | How one robot maps the vine. | explore, nothing flashing |
| dark for 120 s, then words | Nothing is placed before anything is seen. | as the next, the LEDs from 120 s |
| standing still, LEDs dark | The sensors alone: one target a zone against two. | drive: by hand, and nobody drives |
| set route, LEDs dark | The same, moving. | drive: a set route; nothing flashing |
| words: explore, turn to each LED and read it | The whole thing: the robot explores, turns to each LED it sees, reads it, and goes on. | on IR: turn to centre it; read the LEDs' words; `words` from Start; keep moving when the map is done |
| set route: words, 300 ms a bit | One flashing scheme against another on the same path: the robot drives `routes/vine_pass.json` and does nothing about the light. | drive: a set route; on IR: carry on; `words` |
| set route: words, 200 ms a bit | The same with shorter bits. | as above, bit 200 ms |
| set route: 15-bit frames, 500 ms a bit | The same with the scheme of 12_14_1739. | as above, `codes` |

- **A set route** (not used for now: the wheels slip too much to repeat one) (`rrv2/explore/route.py`): a course in `routes/`, the same every run. Put the robot on the route's
  start, facing as it says. `routes/vine_pass.json` is laid out on the map of run 12_14_1739 (its description says
  where it starts): check it against the arena before the first run. The robot goes round nothing: the guard stops
  it at anything in its way.
- **Keep moving when the map is done**: a robot with nothing left to explore drives home and stands there. With
  this ticked it goes instead to the place it can stand that is farthest from where it has been lately, then the
  next, until STOP ALL (`rrv2/explore/mission.py` `keep_moving`). A run with it ticked never ends by itself.
- **Pause / Resume**, beside Start while robots explore: they stand where they are while someone reaches in, and then go on on a new
  plan. The sensors, the map, the LEDs and the recording carry on (`paused` in the capture), so hands in view are mapped too.
  With a growing vine part of the way out, Pause also lets the next LED out: it flashes from then on, and **+** is not needed.
- **Stopping**: STOP ALL ends the run, closes its capture and puts out the LEDs that Start set flashing. A scheme
  played from the Shape tab plays on until **All off**.
- **If exploring fails**: pick the robot under **arrow keys drive** and drive it with the arrow keys. It leaves the
  mission, and the run carries on by hand with the same map and capture. Or start **drive: by hand** from the
  beginning. Nothing guards a robot driven by hand.
- **flash the LEDs** on the Explore tab plays whatever scheme is set on the Shape tab, the set time after Start,
  and ends it with the run. Or play and stop them by hand from the Shape tab during a run: that is recorded just
  the same.

### Afterwards

`python shape/analysis/vine.py shape/data/runs/<run>.jsonl.gz` replays the run for the robot's poses and the map,
and then, given only the code book:

1. reads every light curve (`rrv2/sensing/beacons.py`), and from the curves read, the emitter's clock;
2. places every LED (`rrv2/sensing/leds.py`): one bearing from each place a sensor stood and saw it, its range
   from how bright it was, and all the LEDs together as a chain, neighbours the layout's distance apart (or about
   15 cm). An LED is placed only if it was observed, or lies between two that were;
3. does the same with what had been seen at each moment of the run and nothing later, with the code the live page
   runs: `history.csv`, when each LED was first placed, on what, and how its place moved;
4. takes the chain as the vine: flags the ToF returns that came from behind it, and gives the map with those let
   go and the tube's strip occupied.

When the capture holds the emitter's own record it is used only to check the reading (how far the clock read is
from it, and whose light each curve really was). `--emitter-clock` takes the schedule from that record instead,
for schemes that cannot be read from the light (`sequence`). It writes `figures/vine/<run>/`: `leds.csv`,
`history.csv`, `curves.csv`, `map.png`, `timeline.png`, `corridor.png`, and for a vine that grows `changes.csv` (what
appeared on the map, and when) and `let_out.csv` (how long after each LED came out it was named, and placed). For a run
filmed from above it compares the pose and the LEDs' places against the video's, and never places by them.

- `python shape/analysis/overhead.py track <run> --video <phone video> --start <s>` finds the robot in the overhead video,
  ten times a second: its true path and heading, whatever it drove. `... score` holds the pose of every run tracked against
  it (`figures/overhead/`). `track` needs OpenCV (`pip install opencv-python-headless`); nothing else does.
- `python shape/analysis/wheels.py <run> ... [--old <run> ...]` says how well the wheels carried the robot, against that
  track: travel for a metre of wheel turn, sideways slip, turning on the spot, and every stall (the wheels drive, the robot
  stands), by the video and by the IMU alone. With `--old`, one wheel set against another.
- `python shape/analysis/growth.py <run>` judges a vine that grows: the cells the map held to have appeared, against the vine's
  true outline over the run (read off the video into `data/truth/<run>.json`, `vine`), growth by growth.
- `python shape/analysis/body.py <run>` tells the vine from the walls by what their returns are made of, with nothing said of
  where the vine is or what is new (`rrv2/sensing/vinebody.py`): a wall returns like a matt surface, the vine a fifth of that, and
  from inside the tube along its middle. Every 10 s of the run, from what had been seen by then: the vine's cells, its centreline
  (the ridge of the vine-like returns) and its tip; and the LEDs placed from their bearings alone, at the end and, with
  `--leds-every 30`, from the frames up to every half minute alone. `--pose video` takes the robot's place from the overhead track
  and its heading from the gyro in place of the robot's own pose (a run whose wheels stalled). For a filmed run all of it is held
  against the video. Writes `figures/vine/<run>/body.png`, `body_growth.png`, `body.csv`, `body_line.csv`, `body_leds.csv`
  (`body_video...` with `--pose video`). `python shape/analysis/bodyfilm.py <run> --phone <phone video>` makes `<run>_body.mp4`:
  the phone video beside that map as the run went, the centreline, the tip and the LEDs drawn on both, 6x.

- `python shape/analysis/live.py <capture>` plays a run through the live code at the speed it happened, and says
  whether this computer keeps up.
- `python shape/analysis/targets.py <captures>` holds runs with one target a zone against runs with two;
  with `--map`, a two-target run mapped from each zone's strongest target and from its nearest.
- `python shape/analysis/schemes_trial.py` holds flashing schemes against each other with no robot: on the
  recorded paths of 2026-12-14 and on the set course (`figures/vine/beacons_schemes.csv`, `.png`).
- `python shape/analysis/synthetic.py --scheme words` makes a pretend capture with a known answer (a walled
  arena, a vine, six LEDs) in `data/synthetic/`, to check `vine.py` against; with `--grow` the vine grows as the robot
  drives, and then swings aside (`--swing`, degrees). `python tests/pretend_robot.py`,
  with the server started with `--emitter sim`, is a robot that is not there, in the same arena: it rehearses
  a whole run, page and all, with no robot, no vine and no Mega.
- `python shape/analysis/video.py shape/data/runs/<run>.jsonl.gz --phone <phone video>
  --leds figures/vine/<run>/history.csv` makes `figures/vine/<run>/<run>_video.mp4`: the phone video from Start beside the map
  as the run had it, the ambient and the LEDs' schedule, 3x, with each LED drawn on both from the moment it was
  placed, where it was placed then, the robot's outline as its pose has it, and their true places on the map (`--cut <file>` also writes the phone video cut to the run, `--still T` one frame; `--phone-start <s>`
  for a run not tracked).

## Earlier trials

- **2026-11-16, bench**: LEDs in front of a still robot (`archive/2026-11-16/`, with its notes and figures).
- **2026-11-23 and 24, an Uno on its own**: five LEDs each sending its 15-bit frame, a robot exploring and
  standing still at each pulse ("freeze for IR"). The sketches and videos are in `archive/2026-11-23/`; what the runs were and
  showed is in `data/notes.md`.
- Removed on 2026-12-16, and to be had from commit `ca8bf0f`: `analysis/against_video.py`, the LEDs placed by back-projecting
  every lit frame against placing them by bearings and as a chain (3.8 cm in the middle with 11 of 18 placed, against 3.5 with all 18).
- Removed on 2026-12-15, and to be had from commit `6f68439`: freezing for IR and its analysis
  (`analysis/freezes.py`, `rrv2/sensing/ir.py` `read_frames`); the angle test on a stand, which was never run
  (`analysis/stand.py`, `bearings.py`, the Shape tab's trials); `analysis/material.py` (ranging through the vine's
  skin on the bench: the runs of 2026-12-14 answered it, `data/notes.md`); the `binary` scheme and the gate that let
  a robot react only in step with the emitter, neither of which works without the emitter's clock.
