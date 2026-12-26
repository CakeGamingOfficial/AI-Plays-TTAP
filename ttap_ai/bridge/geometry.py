"""Turns the scene graph's collision solids into a NavGrid."""
from panda3d.core import (BitMask32, CollisionBox, CollisionCapsule, CollisionPolygon,
                          CollisionSphere, NodePath, Point3)

from .nav import NavGrid

WALL, FLOOR = BitMask32(1), BitMask32(2)


def _point(p):
    return p[0], p[1], p[2]


def build(root, include_stashed, skip=()):
    """Generator: yields now and then so the game keeps drawing, returns a NavGrid."""
    grid = NavGrid()
    matches = root.findAllMatches("**/+CollisionNode" + (";+s" if include_stashed else ""))
    skip_keys = {np.getKey() for np in skip if np and not np.isEmpty()}
    world = render  # noqa: F821 - panda builtin
    work = 0
    for k in range(matches.getNumPaths()):
        path = matches.getPath(k)
        node = path.node()
        mask = node.getIntoCollideMask()
        wall, floor = bool((mask & WALL).getWord()), bool((mask & FLOOR).getWord())
        if not (wall or floor) or _under(path, skip_keys):
            continue
        matrix = path.getMat(world)
        scale = matrix.xformVec((1, 0, 0)).length()
        for s in range(node.getNumSolids()):
            solid = node.getSolid(s)
            if not solid.isTangible():
                continue
            if isinstance(solid, CollisionPolygon):
                points = [_point(matrix.xformPoint(Point3(solid.getPoint(n))))
                          for n in range(solid.getNumPoints())]
                # Ramps are often marked as wall and floor at once.
                ramp = floor and wall and abs(matrix.xformVec(solid.getNormal())[2]) > 0.5 * scale
                if floor:
                    grid.add_floor(points, ramp)
                if wall and not ramp:
                    grid.add_wall(points)
            elif wall and isinstance(solid, CollisionSphere):
                centre = _point(matrix.xformPoint(Point3(solid.getCenter())))
                grid.add_wall([centre, centre], solid.getRadius() * scale)
            elif wall and isinstance(solid, CollisionCapsule):
                grid.add_wall([_point(matrix.xformPoint(Point3(solid.getPointA()))),
                               _point(matrix.xformPoint(Point3(solid.getPointB())))],
                              solid.getRadius() * scale)
            elif wall and isinstance(solid, CollisionBox):
                low, high = solid.getMin(), solid.getMax()
                for z in (low[2], high[2]):
                    grid.add_wall([_point(matrix.xformPoint(Point3(x, y, z))) for x, y in
                                   ((low[0], low[1]), (high[0], low[1]),
                                    (high[0], high[1]), (low[0], high[1]))])
            work += 1
            if work % 150 == 0:
                yield
    return grid


def _under(path, keys):
    if not keys:
        return False
    here = NodePath(path)
    while not here.isEmpty():
        if here.getKey() in keys:
            return True
        if not here.hasParent():
            return False
        here = here.getParent()
    return False


def add_triggers(grid, root):
    """Marks door and tunnel triggers so that paths do not cross them by accident."""
    for pattern in ("**/door_trigger_*;+s", "**/tunnel_trigger_*;+s"):
        matches = root.findAllMatches(pattern)
        for k in range(matches.getNumPaths()):
            path = matches.getPath(k)
            bounds = path.getBounds()   # in the parent's coordinates
            if bounds.isEmpty() or bounds.isInfinite():
                continue
            parent = path.getParent()
            centre = render.getRelativePoint(parent, bounds.getCenter())  # noqa: F821
            scale = parent.getMat(render).xformVec((1, 0, 0)).length()  # noqa: F821
            radius = min(8.0, bounds.getRadius() * scale)
            grid.add_trigger(centre[0], centre[1], max(1.5, radius), path.getName())
