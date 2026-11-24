# Dust: data notes

`runs/` holds captures from `python web/server.py --record dust`, gzipped. Each holds every packet every robot
sent, every command sent to them, and the mission's decisions. Rebuild and draw one with
`python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz`.

Names give the local date and time a recording started, as month_day_HHMM. A second recording in the same
minute gets `_2`. Figures for every run go in `dust/figures/`.

The runs of 2026-11-09 to 2026-11-16, their figures and their notes are in `dust/archive/2026-11-09_to_11-16/`.

## Runs

| Run | Robot | Code | What | Outcome |
| --- | --- | --- | --- | --- |
| 11_19_1924 | 68b6 at (0, 0), ccac at (0, -0.3), both facing +x | 7505ad6 | First two-robot explore, regular maze | Explored in 76 s; 7 frontier cells left with no way in a robot fits. Both home: 68b6 within 5 mm, ccac within 10 mm and 2 degrees. No missing-floor cells. Maps agree with themselves (median 3 mm 68b6, 6 mm ccac). `11_19_1924_video.mp4`: the maps from Start with the phone video beside them from 3.3 s (matched on when the robots first drive off; the phone's timestamp is 9 s out), 3x. |
| 11_24_0009 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | Two-robot explore, regular maze, 208 s | Failed. The pose graph joined the maps at 64 s, dropped the join at 79 s and joined them again at 151 s, 37 cm from where it had the first time. 68b6 was held 64 s for "peer localization uncertainty". ccac stopped for good at 99 s ("no room to turn, 3 times in a row"): 68b6 stood 9 to 12 cm from it. |
| 11_24_0013 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | Two-robot explore, 105 s, stopped by hand | The maps were never joined; each robot explored its own. |
| 11_24_0025 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | Two-robot explore, 317 s, stopped by hand | Failed. Maps joined at 16 s, apart at 98 s, joined at 155 s. The robots held each other for "peer localization uncertainty" for most of the run (68b6 199 s, ccac 182 s), 19 cm apart at the end. |
| 11_24_0051 | 68b6 and ccac, starts unknown | d27ed33 + that night's changes, not committed | Two-robot explore, 36 s, stopped by hand | Stopped 14 s into exploring; the maps not joined. |
| 11_24_0052 | 68b6 and ccac, on marks (0, 0) and (0, -0.3), no pose graph | d27ed33 + that night's changes, not committed | Two-robot explore, 6 s | Stopped in the spin. |
| 11_24_0052_2 | 68b6 and ccac, on marks, no pose graph | d27ed33 + that night's changes, not committed | Two-robot explore, 130 s, stopped by hand | The final test, judged a failure at the bench. From the capture: both explored 108 s; 68b6 spent 48 s looking and 32 s waiting against 27 s driving. Not looked into further. |
| 11_24_0054 | 68b6 and ccac, on marks, no pose graph | d27ed33 + that night's changes, not committed | Two-robot explore, 65 s, stopped by hand | The final test, again. ccac was stuck once (wheels turning, robot not). Not looked into further. |

**2026-11-24, two robots.** None of these runs explored the maze as 11_19_1924 did. The code that ran them is not
committed (the captures record `d27ed33-dirty`): it changed through the night, and a replay with any committed code
will not rebuild what the robots did. With unknown starts the pose graph joined the maps in the wrong place or dropped
the join, and the robots held each other up or drove into each other's space. The last three runs put the robots on
marks with no pose graph, as on 2026-11-19, and still did not go well.

**11_19_1924**, looked at again (the shared map showed walls twice, up to 9 cm apart). Three things, by size:
- ccac was put down within 1 cm of its mark but facing about 4.5 degrees right of 68b6: 8 cm at the far end of its
  corridor. `replay.py --align` finds it 10 to 20 s in (start at (-0.008, -0.293) facing -4.7, +-2 degrees) and finds the
  same within 1.5 cm and 2 degrees with the start entered 25 cm and 25 degrees wrong. Laid so, the wall between the big
  room and the corridor is 4.2 cm from itself, not 9.1, and 0.1% and 0.0% of the robots' returns lie deep in what the
  other holds free (7.5% and 1.9% before).
- Both robots draw these thin clear walls 2 to 3.5 cm beyond where they stand, so a wall seen from both sides lies 3 to
  6.5 cm through itself whoever looks: 2.0 and 3.1 cm for 68b6 alone on 11_16_2125, 1.5 and 4.4 cm for ccac alone on
  11_11_1643. Not a pose error; nothing here corrects it. Worth a tape measure against a clear panel and a papered one.
- ccac's heading drifted: back on its start mark its returns sit 5 degrees turned from its own opening spin (68b6: none).
  Not corrected: a pose graph over 4 s stretches took a match one maze cell over and bent 68b6's good path by 29 cm.
The band of suspect cells at the end of ccac's corridor was drawn in the last second, as ccac turned on its start mark
0.5 to 1 m away (2 suspect cells there at 41.6 s, 78 at 98.6 s). ccac was twice sent to look at the corridor's end (37.0
and 39.8 s) and the look was dropped each time once its view from 0.3 m closed the frontier behind it; it then stood 18 s
with nothing to do. Since then suspect cells that hide nothing are looked at too (`rrv2/explore/mission.py`).

