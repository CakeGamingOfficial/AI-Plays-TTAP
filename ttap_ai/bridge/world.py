"""Read-only view of the game: where the toon is, what is around, how the run is going."""
import re
import time
from collections import deque

from . import routes
from .core import GameError

TRACKS = ["toonup", "trap", "lure", "sound", "throw", "squirt", "drop"]
SETTLED = ("walk", "swimming", "finalBattle")

events = deque(maxlen=400)   # (number, text): chat, item messages, dialogue
_event_count = 0


def log_event(text):
    global _event_count
    text = clean(text)
    if not text or (events and events[-1][1] == text):
        return
    _event_count += 1
    events.append((_event_count, text))


def clean(text):
    """Strips panda text property codes (\\1name\\1 ... \\2) and page breaks."""
    text = re.sub("\x01[^\x01]*\x01", "", str(text)).replace("\x02", "").replace("\x03", "")
    text = text.replace("\x07", " / ")
    return " ".join(text.split())


def recent_events(since=0):
    return {"last": _event_count, "events": [t for n, t in events if n > since]}


# -- where are we -----------------------------------------------------------
def client():
    cr = getattr(base, "cr", None)  # noqa: F821
    if cr is None:
        raise GameError("the game is still starting")
    return cr


def place():
    play_game = getattr(getattr(base, "cr", None), "playGame", None)  # noqa: F821
    return play_game.getPlace() if play_game else None


def toon():
    avatar = getattr(base, "localAvatar", None)  # noqa: F821
    if avatar is None:
        raise GameError("no toon is in the game yet")
    return avatar


def fsm_state(thing, name="fsm"):
    fsm = getattr(thing, name, None)
    state = fsm.getCurrentState() if hasattr(fsm, "getCurrentState") else None
    return state.getName() if state else None


_CALM = ("walk", "swimming", "stopped", "stickerBook", "quest", "purchase", "fishing", "elevator")


def phase():
    """One word for what kind of screen the player is looking at."""
    cr = getattr(base, "cr", None)  # noqa: F821
    if cr is None:
        return "starting"
    if getattr(base, "localAvatar", None) is None or place() is None:  # noqa: F821
        login = fsm_state(cr, "loginFSM") or "starting"
        names = {"waitForAvatarList": "loading", "chooseAvatar": "choose_toon",
                 "createAvatar": "make_a_toon"}
        minigame = cr.doFind("inigame") if hasattr(cr, "doFind") else None
        if minigame is not None and getattr(base, "localAvatar", None):  # noqa: F821
            return "minigame"
        hood = getattr(getattr(cr, "playGame", None), "hood", None)
        if hood is not None and fsm_state(hood) == "purchase":
            return "minigame_shop"
        return names.get(login, "loading" if login in ("playingGame", "waitForSetAvatarResponse")
                         else login)
    state = fsm_state(place()) or "loading"
    if state not in _CALM and my_battle() is not None:
        return "battle"
    return state


def branch():
    zone = place().getZoneId() if place() else None
    return routes.branch_of(zone) if zone and zone < 20000 else None


def zone_name(zone):
    if zone is None:
        return None
    if zone >= 20000:
        return "private area (estate, facility or cog building)"
    name = routes.PLACES.get(routes.branch_of(zone), f"zone {zone}")
    if routes.is_interior(zone):
        from toontown.toonbase import TTLocalizer
        title = TTLocalizer.zone2TitleDict.get(zone)
        return f"{title[0] if title and title[0] else 'a building'}, {name}"
    return name


# -- battle -----------------------------------------------------------------
def my_battle():
    from toontown.battle.DistributedBattleBase import DistributedBattleBase
    for thing in list(client().doId2do.values()):
        if isinstance(thing, DistributedBattleBase) and thing.hasLocalToon():
            return thing
    return None


def boss():
    """The boss of the fight the toon is in, or None."""
    from toontown.suit.DistributedBossCog import DistributedBossCog
    for thing in list(client().doId2do.values()):
        if isinstance(thing, DistributedBossCog):
            return thing
    return None


def describe_cog(suit, battle=None):
    info = {"id": suit.doId, "name": clean(suit.getName()).replace("\n", " ")}
    try:
        info.update(level=suit.getActualLevel(), hp=suit.getHP(), max_hp=suit.getMaxHP())
        if suit.getSkeleRevives():
            info["revives"] = suit.getSkeleRevives()
        if suit.getImmuneStatus():
            info["immune"] = True
    except Exception:
        pass
    if battle is not None:
        info["lured"] = suit in battle.luredSuits
        info["trapped"] = getattr(suit, "battleTrap", -1) not in (-1, None)
    return info


def gag_name(track, level):
    from toontown.toonbase import TTLocalizer
    return TTLocalizer.BattleGlobalAvPropStrings[track][level]


