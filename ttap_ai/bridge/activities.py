"""Everything that is neither walking nor fighting: people, shops, ponds, elevators."""
import math
import time

from . import battle, move, ui, world
from .core import GameError


# -- talking -------------------------------------------------------------------
def _advance_dialogue():
    """Clicks through speech bubbles that wait for the player."""
    from toontown.toon.DistributedNPCToonBase import DistributedNPCToonBase
    clicked = False
    speakers = [t for t in list(world.client().doId2do.values())
                if isinstance(t, DistributedNPCToonBase)] + [world.toon()]
    for speaker in speakers:
        try:
            if speaker.nametag.hasButton():
                speaker.clickedNametag()
                clicked = True
        except Exception:
            continue
    return clicked


def _menu():
    """The conversation menu on screen, or None: (kind, details)."""
    for thing in list(world.client().doId2do.values()):
        choice = getattr(thing, "questChoiceGui", None)
        if choice and not choice.isEmpty() and choice.questChoicePosters:
            options = {str(n): ui.deep_text(poster)[:300]
                       for n, poster in enumerate(choice.questChoicePosters, 1)}
            return "task_choice", {"options": options, "note": "choose a number, or \"cancel\""}
        if getattr(thing, "trackChoiceGui", None):
            return "track_choice", ui.listing()
        if getattr(thing, "purchase", None):
            return "gag_shop", {}
        if getattr(thing, "fishGui", None):
            return "fish_sale", ui.listing()
        for name in ("petshopGui", "clothesGUI", "purchaseGui"):
            if getattr(thing, name, None):
                return name, ui.listing()
    return None


def converse(seconds=45):
    """Clicks through dialogue until it ends or a menu needs a decision."""
    end, last_click, calm = time.monotonic() + seconds, 0.0, 0
    before = world.recent_events()["last"]
    while time.monotonic() < end:
        menu = _menu()
        if menu:
            yield from move.sleep(0.3)
            menu = _menu() or menu
            return {"menu": menu[0], **menu[1], "said": world.recent_events(before)["events"]}
        if time.monotonic() - last_click > 0.6 and _advance_dialogue():
            last_click = time.monotonic()
        calm = calm + 1 if world.phase() in world.SETTLED else 0
        if calm > 15:
            break
        yield
    return {"menu": None, "said": world.recent_events(before)["events"], **world.status()}


_last_talk = {"npc": None}


def talk(ident):
    """Walks up to an NPC and starts the conversation."""
    thing, _ = world.locate(ident)
    _last_talk["npc"] = ident
    if not type(thing).__name__.startswith("DistributedNPC"):
        raise GameError(f"{ident} is not an NPC")
    start = world.recent_events()["last"]

    def said():
        return [e for e in world.recent_events(start)["events"] if e.startswith(thing.getName() + ": ")]

    def engaged():
        # With nothing to offer, an NPC says one line and lets go within a frame.
        return world.phase() not in world.SETTLED or _menu() is not None or bool(said())
    for _ in range(3):
        # Collisions only fire on entry, so step away first when already close.
        yield from _step_off(ident, 7.5)
        if engaged():
            return (yield from converse())
        arrived, reason = yield from move.walk(
            lambda: tuple(world.locate(ident)[1]), 1.0, True, ident, engaged, 60)
        if not engaged():
            yield from move.push(world.locate(ident)[1], 1.5, engaged)
        yield from battle._wait(engaged, 2.0)
        if engaged():
            reply = yield from converse()
            if said() and not reply.get("said"):
                reply["said"] = said()
            return reply
    return {"menu": None, "reason": f"no answer ({reason})", **world.status()}


def choose(option):
    """Picks a menu option by number, button id or text, then follows the conversation.

    Task menus close after 20 seconds, often before the AI has made up its mind, so a
    closed menu is reopened by asking the same NPC again; the offers stay the same.
    """
    option = str(option).strip()
    menu = _menu()
    if menu is None and _last_talk["npc"] is not None and world.phase() in world.SETTLED:
        yield from talk(_last_talk["npc"])
        menu = _menu()
    if menu is None:
        raise GameError("no menu is open; talk to an NPC first, or use the screen buttons")
    if menu[0] == "task_choice":
        gui = next(t.questChoiceGui for t in world.client().doId2do.values()
                   if getattr(t, "questChoiceGui", None))
        if option.lower() == "cancel":
            ui.press(gui.cancelButton)
        elif option in menu[1]["options"]:
            ui.press(gui.questChoicePosters[int(option) - 1].chooseButton)
        else:
            raise GameError(f"options are {menu[1]['options']} or cancel")
    else:
        ui.click(option)
    yield from move.sleep(0.6)
    return (yield from converse())


