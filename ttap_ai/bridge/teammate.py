"""Playing together: where another player is, getting to them, joining their battle."""
import math

from . import battle, move, world
from .core import GameError


def _find(name):
    """(toon id, name, the toon object when it is in sight)."""
    wanted, me = str(name).strip().lower(), world.toon().doId
    people = {t.avId: t.name for t in world.client().getOnlineToons() if t.avId != me}
    near = {}
    for do_id, thing in list(world.client().doId2do.items()):
        if do_id != me and type(thing).__name__ == "DistributedToon":
            near[do_id] = thing
            people[do_id] = thing.getName()
    hits = [i for i, n in people.items() if n.lower() == wanted] or \
           [i for i, n in people.items() if wanted and wanted in n.lower()]
    if len(hits) != 1:
        problem = "is not online" if not hits else "fits several players"
        raise GameError(f"{name!r} {problem}; online: {sorted(people.values())}")
    return hits[0], people[hits[0]], near.get(hits[0])


def _battle_of(toon_id):
    from toontown.battle.DistributedBattleBase import DistributedBattleBase
    for thing in list(world.client().doId2do.values()):
        if isinstance(thing, DistributedBattleBase) and any(t.doId == toon_id for t in thing.toons):
            return thing
    return None


def status(name):
    toon_id, name, near = _find(name)
    out = {"name": name, "here": near is not None}
    if near is not None:
        here, there = world.toon().getPos(render), near.getPos(render)  # noqa: F821
        fight = _battle_of(toon_id)
        out.update(distance=round(math.hypot(there[0] - here[0], there[1] - here[1])),
                   laff=[near.hp, near.maxHp], in_battle=fight is not None,
                   same_battle=fight is not None and fight is world.my_battle())
    return out


def join(name):
    """Goes to a player, in this area or another one, and joins their battle if there is one."""
    toon_id, name, near = _find(name)
    if world.phase() not in world.SETTLED:
        raise GameError(f"cannot go to {name} now (phase: {world.phase()})")
    if near is None:
        yield from _teleport_to(toon_id, name)
        yield from battle._wait(lambda: _find(name)[2] is not None, 6)
        near = _find(name)[2]
        if near is None:
            return {"reason": f"arrived, but {name} has moved on", **world.status()}
    if world.phase() in world.SETTLED:
        fight = _battle_of(toon_id)
        if fight is not None:
            yield from move.walk(lambda: tuple(fight.getPos(render)), 0.5, True, fight.doId,  # noqa: F821
                                 lambda: world.phase() not in world.SETTLED, 60)
            yield from battle._wait(lambda: world.my_battle() is not None, 8)
            if world.my_battle() is not None:
                return {"teammate": status(name), **(yield from battle._finish())}
            return {"reason": "the battle is full or just ended", "teammate": status(name), **world.status()}
        yield from move.walk(lambda: tuple(near.getPos(render)), 7.0, True, toon_id,  # noqa: F821
                             lambda: world.phase() not in world.SETTLED or _battle_of(toon_id), 60)
    return {"teammate": status(name), **world.status()}


def _teleport_to(toon_id, name):
    """The same panel a person gets from the friends list."""
    from toontown.toon import ToonTeleportPanel as panels
    before = world.place()
    panels.showTeleportPanel(toon_id, name, f"disable-{toon_id}")
    try:
        done = ("teleport", "notAvailable", "ignored", "otherShard", "unknownHood", "unavailableHood",
                "noHqAccess", "notOnline", "wentAway", "self", "enemyTeam")
        state = lambda: world.fsm_state(panels.globalTeleport or object())  # noqa: E731
        yield from battle._wait(lambda: panels.globalTeleport is None
                                or state() in done, 12)
        if panels.globalTeleport is not None and state() != "teleport":
            raise GameError(f"cannot teleport to {name}: {state()}. Ask them where they are, or travel there")
    finally:
        if panels.globalTeleport is not None:
            panels.hideTeleportPanel()
    yield from battle._wait(lambda: world.place() is not before or world.phase() not in world.SETTLED, 6)
    yield from move.sleep(1.0)
    yield from move.settle()
