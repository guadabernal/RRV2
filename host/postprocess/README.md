# Post-processing

Offline tools that read the fleet captures (`data/fleet_*.jsonl`) written by
`host/fleet_server.py`. They use the rig virtualenv (`host/.venv`, numpy and
matplotlib).

| Script | Purpose |
| --- | --- |
| `maze_map.py` | Replays a capture through the live mapper (`host/fleet_map.py`, scan matching on; `--no-match` for raw odometry) and renders it with matplotlib. |

```bash
host/.venv/bin/python host/postprocess/maze_map.py data/fleet_20260923T191627Z_ef4fe5a2.jsonl
```

Assumptions baked into the defaults (all of them are flags): RRV2 sphere
geometry with sensors A / B / C at +25 / 0 / −25 degrees on a 5 cm radius;
grids mounted with the 8-zone groups horizontal, index increasing to the
left, the last three positions of each group looking at the floor (dropped),
and, with the sensors 4.5 cm above the floor, any downward zone whose range
reaches the floor dropped as a floor return; zones with status 5 count fully,
status 9 at half weight, no-target zones carve nothing; zones beyond 1.2 m
are ignored. The map frame is the robot's local odometry frame: origin and x
axis where the robot was and pointed when the capture's session began.
Scan matching corrects small drift as the run goes on; `--no-match` shows
the plain odometry map for comparison. Outputs: `<capture>_map.png`
(occupancy with the path), `<capture>_hits.png` (raw hit points) and
`<capture>_map.npz` (grid, extent, path).
