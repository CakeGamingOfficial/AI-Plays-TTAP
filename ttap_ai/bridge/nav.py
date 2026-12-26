"""Path finding over the game's own collision geometry.

Pure Python (the game ships without numpy) and free of panda imports, so it can
be unit tested on its own. `geometry.py` turns the scene graph into the
primitives below.

The world is a grid of square cells. Each cell holds zero or more floor heights
(bridges and stairs stack), and a list of vertical wall intervals. A floor is
standable when no wall within the toon's radius overlaps the toon's body.
"""
import heapq
import math

CELL = 1.5
TOON_RADIUS = 1.4
BODY_LOW, BODY_HIGH = 0.4, 2.6   # part of the toon that bumps into walls
MAX_UP, MAX_DOWN = 2.1, 6.0       # some escalators rise at 48 degrees
SQRT2 = math.sqrt(2)


def _segment_distance_sq(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length < 1e-9 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length))
    ex, ey = px - ax - t * dx, py - ay - t * dy
    return ex * ex + ey * ey


def _in_polygon(px, py, pts, slack=0.05):
    """Convex containment test in 2D, either winding."""
    sign = 0
    n = len(pts)
    for i in range(n):
        ax, ay = pts[i][0], pts[i][1]
        bx, by = pts[(i + 1) % n][0], pts[(i + 1) % n][1]
        ex, ey = bx - ax, by - ay
        length = math.hypot(ex, ey)
        if length < 1e-6:
            continue
        cross = (ex * (py - ay) - ey * (px - ax)) / length
        if abs(cross) <= slack:
            continue
        s = 1 if cross > 0 else -1
        if sign == 0:
            sign = s
        elif s != sign:
            return False
    return True


