"""The four Cog boss rounds, played with the same keys a person has.

`play()` is one long action: it follows the boss's own state machine from the
elevator to the reward and calls a routine for each round that is not a normal
battle. Battles inside a boss fight are ordinary ones and use `battle.auto`.
"""
import math
import time

from . import activities, battle, move, ui, world
from .core import GameError

GRAVITY = 32.174
_jump = {"code": None, "since": 0.0, "hold": 0.0}


find = world.boss


def state(boss):
    return getattr(boss, "state", None)


def health(boss):
    """(left, maximum) for the rounds that have a health bar."""
    most = getattr(boss, "bossMaxDamage", None)
    if not most:
        return None
    done = boss.getBossDamage() if hasattr(boss, "getBossDamage") else getattr(boss, "bossDamage", 0)
    return [round(most - done), most]


def status():
    boss = find()
    if boss is None:
        return {"boss": None, **world.status()}
    return {"boss": type(boss).__name__.replace("Distributed", ""), "round": state(boss),
            "health": health(boss), **world.status()}


# -- small moves ----------------------------------------------------------------
def _me():
    return world.toon().getPos(render)  # noqa: F821


def _free():
    return world.phase() in world.SETTLED


def _heading_to(point):
    here = _me()
    return math.degrees(math.atan2(-(point[0] - here[0]), point[1] - here[1]))


def _airborne():
    controls = world.toon().controlManager.currentControls
    return bool(getattr(controls, "isAirborne", 0))


def run_to(point, stop=1.5, seconds=12, until=None):
    """Straight line run in an open arena. `point` may be a function."""
    end, anchor, since = time.monotonic() + seconds, None, time.monotonic()
    goal = point if callable(point) else lambda: point
    try:
        while time.monotonic() < end:
            if until is not None and until():
                return True
            here = goal()
            if here is None:
                return False
            if not _free():
                move.release_all()
                yield
                continue
            pos = _me()
            if math.hypot(here[0] - pos[0], here[1] - pos[1]) <= stop:
                return True
            move.hold("forward", abs(move._turn(world.toon(), _heading_to(here))) < 50)
            if anchor is None or (pos - anchor).length() > 1.0:
                anchor, since = pos, time.monotonic()
            elif time.monotonic() - since > 0.7:
                yield from _hop()
                move.release_all()
                move.hold("reverse", True)
                yield from move.sleep(0.3)
                move.release_all()
                anchor = None
            yield
        return False
    finally:
        move.release_all()


def _hop():
    move.hold("jump", True)
    yield from move.sleep(0.12)
    move.hold("jump", False)


def dodge_frame():
    """Every frame: jump at the moment a boss lands from his stomp attack."""
    if getattr(base, "localAvatar", None) is None or world.place() is None:  # noqa: F821
        return
    boss = find() if world.phase() in ("finalBattle",) else None
    code = getattr(boss, "attackCode", None)
    now = time.monotonic()
    if code != _jump["code"]:
        _jump.update(code=code, since=now)
    if _jump["hold"] and now > _jump["hold"]:
        _jump["hold"] = 0.0
        move.hold("jump", False)
    if boss is None or code != 4 or _jump["hold"]:
        return
    if 0.95 < now - _jump["since"] < 1.2 and not _airborne():
        _jump["hold"] = now + 0.12
        move.hold("jump", True)


GEARS_WIDE = 4.5


def _gears(boss):
    """Where gears thrown at one toon are about to fly: (toon's x, y seen along their path)
    when this toon stands in the way. They fly to where it stood a second earlier."""
    for k, root in enumerate(boss.rotateNode.findAllMatches("gearRoot")):
        if root.getTag("attackCode") in ("7", "11"):
            seen = root.getRelativePoint(world.toon(), (0, 0, 2))
            if abs(seen[0]) < GEARS_WIDE and seen[1] > 0:
                return root, seen
    return None


def _sidestep(boss):
    """Runs out of the way of thrown gears. True if it had to."""
    threat = _gears(boss)
    if threat is None:
        return False
    root, seen = threat
    chart = yield from move.grid()
    ways = []
    for side in (1, -1):
        spot = render.getRelativePoint(root, (side * (GEARS_WIDE + 2), seen[1], seen[2]))  # noqa: F821
        cell = chart.nearest(spot[0], spot[1], _me()[2], 1.6)
        away = abs(boss.getRelativePoint(render, spot)[0])  # noqa: F821
        turn = abs((_heading_to(spot) - world.toon().getH(render) + 180) % 360 - 180) / 25  # noqa: F821 - in feet
        ways.append((cell is None, abs(side * GEARS_WIDE - seen[0]) + turn - 0.2 * away, tuple(spot)))
    if type(boss).__name__ == "DistributedCashbotBoss":      # not towards him
        middle = boss.getPos(render)  # noqa: F821
        ways = [w for w in ways if math.hypot(w[2][0] - middle[0], w[2][1] - middle[1]) > NEAR_CFO - 2] or ways
    yield from run_to(min(ways)[2], 1.0, 1.0, lambda: _gears(boss) is None)
    while _gears(boss) is None and not root.isEmpty() and root.hasParent() and _free():
        yield       # do not walk back into them
    return True


# -- throwing pies (and evidence) -----------------------------------------------------
PIE_FROM = (0.52, 0.97, 2.24)      # where the pie leaves the hand, seen from the toon
WINDUP = 16 / 24                   # seconds between letting go of the key and the pie flying


def pie_speed(power):
    """(forward, upward) speed of a throw. Weak throws fly far and flat in this game."""
    t = power / 100.0
    duration = 1 + 0.5 * t
    return (100 - 70 * t) / duration, GRAVITY * duration / 2