def restock(ident=None, powerful=False):
    """Buys gags (and laff) from a gag clerk with the shop's Restock button."""
    if not (_menu() and _menu()[0] == "gag_shop"):
        if ident is None:
            clerks = [e for e in world.entities(kinds=("npc",)) if e["role"] == "Clerk"]
            if not clerks:
                raise GameError("no gag clerk here; clerks are inside Gag Shops")
            ident = clerks[0]["id"]
        reply = yield from talk(ident)
        if reply["menu"] != "gag_shop":
            return reply
    shop = next(t.purchase for t in world.client().doId2do.values() if getattr(t, "purchase", None))
    before = world.toon().getMoney()
    yield from move.sleep(0.5)
    if powerful:
        from direct.gui import DirectGuiGlobals as DGG
        messenger.send(DGG.B3PRESS + shop.fastRestockButton.guiId, [ui._Mouse()])  # noqa: F821
    else:
        ui.press(shop.fastRestockButton)
    yield from move.sleep(1.0)
    ui.press(shop.backToPlayground)
    yield from move.sleep(1.0)
    yield from move.settle(20)
    spent = before - world.toon().getMoney()
    note = None if spent else "nothing bought: already full, or too few jellybeans for a full restock"
    return {"jellybeans_spent": spent, "note": note, **world.status()}


def _step_off(ident, reach=4.0):
    """The game reacts to walking *into* something, so back away if already there."""
    goal, here = world.locate(ident)[1], world.toon().getPos(render)  # noqa: F821
    if math.hypot(goal[0] - here[0], goal[1] - here[1]) < reach:
        yield from move.press_keys(["reverse"], 0.9)


# -- interacting with anything -----------------------------------------------------
def interact(ident):
    """Does the obvious thing with an entity."""
    thing, _ = world.locate(ident)
    kind = "tunnel" if thing is None else (world.classify(thing) or ("thing",))[0]
    if kind in ("door", "tunnel"):
        ok, reason = yield from move.enter(ident)
        return {"entered": ok, "reason": reason, **world.status()}
    if kind == "npc":
        return (yield from talk(ident))
    if kind == "cog":
        return (yield from battle.start(ident))
    if kind == "fishing_spot":
        return (yield from sit_down(ident))
    before = world.phase(), world.place()
    marker = world.recent_events()["last"]

    def target():
        try:
            return tuple(world.locate(ident)[1])
        except GameError:
            return None

    def changed():
        return target() is None or (world.phase(), world.place()) != before
    yield from _step_off(ident)
    if changed():
        return {"reason": "used it", "changed": True, **world.status()}
    arrived, reason = yield from move.walk(target, 0.5, kind != "battle", ident, changed, 90)
    if not changed():
        goal = target()
        yield from move.push(goal, 1.5, changed)
        yield from move.sleep(1.0)
    if changed() and kind == "treasure":
        reason = "picked up"
    elif kind in ("elevator", "trolley", "battle") and changed():
        yield from battle._wait(lambda: world.phase() not in ("loading", "stopped"), 5)
        reason = f"now: {world.phase()}"
    return {"reason": reason, "changed": changed(), "events": world.recent_events(marker)["events"],
            **world.status()}


def ride(seconds=90):
    """Waits through elevators, minigame intros and cutscenes until there is a choice."""
    end = time.monotonic() + seconds
    calm = 0
    while time.monotonic() < end:
        now = world.phase()
        fight = world.my_battle()
        if fight is not None and world.fsm_state(fight.townBattle) == "Attack":
            break
        calm = calm + 1 if now in ("walk", "choose_toon", "make_a_toon", "minigame", "minigame_shop",
                                     "purchase") else 0
        if calm > 20:
            break
        yield
    return world.status()


# -- fishing -------------------------------------------------------------------------
def _my_spot():
    from toontown.safezone.DistributedFishingSpot import DistributedFishingSpot
    for thing in world.client().doId2do.values():
        if isinstance(thing, DistributedFishingSpot) and thing.localToonFishing:
            return thing
    return None


def sit_down(ident):
    spot, _ = world.locate(ident)
    if spot.avId:
        raise GameError("somebody is already fishing there")
    for _ in range(2):
        yield from _step_off(ident)
        yield from move.walk(lambda: tuple(world.locate(ident)[1]), 0.5, True, ident,
                             lambda: world.phase() not in world.SETTLED, 90)
        yield from battle._wait(lambda: _my_spot() is not None, 4)
        if _my_spot() is not None or world.phase() not in world.SETTLED:
            break
    if _my_spot() is None:
        return {"fishing": False, "events": world.recent_events()["events"][-3:], **world.status()}
    yield from move.sleep(2.0)
    return {"fishing": True, **world.status()}


