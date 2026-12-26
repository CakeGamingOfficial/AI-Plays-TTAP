"""Walking: every movement goes through the same input states as the arrow keys."""
import math
import time

from direct.showbase.InputStateGlobal import inputState

from . import geometry, routes, world
from .core import GameError

SOURCE = "ttap-ai"
KEYS = ("forward", "reverse", "turnLeft", "turnRight", "slideLeft", "slideRight", "jump")
TURN_RATE = 400.0          # degrees per second, about a quick mouse flick
_grids = {}


# -- keys ---------------------------------------------------------------------
def hold(name, on):
    inputState.set(name, bool(on), inputSource=SOURCE)


def release_all():
    for key in KEYS:
        hold(key, False)


def sleep(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        yield


def press_keys(keys, seconds=0.5):
    """Holds movement keys for a while; other names are sent as key events."""
    moves = [k for k in keys if k in KEYS]
    others = [k for k in keys if k not in KEYS]
    seconds = max(0.05, min(10.0, float(seconds)))
    try:
        for key in moves:
            hold(key, True)
        for key in others:
            messenger.send(key)  # noqa: F821
        yield from sleep(seconds)
    finally:
        release_all()
        for key in others:
            messenger.send(key + "-up")  # noqa: F821
    return world.status()


def turn_to(heading):
    avatar = world.toon()
    while True:
        error = _turn(avatar, heading)
        if abs(error) < 2:
            return
        yield


def _turn(avatar, heading):
    current = avatar.getH(render)  # noqa: F821
    error = (heading - current + 180) % 360 - 180
    limit = TURN_RATE * globalClock.getDt()  # noqa: F821
    avatar.setH(render, current + max(-limit, min(limit, error)))  # noqa: F821
    return error


# -- maps -----------------------------------------------------------------------
def grid():
    """The walkable map of the current area, built on first use (a generator)."""
    here = world.place()
    zone = here.getZoneId()
    outdoors = zone < 20000 and not routes.is_interior(zone)
    root = getattr(getattr(here, "loader", None), "geom", None) if outdoors else None
    if root is None or root.isEmpty():
        root, outdoors = render, False  # noqa: F821
    size = root.findAllMatches("**/+CollisionNode;+s").getNumPaths() if not outdoors else 0
    boss = world.boss() if not outdoors else None
    if boss is not None:     # pies, gears and safes come and go all the time there
        size = getattr(boss, "state", None)
    key = (root.getKey(), routes.branch_of(zone) if outdoors else zone, size)
    if key in _grids:
        return _grids[key]
    # Avatars, doors and elevators move or vanish; they are not part of the map.
    movable = []
    if not outdoors:
        for thing in world.client().doId2do.values():
            kind = world.classify(thing) if hasattr(thing, "getPos") else None
            if thing is world.toon() or (kind and kind[0] in ("npc", "cog", "toon", "battle", "treasure")):
                movable.append(thing)
        movable += [camera, boss]  # noqa: F821
    built = yield from geometry.build(root, outdoors, movable)
    geometry.add_triggers(built, root)
    if len(_grids) > 6:
        _grids.pop(next(iter(_grids)))
    _grids[key] = built
    return built


def _obstacles(ignore, cogs):
    out = []
    for entity in world.entities(120):
        if entity["id"] == ignore:
            continue
        x, y = entity["at"][:2]
        if entity["kind"] == "npc":
            out.append((x, y, 5.5))
        elif entity["kind"] == "cog" and cogs:
            out.append((x, y, 8.0))
        elif entity["kind"] == "battle" and cogs:
            out.append((x, y, 14.0))
        elif entity["kind"] in ("trolley", "elevator", "fishing_spot"):
            out.append((x, y, 6.0))
    return out


# -- walking ---------------------------------------------------------------------
def walk(target, stop=1.0, avoid_cogs=True, ignore=None, until=None, limit=120,
         around=None):
    """Walks to `target`, a function giving the goal's current (x, y, z or None).

    Ends when closer than `stop`, when `until()` is true, or when the game takes
    control away (battle, door, dialog). `around()` adds (x, y, radius) spots to
    stay clear of. Returns (arrived, reason).
    """
    avatar = world.toon()
    here = world.place()
    if here is None or world.fsm_state(here) not in world.SETTLED:
        raise GameError(f"cannot walk now (phase: {world.phase()})")
    chart = yield from grid()
    points, exact, planned, planned_for = [], False, 0.0, None
    stuck, last_progress, anchor = 0, time.monotonic(), avatar.getPos(render)  # noqa: F821
    started = time.monotonic()
    closest, closest_time = 1e9, time.monotonic()
    try:
        while True:
            now = time.monotonic()
            if until is not None and until():
                return True, "done"
            if world.place() is not here or world.fsm_state(here) not in world.SETTLED:
                return False, f"interrupted: {world.phase()}"
            goal = target()
            if goal is None:
                return False, "the target is gone"
            pos = avatar.getPos(render)  # noqa: F821
            gap = math.hypot(goal[0] - pos[0], goal[1] - pos[1])
            level = goal[2] is None or abs(goal[2] - pos[2]) < 5
            if gap <= stop and level:
                return True, "arrived"
            if gap < closest - 1.0:
                closest, closest_time = gap, now
            if now - started > limit or (now - closest_time > 40 and stuck > 6):
                return False, f"gave up {gap:.0f} feet short; the way may be blocked"

            moved = planned_for and math.hypot(goal[0] - planned_for[0], goal[1] - planned_for[1]) > 6
            if not points and (now - planned > 1.0) or moved or now - planned > (3.0 if avoid_cogs else 8.0):
                found, exact = chart.find_path(tuple(pos), tuple(goal), _obstacles(ignore, avoid_cogs)
                                               + (around() if around else []))
                planned, planned_for = now, goal
                if found is None:
                    points, exact = [], False
                else:
                    points = found[1:] if len(found) > 1 else []
            while points and math.hypot(points[0][0] - pos[0], points[0][1] - pos[1]) < 1.2:
                points.pop(0)
            aim = points[0] if points else goal
            if not points and not exact and gap > 25 and now - planned > 0.2:
                return False, f"no walkable route; stopped {gap:.0f} feet away"

            if _train_coming(pos, aim):
                hold("forward", False)
                last_progress = closest_time = now
                yield
                continue
            heading = math.degrees(math.atan2(-(aim[0] - pos[0]), aim[1] - pos[1]))
            error = _turn(avatar, heading)
            hold("forward", abs(error) < 50)

            if (pos - anchor).length() > 0.7:
                anchor, last_progress = pos, now
            elif now - last_progress > 0.8:
                if gap < 6.5 and level and stop >= 0.5 and ignore is not None:
                    return True, "touching it"       # doors and props are solid
                stuck += 1
                yield from _unstick(avatar, chart, pos, heading, stuck)
                anchor, last_progress = avatar.getPos(render), time.monotonic()  # noqa: F821
                points, planned = [], 0.0
                if stuck > 14:
                    return False, f"stuck {gap:.0f} feet short of the target"
            yield
    finally:
        release_all()


_trains = {}


def _train_coming(pos, aim, reach=15.0, half=13.0, cross=2.3):
    """Would a step towards `aim` lead in front of a train? The trains of Cashbot HQ run
    along x, each on its own track, and hurt."""
    now, step = time.monotonic(), aim[1] - pos[1]
    for train in getattr(world.place(), "trains", None) or ():
        engine = train.locomotive
        if engine is None or engine.isEmpty():
            continue
        x, y, _ = engine.getPos(render)  # noqa: F821
        seen_x, seen_at, speed = _trains.get(id(train), (x, now, 0.0))
        if now - seen_at > 0.1:
            speed = (x - seen_x) / (now - seen_at)
            _trains[id(train)] = x, now, speed
        elif id(train) not in _trains:
            _trains[id(train)] = x, now, 0.0
        gap = y - pos[1]
        if abs(gap) < half or gap * step <= 0 or abs(gap) - half > reach or abs(step) < abs(gap) - half:
            continue        # already on this track (then get off it), or not about to cross it
        way = -1 if train.bFlipped else 1       # the cars trail behind
        front, tail = x - way * 25, x + way * train.CarLength * (len(train.cars) + 1)
        sweep = speed * cross
        low, high = min(front, tail, front + sweep, tail + sweep), max(front, tail, front + sweep, tail + sweep)
        if low - 15 < pos[0] < high + 15:
            return True
    return False


def _unstick(avatar, chart, pos, heading, attempt):
    """Jump first (kerbs), then back off and remember the obstacle."""
    if attempt % 3 == 1:
        hold("jump", True)
        yield from sleep(0.15)
        hold("jump", False)
        yield from sleep(0.45)
        return
    angle = math.radians(heading)
    for ahead in (1.5, 3.0):
        chart.block(pos[0] - math.sin(angle) * ahead, pos[1] + math.cos(angle) * ahead)
    hold("forward", False)
    hold("reverse", True)
    yield from sleep(0.35)
    hold("reverse", False)
    avatar.setH(render, heading + (70 if attempt % 2 else -70))  # noqa: F821
    hold("forward", True)
    yield from sleep(0.3)


def push(target, seconds, until):
    """Walks straight at a point regardless of the map, e.g. through a door."""
    avatar = world.toon()
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end and not until():
            pos = avatar.getPos(render)  # noqa: F821
            heading = math.degrees(math.atan2(-(target[0] - pos[0]), target[1] - pos[1]))
            hold("forward", abs(_turn(avatar, heading)) < 40)
            yield
        return until()
    finally:
        release_all()


def settle(seconds=60):
    """Waits for loads, doors and teleports to finish."""
    end = time.monotonic() + seconds
    calm = 0
    busy = ("starting", "loading", "quietZone", "teleportIn", "teleportOut", "tunnelIn", "tunnelOut",
            "doorIn", "doorOut", "DFA", "trialerFA", "start", "final", "init", "died")
    while time.monotonic() < end:
        calm = 0 if world.phase() in busy else calm + 1
        if calm > 8:
            return True
        yield
    return False


# -- actions ------------------------------------------------------------------------
def goto(x=None, y=None, z=None, id=None, stop=None, avoid_cogs=True):
    """Walk to coordinates or close to an entity."""
    if id is not None:
        thing, _ = world.locate(id)

        def target():
            if thing is not None and world.client().doId2do.get(thing.doId) is not thing:
                return None
            return world.locate(id)[1]
        arrived, reason = yield from walk(target, 6.0 if stop is None else stop, avoid_cogs, id)
    else:
        if x is None or y is None:
            raise GameError("give an id, or x and y")
        arrived, reason = yield from walk(lambda: (x, y, z), 1.5 if stop is None else stop, avoid_cogs)
    return {"arrived": arrived, "reason": reason, **world.status()}


def teleport(place):
    """Uses the map page: only to playgrounds the toon has teleport access to."""
    zone = routes.find_place(place)
    if zone is None:
        raise GameError(f"unknown place {place!r}; known: {sorted(routes.PLACES.values())}")
    hood, avatar, here = routes.hood_of(zone), world.toon(), world.place()
    if world.fsm_state(here) not in world.SETTLED:
        raise GameError(f"cannot teleport now (phase: {world.phase()})")
    access = [h for h in avatar.getTeleportAccess() if h in base.cr.hoodMgr.getAvailableZones()]  # noqa: F821
    if hood not in access:
        raise GameError(f"no teleport access to {routes.PLACES.get(hood, hood)}; "
                        f"have {[routes.PLACES.get(h, h) for h in access]}")
    # Same steps as opening the book on the map page and clicking the playground.
    avatar.sendUpdate("checkTeleportAccess", [hood])
    here.handleBookCloseTeleport(hood, hood)
    yield from sleep(0.5)
    yield from settle()
    return world.status()


def enter(ident):
    """Goes through a door or tunnel."""
    thing, pos = world.locate(ident)
    here, zone = world.place(), world.place().getZoneId()

    def left():
        current = world.place()
        return (current is not here or world.fsm_state(here) not in world.SETTLED
                or (thing is not None and current.getZoneId() != zone and routes.is_interior(zone)))
    if thing is not None:
        door = thing.getDoorNodePath()
        front = render.getRelativePoint(door, (thing.doorX, -7, 0))  # noqa: F821
        inside = render.getRelativePoint(door, (thing.doorX, 3, 0))  # noqa: F821
        arrived, reason = yield from walk(lambda: tuple(front), 2.0, True, ident, left)
        if not arrived:
            return False, reason
        yield from push(inside, 5, left)
        if not left():      # some doors only react further in
            trigger = door.getParent().find(f"**/{thing.getTriggerName()};+s")
            if not trigger.isEmpty():
                yield from push(render.getRelativePoint(  # noqa: F821
                    trigger.getParent(), trigger.getBounds().getCenter()), 4, left)
    else:
        arrived, reason = yield from walk(lambda: (pos[0], pos[1], None), 1.0, True, ident, left, 240)
        if not left():
            yield from push(pos, 4, left)
    if not left():
        return False, "reached it, but it did not open"
    yield from sleep(0.5)
    if world.phase() == "squished":     # by a train or a stomper on the way
        end = time.monotonic() + 15
        while world.phase() not in world.SETTLED and time.monotonic() < end:
            yield
        return False, "was squished on the way"
    end = time.monotonic() + 30
    while time.monotonic() < end:
        yield from settle()
        if world.phase() in world.SETTLED:
            break
        yield from sleep(0.2)
    if world.phase() in world.SETTLED and world.place() is here and world.place().getZoneId() == zone:
        return False, "it did not let us through"
    return True, "went through"


def travel(place):
    """Gets to a zone by teleport, tunnels and doors. Accepts a zone id or name."""
    zone = routes.find_place(place)
    if zone is None:
        raise GameError(f"unknown place {place!r}; known: {sorted(routes.PLACES.values())}")
    avatar = world.toon()
    goal = routes.branch_of(zone)
    for _ in range(12):
        current = world.place().getZoneId()
        if current == zone or (current < 20000 and not routes.is_interior(zone)
                               and not routes.is_interior(current) and routes.branch_of(current) == goal):
            return {"arrived": True, **world.status()}
        if world.phase() not in world.SETTLED:
            return {"arrived": False, "reason": f"interrupted: {world.phase()}", **world.status()}
        access = [h for h in avatar.getTeleportAccess() if h in base.cr.hoodMgr.getAvailableZones()]  # noqa: F821
        keys = avatar.getTeleportAccess() if (avatar.slotData or {}).get("tpsanity") == 1 else None
        start = routes.branch_of(current) if current < 20000 else None
        plan = routes.plan(start, goal, access, keys)
        if plan is None:
            return {"arrived": False, "reason": "no route with the current teleport access",
                    **world.status()}
        hood, route = plan
        if hood is None and current < 20000 and routes.is_interior(current):
            ok, reason = yield from _leave_building()
            if not ok:
                return {"arrived": False, "reason": reason, **world.status()}
            continue
        if hood is not None:
            before = world.place()
            yield from teleport(hood)
            if world.place() is before and world.place().getZoneId() == current:
                return {"arrived": False, "reason": "the teleport did not happen", **world.status()}
            continue
        if len(route) > 1:
            ok, reason = yield from enter(f"tunnel:{route[1]}")
        else:
            ok, reason = yield from _enter_building(zone)
        if not ok:
            return {"arrived": False, "reason": reason, "next_step": routes.PLACES.get(route[-1]),
                    **world.status()}
    return {"arrived": False, "reason": "too many steps", **world.status()}


def _leave_building():
    exits = [e for e in world.entities(kinds=("door",)) if not routes.is_interior(e.get("zone") or 2000)]
    if not exits:
        return False, "no way out of this building found"
    return (yield from enter(exits[0]["id"]))


def _find_door(zone):
    from toontown.building.DistributedDoor import DistributedDoor
    for thing in world.client().doId2do.values():
        if isinstance(thing, DistributedDoor) and world.door_zone(thing) == zone:
            return thing
    return None


def _enter_building(zone):
    door = _find_door(zone)
    if door is None:
        # Doors of far away street blocks only exist once we are close.
        store = base.cr.playGame.dnaStore  # noqa: F821
        block = routes.door_block(zone)
        try:
            spot = store.getDoorPosHprFromBlockNumber(block).getPos(render)  # noqa: F821
        except Exception:
            return False, f"no building {block} on this street"
        arrived, reason = yield from walk(lambda: tuple(spot), 25.0, True, None,
                                          lambda: _find_door(zone) is not None, 240)
        yield from sleep(1.0)
        door = _find_door(zone)
        if door is None:
            return False, ("the building has no open door, cogs may have taken it over"
                           if arrived else reason)
    return (yield from enter(door.doId))
