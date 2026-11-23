# Dust exploration

How one robot or a team explores an unstructured space (dust, ground, walls) on its own. Tested in the maze.

- Run: `python web/server.py --record dust`, then Start on the Explore tab. The mission is in `rrv2/explore/`.
- Analyse: `python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz` rebuilds the run's map with
  each robot's map laid as the mission laid it, reports on it and draws it into `figures/`. `--slam`
  solves the pose graph afresh (`rrv2/sensing/slam.py`).
  `python dust/analysis/experiments.py dust/data/runs/<run>.jsonl.gz` replays a run every way there is to lay
  the maps (as recorded, the rigid fit, the pose graph; from the start poses entered, one entered wrong, or
  none) and writes each map, all of them side by side and a table of numbers to compare them by into
  `figures/experiments/<run>/` (`all.png`, `metrics.csv`; what each column means is in the script).
- Routes: `routes/<name>.json` are set courses for the Explore tab's **run** menu (format in
  `rrv2/explore/route.py`). Each robot drives straight legs through its waypoints, the same every run;
  the capture records each waypoint reached and how far off the leg the robot was there.
- `data/notes.md` says what each run was and what it showed.
- `archive/` holds earlier sets of runs with their figures and notes: `2026-11-09_to_11-16/` is the first 13,
  one robot each.