class NavGrid:
    def __init__(self, cell=CELL):
        self.cell = cell
        self.floors = {}      # (i, j) -> [z, ...] ascending
        self.walls = {}       # (i, j) -> [(zlow, zhigh), ...]
        self.triggers = {}    # (i, j) -> name of a door/tunnel trigger there
        self.learned = {}     # (i, j) -> extra cost found out by getting stuck
        self._standable = {}

    # -- building -----------------------------------------------------------
    def key(self, x, y):
        return int(math.floor(x / self.cell)), int(math.floor(y / self.cell))

    def center(self, i, j):
        return (i + 0.5) * self.cell, (j + 0.5) * self.cell

    def _cells(self, pts, margin=0.0):
        i0, j0 = self.key(min(p[0] for p in pts) - margin, min(p[1] for p in pts) - margin)
        i1, j1 = self.key(max(p[0] for p in pts) + margin, max(p[1] for p in pts) + margin)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                yield i, j

    def add_floor(self, pts, solid=False):
        """A walkable convex polygon, as [(x, y, z), ...]; a solid one also bumps heads."""
        # Newell normal: robust to collinear leading vertices.
        nx = ny = nz = 0.0
        for a, b in zip(pts, pts[1:] + pts[:1]):
            nx += (a[1] - b[1]) * (a[2] + b[2])
            ny += (a[2] - b[2]) * (a[0] + b[0])
            nz += (a[0] - b[0]) * (a[1] + b[1])
        if abs(nz) < 1e-6:
            return
        ox, oy, oz = pts[0]
        # Slivers narrower than a cell still count: accept a centre just outside.
        for i, j in self._cells(pts):
            x, y = self.center(i, j)
            if not _in_polygon(x, y, pts, slack=0.3):
                continue
            z = oz - (nx * (x - ox) + ny * (y - oy)) / nz
            levels = self.floors.setdefault((i, j), [])
            if all(abs(z - other) > 0.25 for other in levels):
                levels.append(z)
                levels.sort()
            if solid:
                self.walls.setdefault((i, j), []).append((z, z))

    def add_wall(self, pts, radius=0.0):
        """A solid polygon, segment or point, optionally thickened by radius."""
        low = min(p[2] for p in pts) - radius
        high = max(p[2] for p in pts) + radius
        reach = TOON_RADIUS * 0.95 + radius
        n = len(pts)
        edges = [(pts[k], pts[(k + 1) % n]) for k in range(n)] if n > 2 else [(pts[0], pts[-1])]
        for i, j in self._cells(pts, reach):
            x, y = self.center(i, j)
            near = any(_segment_distance_sq(x, y, a[0], a[1], b[0], b[1]) < reach * reach
                       for a, b in edges)
            if near or (n > 2 and self._area(pts) > 0.5 and _in_polygon(x, y, pts)):
                self.walls.setdefault((i, j), []).append((low, high))

    @staticmethod
    def _area(pts):
        return abs(sum(a[0] * b[1] - b[0] * a[1]
                       for a, b in zip(pts, list(pts[1:]) + [pts[0]]))) / 2

    def add_trigger(self, x, y, radius, name):
        for i, j in self._cells([(x, y)], radius):
            cx, cy = self.center(i, j)
            if math.hypot(cx - x, cy - y) <= radius:
                self.triggers[(i, j)] = name

    # -- queries ------------------------------------------------------------
    def standable(self, i, j):
        """Floor heights of the cell that a toon fits on."""
        cached = self._standable.get((i, j))
        if cached is None:
            walls = self.walls.get((i, j), ())
            cached = [z for z in self.floors.get((i, j), ())
                      if not any(lo < z + BODY_HIGH and hi > z + BODY_LOW for lo, hi in walls)]
            self._standable[(i, j)] = cached
        return cached

    def nearest(self, x, y, z=None, reach=12.0):
        """Closest standable node (i, j, z) to a point, or None."""
        ci, cj = self.key(x, y)
        best, best_cost = None, None
        span = int(reach / self.cell) + 1
        for ring in range(span + 1):
            if best is not None and (ring - 1) * self.cell > best_cost:
                break
            for i in range(ci - ring, ci + ring + 1):
                for j in range(cj - ring, cj + ring + 1):
                    if max(abs(i - ci), abs(j - cj)) != ring:
                        continue
                    cx, cy = self.center(i, j)
                    for floor in self.standable(i, j):
                        cost = math.hypot(cx - x, cy - y)
                        if z is not None:
                            cost += 1.5 * max(0.0, abs(floor - z) - 0.5)
                        if best is None or cost < best_cost:
                            best, best_cost = (i, j, floor), cost
        return best

    def _step(self, i, j, z):
        """Height reached when moving onto a cell from height z, or None."""
        options = [f for f in self.standable(i, j) if -MAX_DOWN <= f - z <= MAX_UP]
        return max(options) if options else None

    def find_path(self, start, goal, avoid=(), max_nodes=400000):
        """A* from (x, y, z) to (x, y, z or None).

        avoid: (x, y, radius) circles that are expensive to enter.
        Returns (waypoints, exact): exact is False when the goal could not be
        reached and the path leads to the closest reachable point instead.
        """
        src = self.nearest(*start)
        dst = self.nearest(goal[0], goal[1], goal[2])
        if src is None or dst is None:
            return None, False
        gi, gj, gz = dst
        soft = {}
        for ax, ay, radius in avoid:
            if math.hypot(ax - goal[0], ay - goal[1]) < 1.0:
                continue
            for i, j in self._cells([(ax, ay)], radius):
                cx, cy = self.center(i, j)
                if math.hypot(cx - ax, cy - ay) < radius:
                    soft[(i, j)] = 40.0
        goal_trigger_cells = {(i, j) for i, j in self._cells([(goal[0], goal[1])], 6.0)}

        def heuristic(i, j):
            dx, dy = abs(i - gi), abs(j - gj)
            return max(dx, dy) + (SQRT2 - 1) * min(dx, dy)

        def quantise(i, j, z):
            return i, j, round(z)

        begin = quantise(*src)
        height = {begin: src[2]}
        cost = {begin: 0.0}
        parent = {}
        heap = [(heuristic(src[0], src[1]), 0.0, begin)]
        closed = set()
        best, best_h = begin, heuristic(src[0], src[1])
        exact = False
        while heap and len(closed) < max_nodes:
            _, g, node = heapq.heappop(heap)
            if node in closed:
                continue
            closed.add(node)
            i, j = node[0], node[1]
            z = height[node]
            h = heuristic(i, j)
            if h < best_h:
                best, best_h = node, h
            if i == gi and j == gj and abs(z - gz) < 1.5:
                best, exact = node, True
                break
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if not (di or dj):
                        continue
                    nz = self._step(i + di, j + dj, z)
                    if nz is None:
                        continue
                    if di and dj and (self._step(i + di, j, z) is None
                                      or self._step(i, j + dj, z) is None):
                        continue
                    cell = (i + di, j + dj)
                    step = SQRT2 if di and dj else 1.0
                    step += soft.get(cell, 0.0) + self.learned.get(cell, 0.0)
                    if cell in self.triggers and cell not in goal_trigger_cells:
                        step += 60.0
                    if z - nz > MAX_UP:
                        step += 3.0
                    following = quantise(cell[0], cell[1], nz)
                    total = g + step
                    if following not in closed and total < cost.get(following, 1e18):
                        cost[following] = total
                        height[following] = nz
                        parent[following] = node
                        heapq.heappush(heap, (total + heuristic(*cell), total, following))
        nodes = [best]
        while nodes[-1] in parent:
            nodes.append(parent[nodes[-1]])
        nodes.reverse()
        cells = [(n[0], n[1], height[n]) for n in nodes]
        return self._smooth(cells, soft), exact

    def clear_line(self, a, b, soft=()):
        """Can a toon walk straight between two nodes?"""
        ax, ay = self.center(a[0], a[1])
        bx, by = self.center(b[0], b[1])
        steps = max(1, int(math.hypot(bx - ax, by - ay) / (self.cell * 0.4)))
        z, last = a[2], (a[0], a[1])
        for s in range(1, steps + 1):
            t = s / steps
            cell = self.key(ax + (bx - ax) * t, ay + (by - ay) * t)
            if cell == last:
                continue
            z = self._step(cell[0], cell[1], z)
            if z is None or cell in self.learned or cell in self.triggers or cell in soft:
                return False
            last = cell
        return abs(z - b[2]) < 1.5

    def _smooth(self, cells, soft):
        points, k = [cells[0]], 0
        while k < len(cells) - 1:
            far = k + 1
            for candidate in range(min(len(cells) - 1, k + 40), k + 1, -1):
                if self.clear_line(cells[k], cells[candidate], soft):
                    far = candidate
                    break
            points.append(cells[far])
            k = far
        return [(*self.center(i, j), z) for i, j, z in points]

    def block(self, x, y, amount=25.0):
        """Remember that walking here did not work."""
        cell = self.key(x, y)
        self.learned[cell] = self.learned.get(cell, 0.0) + amount
