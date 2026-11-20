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
