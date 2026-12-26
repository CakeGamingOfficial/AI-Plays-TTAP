"""From the title screen to a toon standing in Toontown, connected to Archipelago."""
import time

from . import battle, move, ui, world
from .core import GameError


def _chooser():
    return getattr(world.client(), "avChoice", None)


def enter_game(slot=0, name=None):
    """Picks the toon in a slot, or makes a random new one if the slot is empty."""
    yield from battle._wait(lambda: world.phase() not in ("starting", "loading"), 60)
    if getattr(base, "localAvatar", None):  # noqa: F821
        return (yield from _back_to_world())
    ready = yield from battle._wait(
        lambda: world.phase() == "make_a_toon" or (_chooser() and getattr(_chooser(), "panelList", None)), 60)
    if not ready:
        raise GameError(f"no toon chooser on screen (phase: {world.phase()})")
    if world.phase() != "make_a_toon":
        yield from move.sleep(1.0)
        panels = _chooser().panelList
        if not 0 <= slot < len(panels):
            raise GameError(f"slot goes from 0 to {len(panels) - 1}")
        panel = panels[slot]
        button = getattr(panel, "chooseButton", panel)
        ui.press(button if button.guiId in {w.guiId for w in ui.widgets()} else panel)
        yield from battle._wait(lambda: world.phase() == "make_a_toon" or world.place(), 30)
    if world.phase() == "make_a_toon":
        yield from _make_toon(name)
    yield from battle._wait(lambda: world.place() is not None, 60)
    yield from move.settle()
    return world.status()


def _back_to_world():
    """The toon is already playing; finish a minigame or its shop if one is open."""
    end = time.monotonic() + 200
    while world.place() is None:
        if time.monotonic() > end:
            raise GameError(f"the toon did not come back to Toontown (phase: {world.phase()})")
        if world.phase() == "minigame_shop":
            leave = next((w for w in ui.widgets() if "exit back" in ui.describe(w)["text"].lower()), None)
            if leave:
                ui.press(leave)
        yield from move.sleep(1.5)
    yield from move.settle()
    return world.status()


def _make_toon(name):
    """Accepts the random look of every shop, then a random (or typed) name."""
    maker = world.client().avCreate
    end = time.monotonic() + 120
    while time.monotonic() < end and world.phase() == "make_a_toon":
        yield from move.sleep(1.0)
        if world.phase() != "make_a_toon":
            return
        shop = world.fsm_state(maker)
        if shop == "NameShop":
            yield from _name_toon(maker, name)
            continue
        button = getattr(maker, "guiNextButton", None)
        if shop == "GenderShop" and getattr(maker, "gs", None):
            gender = getattr(maker.gs, "boyButton", None)
            if gender and maker.toon is None:
                ui.press(gender)
                continue
        if button and not button.isHidden():
            ui.press(button)


def _name_toon(maker, name):
    texts = {ui.describe(w)["text"].lower(): w for w in ui.widgets()}
    for label in ("ok", "yes", "done"):
        hit = next((w for t, w in texts.items() if t == label), None)
        if hit:
            ui.press(hit)
            yield
            return
    done = getattr(maker, "guiDoneButton", None)
    if done and not done.isHidden():
        ui.press(done)
    yield


def connect_archipelago(slot, address, password=None):
    """Logs into the multiworld, exactly like typing the chat commands."""
    avatar = world.toon()
    before = world.recent_events()["last"]
    if not avatar.slotData:     # a refused attempt leaves a half-open connection behind
        base.talkAssistant.sendOpenTalk("~ap disconnect")  # noqa: F821
        yield from move.sleep(0.6)
    if password:
        base.talkAssistant.sendOpenTalk(f"~ap password {password}")  # noqa: F821
        yield from move.sleep(0.6)
    base.talkAssistant.sendOpenTalk(f"~ap slot {slot}")  # noqa: F821
    yield from move.sleep(0.6)
    base.talkAssistant.sendOpenTalk(f"~ap connect {address}")  # noqa: F821

    def refused():
        return any("Invalid slot" in line or "nvalid password" in line
                   for line in world.recent_events(before)["events"])
    yield from battle._wait(lambda: bool(avatar.slotData) or refused(), 30)
    if not avatar.slotData:
        if refused():
            raise GameError(f"the multiworld does not know the slot '{slot}' or refused the password; "
                            "write the slot name exactly as in the Archipelago room")
        said = world.recent_events()["events"][-5:]
        if any("new seed" in line for line in said):
            raise GameError("this toon belongs to another seed; use a different --toon slot "
                            "(or type ~ap reset in the game to wipe this toon's progress)")
        raise GameError(f"Archipelago did not answer: {said}")
    yield from move.sleep(2.0)
    return world.status()
