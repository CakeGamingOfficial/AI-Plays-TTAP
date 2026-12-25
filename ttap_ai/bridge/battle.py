"""Battle menus, driven through their own buttons."""
import time

from . import move, tactics, ui, world
from .core import GameError

TRACK_ALIASES = {"heal": 0, "toon-up": 0, "toon_up": 0}


def _need_menu():
    battle = world.my_battle()
    if battle is None:
        raise GameError(f"not in a battle (phase: {world.phase()})")
    return battle, battle.townBattle


def _wait(condition, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        yield
    return False


def _track_index(track):
    if isinstance(track, int):
        return track
    name = str(track).lower()
    if name in TRACK_ALIASES:
        return TRACK_ALIASES[name]
    if name not in world.TRACKS:
        raise GameError(f"unknown gag track {track!r}; use one of {world.TRACKS}")
    return world.TRACKS.index(name)


def _pick(panel, members, target, what):
    if target is None:
        raise GameError(f"choose a target {what}: "
                        f"{[{'id': m.doId, 'index': i} for i, m in enumerate(members)]}")
    index = next((i for i, m in enumerate(members) if m.doId == target),
                 target if isinstance(target, int) and 0 <= target < len(members) else None)
    if index is None:
        raise GameError(f"{target} is not in this battle")
    button = panel.avatarButtons[index]
    if button.isHidden():
        return False
    ui.press(button)
    return True


def _back_to_menu(town):
    """Leaves sub-menus so that a new choice starts from the gag panel."""
    state = world.fsm_state(town)
    panels = {"ChooseCog": town.chooseCogPanelDoneEvent, "ChooseToon": town.chooseToonPanelDoneEvent,
              "Fire": town.fireCogPanelDoneEvent}
    if state in panels:
        messenger.send(panels[state], [{"mode": "Back"}])  # noqa: F821
        yield


def act(action="attack", track=None, level=None, target=None, wait=True):
    """One turn: attack, pass, run or fire. Then waits for the next decision."""
    if _reflex["used"] and wait:
        late, _reflex["used"] = _reflex["used"], None
        outcome = yield from _finish()
        return {"chosen": None, "note": f"time ran out before this arrived, so '{late}' was played "
                                        "instead; choose again for the situation below", **outcome}
    battle, town = _need_menu()
    ready = yield from _wait(lambda: world.my_battle() is not battle or world.fsm_state(town)
                             in ("Attack", "ChooseCog", "ChooseToon", "Fire", "Run"), 60)
    if not ready or world.my_battle() is not battle:
        return (yield from _finish())
    yield from _back_to_menu(town)
    if world.fsm_state(town) != "Attack":
        raise GameError(f"the battle menu is on {world.fsm_state(town)}; use the screen buttons")
    inventory = world.toon().inventory
    chosen = None
    if action == "attack":
        track_index, level_index = _track_index(track), int(level) - 1
        if not 0 <= level_index < 7:
            raise GameError("level goes from 1 to 7")
        button = inventory.buttons[track_index][level_index]
        gag = world.gag_name(track_index, level_index)
        if inventory.numItem(track_index, level_index) < 1:
            raise GameError(f"no {gag} left")
        if not inventory.itemIsUsable(track_index, level_index):
            raise GameError(f"{gag} is not trained yet")
        if str(button["state"]) != "normal":
            raise GameError(f"{gag} cannot be used this turn")
        # A single cog needs no target; check first so the choice is atomic.
        ui.press(button)
        yield
        state = world.fsm_state(town)
        if state == "Attack":
            raise GameError(f"the game refused {gag} this turn")
        if state in ("ChooseCog", "ChooseToon"):
            cogs = state == "ChooseCog"
            members = battle.activeSuits if cogs else battle.activeToons
            panel = town.chooseCogPanel if cogs else town.chooseToonPanel
            try:
                picked = _pick(panel, members, target, "cog" if cogs else "toon")
            except GameError:
                yield from _back_to_menu(town)
                raise
            if not picked:
                yield from _back_to_menu(town)
                raise GameError(f"{gag} cannot target that one (lured, trapped or immune)")
        chosen = gag
    elif action == "pass":
        ui.press(inventory.passButton)
    elif action == "run":
        ui.press(inventory.runButton)
        yield
        ok = [w for w in ui.widgets() if town.runPanel in _ancestors(w)
              and ui.describe(w)["text"].lower() in ("ok", "yes")]
        if world.fsm_state(town) == "Run":
            if not ok:
                raise GameError("the run confirmation did not appear")
            ui.press(ok[0])
    elif action == "fire":
        if not world.toon().getPinkSlips():
            raise GameError("no pink slips")
        ui.press(inventory.fireButton)
        yield
        if world.fsm_state(town) != "Fire" or not _pick(town.FireCogPanel, battle.activeSuits,
                                                        target, "cog"):
            yield from _back_to_menu(town)
            raise GameError("that cog cannot be fired")
    else:
        raise GameError("action is attack, pass, run or fire; for SOS cards click the SOS button")
    if not wait:
        return {"chosen": chosen or action}
    yield from move.sleep(1.0)
    outcome = yield from _finish()
    return {"chosen": chosen or action, **outcome}


def _ancestors(widget):
    out, np = [], widget
    while np.hasParent():
        np = np.getParent()
        out.append(np)
    return out


def _finish(seconds=150):
    """Waits until the toon must choose again or the battle is over."""
    end = time.monotonic() + seconds
    calm = 0
    while time.monotonic() < end:
        battle = world.my_battle()
        if battle is None:
            calm = calm + 1 if world.phase() in ("walk",) else 0
            if calm > 10 or world.phase() in ("stopped", "elevator"):
                return {"battle_over": True, **world.status()}
        else:
            calm = 0
            if world.fsm_state(battle.townBattle) == "Attack":
                return {"battle_over": False, **world.status()}
            _skip_reward(battle)
        yield
    return {"battle_over": world.my_battle() is None, "reason": "still waiting", **world.status()}


def _skip_reward(battle):
    if world.fsm_state(battle) != "Reward":
        return
    for widget in ui.widgets():
        if ui.describe(widget)["text"].lower() == "skip":
            ui.press(widget)
            return


def auto(min_laff=0, rounds=30):
    """Fights on with the built-in tactics; stops early when laff drops too low."""
    _reflex["used"] = None
    _need_menu()
    played = []
    outcome = yield from _finish()
    for _ in range(int(rounds)):
        if outcome["battle_over"] or "battle" not in outcome:
            break
        if world.toon().hp <= min_laff:
            return {"note": f"laff is down to {world.toon().hp}", "played": played, **outcome}
        choice = tactics.choose(outcome["battle"], world.gags(), world.toon().hp)
        try:
            outcome = yield from act(**choice)
            played.append(outcome.pop("chosen"))
        except GameError as error:
            played.append(f"pass ({error})")
            outcome = yield from act("pass")
            outcome.pop("chosen")
    return {"played": played, **outcome}


_reflex = {"on": False, "used": None, "running": None}


def reflex(on=True):
    """Lets the bridge play a sensible move when nobody has chosen in time."""
    _reflex.update(on=bool(on), used=None)
    return _reflex["on"]


def reflex_frame(busy):
    """Called every frame; `busy` when another action is in control."""
    if _reflex["running"] is not None:
        try:
            next(_reflex["running"])
        except StopIteration:
            _reflex["running"] = None
        except GameError:
            _reflex["running"] = None
        return
    if not _reflex["on"] or busy or getattr(base, "localAvatar", None) is None:  # noqa: F821
        return
    if world.phase() != "battle":
        return
    battle = world.my_battle()
    timer = getattr(battle, "timer", None)
    if (world.fsm_state(battle.townBattle) not in ("Attack", "ChooseCog", "ChooseToon", "Fire")
            or timer is None or timer.getT() > 4.0):
        return
    choice = tactics.choose(world.battle_view(), world.gags(), world.toon().hp)
    _reflex["used"] = " ".join(str(v) for v in choice.values() if v is not None)
    world.log_event(f"[reflex] time was nearly up: played {_reflex['used']}")
    _reflex["running"] = act(**choice, wait=False)


def wait_turn():
    return (yield from _finish())


def start(ident):
    """Chases a cog and touches it to start the battle."""
    thing, _ = world.locate(ident)
    if not world._is_cog(thing):
        raise GameError(f"{ident} is not a cog")

    def target():
        try:
            return world.locate(ident)[1]
        except GameError:
            return None
    _reflex["used"] = None
    arrived, reason = yield from move.walk(
        target, 0.3, False, ident, lambda: world.phase() not in world.SETTLED, 60)
    if world.my_battle() is None and world.phase() not in ("WaitForBattle", "battle"):
        return {"battle": False, "reason": reason, **world.status()}
    yield from _wait(lambda: world.my_battle() is not None or world.phase() == "walk", 15)
    if world.my_battle() is None:
        return {"battle": False, "reason": "the cog refused the battle", **world.status()}
    return (yield from _finish())
