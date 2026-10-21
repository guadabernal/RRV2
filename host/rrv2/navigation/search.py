"""Deterministic bounded eight-neighbor historical route proposals."""
from array import array
from fractions import Fraction
import math
import time

from rrv2.protocol.types import Code, Pose2
from .planning_values import RouteProposal, SearchRequest, SearchResult


class _Limit(Exception):
    pass


def _upper_float(value):
    try:
        rounded = float(value)
    except OverflowError:
        return math.inf
    return math.nextafter(rounded, math.inf) if rounded < value else rounded


def _norm_bound(x, y):
    a, b = sorted((abs(x), abs(y)))
    return b + a / 2


def _transform_error(captured):
    grid = captured.query
    remaining = {proof.target: proof for proof in captured.transforms}
    if len(remaining) != len(captured.transforms):
        return None
    x0, y0, resolution = map(Fraction, (grid.x0_m, grid.y0_m, grid.resolution_m))
    x1, y1 = x0 + grid.width * resolution, y0 + grid.height * resolution
    frame, visited, total, radius = grid.frame, set(), Fraction(0), None
    while frame in remaining:
        if frame in visited:
            return None
        visited.add(frame)
        proof = remaining.pop(frame)
        tx, ty = Fraction(proof.pose.x_m), Fraction(proof.pose.y_m)
        radius = (_norm_bound(max(abs(x0 - tx), abs(x1 - tx)), max(abs(y0 - ty), abs(y1 - ty)))
                  if radius is None else radius + _norm_bound(tx, ty))
        total += Fraction(proof.position_error_m) + radius * min(Fraction(proof.yaw_error_rad), 2)
        frame = proof.source
    total = _upper_float(total)
    return None if remaining or frame in visited or not math.isfinite(total) else total


def _distance_line(values):
    n = len(values)
    sites = array('i', [0]) * n
    boundaries = array('d', [0]) * (n + 1)
    boundaries[0], boundaries[1] = -math.inf, math.inf
    top = 0
    for q in range(1, n):
        while True:
            p = sites[top]
            crossing = ((values[q] + q * q) - (values[p] + p * p)) / (2 * (q - p))
            if crossing > boundaries[top]:
                break
            top -= 1
        top += 1
        sites[top], boundaries[top], boundaries[top + 1] = q, crossing, math.inf
    result = array('d', [0]) * n
    top = 0
    for q in range(n):
        while boundaries[top + 1] < q:
            top += 1
        result[q] = (q - sites[top]) ** 2 + values[sites[top]]
    return result


def _blocked(request, radius, check):
    grid = request.captured
    width, height = grid.query.width, grid.query.height
    resolution = grid.query.resolution_m
    if radius >= min(width, height) * resolution:
        return bytearray([1]) * (width * height)
    distances = array('d', [0]) * (width * height)
    for y in range(height):
        check()
        row = array('d', (0 if grid.conflicts[i] or grid.cells[i] == 255 or
            grid.cells[i] >= request.limits.occupied_percent else 1e12
            for i in range(y * width, (y + 1) * width)))
        distances[y * width:(y + 1) * width] = _distance_line(row)
    for x in range(width):
        check()
        column = _distance_line(array('d', (distances[y * width + x] for y in range(height))))
        for y, value in enumerate(column):
            distances[y * width + x] = value
    full_cell_margin = math.sqrt(2)
    threshold = (radius / resolution + full_cell_margin) ** 2
    blocked = bytearray(width * height)
    for y in range(height):
        check()
        for x in range(width):
            edge_distance = min(x, y, width - x - 1, height - y - 1) * resolution
            i = y * width + x
            blocked[i] = distances[i] <= threshold or edge_distance < radius
    return blocked


class _Heap:
    def __init__(self, count, costs, heuristic):
        self.items = array('I')
        self.positions = array('i', [-1]) * count
        self.costs, self.heuristic = costs, heuristic

    def key(self, index):
        h = self.heuristic(index)
        return self.costs[index] + h, h, index

    def _swap(self, a, b):
        self.items[a], self.items[b] = self.items[b], self.items[a]
        self.positions[self.items[a]], self.positions[self.items[b]] = a, b

    def update(self, index):
        at = self.positions[index]
        if at < 0:
            at = len(self.items)
            self.positions[index] = at
            self.items.append(index)
        while at:
            parent = (at - 1) // 2
            if self.key(self.items[parent]) <= self.key(self.items[at]):
                break
            self._swap(at, parent)
            at = parent

    def pop(self):
        result = self.items[0]
        last = self.items.pop()
        self.positions[result] = -1
        if self.items:
            self.items[0] = last
            self.positions[last] = 0
            at = 0
            while 2 * at + 1 < len(self.items):
                child = 2 * at + 1
                if child + 1 < len(self.items) and self.key(self.items[child + 1]) < self.key(self.items[child]):
                    child += 1
                if self.key(self.items[at]) <= self.key(self.items[child]):
                    break
                self._swap(at, child)
                at = child
        return result


