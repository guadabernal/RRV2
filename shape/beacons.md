# Beacons with no shared clock

What the vine's LEDs flash, how a robot reads which LED a light is, and why: the reading behind the choice
(2026-12-15), the trials on the runs of 2026-12-14, and what is still to be confirmed on the robots.

## The problem

- **Emitters.** IR LEDs along the vine, about 15 cm apart, 6 now and up to 30 later. Each is fully on or fully off.
  One controller drives them all, so they keep time with each other.
- **Receiver.** A robot's three ToF sensors give, ten times a second, the ambient light in 8 x 8 zones each (a
  zone is 5.6 degrees wide). An LED in view raises one to four zones by 400 to 40 000 kcps/SPAD over a floor of
  20 to 100.
- **No clock is shared.** In the field the vine and the robot are separate systems. They share only what is fixed
  in advance: the code book (what each LED flashes and how long a bit lasts), the LEDs' order along the vine and
  roughly how far apart they are.
- **What is wanted.** Which LED a lit zone is, almost never wrongly, within the few seconds an LED stays in view of
  a moving robot; light that is not an LED refused; each LED lit much of the time, because every lit frame is
  also a bearing to it; and the same for 30 LEDs as for 6.

On 2026-12-14 the LEDs' identity came from the emitter's own record of when each was on. That is not available
in the field, and neither is the gate that let a robot react only to light "in step with the emitter".

## What has been done about this elsewhere

- **Lights and radio beacons.** A lighthouse is told from its neighbours by its rhythm (flashing, group
  flashing, occulting, Morse) [1]. IALA's guideline on rhythmic characters [2] holds that shorter periods are
  identified sooner, that eclipses should stay short so the light is not lost, and that lights flashed in
  sequence along a channel give direction but fail when a viewer sees them out of order. VOR and NDB stations
  repeat a Morse identifier [3, 4]. LORAN-C marks time with a master station's extra pulse, the secondaries
  following at fixed delays [5]: a common marker turns a time slot into an identity.
- **Sharing a channel.** By time (slots after a common marker: LORAN, the Lighthouse 1.0 sync flash [6]), by
  frequency (each beacon its own blink rate: a window of L samples tells about L/2 rates apart [7]), or by code.
  Gold codes [8, 9] and optical orthogonal codes [10, 11] are built for many users adding up on one detector;
  the orthogonal codes are sparse (three lit bits in 37 for 6 users, in 181 for 30), so an LED would be lit 2 to
  8% of the time. For beacons each seen in its own pixel, and read from any moment, the fitting family is the
  cyclically permutable codes (Gilbert 1963 [12]; [13, 14]): words chosen so that every turn of every word is
  some bits from every turn of every other. Comma-free codes and frame markers [16, 17] are the alternative, at
  the cost of bits that carry no identity.
- **Cameras reading lamps.** The camera-communication schemes of IEEE 802.15.7 (UFSOOK and its kin [19, 20, 21])
  blink far above the frame rate and need an exposure much shorter than a blink; with a sensor that gathers
  light over most of a 100 ms frame they do not transfer. Their lessons do: clocks that are not shared make
  errors come in bursts as samples slide across bit edges, and the cure is several samples a bit [18, 22, 23].
  Luxapose [24] and the "visual light landmarks" of Rajagopal et al. [25] give each lamp a tone; the latter
  found a preamble sent by all lamps together made the start of a frame much easier to find.
- **Markers that blink an identity.** CoBe [26]: beacons that share no clock repeat a 15-bit word, one bit a
  camera frame, and a table maps every turn and every one-bit error of each word to its beacon; anything else
  is refused. Licea et al. [7] set out the theory for the UVDAR markers on drones: words equal under turning,
  1, 2 or 3 bits apart (no protection, detection, correction), limits on runs of ones (a steady reflection is
  no word) and zeros (a dark LED must still be followed), plain on-off words read sooner than Manchester, and a
  word no longer than the clocks' mismatch allows. Outdoors they found 47 to 66% of errors a single sample
  long. Earlier UVDAR and event-camera markers used blink rates [27, 28, 29]. BeAMS [33] uses on-off infrared
  beacons at 10 Hz that share no clock.
- **Not found.** A receiver as slow as this one that gathers light over the whole frame; tables of the best
  codes under limits on runs and lit share; anything on handing over by silence for optical beacons, or on
  beacons whose transmissions tell a searcher where to look next.