def aim(root, centre, code, here=None, powers=range(0, 101, 4), step=0.05, longest=1.8):
    """(heading, power, margin) of the throw that hits something marked `code`, or None.

    Follows each possible flight through the solids below `root`, the way a player
    learns to judge a throw, and takes the middle of the widest range that works.
    """
    from panda3d.core import (BitMask32, CollisionHandlerQueue, CollisionNode,
                              CollisionSphere, CollisionTraverser)
    here = here or _me()
    dx, dy = centre[0] - here[0], centre[1] - here[1]
    distance = math.hypot(dx, dy)
    lean = math.degrees(math.asin(min(0.9, PIE_FROM[0] / max(1.0, distance))))
    heading = math.degrees(math.atan2(-dx, dy)) + lean      # the hand is right of the middle
    ahead = (-math.sin(math.radians(heading)), math.cos(math.radians(heading)))
    start = (here[0] + ahead[0] * PIE_FROM[1] + ahead[1] * PIE_FROM[0],
             here[1] + ahead[1] * PIE_FROM[1] - ahead[0] * PIE_FROM[0], here[2] + PIE_FROM[2])
    finder, queue, nodes = CollisionTraverser("aim"), CollisionHandlerQueue(), []
    for power in powers:
        forward, up = pie_speed(power)
        for n in range(1, int(longest / step)):
            t = n * step
            point = (start[0] + ahead[0] * forward * t, start[1] + ahead[1] * forward * t,
                     start[2] + up * t - GRAVITY / 2 * t * t)
            if forward * t > distance + 14:
                break
            node = CollisionNode(f"{power}:{n}")
            node.addSolid(CollisionSphere(*point, 1.0))      # as wide as a pie
            node.setFromCollideMask(BitMask32.bit(8))
            node.setIntoCollideMask(BitMask32.allOff())
            path = render.attachNewNode(node)  # noqa: F821
            finder.addCollider(path, queue)
            nodes.append(path)
    finder.traverse(root)
    first = {}      # power -> (step, everything touched in that step)
    for k in range(queue.getNumEntries()):
        entry = queue.getEntry(k)
        power, n = map(int, entry.getFromNode().getName().split(":"))
        if power not in first or n < first[power][0]:
            first[power] = n, set()
        if n == first[power][0]:
            first[power][1].add(entry.getIntoNodePath().getNetTag("pieCode"))
    for path in nodes:
        path.removeNode()
    best, run = None, []
    for power in list(powers) + [None]:
        if power is not None and first.get(power, (0, ()))[1] == {str(code)}:
            run.append(power)
            continue
        if run and (best is None or len(run) > best[1]):
            best = run[len(run) // 2], len(run)
        run = []
    return best and (heading, best[0], best[1])


def throw(find_shot, stop=lambda: False):
    """Turns and throws one pie; `find_shot` gives (heading, power, ...) or None."""
    avatar = world.toon()
    end, shot = time.monotonic() + 1.5, None
    while time.monotonic() < end:
        if not _free() or stop():
            return False
        shot = find_shot()
        if shot is None:
            return False
        if abs(move._turn(avatar, shot[0])) < 1.5 and not _airborne():
            break
        yield
    key = base.controls.ACTION_BUTTON  # noqa: F821
    pressed = globalClock.getFrameTime()  # noqa: F821
    held = avatar.piePowerSpeed * (shot[1] / 100.0) ** (1 / avatar.piePowerExponent)
    messenger.send(f"time-{key}", [pressed])  # noqa: F821
    yield from move.sleep(held)
    messenger.send(f"time-{key}-up", [pressed + held + 0.0005])  # noqa: F821
    end = time.monotonic() + WINDUP + 0.1
    while time.monotonic() < end and _free():
        yield
    return True


# -- V.P. ----------------------------------------------------------------------------
def vp_open_door(boss):
    """(+1/-1, node) for the tread door that is open now, or None."""
    for sign, name in ((-1, "insidesANodePath"), (1, "insidesBNodePath")):
        node = getattr(boss, name, None)
        if node is not None and not node.isStashed():
            return sign, node
    return None


def _doorway_clear(boss):
    """Seconds until the last of the gears that sweep out of the open door has passed."""
    strafe = getattr(boss, "strafeInterval", None)
    if strafe is None or not strafe.isPlaying():
        return 0.0
    worn = boss.getBossDamage() / boss.bossMaxDamage
    gears = int(4 + 6 * worn + 0.5)
    return 0.7 + (5.0 - 4.0 * worn) * (gears - 1) / gears + 0.4 - strafe.getT()


def _good_door(boss):
    """The side to wait on: +1 his front, -1 his back, where his chest is open too.
    His doors open in turn, but on the slopes always the front one (the back one cannot
    be hit there anyway) and near the end always the back one."""
    left = 1 - boss.getBossDamage() / boss.bossMaxDamage
    if left <= 0.06:
        return -1
    y = boss.getY(render)  # noqa: F821
    sloping = -14 < y < 25 or -100 < y < -60
    return 1 if sloping or 0.65 <= left <= 0.84 or 0.28 <= left <= 0.48 else -1


DOOR_SPOTS = [(x, y) for y in (14.8, 16.5, 19, 23, 28, 35) for x in (0, 2.5, -2.5)]
CHEST_SPOTS = [(side * x, y) for side in (1, -1)
               for x, y in ((14, -6), (14, -11), (14, -16), (20, -8), (20, -14), (26, -10))] + [(0, -22), (3, -22), (-3, -22), (0, -26)]


_splats = []        # what the toon's own pies hit, newest last


def _listen_for_splats():
    from direct.showbase.DirectObject import DirectObject
    global _ears
    _ears = DirectObject()
    _ears.accept("pieSplat", lambda toon, code: toon is world.toon() and _splats.append(code))
    del _splats[:]


def _best_spot(boss, node, spots, code, centre):
    """The nearest spot (x, y seen from `node`) with an easy throw, or None."""
    chart = yield from move.grid()
    here, best = _me(), None
    for x, y in spots:
        spot = render.getRelativePoint(node, (x, y, 0))  # noqa: F821
        cell = chart.nearest(spot[0], spot[1], None, 2.5)
        if cell is None or abs(cell[2] - boss.getZ(render)) > 11:  # noqa: F821
            continue
        shot = aim(boss, centre, code, (spot[0], spot[1], cell[2]))
        if shot and (code == 4 or shot[2] > 4):
            cost = math.hypot(spot[0] - here[0], spot[1] - here[1]) + 80 / shot[2]
            if code == 4:      # from the door it is a run around him to his chest
                cost += (abs(abs(x) - 14) + abs(y) + 6 if y > 0 else 0) + 60 / shot[2]
            if best is None or cost < best[0]:
                best = cost, (x, y)
        yield
    return best and best[1]


def vp(boss):
    """Pies: into the open tread doors to stun him, then at his chest."""
    insides, body = 4, 1
    bad, thrown, dizzy, tried = [], 0, False, None
    _listen_for_splats()
    while find() is boss and state(boss) in ("BattleThree", "NearVictory"):
        if not _free():
            yield
            continue
        if (yield from _sidestep(boss)):
            continue
        if world.toon().numPies < 1:
            yield from _fetch_pies(boss)
            continue
        node, sign, opened = boss.insidesANodePath, _good_door(boss), vp_open_door(boss)
        if _dizzy(boss) != dizzy:
            dizzy, bad, thrown, tried = _dizzy(boss), [], 0, None
        if dizzy:
            code, spots = body, CHEST_SPOTS
            busy = lambda: _dizzy(boss)  # noqa: E731
        elif opened and opened[0] == sign and _doorway_clear(boss) < 0.5:
            code, spots = insides, [(x, sign * y) for x, y in DOOR_SPOTS]
            busy = lambda: vp_open_door(boss) is not None  # noqa: E731
        else:
            # Beside the doorway, out of the gears' way.
            here = node.getRelativePoint(world.toon(), (0, 0, 0))
            beside = math.copysign(14, here[0]), sign * 8
            if math.dist((here[0], here[1]), beside) > 3:
                yield from _circle(boss, node, beside, lambda: _dizzy(boss) or _gears(boss))
            thrown, bad, tried = 0, [], None
            yield
            continue
        centre = render.getRelativePoint(node, (0, 0, 3))  # noqa: F821

        def shot():
            here = node.getRelativePoint(world.toon(), (0, 0, 0))  # noqa: B023
            if code == body and abs(here[0]) < 8 and here[1] > -20:  # noqa: B023
                return None     # so close behind him the swaying body gets in the way
            if code == insides and abs(here[1]) < 13.8:  # noqa: B023
                return None     # his electric treads would touch the toon when he rolls
            found = aim(boss, centre, code)  # noqa: B023
            return found if found and found[2] > (1 if code == insides else 4) else None  # noqa: B023
        stale = thrown > 1 and code not in _splats[-3:]
        if stale:
            bad.append(tuple(node.getRelativePoint(world.toon(), (0, 0, 0)))[:2])
        heard = len(_splats)
        if not stale and (yield from throw(shot, lambda: _gears(boss))):
            thrown += 1
            landed = time.monotonic() + 0.8
            while code == insides and len(_splats) == heard and time.monotonic() < landed:
                yield       # did it stun him? then run for his chest at once
        else:
            thrown = 0
            if tried and shot() is None and not _gears(boss):
                bad.append(tried)       # looked good from afar, but there is no throw here
            spots = [s for s in spots if all(math.dist(s, b) > 2.2 for b in bad)]
            spot = yield from _best_spot(boss, node, spots, code, centre)
            tried = spot
            if spot:
                yield from _circle(boss, node, spot, lambda: not busy() or (not bad and (shot() or (0, 0, 0))[2] >= 3.5))  # noqa: B023
        yield


def _dizzy(boss):
    return getattr(boss, "attackCode", None) in (12, 0) or state(boss) == "NearVictory"


def _circle(boss, node, spot, until):
    """Walks around the boss to a spot given as seen from `node`."""
    def goal():
        point = render.getRelativePoint(node, (*spot, 0))  # noqa: F821
        return point[0], point[1], None

    def body():
        # His treads are electric: a box of 18 by 20 feet, covered by four circles.
        corners = [render.getRelativePoint(node, (x, y, 0))  # noqa: F821
                   for x in (-4, 4) for y in (-5, 5)]
        return [(c[0], c[1], 8.6) for c in corners]
    checked = [0.0]

    def done():      # `until` may be costly: ask a few times a second
        if time.monotonic() - checked[0] < 0.25:
            return False
        checked[0] = time.monotonic()
        return until()
    if _free():
        yield from move.walk(goal, 1.5, False, until=done, limit=12, around=body)


def _fetch_pies(boss):
    """Jump up against the bottom of the cage."""
    cage = boss.cage
    avatar = world.toon()
    under = lambda: cage.getPos(render)  # noqa: E731,F821
    yield from move.walk(lambda: (under()[0], under()[1], None), 2.0, False, limit=30)
    end = time.monotonic() + 12
    while time.monotonic() < end and avatar.numPies < 1:
        if _free():
            yield from _hop()
            yield from move.sleep(0.9)
        yield


# -- C.F.O. ------------------------------------------------------------------------------
def _crane_keys(vertical=0, sideways=0):
    """+1 slides the magnet out, +1 swings the arm to the right."""
    move.hold("forward", vertical > 0)
    move.hold("reverse", vertical < 0)
    move.hold("turnRight", sideways > 0)
    move.hold("turnLeft", sideways < 0)


def _magnet(on):
    key = base.controls.CRANE_GRAB_KEY  # noqa: F821
    messenger.send(key if on else key + "-up")  # noqa: F821


def _polar(crane, point):
    """(arm angle, slide) that puts the magnet over a point in the room."""
    here = crane.hinge.getRelativePoint(render, point)  # noqa: F821
    return math.degrees(math.atan2(-here[0], here[1])), math.hypot(here[0], here[1])


def _reaches(crane, point, slack=3.0):
    angle, slide = _polar(crane, point)
    beside = math.degrees(slack / max(slide, 10.0))
    return (crane.armMinH - beside <= angle <= crane.armMaxH + beside
            and crane.craneMinY - slack <= slide <= crane.craneMaxY + slack)


def _my_crane(boss):
    return next((c for c in boss.cranes.values() if c.avId == world.toon().doId), None)


def _landing(boss, crane, thing):
    """(impact, miss) if the held thing were let go now."""
    head = render.getRelativePoint(boss.neck, (2, 0, 0))  # noqa: F821
    velocity = render.getRelativeVector(  # noqa: F821
        crane.bottomLink, crane.bottomLink.node().getPhysicsObject().getVelocity()) * 1.5
    start, miss, impact = thing.getPos(render), 1e9, 0.0  # noqa: F821
    for n in range(1, 50):
        t = n * 0.03
        point = (start[0] + velocity[0] * t, start[1] + velocity[1] * t,
                 start[2] + 4 + velocity[2] * t - GRAVITY / 2 * t * t)
        if point[2] < 4:
            break
        gap = math.dist(point, head)
        if gap < miss:
            speed = math.hypot(velocity[0], velocity[1], velocity[2] - GRAVITY * t)
            miss, impact = gap, min(1.0, speed ** 1.75 / 466.475)
    return impact, miss


def _aim_crane(crane, point, near=1.0):
    """Moves the magnet over a point. True once it is there."""
    angle, slide = _polar(crane, point)
    angle = max(crane.armMinH, min(crane.armMaxH, angle))
    slide = max(crane.craneMinY, min(crane.craneMaxY, slide))
    turn, push = angle - crane.arm.getH(), slide - crane.crane.getY()
    sideways = 0 if abs(turn) < near * 2 else -math.copysign(1, turn)
    vertical = 0 if abs(push) < near else math.copysign(1, push)
    _crane_keys(vertical, sideways)
    return not sideways and not vertical


def _goons(boss):
    """The boss's own list forgets goons that come back, so ask the game for all of them."""
    return [o for o in list(world.client().doId2do.values())
            if type(o).__name__ == "DistributedCashbotBossGoon" and not o.isEmpty() and o.state != "Off"]


def _loose(thing):
    return thing.state in ("Free", "Initial", "SlidingFloor", "Stunned", "Dropped", "Recovery")


def _cargo(boss, crane, awake=("Stunned", "Recovery")):
    """The best thing this crane can pick up now: a safe while he is dizzy, else a stunned goon."""
    if getattr(boss, "attackCode", None) in (12, 0):
        things = [s for n, s in boss.safes.items() if n and _loose(s)]
    else:
        things = [g for g in _goons(boss) if g.state in awake]
    # The magnet pulls things in from a few feet away.
    things = [t for t in things if _reaches(crane, t.getPos(render), 7.0)]  # noqa: F821
    return min(things, key=lambda t: abs(_polar(crane, t.getPos(render))[0] - crane.arm.getH()),  # noqa: F821
               default=None)


def _operate(boss, crane):
    """On the crane: pick things up and swing them at his head until there is nothing left to do."""
    idle = time.monotonic()
    try:
        while _my_crane(boss) is crane and state(boss) == "BattleThree":
            if crane.heldObject is not None:
                yield from _swing(boss, crane)
                idle = time.monotonic()
                continue
            thing = _cargo(boss, crane)
            if thing is None:
                _crane_keys()
                _magnet(False)
                if time.monotonic() - idle > (6 if getattr(boss, "attackCode", None) in (12, 0) else 0.5):
                    _report("crane", f"nothing to lift; goons {[g.state for g in _goons(boss) if g.state != 'Off']}")
                    break
                yield
                continue
            if _aim_crane(crane, thing.getPos(render), 1.2) or crane.magnetOn:  # noqa: F821
                _magnet(True)
            yield
    finally:
        _crane_keys()
        _magnet(False)
        if _my_crane(boss) is crane:
            messenger.send("escape")  # noqa: F821
    yield from battle._wait(lambda: _my_crane(boss) is None and _free(), 4)


def _swing(boss, crane):
    """Pumps the cable like a playground swing and lets go when the flight ends at his head."""
    thing, start, best = crane.heldObject, time.monotonic(), 0.0
    way, since = -1, start
    while crane.heldObject is thing and _my_crane(boss) is crane:
        now = time.monotonic()
        head = render.getRelativePoint(boss.neck, (2, 0, 0))  # noqa: F821
        angle, _ = _polar(crane, head)
        turn = angle - crane.arm.getH()
        # In step with the pendulum: push the way the load is already swinging.
        ahead = crane.arm.getRelativeVector(
            crane.bottomLink, crane.bottomLink.node().getPhysicsObject().getVelocity())[1]
        slide = crane.crane.getY()
        if way < 0 and (slide < crane.craneMinY + 1 or (ahead > 2 and slide < crane.craneMaxY - 9)):
            way, since = 1, now
        elif way > 0 and slide > crane.craneMaxY - 0.5 and ahead < 0 and now - since > 0.8:
            way, since = -1, now
        _crane_keys(way, 0 if abs(turn) < 1.5 else -math.copysign(1, turn))
        impact, miss = _landing(boss, crane, thing)
        best = max(best, impact if miss < 3.5 else 0)
        # A goon must hit hard enough to stun him; safes count by their force, so take what comes soon.
        goon = "Goon" in type(thing).__name__
        wanted = (0.8 if now - start < 9 else 0.65 if now - start < 16 else 0.3) if goon else 0.6
        if miss < 3.5 and impact >= wanted and now - start > 0.5:
            _magnet(False)
            _report("crane", f"let go: impact {impact:.2f}, miss {miss:.1f}, after {now - start:.1f} s")
            break
        if now - start > 25:
            _magnet(False)
            _report("crane", f"gave up: best impact on target {best:.2f}")
            break
        yield
    _crane_keys()
    yield from move.sleep(0.4)


def _report(what, text):
    """Shows up in the game's own log, for finding out what went wrong."""
    print(f"[ttap {what}] {text}", flush=True)


NEAR_CFO = 21


def _stomp(boss, goon):
    """Jumps onto a goon from behind; that stuns it for a while."""
    end = time.monotonic() + 12
    while time.monotonic() < end and _free() and goon in _goons(boss) and goon.state == "Walk":
        if (yield from _sidestep(boss)):
            continue
        middle, spot = boss.getPos(render), goon.getPos(render)  # noqa: F821
        if math.hypot(spot[0] - middle[0], spot[1] - middle[1]) < NEAR_CFO - 3:
            break
        behind = render.getRelativePoint(goon, (0, -5, 0))  # noqa: F821
        seen = goon.getRelativePoint(world.toon(), (0, 0, 0))
        close = math.hypot(seen[0], seen[1])
        if close > 16:
            yield from move.walk(lambda: (behind[0], behind[1], None), 4, False, limit=1.5,  # noqa: B023
                                 until=lambda: _gears(boss) is not None or not _free(),
                                 around=lambda: _obstacles(boss))
            continue
        if close < 7.5 and seen[1] < 1:
            move.hold("forward", True)
            move._turn(world.toon(), _heading_to(goon.getPos(render)))  # noqa: F821
            move.hold("jump", close < 7)
            yield
            continue
        move.hold("jump", False)
        if close < 14 and seen[1] > 2:      # it looks this way: go around, not through its beam
            side = math.copysign(10, seen[0] or 1)
            behind = render.getRelativePoint(goon, (side, -3, 0))  # noqa: F821
        yield from run_to(behind, 1.5, 0.35)
    move.release_all()
    return goon in _goons(boss) and goon.state in ("Stunned", "Recovery")


def _board(boss, crane):
    """Walks into the crane's controls."""
    base_pos = crane.root.getPos(render)  # noqa: F821
    behind = render.getRelativePoint(crane.root, (0, -8.5, 0))  # noqa: F821

    def hold_off():
        return _gears(boss) is not None or world.phase() == "crane"
    yield from move.walk(lambda: (behind[0], behind[1], None), 1.5, False, until=hold_off, limit=15,
                         around=lambda: _obstacles(boss))
    if world.phase() != "crane":
        yield from run_to((base_pos[0], base_pos[1]), 2.5, 3, hold_off)
    yield from battle._wait(lambda: _my_crane(boss) is not None or not _free(), 1.0)
    return _my_crane(boss)


def _obstacles(boss):
    """What to walk around: the boss, live goons and what they see in front of them."""
    out = [(boss.getX(render), boss.getY(render), NEAR_CFO - 2)]  # noqa: F821
    for goon in _goons(boss):
        if goon.state == "Walk":
            front = render.getRelativePoint(goon, (0, 4, 0))  # noqa: F821
            out.append((front[0], front[1], 9))
    return out


def cfo(boss):
    """Goons (stomped first) at his head to make him dizzy, then safes while he is."""
    tired = {}
    while find() is boss and state(boss) == "BattleThree":
        crane = _my_crane(boss)
        if crane:
            yield from _operate(boss, crane)
            tired[crane] = time.monotonic() + 5.5      # the game locks a crane one just left
            continue
        if not _free():
            yield
            continue
        if (yield from _sidestep(boss)):
            continue
        now, spot, middle = time.monotonic(), _me(), boss.getPos(render)  # noqa: F821
        out = math.hypot(spot[0] - middle[0], spot[1] - middle[1])
        if out < NEAR_CFO - 1:      # too close to him: straight away, he swats and kicks
            away = [middle[k] + (spot[k] - middle[k]) / max(out, 1) * (NEAR_CFO + 3) for k in (0, 1)]
            yield from run_to(away, 1.5, 1.5)
            continue
        # The slender side cranes cannot lift safes and wake goons: leave them alone.
        cranes = [c for c in boss.cranes.values() if "Side" not in type(c).__name__
                  and not c.avId and tired.get(c, 0) < now]
        here = _me()
        ready = [(math.dist(here, c.root.getPos(render)), n, c) for n, c in enumerate(cranes)  # noqa: F821
                 if _cargo(boss, c, ("Stunned",))]     # one waking up would be gone too soon
        if ready:
            started = time.monotonic()
            got = yield from _board(boss, min(ready)[2])
            _report("crane", f"boarding took {time.monotonic() - started:.1f} s: {'done' if got else world.phase()}")
            continue
        def flat(a, b):
            return math.hypot(a[0] - b[0], a[1] - b[1])
        middle, best = boss.getPos(render), None  # noqa: F821
        for goon in _goons(boss):
            spot = goon.getPos(render)  # noqa: F821
            if goon.state != "Walk" or flat(spot, middle) < NEAR_CFO:
                continue        # he swats whoever comes that close
            ways = [flat(spot, c.root.getPos(render)) for c in cranes if _reaches(c, spot, 0)]  # noqa: F821
            if ways and (best is None or flat(here, spot) + min(ways) < best[0]):
                best = flat(here, spot) + min(ways), goon
        if best:
            goon = best[1]
            done = yield from _stomp(boss, goon)
            _report("crane", f"stomp: {'stunned' if done else 'missed'}")
            continue
        # Nothing yet: wait next to a crane, away from the middle.
        if cranes:
            rest = render.getRelativePoint(cranes[0].root, (0, -9, 0))  # noqa: F821
            if math.hypot(here[0] - rest[0], here[1] - rest[1]) > 4:
                yield from move.walk(lambda: (rest[0], rest[1], None), 2, False, limit=6,
                                     until=lambda: _gears(boss) is not None, around=lambda: _obstacles(boss))
        yield


# -- C.J. --------------------------------------------------------------------------------
def _press(key, on):
    name = getattr(base.controls, key)  # noqa: F821
    messenger.send(name if on else name + "-up")  # noqa: F821


def cannon_shot(start, target, speed=80.0, gravity=32.0, barrel=6.0):
    """(heading, angle, seconds) of the flattest shot from the barrel's hinge to a point."""
    dx, dy, dz = (target[k] - start[k] for k in range(3))
    distance, best = math.hypot(dx, dy), None
    for step in range(10 * 5, 85 * 5):
        angle = math.radians(step / 5)
        t = (distance - barrel * math.cos(angle)) / (speed * math.cos(angle))
        height = barrel * math.sin(angle) + speed * math.sin(angle) * t - gravity / 2 * t * t
        if best is None or abs(height - dz) < best[0] - 0.4:
            best = abs(height - dz), step / 5, t
    if best is None or best[0] > 1.5:
        return None
    return math.degrees(math.atan2(-dx, dy)), best[1], best[2]


def _chair_spot(chair):
    """The middle of what a flying toon has to touch, in the room."""
    for node in chair.nodePath.findAllMatches("**/+CollisionNode"):
        if "headSphere" in node.getName() or node.getName().startswith("Chair-") or node.getName() == "trigger-chair":
            if not node.isStashed() and node.node().getNumSolids():
                return render.getRelativePoint(node, node.node().getSolid(0).getCollisionOrigin())  # noqa: F821
    spot = chair.nodePath.getPos(render)  # noqa: F821
    return spot[0], spot[1], spot[2] + 4


def cannons(boss):
    """Fills the jury with toons, shot from a cannon."""
    seen = {}
    while find() is boss and state(boss) == "BattleTwo":
        cannon = next((c for c in boss.cannons.values() if c.avId == world.toon().doId), None)
        if cannon is None:
            free = [c for c in boss.cannons.values() if not c.avId and c.nodePath]
            if not _free() or not free:
                yield
                continue
            here = _me()
            nearest = min(free, key=lambda c: math.dist(here, c.nodePath.getPos(render)))  # noqa: F821
            spot = nearest.nodePath.getPos(render)  # noqa: F821
            yield from run_to((spot[0], spot[1]), 0.5, 6, lambda: not _free())
            yield from battle._wait(lambda: nearest.avId, 1.0)  # noqa: B023
            continue
        if not cannon.madeGui:
            yield
            continue
        chairs = [c for c in boss.chairs.values() if c.state != "ToonJuror"]
        if not chairs or cannon.cannonBallsLeft <= 0:
            yield
            continue
        start, best, now = cannon.barrel.getPos(render), None, time.monotonic()  # noqa: F821
        aimed = cannon.cannon.getH(render), cannon.barrel.getP()  # noqa: F821
        for chair in chairs:
            spot = _chair_spot(chair)
            before = seen.setdefault(chair, (spot, now))
            age = now - before[1]
            drift = [(spot[k] - before[0][k]) / age if age > 0.5 else 0.0 for k in range(3)]
            if age > 3:
                seen[chair] = spot, now
            shot = cannon_shot(start, spot)
            shot = shot and cannon_shot(start, [spot[k] + drift[k] * (shot[2] + 0.1) for k in range(3)])
            if shot is None:
                continue
            turn = (shot[0] - aimed[0] + 180) % 360 - 180
            rise = shot[1] - aimed[1]
            rotation = cannon.cannonPosition[0] + turn
            if not -55 < rotation < 50:
                continue
            if best is None or max(abs(turn), abs(rise)) < best[0]:
                best = max(abs(turn), abs(rise)), turn, rise, chair
        if best is None:
            yield
            continue
        _, turn, rise, chair = best
        for key, on in (("MOVE_LEFT", turn > 0.5), ("MOVE_RIGHT", turn < -0.5),
                        ("MOVE_UP", rise > 0.5), ("MOVE_DOWN", rise < -0.5)):
            _press(key, on)
        if abs(turn) <= 0.6 and abs(rise) <= 0.6:
            _press("JUMP", True)
            yield
            _press("JUMP", False)
            _report("cannon", f"shot at chair {chair.index}, {cannon.cannonBallsLeft} left, "
                              f"{sum(c.state == 'ToonJuror' for c in boss.chairs.values())} seated")
            yield from battle._wait(lambda: not cannon.madeGui, 1.0)  # noqa: B023
        yield


def evidence(boss):
    """Throws evidence at the defence's pan of the scale, over and over."""
    pan, spot, misses = 5, None, 0
    _listen_for_splats()
    while find() is boss and state(boss) in ("BattleThree", "NearVictory"):
        if not _free():
            yield
            continue
        if (yield from _sidestep(boss)):
            continue
        if world.toon().numPies < 1:
            stand = boss.realWitnessStand.getBounds().getCenter()
            stand = render.getRelativePoint(boss.realWitnessStand.getParent(), stand)  # noqa: F821
            yield from move.walk(lambda: (stand[0], stand[1], None), 1.0, False,  # noqa: B023
                                 until=lambda: world.toon().numPies > 0 or _gears(boss) is not None, limit=20)
            if world.toon().numPies < 1:
                yield from run_to((stand[0], stand[1]), 1.0, 2, lambda: world.toon().numPies > 0)
            continue
        node = boss.defensePanNodePath
        centre = node.getPos(render)  # noqa: F821
        here = _me()
        far = math.hypot(centre[0] - here[0], centre[1] - here[1])

        def shot():
            return aim(boss.scaleNodePath, centre, pan, powers=range(0, 101, 5))  # noqa: B023
        ready = far < 45 and misses < 4 and shot()
        if ready:
            heard = len(_splats)
            if (yield from throw(shot, lambda: _gears(boss))):
                yield from battle._wait(lambda: len(_splats) > heard, 0.2)  # noqa: B023
                misses = 0 if pan in _splats[-3:] else misses + 1
            continue
        misses = 0
        chart = yield from move.grid()
        ways = []
        for ring in (16, 22, 28):
            for turn in range(0, 360, 30):
                x = centre[0] + ring * math.cos(math.radians(turn))
                y = centre[1] + ring * math.sin(math.radians(turn))
                cell = chart.nearest(x, y, None, 2.0)
                if cell is None or (spot and math.hypot(x - spot[0], y - spot[1]) < 6):
                    continue
                if any(math.hypot(x - g.getX(render), y - g.getY(render)) < 22  # noqa: F821
                       for g in _gavels(boss)):
                    continue
                found = aim(boss.scaleNodePath, centre, pan, (x, y, cell[2]), range(0, 101, 10))
                if found:
                    ways.append((math.hypot(x - here[0], y - here[1]) - 4 * found[2], x, y))
                yield
        if not ways:
            _report("evidence", "found no place to throw from")
            spot = None
            yield from move.sleep(0.5)
            continue
        spot = min(ways)[1:]
        yield from move.walk(lambda: (*spot, None), 1.5, False, limit=15,  # noqa: B023
                             until=lambda: _gears(boss) is not None)


def _gavels(boss):
    return [g.nodePath if hasattr(g, "nodePath") else g for g in getattr(boss, "gavels", {}).values()]


# -- C.E.O. ------------------------------------------------------------------------------
def _dishes(boss):
    """Dishes on the belts: (belt, number, node)."""
    return [(belt, index, belt.foodNodes[index]) for belt in boss.belts if belt
            for index, dish in belt.foodModelDict.items() if not dish.isStashed() and not dish.isEmpty()]


def _hungry(boss):
    """Seated cogs who want food: (angry first, table, chair)."""
    return [(status != table.ANGRY, table, chair) for table in boss.tables.values() if table
            for chair, status in table.dinerStatus.items() if status in (table.HUNGRY, table.ANGRY)]


def _seat(table, chair):
    node = table.tableGroup.find(f"**/ChairCol-{table.index}-{chair}")
    if node.isEmpty():
        return table.chairLocators[chair].getPos(render)  # noqa: F821
    low, high = node.getTightBounds(render)  # noqa: F821
    return (low + high) / 2


def serving(boss):
    """Carries food from the belts to the hungry cogs until they burst."""
    me, tried = world.toon().doId, {}
    while find() is boss and state(boss) == "BattleTwo":
        if not _free():
            yield
            continue
        here, now = _me(), time.monotonic()
        if not boss.toonFoodStatus.get(me):
            dishes = [d for d in _dishes(boss) if tried.get(d[:2], 0) < now]
            if not dishes:
                yield
                continue
            belt, index, node = min(dishes, key=lambda d: math.dist(here[:2], d[2].getPos(render)[:2]))  # noqa: F821
            yield from move.walk(lambda: (*node.getPos(render)[:2], None), 2.5, False, limit=12,  # noqa: B023,F821
                                 until=lambda: boss.toonFoodStatus.get(me))
            yield from battle._wait(lambda: boss.toonFoodStatus.get(me), 0.4)
            if not boss.toonFoodStatus.get(me):
                tried[(belt, index)] = time.monotonic() + 3
            continue
        guests = [g for g in _hungry(boss) if tried.get((g[1].index, g[2]), 0) < now]
        if not guests:
            yield
            continue
        _, table, chair = min(guests, key=lambda g: math.dist(here[:2], _seat(g[1], g[2])[:2]) - 30 * (not g[0]))
        seat = _seat(table, chair)
        yield from move.walk(lambda: (seat[0], seat[1], None), 2.0, False, limit=15,  # noqa: B023
                             until=lambda: not boss.toonFoodStatus.get(me))
        if boss.toonFoodStatus.get(me) and _free():
            yield from run_to((seat[0], seat[1]), 0.5, 1.5, lambda: not boss.toonFoodStatus.get(me))
        if boss.toonFoodStatus.get(me):
            _report("serve", f"could not reach seat {chair} at table {table.index}")
            tried[(table.index, chair)] = time.monotonic() + 8


def _soak(boss, table):
    """Aims the pitcher at him, builds up pressure and lets go."""
    from toontown.toonbase import ToontownGlobals
    jump = base.controls.JUMP  # noqa: F821
    pressing = False
    try:
        while find() is boss and state(boss) == "BattleFour" and table.avId == world.toon().doId:
            if world.phase() != "crane":
                yield
                continue
            nozzle, him = table.nozzle.getPos(render), boss.getPos(render)  # noqa: F821
            wanted = math.degrees(math.atan2(him[1] - nozzle[1], him[0] - nozzle[0])) - 90
            off = (wanted - table.waterPitcherNode.getH() + 180) % 360 - 180
            _crane_keys(0, (off < -1) - (off > 1))
            busy = table.fireTrack and table.fireTrack.isPlaying()
            if not pressing and not busy:
                messenger.send(jump)  # noqa: F821
                pressing = table.aimStart is not None
            elif pressing:
                far = math.hypot(him[0] - nozzle[0], him[1] - nozzle[1])
                coming = getattr(boss, "attackCode", None) == ToontownGlobals.BossCogMoveAttack
                ready = table.power >= 0.975 or (coming and far < 25)
                if ready and abs(off) < 3:
                    _report("water", f"power {table.power:.2f} from {far:.0f} ft")
                    messenger.send(jump + "-up")  # noqa: F821
                    pressing = False
                elif coming and far < 14:
                    messenger.send("escape")  # noqa: F821
            yield
    finally:
        _crane_keys()
        if pressing:
            messenger.send(jump + "-up")  # noqa: F821


def pitchers(boss):
    """Sprays the C.E.O. with the water pitchers on the tables."""
    tried = {}
    while find() is boss and state(boss) == "BattleFour":
        mine = next((t for t in boss.tables.values() if t and t.avId == world.toon().doId), None)
        if mine:
            yield from _soak(boss, mine)
            continue
        if not _free():
            yield
            continue
        here, him, now = _me(), boss.getPos(render), time.monotonic()  # noqa: F821
        tables = [t for t in boss.tables.values() if t and t.state == "Free" and not t.avId
                  and t.allowLocalRequestControl and tried.get(t.index, 0) < now]
        if not tables:
            if (yield from _sidestep(boss)):
                continue
            yield
            continue

        def cost(table):
            spot = table.getPos()
            return math.dist(here[:2], spot[:2]) + 2 * max(0, 45 - math.dist(him[:2], spot[:2]))
        table = min(tables, key=cost)
        spot = table.getPos()
        yield from run_to((spot[0], spot[1]), 1.0, 9, lambda: table.avId or not _free())  # noqa: B023
        yield from battle._wait(lambda: table.avId, 0.8)  # noqa: B023
        if not table.avId:
            tried[table.index] = time.monotonic() + 6


# -- the whole fight -----------------------------------------------------------------------
ROUNDS = {("SellbotBoss", "BattleThree"): vp, ("SellbotBoss", "NearVictory"): vp,
          ("CashbotBoss", "BattleThree"): cfo,
          ("LawbotBoss", "BattleTwo"): cannons, ("LawbotBoss", "BattleThree"): evidence,
          ("LawbotBoss", "NearVictory"): evidence,
          ("BossbotBoss", "BattleTwo"): serving, ("BossbotBoss", "BattleFour"): pitchers}


def _routine(boss):
    return ROUNDS.get((type(boss).__name__.replace("Distributed", ""), state(boss)))


def play_round():
    """Plays the current action round until it ends."""
    boss = find()
    routine = boss and _routine(boss)
    if routine is None:
        raise GameError(f"no action round to play ({boss and state(boss)})")
    started = health(boss)
    yield from routine(boss)
    return {"health_before": started, **status()}


def _hurry(boss):
    """Skips what can be skipped: cutscenes, speeches, the elevator's countdown."""
    from toontown.toonbase import ToontownGlobals
    from .activities import _advance_dialogue
    if world.phase() == "elevator":
        messenger.send(ToontownGlobals.ElevatorHotkeyOn)  # noqa: F821
    if boss is None:
        return
    messenger.send("cutsceneSkip")  # noqa: F821
    for name in ("cagedToon", "resistanceToon", "witnessToon"):     # whoever gives the speech
        speaker = getattr(boss, name, None)
        if speaker is not None and (state(boss) or "").startswith(("Prepare", "Epilogue")):
            speaker.clickedNametag()
    _advance_dialogue()


def play():
    """Follows a boss fight: returns for every gag battle and when it is all over."""
    calm, hurried, seen = 0, 0.0, find() is not None
    while True:
        boss, now = find(), time.monotonic()
        seen = seen or boss is not None
        fight = world.my_battle()
        if fight is not None and world.fsm_state(fight.townBattle) == "Attack":
            return {"battle": True, **status()}
        if boss is not None and _routine(boss) and _free():
            yield from _routine(boss)(boss)
        elif now - hurried > 1.5:
            hurried = now
            _hurry(boss)
        calm = calm + 1 if boss is None and world.phase() == "walk" else 0
        if calm > 40:
            return {"over": True, "took_part": seen, **world.status()}
        yield