**11_19_1924**, replayed six ways (`analysis/experiments.py`; `figures/experiments/11_19_1924/`: each map, all of them
side by side in `all.png`, every number in `metrics.csv`). The same packets, the maps laid as recorded, by the earlier
rigid fit and by the pose graph (`rrv2/sensing/slam.py`, which replaced the rigid fit in the mission): from the start
poses entered, with ccac's entered 25 cm, 25 cm and 25 degrees off, and (the pose graph) from none.
- Laid any way but as recorded, the robots' returns stay out of what the other holds free: 0.2% and 0.0% at most (7.5%
  and 1.9% as recorded), except the rigid fit from ccac's wrong start, 1.9% and 0.6%.
- ccac's start is found at (-0.008, -0.293) facing -4.7 degrees by the rigid fit, (-0.013, -0.290) facing -4.0 by the
  pose graph, and (-0.005, -0.297) facing -4.0 by the pose graph from no start poses. From the wrong start both are left
  facing -2.7 and -2.8.
- ccac's heading drift: back on its start mark at the end, its returns lie 19 mm (median; 90% within 31) from those of
  its opening spin as recorded, 20 with the rigid fit: no one turn of a whole map takes it out. The pose graph turned
  ccac's map 4.0 and 4.6 degrees over the run from the wrong start and from none, and those returns then lie 5.6 and
  4.5 mm off (90%: 11 and 10). From the start poses entered it turned it 1.4 degrees, and they lie 17.0 mm off (29.5).
  68b6: 4 to 5 mm every way. What decides it is the check the graph makes before letting a map bend over time: bent, the
  map must lie on held-out returns at least 0.5 mm closer on average than unbent. In the last solve from the start poses
  entered it was 0.34 mm closer, and the bend was refused. A review of this code reported 4.4 mm for that case; its own
  frozen copy of the code gives 17.0 here. Its replay had ccac's poses about 1 mm different from 42 s on, and the check
  passed by 1.4 mm. So the drift taken out turns on a fraction of a millimetre.
- Each map agrees with itself better where ccac's drift was taken out: ccac's things seen again 10 s or more later lie
  2.8 and 2.9 mm off (90% within 17 and 18), against 5.7 (26) as recorded and 4.6 (24) by the pose graph from the start
  poses entered. 1 cm cells per 1000 obstacle points: 75.5 as recorded, 72.6 rigid, 68.7 to 70.6 pose graph.
- Time: the pose graph's longest solve took 24 to 25 s from the start poses entered (with one BLAS thread or many), 5 s
  from none, against 1.4 s for the rigid fit. Live, the mission waits on each, and the maps are made again with the
  robots stopped.
- The graph has ccac at the end to +-43 mm and +-4.2 degrees from the start poses entered, +-47 mm and 4.1 from the
  wrong start, +-26 mm and 3.0 from none; 68b6 +-17 mm and 1.8: from noise assumed, not measured.
- Thin walls are still drawn twice in all six (the middle wall near x = 0.4 m): the 2 to 3.5 cm each robot draws them
  beyond where they stand is within a map, and laying the maps does not touch it.
- A replay follows what the robots did: live, with the pose graph they would have waited until the maps were joined,
  and other maps would have sent them elsewhere. Neither shows here.

**11_19_1924**, the video again with the maps laid by the pose graph (`figures/11_19_1924_video_pose_graph.mp4`,
`analysis/video.py --slam`; the phone video is `.private/11_19_1924_phone.mov` on the lab PC, from 3.3 s, 3x). Every
frame is laid by the graph's corrections at the end of the run: what the graph makes of the whole run, not what the
robots had (the run had no pose graph; solved every 3 s, the graph drops the join from about 60 s to 87 s:
`docs/session_2026-11-23.md`). The wall between the big room and ccac's corridor is drawn once, not twice; the thin
walls each robot draws through themselves stay as in `11_19_1924_video.mp4`.
