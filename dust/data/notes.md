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
| 11_19_1834 | 68b6 at (0, 0.3), ccac at (0, 0), both facing +x | c651bc8 | First two-robot explore, regular maze | Explored in 85 s; 46 frontier cells left with no way in a robot fits. ccac home within 2 mm. 68b6 got a path home at 85 s, did not move, and was dropped from the targets at 88 s with no reason recorded: it ended 0.6 m from its start. Both maps agree with themselves (median 3-4 mm). `11_19_1834_video.mp4`: the phone video (from 12 s after Start) beside the live maps, 3x. |
