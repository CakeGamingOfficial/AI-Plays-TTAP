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


DOOR_SPOTS = [(0, y) for y in (12.5, 14, 17, 20, 23, 26, 30, 35)] + [
    (side * x, y) for side in (1, -1) for x, y in ((5, 13), (6, 14), (8, 16), (10, 14), (10, 20))]
CHEST_SPOTS = [(side * x, y) for side in (1, -1)
               for x, y in ((14, -6), (14, -11), (14, -16), (20, -8), (20, -14), (26, -10), (8, -14), (9, -18))] + [(0, -26)]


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
    bad, thrown, dizzy = [], 0, False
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
            dizzy, bad, thrown = _dizzy(boss), [], 0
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
            thrown = 0
            yield
            continue
        centre = render.getRelativePoint(node, (0, 0, 3))  # noqa: F821

        def shot():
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
            spots = [s for s in spots if all(math.dist(s, b) > 5 for b in bad)]
            spot = yield from _best_spot(boss, node, spots, code, centre)
            if spot:
                yield from _circle(boss, node, spot, lambda: not busy() or (not bad and (shot() or (0, 0, 0))[2] >= 4))  # noqa: B023
        yield


def _dizzy(boss):
    return boss.attackCode in (12, 0) or state(boss) == "NearVictory"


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
    return (crane.armMinH - 4 <= angle <= crane.armMaxH + 4
            and crane.craneMinY - slack <= slide <= crane.craneMaxY + slack)


def _my_crane(boss):
    return next((c for c in boss.cranes.values() if c.avId == world.toon().doId), None)


def _landing(boss, crane, thing):
    """(impact, miss) if the held thing were let go now."""
    head = render.getRelativePoint(boss.neck, (2, 0, 0))  # noqa: F821
    velocity = render.getRelativeVector(  # noqa: F821
        crane.bottomLink, crane.bottomLink.node().getPhysicsObject().getVelocity()) * 1.5
    start = thing.getPos(render)  # noqa: F821
    speed, miss = velocity.length(), 1e9
    for n in range(1, 40):
        t = n * 0.04
        point = (start[0] + velocity[0] * t, start[1] + velocity[1] * t,
                 start[2] + 4 + velocity[2] * t - 16 * t * t)
        if point[2] < 4:
            break
        miss = min(miss, math.dist(point, head))
    return min(1.0, speed ** 1.75 / 466.475), miss


# -- the whole fight -----------------------------------------------------------------------
ROUNDS = {("SellbotBoss", "BattleThree"): vp, ("SellbotBoss", "NearVictory"): vp}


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
    caged = getattr(boss, "cagedToon", None)
    if caged is not None and state(boss) in ("PrepareBattleThree", "Epilogue"):
        caged.clickedNametag()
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