## The candidates

| Scheme | How identity is carried | Lit share, 6 / 30 LEDs | What limits it |
| --- | --- | --- | --- |
| One LED at a time (run on 2026-12-14) | whose turn it is | 8% / 2% | all LEDs flash alike: without the emitter's clock nothing says whose turn it is |
| One at a time after a start mark, 2 s of dark handing over | the turn, counted from a mark all LEDs flash | 7% / 1% | the mark and the turn must be seen in one view: a wait of up to a whole cycle (33 s / 158 s) |
| All flash together, then a slot each (LORAN, [25]) | the slot after the common flash | 33% / 9% | the frame grows with the LEDs; an LED dark for 9 s cannot be followed |
| Each LED its own blink rate | the rate | 50% | rates crowd together: 30 between 0.4 and 2.5 Hz are 0.07 Hz apart, 14 s to tell two apart |
| Frames with a sync word (run on 2026-12-14: `codes`) | 10 bits after 1110 | 40 to 47% | 5 of 15 bits carry no identity; 7.5 s a frame at 500 ms a bit |
| Sets of three in turn, a word each | the word | 24% / 5% | as words, lit a fraction of the time |
| Gold codes, 31 bits | the code | 47% | 9.3 s a code; runs of 8 to 10 dark bits |
| Cyclic words (`words`) | the word, at any turn | 53 to 56% | none of the above; a word is 2.7 to 4.5 s |

## Trials

**The reader.** `rrv2/sensing/beacons.py`: a lit zone starts a light curve at the bearing in the world it looks
along; every frame then adds what is seen along that bearing, lit or dark, as the robot turns and moves. The
curve is held against every LED's pattern at every shift in time (a bank of matched filters) and is given an
LED's identity only if it follows that pattern with a correlation of 0.8, 0.15 better than any other LED's,
over a word and two bits; otherwise it is refused. One curve read sets the emitter's clock for the robot (the
LEDs keep time together), and later curves are read against it from 8 bits, with a margin of 0.25.

**On the real coded run.** 12_14_1739 (15-bit frames with a sync word, 500 ms a bit), read with no schedule
(`analysis/vine.py`, `figures/vine/12_14_1739/curves.csv`): of 237 light curves the reader names 35, 30 alone
and 5 against the clock the others gave. All 35 are the LED the emitter's own record says was flashing that way;
none is wrong. Four of them are not the LED itself but its reflection in the floor, at the LED's bearing and
14 to 20 degrees below it, flashing its word. The rest were not named because they were too short for a 7.5 s
frame (174), steady (25), or fitted nothing or two LEDs (3). LEDs 1 to 5 were named; LED 0 never was, and is
still placed, by its bearings from the two places it was seen and by the chain. The clock read from the light
puts the LEDs' changes 25 ms after the emitter's record of them (the record is of the command), 95% of the 29
readings within 7 ms of that. A reader that waits for each frame's sync word named 8
curves on the same run.

**Replays on the recorded paths.** `shape/analysis/schemes_trial.py`: the three runs with LEDs, their robot,
path and frame times kept, their ambient with every LED dark as the background, and the light each scheme would
add from the LEDs' true places (100 kcps/SPAD at 1 m, falling as the square of the distance, within 55 degrees
of the LED's facing; a fifth of it reflected in the floor). Put back in this way, the run's own scheme gives
3000 to 3100 lit frames and 24 to 29 curves named against the real 3805 and 32. Each row: three paths, two
random phases, 36 LEDs to name; a 30-LED book is carried by the same six LEDs. The wait is from a curve's first
lit frame to the first moment it could be named.