def reach(power, water, vzero=25.0, angle_max=30.0):
    """(distance, flight time) of a cast, from the game's bobber physics."""
    speed, angle = power * vzero, math.radians(power * angle_max)
    up, drop = speed * math.sin(angle), 8.5 - water
    flight = (up + math.sqrt(up * up + 2 * 32.2 * drop)) / 32.2
    return 3.0 + speed * math.cos(angle) * flight, flight


def aim(spot):
    """Power and heading for the fish shadow that is easiest to hit, or None."""
    pivot = spot.angleNP
    parent = pivot.getParent()
    best = None
    for shadow in list(spot.pond.targets.values() if isinstance(spot.pond.targets, dict)
                       else spot.pond.targets):
        where = shadow.getPos(parent)
        distance = math.hypot(where[0], where[1])
        heading = math.degrees(math.atan2(-where[0], where[1]))
        if abs(heading) > 45:
            continue
        power = min((p / 50 for p in range(5, 51)),
                    key=lambda p: abs(reach(p, spot.waterLevel)[0] - distance))
        miss = abs(reach(power, spot.waterLevel)[0] - distance)
        if best is None or miss < best[0]:
            best = miss, power, heading
    return best


def fish(casts=10, sell=True):
    """Casts repeatedly. Sit on a fishing spot first (interact with one)."""
    spot = _my_spot()
    if spot is None:
        raise GameError("not on a fishing spot; interact with a fishing_spot first")
    avatar, caught = world.toon(), []
    full = False
    for _ in range(max(1, min(40, int(casts)))):
        ok = yield from battle._wait(
            lambda: world.fsm_state(spot) in ("waiting", "reward", "sellFish", "fishing"), 20)
        if not ok or _my_spot() is None:
            break
        if avatar.isFishTankFull():
            full = True
            break
        if avatar.getMoney() < 1:
            caught.append("out of jellybeans")
            break
        shot = None
        end = time.monotonic() + 8
        while time.monotonic() < end:
            shot = aim(spot)
            if shot and shot[0] < 1.0:
                break
            yield
        if shot is None:
            shot = 0, 0.6, 0.0
        marker = world.recent_events()["last"]
        # Equivalent to dragging the cast button: aim, then let go.
        spot.fsm.request("localAdjusting")
        yield
        if world.fsm_state(spot) != "localAdjusting":
            break
        taskMgr.remove(spot.taskName("adjustCastTask"))  # noqa: F821
        spot.power = shot[1]
        spot.angleNP.setH(max(-45, min(45, shot[2])))
        spot.fsm.request("localCasting")
        # A miss leaves the bobber floating until the next cast: give passers-by a moment.
        bite = yield from battle._wait(
            lambda: world.fsm_state(spot) in ("waitForAI", "reward", "waiting", "leaving"), 9)
        if not bite:
            caught.append("no bite")
            continue
        yield from battle._wait(lambda: world.fsm_state(spot) in ("reward", "waiting", "leaving"), 10)
        yield from move.sleep(0.7)
        panel = getattr(spot, "fishPanel", None)
        label = ""
        if panel and not panel.isEmpty() and not panel.isHidden():
            label = ui._text(panel)
        item = getattr(spot, "itemLabel", None)
        if not label and item and not item.getTop().isEmpty() and item.getTop() == aspect2d:  # noqa: F821
            label = item["text"]
        caught.append(world.clean(label) or "; ".join(world.recent_events(marker)["events"]) or "?")
    return {"caught": caught, "bucket": [len(avatar.getFishTank()), avatar.getMaxFishTank()],
            "bucket_full": full, "note": "sell fish at the pet shop, or via the on-screen buttons"
            if full else None, **world.status()}


def stop_fishing():
    spot = _my_spot()
    if spot is None:
        raise GameError("not fishing")
    ui.press(spot.exitButton)
    yield from battle._wait(lambda: _my_spot() is None and world.phase() == "walk", 15)
    return world.status()


# -- chat ------------------------------------------------------------------------------
def say(text):
    """Chat. Archipelago commands start with '!' (e.g. !hint Silly Street)."""
    text = str(text).strip()
    if not text:
        raise GameError("nothing to say")
    if text.startswith("~"):
        # '~' is the magic word prefix. Only the Archipelago login commands are fair play.
        if not text.lower().startswith("~ap "):
            raise GameError("magic words are cheats and stay off limits")
    base.talkAssistant.sendOpenTalk(text[:200])  # noqa: F821
    return {"said": text}