def gags():
    """Every gag the toon may use, with stock and effect."""
    from toontown.battle.BattleBase import attackAffectsGroup
    from toontown.toonbase import ToontownBattleGlobals as Globals
    avatar = toon()
    out = []
    access = avatar.getTrackAccess()
    for track in range(7):
        if not access[track]:
            continue
        for level in range(7):
            count = avatar.inventory.numItem(track, level)
            if level >= access[track] or not avatar.inventory.itemIsUsable(track, level):
                if not count:
                    continue
            out.append({
                "gag": gag_name(track, level), "track": TRACKS[track], "level": level + 1,
                "have": count, "max": avatar.inventory.getMax(track, level),
                "power": Globals.getAvPropDamage(track, level, avatar.experience),
                "accuracy": Globals.AvPropAccuracy[track][level],
                "hits_all": bool(attackAffectsGroup(track, level))})
    return out


def battle_view():
    battle = my_battle()
    if battle is None:
        return None
    town = getattr(battle, "townBattle", None)
    state = fsm_state(town) if town else None
    timer = getattr(battle, "timer", None)
    return {
        "choosing": state in ("Attack", "ChooseCog", "ChooseToon", "Fire", "SOS", "Run"),
        "menu": state, "battle_state": fsm_state(battle),
        "seconds_left": round(timer.getT()) if timer and state != "Off" else None,
        "cogs": [describe_cog(s, battle) for s in battle.activeSuits],
        "joining_cogs": len([s for s in battle.suits if s not in battle.activeSuits]),
        "toons": [{"id": t.doId, "name": t.getName(), "laff": t.hp, "max_laff": t.maxHp,
                   "me": t.doId == toon().doId} for t in battle.activeToons]}


# -- things in the world -----------------------------------------------------
def _door_spot(door):
    np = door.getDoorNodePath()
    return None if np.isEmpty() else render.getRelativePoint(np, (door.doorX, 0, 0))  # noqa: F821


def _position(thing):
    if hasattr(thing, "getDoorNodePath"):
        return _door_spot(thing)
    if hasattr(thing, "getElevatorModel"):
        model = thing.getElevatorModel()
        return None if not model or model.isEmpty() else render.getRelativePoint(model, (0, 5, 0))  # noqa: F821
    for name in ("nodePath", "trolleyCar", "treasure"):
        np = getattr(thing, name, None)
        if hasattr(np, "isEmpty") and not np.isEmpty() and np.getTop() == render:  # noqa: F821
            return np.getPos(render)  # noqa: F821
    prop = getattr(thing, "propId", None)
    if prop is not None and "KnockKnock" in type(thing).__name__:
        np = render.find(f"**/KnockKnockDoorSphere_{prop};+s")  # noqa: F821
        return None if np.isEmpty() else np.getBounds().getCenter() if np.getParent().isEmpty() \
            else render.getRelativePoint(np.getParent(), np.getBounds().getCenter())  # noqa: F821
    if hasattr(thing, "isEmpty") and hasattr(thing, "getPos"):
        if not thing.isEmpty() and thing.getTop() == render:  # noqa: F821
            return thing.getPos(render)  # noqa: F821
    return None


HIDDEN_CLASSES = ("FishingTarget", "Butterfly", "Pond", "Manager", "Mgr", "PartyGate", "Target",
                  "AnimatedProp", "Smart", "District", "TimeManager")


def classify(thing):
    """(kind, label, extra) of a distributed object, or None if a player cannot use it."""
    name = type(thing).__name__.replace("Distributed", "", 1)
    if thing is toon() or any(part in name for part in HIDDEN_CLASSES):
        return None
    if name.startswith("NPC"):
        role = re.sub(r"^NPC|InToonHall$", "", name)
        return "npc", clean(thing.getName()), {"role": role}
    if name == "Toon":
        return "toon", thing.getName(), {"laff": [thing.hp, thing.maxHp]}
    if "KnockKnock" in name:
        return "knock_knock_door", "Knock knock door", {}
    if name.endswith("Door") or name == "DoorEntity":
        if not hasattr(thing, "getDoorNodePath"):
            return "facility_door", name, {}
        zone = door_zone(thing)
        extra = {"leads_to": zone_name(zone), "zone": zone} if zone else {"door_index": thing.doorIndex}
        return "door", _door_title(thing, zone), extra
    if hasattr(thing, "getElevatorModel"):
        return "elevator", _elevator_title(thing), {}
    if "Treasure" in name:
        return "treasure", name, {}
    if name.startswith("Battle") or name.endswith("Battle") or "BattleBldg" in name:
        return "battle", f"{len(thing.suits)} cogs vs {len(thing.toons)} toons", {}
    if name == "Trolley":
        return "trolley", "Trolley (minigames for jellybeans)", {}
    if name == "FishingSpot":
        return "fishing_spot", "Fishing dock", {"occupied": bool(thing.avId)}
    if _is_cog(thing):
        cog = describe_cog(thing)
        cog.pop("id")
        return "cog", cog.pop("name"), cog
    if "Building" in name:
        return None   # its door or elevator is listed instead
    return name, name, {}