| Scheme | LEDs | LEDs named | Curves right / wrong | Wait for a name (s) | Lit frames given a name |
| --- | --- | --- | --- | --- | --- |
| One LED at a time, 10 flashes of 1 s | 6 | 0 of 36 | 0 / 0 | - | 0 of 2 064 |
|  | 30 | 0 of 36 | 0 / 0 | - | 0 of 752 |
| One at a time after a start mark, 2 s of dark handing over | 6 | 0 of 36 | 0 / 0 | - | 0 of 2 031 |
|  | 30 | 0 of 36 | 0 / 0 | - | 0 of 452 |
| All flash together, then a 300 ms slot each | 6 | 36 of 36 | 258 / 1 | 3.5 | 7 347 of 10 307 |
|  | 30 | 0 of 36 | 0 / 0 | - | 0 of 2 841 |
| Each LED its own blink rate, 0.4 to 2.5 Hz | 6 | 35 of 36 | 425 / 1 | 1.3 | 12 941 of 16 051 |
|  | 30 | 36 of 36 | 202 / 0 | 4.3 | 10 497 of 16 121 |
| 15-bit frames with a sync word, 500 ms a bit | 6 | 29 of 36 | 146 / 0 | 8.7 | 7 069 of 12 840 |
|  | 30 | 32 of 36 | 120 / 0 | 8.7 | 7 354 of 14 617 |
| 15-bit frames with a sync word, 300 ms a bit | 6 | 36 of 36 | 227 / 1 | 5.1 | 8 814 of 13 013 |
|  | 30 | 35 of 36 | 166 / 0 | 5.1 | 8 708 of 14 805 |
| Sets of three in turn, 15-bit words | 6 | 34 of 36 | 152 / 0 | 3.5 | 4 879 of 7 557 |
|  | 30 | 13 of 36 | 22 / 0 | 5.1 | 741 of 1 214 |
| Gold codes, 31 bits, 300 ms a bit | 6 | 36 of 36 | 259 / 0 | 2.7 | 9 965 of 14 439 |
|  | 30 | 35 of 36 | 256 / 0 | 2.7 | 11 079 of 16 048 |
| Cyclic words, 9 bits (13 for 30 LEDs), 200 ms a bit | 6 | 36 of 36 | 367 / 0 | 2.3 | 14 039 of 17 891 |
|  | 30 | 36 of 36 | 284 / 0 | 3.1 | 12 541 of 17 336 |
| Cyclic words, 9 bits (13 for 30 LEDs), 300 ms a bit | 6 | 36 of 36 | 271 / 0 | 3.5 | 12 599 of 17 579 |
|  | 30 | 36 of 36 | 219 / 0 | 4.7 | 11 197 of 16 985 |
| Cyclic words, 9 bits (13 for 30 LEDs), 500 ms a bit | 6 | 36 of 36 | 182 / 0 | 5.5 | 10 453 of 17 269 |
|  | 30 | 35 of 36 | 137 / 0 | 7.5 | 8 870 of 16 605 |
| Cyclic words, 13 bits, 300 ms a bit | 6 | 36 of 36 | 257 / 0 | 4.7 | 12 533 of 17 811 |
|  | 30 | 36 of 36 | 219 / 0 | 4.7 | 11 197 of 16 985 |
| Cyclic words, 15 bits, 300 ms a bit | 6 | 36 of 36 | 249 / 0 | 5.1 | 11 818 of 16 877 |
|  | 30 | 36 of 36 | 179 / 0 | 5.1 | 10 075 of 16 917 |

Of the curves that the model puts no LED behind, none to three a row were given a name.

**On a set course.** The same reader on `shape/routes/vine_pass.json`: 4.2 m in 111 s, twice round, the robot
turning to each leg and never stopping, so nothing in its motion depends on the light. LEDs named of six, the
mean of three random phases:

| Scheme | 6 LEDs | 30 LEDs |
| --- | --- | --- |
| One LED at a time, 10 flashes of 1 s | 0 | 0 |
| One at a time after a start mark, 2 s of dark handing over | 0 | 0 |
| All flash together, then a 300 ms slot each | 5.7 | 0 |
| Each LED its own blink rate, 0.4 to 2.5 Hz | 5 | 5.3 |
| 15-bit frames with a sync word, 500 ms a bit | 0 | 0 |
| 15-bit frames with a sync word, 300 ms a bit | 2.7 (2 misnamed) | 2.7 |
| Sets of three in turn, 15-bit words | 0.7 | 0 |
| Gold codes, 31 bits, 300 ms a bit | 0 | 0 |
| Cyclic words, 9 bits (13 for 30 LEDs), 200 ms a bit | 6 | 6 |
| Cyclic words, 9 bits (13 for 30 LEDs), 300 ms a bit | 5.7 | 5 |
| Cyclic words, 9 bits (13 for 30 LEDs), 500 ms a bit | 2.7 | 0 |
| Cyclic words, 13 bits, 300 ms a bit | 5.7 | 5 |
| Cyclic words, 15 bits, 300 ms a bit | 5.7 (1 misnamed) | 3.7 |