def _visible(a, b, blocked, width, check):
    x, y = a % width, a // width
    end_x, end_y = b % width, b // width
    dx, dy = abs(end_x - x), abs(end_y - y)
    sx, sy = (1 if end_x > x else -1), (1 if end_y > y else -1)
    ix = iy = 0
    while ix < dx or iy < dy:
        check()
        horizontal = (1 + 2 * ix) * dy
        vertical = (1 + 2 * iy) * dx
        if horizontal == vertical:
            if blocked[y * width + x + sx] or blocked[(y + sy) * width + x]:
                return False
            x, y, ix, iy = x + sx, y + sy, ix + 1, iy + 1
        elif horizontal < vertical:
            x, ix = x + sx, ix + 1
        else:
            y, iy = y + sy, iy + 1
        if blocked[y * width + x]:
            return False
    return True


def search(request: SearchRequest, *, now_ns=None, clock=time.monotonic_ns):
    if type(request) is not SearchRequest:
        raise ValueError('invalid search request')
    started = clock()
    now = started if now_ns is None else now_ns
    digest, expanded = request.digest, 0

    def result(code, reason, proposal=None):
        return SearchResult(request.request_id, digest, code, reason, expanded, proposal)

    def check():
        elapsed = clock() - started
        if elapsed < 0 or elapsed >= request.limits.timeout_ns:
            raise _Limit

    if now < request.admitted_ns or now - request.admitted_ns > request.limits.max_age_ns:
        return result(Code.STALE, 'stale_query')
    grid = request.captured.query
    width, height = grid.width, grid.height
    count = width * height
    if count > request.limits.cells:
        return result(Code.FULL, 'cell_limit')
    transform_error = _transform_error(request.captured)
    if transform_error is None:
        return result(Code.NOT_READY, 'transform_uncertainty')

    def cell(pose):
        x = math.floor((pose.x_m - grid.x0_m) / grid.resolution_m)
        y = math.floor((pose.y_m - grid.y0_m) / grid.resolution_m)
        return y * width + x if 0 <= x < width and 0 <= y < height else None

    start, goal = cell(request.start), cell(request.goal)
    if start is None or goal is None:
        return result(Code.NOT_READY, 'region_limit')
    try:
        footprint = request.footprint
        inflation = _upper_float(sum(map(Fraction, (footprint.radius_m, footprint.position_error_m,
            footprint.clearance_m, footprint.stopping_m, transform_error))))
        blocked = _blocked(request, inflation, check)
        if blocked[start] or blocked[goal]:
            return result(Code.NOT_READY, 'blocked_endpoint')
        costs = array('d', [math.inf]) * count
        parents = array('i', [-1]) * count
        closed = bytearray(count)
        goal_x, goal_y = goal % width, goal // width

        def heuristic(index):
            dx, dy = abs(index % width - goal_x), abs(index // width - goal_y)
            return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)

        costs[start] = 0
        heap = _Heap(count, costs, heuristic)
        heap.update(start)
        while heap.items:
            check()
            if expanded >= request.limits.expansions:
                return result(Code.FULL, 'search_limit')
            current = heap.pop()
            expanded += 1
            if current == goal:
                break
            closed[current] = 1
            x, y = current % width, current // width
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if not (dx or dy) or not (0 <= x + dx < width and 0 <= y + dy < height):
                        continue
                    adjacent = (y + dy) * width + x + dx
                    if blocked[adjacent] or closed[adjacent]:
                        continue
                    if dx and dy and (blocked[y * width + x + dx] or blocked[(y + dy) * width + x]):
                        continue
                    cost = costs[current] + (math.sqrt(2) if dx and dy else 1)
                    if cost < costs[adjacent]:
                        costs[adjacent], parents[adjacent] = cost, current
                        heap.update(adjacent)
        else:
            return result(Code.NOT_READY, 'no_path')
        reverse = array('I', [goal])
        while reverse[-1] != start:
            check()
            reverse.append(parents[reverse[-1]])
        route = reverse[::-1]
        simplified = [start]
        anchor, candidate = 0, 2
        while candidate < len(route):
            if not _visible(route[anchor], route[candidate], blocked, width, check):
                anchor = candidate - 1
                simplified.append(route[anchor])
                if len(simplified) >= request.limits.waypoints:
                    return result(Code.FULL, 'path_limit')
            candidate += 1
        if simplified[-1] != goal:
            simplified.append(goal)
        points = [request.start]
        for index in simplified:
            points.append(Pose2(grid.x0_m + (index % width + .5) * grid.resolution_m,
                                grid.y0_m + (index // width + .5) * grid.resolution_m, 0.))
        points.append(request.goal)
        points = tuple(p for i, p in enumerate(points) if not i or p != points[i - 1])
        if len(points) > request.limits.waypoints:
            return result(Code.FULL, 'path_limit')
        length = math.fsum(math.hypot(b.x_m - a.x_m, b.y_m - a.y_m) for a, b in zip(points, points[1:]))
        check()
        proposal = RouteProposal(request.request_id, digest, request.capture_key,
                                 request.captured.identity, points, length)
        return result(None, 'route', proposal)
    except _Limit:
        return result(Code.TIMEOUT, 'search_limit')