def _is_cog(thing):
    from toontown.suit.DistributedSuitBase import DistributedSuitBase
    return isinstance(thing, DistributedSuitBase)


def door_zone(door):
    """Zone behind a door. The game itself only learns it once the door opens."""
    from toontown.building import DoorTypes
    if door.doorType in (DoorTypes.EXT_COGHQ, DoorTypes.INT_COGHQ, DoorTypes.INT_HOUSE,
                         DoorTypes.EXT_HOUSE):
        return None
    outside = routes.branch_of(door.zoneId)
    return outside if routes.is_interior(door.zoneId) else outside + 500 + int(door.block)


def _door_title(door, zone):
    if zone and routes.is_interior(zone):
        try:
            title = base.cr.playGame.dnaStore.getTitleFromBlockNumber(door.block)  # noqa: F821
        except Exception:
            title = ""
        return clean(title) or zone_name(zone)
    if zone:
        return f"Exit to {zone_name(zone)}"
    return f"{'Way out' if routes.is_interior(door.zoneId) else 'Entrance'} {door.doorIndex}"


def _elevator_title(elevator):
    building = getattr(elevator, "bldg", None)
    if building is not None and hasattr(building, "numFloors"):
        tracks = {"s": "Sellbot", "m": "Cashbot", "l": "Lawbot", "c": "Bossbot"}
        return (f"{tracks.get(chr(building.track) if isinstance(building.track, int) else building.track, 'Cog')}"
                f" building, {building.numFloors} floors, difficulty {building.difficulty + 1}")
    try:
        return clean(elevator.getDestName()) or "Elevator"
    except Exception:
        return type(elevator).__name__.replace("Distributed", "")


def tunnels():
    out = {}
    matches = render.findAllMatches("**/tunnel_trigger_*;+s")  # noqa: F821
    for k in range(matches.getNumPaths()):
        np = matches.getPath(k)
        zone = int(np.getName().rsplit("_", 1)[1])
        centre = render.getRelativePoint(np.getParent(), np.getBounds().getCenter())  # noqa: F821
        out[f"tunnel:{routes.branch_of(zone)}"] = (routes.branch_of(zone), centre)
    return out


def entities(radius=None, kinds=None):
    avatar = toon()
    here = avatar.getPos(render)  # noqa: F821
    found = []

    def add(ident, kind, label, extra, pos):
        distance = (pos - here).length()
        if (radius and distance > radius) or (kinds and kind not in kinds):
            return
        found.append({"id": ident, "kind": kind, "name": label, "distance": round(distance),
                      "at": [round(pos[0], 1), round(pos[1], 1), round(pos[2], 1)], **extra})

    for do_id, thing in list(client().doId2do.items()):
        try:
            described = classify(thing)
            pos = _position(thing) if described else None
        except Exception:
            continue
        if pos is not None:
            add(do_id, *described, pos)
    for ident, (zone, pos) in tunnels().items():
        add(ident, "tunnel", f"Tunnel to {routes.PLACES.get(zone, zone)}", {}, pos)
    found.sort(key=lambda e: e["distance"])
    return found


def locate(ident):
    """(object or None, position) of an entity id from `entities`."""
    if isinstance(ident, str) and ident.startswith("tunnel:"):
        known = tunnels()
        if ident not in known:
            raise GameError(f"no {ident} here; there are {sorted(known)}")
        return None, known[ident][1]
    try:
        thing = client().doId2do.get(int(ident))
    except (TypeError, ValueError):
        raise GameError(f"{ident!r} is not an entity id")
    if thing is None:
        raise GameError(f"{ident} is not here any more")
    pos = _position(thing)
    if pos is None:
        raise GameError(f"{ident} has no position right now")
    return thing, pos