On the move an LED is in view 3 to 5 s. A word, or frame, or code longer than that is not read at all.

## The choice

**Every LED lit all the time, each repeating its own 13-bit word at 300 ms a bit, all words starting together**
(`rrv2/emitters/schemes.py` `words`).

- **Why words at any turn.** Nothing is spent on a start mark or a pause, so the word is as short as the number
  of LEDs allows, and a view that begins anywhere in it is as good as one that begins at its start. It is the
  one family in the trials that names every LED on the recorded paths and nearly every one on the set course,
  for 6 LEDs and for 30, with the LEDs lit over half the time (`figures/vine/beacons_schemes.png`).
- **Why 13 bits.** A book of 6 words of 13 bits is 3 bits apart at every turn, so one misread bit still leaves
  the right word nearest; a book of 32 is 2 bits apart. One length serves a vine of any size here. In the
  replays none of 476 readings on the paths were misnamed with it (2 of 468 in another draw), and none of 84 on the course; on the robot, none of 241
  (below). Nine-bit words (2 bits apart for 6 LEDs) are read 1.2 s sooner, and were misnamed in none of 323 readings:
  the trials do not separate the two, the distance does.
- **Why 300 ms a bit.** Three frames a bit: two lie wholly inside every bit wherever the frames fall, and a dark
  bit leaves two frames with clean ranges in the zones the LED lights (below). At 200 ms the replays name more
  (6.0 of 6 on the course) and misname none of 367 on the paths. Whether the ambient is gathered over the whole
  frame, as the replays assume, or sampled in 15 to 20 ms of it, as the edges in the runs of 2026-12-14
  suggest, is not settled: with a sampled ambient 200 ms would read as cleanly as 300. At 500 ms a word outlasts
  the view: 2.7 of 6 on the course.
- **Runs.** No more than 3 lit bits running (a steady light is then never a word) and 2 dark (0.6 s: the
  bearing is not lost, and the curve does not end).
- **Refusing.** A curve that follows no word, or two words alike, is not named; the robot keeps listening. One
  frame of the robot's own ToF light off something shiny never starts anything: light counts when it lasts two
  frames on one bearing, and every bit is three.

**The two ideas considered first.**

- *When an LED goes dark for 2 s it is done and its neighbour starts, so go and look there.* As the way of
  telling the LEDs apart it does not hold up: all LEDs flash alike, so the robot must see a start mark and count
  turns from it in one view, each LED is lit 1 to 7% of the time, and the wait for a given LED is up to a whole
  cycle, growing with the number of LEDs. On the recorded paths and on the set course it names none. Flashing
  one after another does say which way the vine runs, which is what sequenced channel lights are for [2]; with
  words the order along the vine is known from the names themselves.
- *A few at a time with distinct patterns, the next set a similar but different pattern.* It works where the
  LEDs' turn comes while the robot looks (34 of 36 named for 6 LEDs in sets of three), but the LEDs are lit a
  quarter of the time for 6 and a twentieth for 30, and on the set course almost nothing is named. Its one
  advantage, fewer LEDs lit at once, is not needed: neighbours 15 cm apart fall in different zones out to
  about 1.5 m, and where two merge the brighter is read. Using the same few words again along the vine is the
  fallback if a vine ever needs more LEDs than a book of 13 bits holds apart.

## The light against the robot's own ranging

The ambient an LED puts in a zone costs that zone's range, not its accuracy (`figures/vine/12_14_ambient_ranging.png`;
193 standing stretches of the three runs, each zone against its own dark frames):

| Ambient added (kcps/SPAD) | Usable range | No target | Scatter |
| --- | --- | --- | --- |
| under 30 | 99.4% | 0.3% | 1.5 mm |
| 30 to 100 | 98.1% | 1.3% | 1.5 mm |
| 100 to 300 | 86.3% | 10.8% | 3.0 mm |
| 300 to 1000 | 53.9% | 38.0% | 7.4 mm |
| 1000 to 3000 | 27.2% | 63.5% | 15.2 mm |

