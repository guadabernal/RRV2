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
