# Dust exploration

How one robot or a team explores an unstructured space (dust, ground, walls) on its own. Tested in the maze.

- Run: `python web/server.py --record dust`, then Start on the Explore tab. The mission is in `rrv2/explore/`.
- Analyse: `python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz` rebuilds the run's map with the
  same code the mission ran, reports on it and draws it into `figures/`.
- `data/notes.md` says what each run was and what it showed.
