"""Hooks the bridge into a game client that is about to start."""
import base64
import os
import sys
import tempfile
import traceback


def _screenshot(width=960):
    """The current frame as a base64 JPEG."""
    from panda3d.core import Filename, PNMImage
    from .core import GameError
    image = PNMImage()
    if not base.win.getScreenshot(image):  # noqa: F821
        raise GameError("the window has no picture yet")
    if image.getXSize() > width:
        small = PNMImage(width, max(1, image.getYSize() * width // image.getXSize()))
        small.boxFilterFrom(1.0, image)
        image = small
    handle, path = tempfile.mkstemp(suffix=".jpg")
    os.close(handle)
    try:
        if not image.write(Filename.fromOsSpecific(path)):
            raise GameError("could not encode the screenshot")
        with open(path, "rb") as file:
            return {"media_type": "image/jpeg", "data": base64.b64encode(file.read()).decode()}
    finally:
        os.unlink(path)


def _record(owner, name, describe):
    """Copies what a method is told into the event log; behaviour is unchanged."""
    original = getattr(owner, name)

    def wrapper(self, *args, **kwargs):
        try:
            describe(self, *args, **kwargs)
        except Exception:
            traceback.print_exc()
        return original(self, *args, **kwargs)
    setattr(owner, name, wrapper)


def _install_recorders():
    from otp.avatar.Avatar import Avatar
    from toontown.toon.DistributedToon import DistributedToon
    from toontown.toon.LocalToon import LocalToon
    from toontown.toon.ElevatorNotifier import ElevatorNotifier
    from . import world

    def speech(self, text, *_, **__):
        if text and self is not getattr(base, "localAvatar", None):  # noqa: F821
            world.log_event(f"{self.getName()}: {text}")

    def pages(self, addressee, paragraph, message, *_, **__):
        world.log_event(f"{self.getName()}: {message}")

    def item(self, reward_id, player, is_local):
        from toontown.archipelago.definitions.rewards import get_ap_reward_from_id
        reward = get_ap_reward_from_id(reward_id)
        text = reward.formatted_header() if hasattr(reward, "formatted_header") else type(reward).__name__
        world.log_event(f"[item from {'myself' if is_local else player}] {text}")

    _record(Avatar, "setChatAbsolute", speech)
    _record(DistributedToon, "displayTalk", speech)
    _record(Avatar, "setPageChat", pages)
    _record(LocalToon, "showReward", item)
    _record(LocalToon, "sendArchipelagoMessages",
            lambda self, messages: [world.log_event(f"[archipelago] {m}") for m in messages])
    _record(LocalToon, "displayTalkWhisper",
            lambda self, sender, name, text, *_, **__: world.log_event(f"[whisper] {name}: {text}"))
    _record(LocalToon, "displayWhisper",
            lambda self, sender, text, *_, **__: world.log_event(f"[whisper] {text}"))
    _record(ElevatorNotifier, "showMe",
            lambda self, text, *_, **__: world.log_event(f"[notice] {text}"))


def install(port):
    """Call before the game's launcher is imported. Returns once the hook is set."""
    from direct.task.TaskManagerGlobal import taskMgr
    state = {"bridge": None, "recorders": False}

    def frame(task):
        import builtins
        if not hasattr(builtins, "base") or getattr(builtins.base, "cr", None) is None:
            return task.cont
        if state["bridge"] is None:
            state["bridge"] = _build(port)
            print(f"[ttap-ai] bridge listening on 127.0.0.1:{state['bridge'].port}", file=sys.stderr,
                  flush=True)
        if not state["recorders"] and "toontown.toon.LocalToon" in sys.modules:
            state["recorders"] = True
            try:
                _install_recorders()
            except Exception:
                traceback.print_exc()
        state["bridge"].frame()
        return task.cont

    taskMgr.add(frame, "ttap-ai-bridge", sort=-5)


def _build(port):
    from . import activities, battle, boss, login, move, planning, teammate, ui, world
    from .core import Bridge
    bridge = Bridge(port, {
        "ping": lambda: "pong",
        "status": world.status,
        "entities": world.entities,
        "events": world.recent_events,
        "tasks": world.tasks,
        "gags": world.gags,
        "progress": world.progress,
        "access": world.settings,
        "screenshot": _screenshot,
        "ui": ui.listing,
        "click": ui.click,
        "type": ui.type_text,
        "goto": move.goto,
        "teleport": move.teleport,
        "travel": move.travel,
        "keys": move.press_keys,
        "interact": activities.interact,
        "talk": activities.talk,
        "choose": activities.choose,
        "converse": activities.converse,
        "restock": activities.restock,
        "fish": activities.fish,
        "stop_fishing": activities.stop_fishing,
        "say": activities.say,
        "wait_ready": activities.ride,
        "battle": battle.act,
        "battle_auto": battle.auto,
        "battle_wait": battle.wait_turn,
        "reflex": battle.reflex,
        "teammate_status": teammate.status,
        "teammate_join": teammate.join,
        "fight": battle.start,
        "enter_game": login.enter_game,
        "connect_archipelago": login.connect_archipelago,
        "boss_status": boss.status,
        "boss_round": boss.play_round,
        "boss_play": boss.play,
        "facts": planning.facts,
    }, on_frame=[lambda: battle.reflex_frame(bridge.current is not None), boss.dodge_frame])
    return bridge