- The range that is read is not biased: lit against dark, the same zone reads 1.000 (quartiles 0.955 to 1.033).
- It is the zones looking at the LED: 4 to 6 of 192 with an LED 0.2 to 0.6 m away, about 2% of a round of
  readings for each LED in view. Zones one away are 95% usable. The frame after the LED goes dark is still
  affected (60% usable), the one after that is not (97.5%).
- A zone that looks at something bright of its own (the floor, anything nearer than 15 cm) hardly notices; a
  zone on a wall loses its range 4 times in 5.
- The map does not change: built without every frame that had a lit zone, suspect cells are 46.7% of obstacle
  cells against 47.1%.
- The bench tests of 2026-11-16 were the far end: peaks of 98 000 kcps/SPAD, the whole array aglow, 41% of
  ranges usable.

So the balance is not a lower lit share. An LED lit half the time costs a few zones' ranges half the time, and
those are had back from the same zones' dark frames: with 300 ms bits and at most 3 lit bits running, a zone
goes at most 1.0 s without a clean range, and every dark bit leaves two clean frames. **The rule**: a zone's
range is not used, and its missing return is not counted as an edge, when its ambient is 100 kcps/SPAD or more
over its own dim level in that frame or the one before. The robot needs no clock for it: the zone's ambient
says. Only an LED within about 10 cm of a sensor lights enough of the array to matter.

## To confirm on the robots

1. **`words` while exploring**: done on 2026-12-15 (12_15_1719, 1725, 1800 and 1803): 241 lights named, none wrongly
   (2 could not be checked; `data/notes.md`). The set course, one scheme a run, was tried once and dropped: the wheels slip too much to
   repeat it. Shorter bits and shorter words are therefore tried on recorded paths only (above).
2. **The step of the ambient** when an LED switches, against the emitter's record: whether the ambient is
   gathered over the frame or sampled, which decides whether 200 ms bits are safe.
3. **The clocks' drift** between the Mega and a robot over a run (0.26 ms a second on 2026-12-14), and that a
   clock read from one LED holds for the rest.
4. **Two LEDs in one zone** at range, and the LED's reflection in the floor: that neither is misnamed.
5. **A run with nothing lit**: done: nothing was named in the 120 s of dark that began 12_15_1719 and 1725.

## References

Read in full unless marked (a): abstract or record only.

