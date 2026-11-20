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