# -- run progress -------------------------------------------------------------
def tasks():
    from toontown.quest import Quests
    from toontown.toon import NPCToons
    avatar, out = toon(), []
    for index, desc in enumerate(avatar.quests):
        quest_id, from_npc, to_npc, reward_id, progress = desc
        quest = Quests.getQuest(quest_id)
        if quest is None:
            continue
        done = quest.getCompletionStatus(avatar, desc) == Quests.COMPLETE
        entry = {"task": clean(quest.getString()), "done": done,
                 "type": type(quest).__name__}
        for key, getter in (("progress", lambda: quest.getProgressString(avatar, desc)),
                            ("where", quest.getLocationName if hasattr(quest, "getLocationName") else None),
                            ("reward", lambda: Quests.getReward(reward_id).getPosterString())):
            try:
                value = clean(getter()) if getter else ""
            except Exception:
                value = ""
            if value:
                entry[key] = value
        if to_npc == Quests.ToonHQ:
            entry["return_to"] = "any HQ officer in a Toon HQ"
        else:
            zone = NPCToons.getNPCZone(to_npc)
            entry["return_to"] = f"{NPCToons.getNPCName(to_npc)} in {zone_name(zone)}"
            entry["return_zone"] = zone
        out.append(entry)
    return out


def item_name(item_id):
    from apworld.toontown.items import get_item_def_from_id
    definition = get_item_def_from_id(item_id)
    if definition is None:
        return f"item {item_id}"
    return getattr(definition.name, "value", definition.name)


def progress():
    """Archipelago progress: goal, received items, what is left to check."""
    from collections import Counter
    from BaseClasses import MultiWorld
    from apworld.toontown import locations, test_location
    from apworld.toontown.locations import ToontownLocationType as Type
    avatar = toon()
    slot = avatar.slotData or {}
    out = {"connected": bool(slot), "goal": clean(avatar.getWinCondition().generate_npc_dialogue()),
           "goal_done": bool(slot) and bool(avatar.getWinCondition().satisfied())}
    if not slot:
        return out
    checked = set(avatar.getCheckedLocations())
    out["items"] = dict(Counter(item_name(i[1]) for i in avatar.getReceivedItems()).most_common())
    page = getattr(avatar, "locationPage", None)
    hidden = set()
    if page is not None:
        try:
            hidden = set(page.get_disabled_location_types())
        except Exception:
            pass
    open_now, locked = {}, 0
    for spot in locations.LOCATION_DEFINITIONS:
        ident = locations.LOCATION_NAME_TO_ID[spot.name.value]
        if ident in checked or spot.type in hidden:
            continue
        if page is not None and hasattr(page, "is_enabled_estate_location"):
            try:
                if not page.is_enabled_estate_location(spot):
                    continue
            except Exception:
                pass
        try:
            reachable = test_location(spot, avatar, MultiWorld, 1, slot)
        except Exception:
            reachable = False
        if reachable:
            region = getattr(spot.region, "value", str(spot.region))
            open_now.setdefault(f"{region} / {Type(spot.type).name.lower()}", []).append(spot.name.value)
        else:
            locked += 1
    out.update(checked=len(checked), locked=locked, reachable=sum(map(len, open_now.values())),
               open=open_now,
               options={k: v for k, v in slot.items() if isinstance(v, (int, str, bool))})
    return out


def settings():
    avatar = toon()
    return {"teleport_access": [routes.PLACES.get(h, h) for h in avatar.getTeleportAccess()]}


def status():
    """The compact snapshot handed to the AI after every action."""
    now = phase()
    out = {"phase": now}
    if now in ("starting", "loading", "choose_toon", "make_a_toon", "minigame", "minigame_shop") \
            or getattr(base, "localAvatar", None) is None:  # noqa: F821
        return out
    avatar, here = toon(), place()
    pos = avatar.getPos(render)  # noqa: F821
    zone = here.getZoneId() if here else None
    out.update(
        place=zone_name(zone), zone=zone, position=[round(p, 1) for p in pos],
        heading=round(avatar.getH(render) % 360),  # noqa: F821
        laff=[avatar.hp, avatar.maxHp], jellybeans=[avatar.getMoney(), avatar.getMaxMoney()],
        gags=[sum(avatar.inventory.numItem(t, l) for t in range(7) for l in range(7)),
              avatar.getMaxCarry()],
        tasks_carried=[len(avatar.quests), avatar.getQuestCarryLimit()],
        connected=bool(avatar.slotData))
    battle = battle_view()
    if battle:
        out["battle"] = battle
    inside = venue()
    if inside:
        out["venue"] = inside
    return out


def venue():
    """What special place this is: a boss fight, a cog building or a facility."""
    from toontown.suit.DistributedBossCog import DistributedBossCog
    for thing in list(client().doId2do.values()):
        name = type(thing).__name__.replace("Distributed", "", 1)
        if isinstance(thing, DistributedBossCog):
            return {"kind": "boss", "name": name, "round": getattr(thing, "state", None)}
        if name in ("SuitInterior", "CogdoInterior"):
            return {"kind": "building", "floor": thing.currentFloor + 1, "floors": thing.numFloors,
                    "state": fsm_state(thing)}
        if name in ("Factory", "Mint", "Stage", "CountryClub"):
            return {"kind": "facility", "name": name}
    return None


def clock():
    return time.monotonic()
