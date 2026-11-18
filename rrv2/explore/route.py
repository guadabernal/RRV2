"""Routes: each robot drives a set course, the same every run, for experiments that compare runs.

A route is a JSON file in <project>/routes/, named on the page as <project>/<file name>:

    {"description": "a square in the maze's north room",
     "robots": [{"robot": "ccac", "start": [0.0, 0.0, 90], "waypoints": [[0.0, 0.5], [0.5, 0.5]]}]}

Metres, in whatever frame the starts are given in (a maze corner, say); start heading in degrees,
counterclockwise from +x, all within the map (MapConfig.size_m, centred on the origin). Place
each robot on its start, facing that way. An entry with "robot"
(the first characters of a chip ID) goes to that robot; the others go to the remaining robots in
chip ID order. Every robot started must get exactly one entry.

Each leg is the straight line from one waypoint to the next (from the start, for the first), and
the robot drives through the waypoints without stopping (runner.py). It does not go round
anything: something in the way, an edge, a tilt or stuck wheels stop it where it is, and the
mission says why.
"""
from __future__ import annotations

import json
import math
import re

from rrv2.link.capture import PROJECTS, ROOT
from rrv2.sensing.mapping import MapConfig

NAME = re.compile(r"[A-Za-z0-9_-]+")


def routes() -> list[dict]:
    """Every route of every project, for the page: name, description and its robots' entries."""
    out = []
    for project in PROJECTS:
        for path in sorted((ROOT / project / "routes").glob("*.json")):
            name = f"{project}/{path.stem}"
            try:
                out.append(dict(name=name, **load(name)))
            except ValueError as error:
                out.append(dict(name=name, error=str(error)))
    return out


def load(name: str) -> dict:
    """The route called `name` (project/file), checked: description, and robots as
    [{"robot": str or None, "start": (x, y, heading rad), "waypoints": [(x, y), ...]}]."""
    project, _, stem = name.partition("/")
    if project not in PROJECTS or not NAME.fullmatch(stem):
        raise ValueError(f"no route called {name!r}")
    path = ROOT / project / "routes" / f"{stem}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"no route called {name!r}") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"{name}: not valid JSON ({error})") from None
    robots = []
    for k, entry in enumerate(data.get("robots") or []):
        try:
            x, y, deg = (float(v) for v in entry["start"])
            points = [(float(px), float(py)) for px, py in entry["waypoints"]]
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{name}: robot {k + 1} needs a start [x, y, heading] and waypoints [[x, y], ...]") from None
        if not points:
            raise ValueError(f"{name}: robot {k + 1} has no waypoints")
        edge = MapConfig().size_m / 2
        if any(abs(v) > edge for p in [(x, y), *points] for v in p):
            raise ValueError(f"{name}: robot {k + 1} goes off the map, which covers {edge:g} m round the origin each way")
        robots.append(dict(robot=entry.get("robot") or None, start=(x, y, math.radians(deg)), waypoints=points))
    if not robots:
        raise ValueError(f"{name}: no robots")
    return dict(description=str(data.get("description", "")), robots=robots)


def assign(route: dict, robot_ids) -> dict:
    """robot id -> its entry of the route."""
    ids, entries, out = sorted(robot_ids), list(route["robots"]), {}
    for entry in [e for e in entries if e["robot"]]:
        rid = next((r for r in ids if r.startswith(entry["robot"].lower())), None)
        if rid is None:
            raise ValueError(f"the route is for robot {entry['robot']}, which was not picked")
        ids.remove(rid)
        out[rid] = entry
    unnamed = [e for e in entries if not e["robot"]]
    if len(unnamed) != len(ids):
        raise ValueError(f"the route has {len(entries)} robots and {len(robot_ids)} were picked")
    out.update(zip(ids, unnamed))
    return out


def foot(pose, a, b) -> tuple[float, float]:
    """The point of the leg a -> b nearest the robot: where pure pursuit is to follow the leg from."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 < 1e-12 else max(0.0, min(1.0, ((pose[0] - a[0]) * dx + (pose[1] - a[1]) * dy) / length2))
    return a[0] + t * dx, a[1] + t * dy


def progress(pose, a, b) -> tuple[float, float]:
    """(how far past b the robot is along the leg a -> b, m: negative before it; how far left of the leg, m)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return 0.0, 0.0
    px, py = pose[0] - a[0], pose[1] - a[1]
    return (px * dx + py * dy) / length - length, (dx * py - dy * px) / length