1. "Light characteristic", Wikipedia. https://en.wikipedia.org/wiki/Light_characteristic
2. IALA Guideline G1116, Selection of Rhythmic Characters and Synchronization of Lights for Aids to Navigation, Ed. 1.1, 2016. https://www.iala.int/product/g1116/
3. "VHF omnidirectional range", Wikipedia. https://en.wikipedia.org/wiki/VHF_omnidirectional_range
4. "Non-directional beacon", Wikipedia. https://en.wikipedia.org/wiki/Non-directional_beacon
5. W. E. Mazur Jr., Operational Considerations for the Use of LORAN-C Skywaves for Time Synchronization, NASA GSFC X-573-71-145, 1971. https://ntrs.nasa.gov/citations/19710015404
6. "Lighthouse tracking", VR/AR Wiki, https://vrarwiki.com/wiki/Lighthouse_tracking ; Bitcraze, "Lighthouse system overview", https://www.bitcraze.io/documentation/repository/crazyflie-firmware/master/functional-areas/lighthouse/system_overview/
7. D. Bonilla Licea, V. Walter, M. Ghogho, M. Saska, "Optical communication-based identification for multi-UAV systems: theory and practice", Autonomous Robots, 2025. https://arxiv.org/abs/2302.04770
8. R. Gold, "Optimal binary sequences for spread spectrum multiplexing", IEEE Trans. Inf. Theory, 1967. doi:10.1109/TIT.1967.1054048 (a)
9. D. Sarwate, M. Pursley, "Crosscorrelation properties of pseudorandom and related sequences", Proc. IEEE, 1980. doi:10.1109/PROC.1980.11697 (a)
10. F. Chung, J. Salehi, V. Wei, "Optical orthogonal codes: design, analysis and applications", IEEE Trans. Inf. Theory, 1989. doi:10.1109/18.30982 (a)
11. C. Zhao et al., "Cyclic relative difference families with block size four and their applications", 2023. https://arxiv.org/abs/2306.11997 (a)
12. E. N. Gilbert, "Cyclically permutable error-correcting codes", IEEE Trans. Inf. Theory, 1963. doi:10.1109/TIT.1963.1057840 (a)
13. N. Q. A, L. Gyorfi, J. Massey, "Constructions of binary constant-weight cyclic codes and cyclically permutable codes", IEEE Trans. Inf. Theory, 1992. doi:10.1109/18.135636 (a)
14. S. Bitan, T. Etzion, "Constructions for optimal constant weight cyclically permutable codes and difference families", IEEE Trans. Inf. Theory, 1995. doi:10.1109/18.370117 (a)
15. J. Massey, P. Mathys, "The collision channel without feedback", IEEE Trans. Inf. Theory, 1985. doi:10.1109/TIT.1985.1057010 (a)
16. S. Golomb, B. Gordon, L. Welch, "Comma-free codes", Canadian J. Math., 1958. doi:10.4153/CJM-1958-023-9 (a)
17. R. Scholtz, "Frame synchronization techniques", IEEE Trans. Commun., 1980. doi:10.1109/TCOM.1980.1094813 (a)
18. M. Ratosi, G. Simon, "Robust VLC beacon identification for indoor camera-based localization systems", Sensors, 2020. doi:10.3390/s20092522
19. R. D. Roberts, "Undersampled frequency shift ON-OFF keying (UFSOOK) for camera communications (CamCom)", WOCC 2013. doi:10.1109/WOCC.2013.6676454 (a)
20. P. Luo et al., "Undersampled-based modulation schemes for optical camera communications", IEEE Commun. Mag., 2018. doi:10.1109/MCOM.2018.1601017 (a)
21. S. Aboagye et al., "RIS-assisted visible light communication systems: a tutorial", 2022 (its Table I summarises IEEE 802.15.7). https://arxiv.org/abs/2204.07198
22. X. Zhang et al., "Symbol rate maximization in rolling-shutter OCC: design and implementation considerations", 2026. https://arxiv.org/abs/2602.08474
23. T. Kondo, R. Kitaoka, W. Chujo, "Multiple-access capability of LED visible light communication with low-frame-rate CMOS camera for control and data transmission of mobile objects", IEEE/SICE SII 2015. (a)
24. Y.-S. Kuo, P. Pannuto, K.-J. Hsiao, P. Dutta, "Luxapose: indoor positioning with mobile phones and visible light", MobiCom 2014. doi:10.1145/2639108.2639109
25. N. Rajagopal, P. Lazik, A. Rowe, "Visual light landmarks for mobile devices", IPSN 2014. doi:10.1109/IPSN.2014.6846757
26. R. Rabinovich, I. Jubran, A. Wetzler, R. Kimmel, "CoBe: coded beacons for localization, object tracking, and SLAM augmentation", IEEE CASE 2020. https://arxiv.org/abs/1708.05625
27. V. Walter, N. Staub, M. Saska, A. Franchi, "Mutual localization of UAVs based on blinking ultraviolet markers and 3D time-position Hough transform", IEEE CASE 2018. (a)
28. V. Walter, N. Staub, A. Franchi, M. Saska, "UVDAR system for visual relative localization with application to leader-follower formations of multirotor UAVs", IEEE RA-L, 2019. doi:10.1109/LRA.2019.2901683 (a)
29. A. Censi, J. Strubel, C. Brandli, T. Delbruck, D. Scaramuzza, "Low-latency localization by active LED markers tracking using a dynamic vision sensor", IROS 2013. doi:10.1109/IROS.2013.6696456
30. L. Naimark, E. Foxlin, "Encoded LED system for optical trackers", ISMAR 2005. doi:10.1109/ISMAR.2005.28 (a)
31. L. Gorse, C. Loffler, C. Mutschler, "Optical camera communication for active marker identification in camera-based positioning systems", WPNC 2018. (a)
32. N. Matsushita et al., "ID CAM: a smart camera for scene capturing and ID recognition", ISMAR 2003. doi:10.1109/ISMAR.2003.1240706 (a)
33. V. Pierlot, M. Van Droogenbroeck, "BeAMS: a beacon-based angle measurement sensor for mobile robot positioning", IEEE Trans. Robotics, 2014. doi:10.1109/TRO.2013.2293834 (a)
34. ST, "VL53L5CX" product page and UM2884, and the ST community's answers on ambient light and target status (the tables of the datasheet were not opened): https://www.st.com/en/imaging-and-photonics-solutions/vl53l5cx.html
