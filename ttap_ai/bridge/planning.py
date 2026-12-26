"""Facts about the run in a form a program can plan with (world.progress is for people)."""
from . import routes, world


def _goal(avatar):
    """What the win condition still needs, one entry per part."""
    from toontown.archipelago.util import win_condition as wins
    whole, out = avatar.getWinCondition(), []
    for part in getattr(whole, "win_conditions", [whole]):
        name = type(part).__name__

        def needed(what, part=part, name=name):
            return getattr(part, f"_{name}__get_{what}_needed")()
        if isinstance(part, wins.BossDefeatWinCondition):
            out.append({"kind": "bosses", "need": needed("bosses")})
        elif isinstance(part, wins.GlobalTaskWinCondition):
            out.append({"kind": "tasks", "need": needed("tasks")})
        elif isinstance(part, wins.HoodTaskWinCondition):
            done = getattr(part, f"_{name}__get_tasks_completed")()
            hoods = {hood: max(0, part.tasks_per_hood_needed - done.get(hood, 0))
                     for hood in part.hood_id_to_name}
            out.append({"kind": "hood_tasks", "need": sum(hoods.values()), "hoods": hoods})
        elif isinstance(part, wins.GagTrackWinCondition):
            maxed = part._get_gags_maxxed()
            out.append({"kind": "gag_tracks", "need": max(0, part.gag_tracks - sum(maxed.values())),
                        "maxed": [world.TRACKS[t] for t, done in maxed.items() if done]})
        elif isinstance(part, wins.FishSpeciesWinCondition):
            out.append({"kind": "fish", "need": max(0, part.fish_species - part._get_fish_species_caught())})
        elif isinstance(part, wins.LaffOLympicsWinCondition):
            out.append({"kind": "laff", "need": max(0, part.laff_points - avatar.getMaxHp())})
        elif isinstance(part, wins.BountyWinCondition):
            out.append({"kind": "bounties", "need": needed("bounties")})
    return out


def _task(avatar, desc):
    """A ToonTask as plain data: what to do, to whom, where, how often."""
    from toontown.quest import Quests
    from toontown.toon import NPCToons
    quest_id, _, to_npc, reward_id, progress = desc
    quest = Quests.getQuest(quest_id)
    if quest is None:
        return None
    done = quest.getCompletionStatus(avatar, desc) == Quests.COMPLETE
    count = getattr(quest, "getNumQuestItems", lambda: 1)()
    out = {"id": quest_id, "kind": type(quest).__name__.replace("Quest", ""), "done": done,
           "text": world.clean(quest.getString()), "reward": reward_id,
           "count": max(0, count - (progress & 0xFFFF)) if count and count > 0 else 1}
    where = quest.getLocation() if hasattr(quest, "getLocation") else Quests.Anywhere
    if where != Quests.Anywhere:
        out["zone"] = where
    if isinstance(quest, Quests.RecoverItemQuest):
        holder, how = quest.getHolder(), quest.getHolderType()
        if holder == Quests.AnyFish:
            out["kind"] = "Fish"
        elif holder != Quests.Any:
            out[{"type": "cog", "level": "level", "track": "dept"}[how]] = holder
    elif isinstance(quest, Quests.BuildingQuest):
        out["floors"] = quest.getNumFloors()
        if quest.getBuildingTrack() != Quests.Any:
            out["dept"] = quest.getBuildingTrack()
    elif isinstance(quest, Quests.CogTrackQuest):
        out["dept"] = quest.getCogTrack()
    elif isinstance(quest, Quests.CogLevelQuest):
        out["level"] = quest.getCogLevel()
    elif isinstance(quest, Quests.CogQuest) and quest.getCogType() != Quests.Any:
        out["cog"] = quest.getCogType()
    elif isinstance(quest, Quests.DeliverGagQuest):
        track, level = quest.getGagType()
        out.update(track=world.TRACKS[track], gag_level=level + 1,
                   enough=avatar.inventory.numItem(track, level) >= quest.getNumGags())
    if to_npc == Quests.ToonHQ:
        out["to"] = None
    else:
        out.update(to=NPCToons.getNPCName(to_npc), to_zone=NPCToons.getNPCZone(to_npc))
    return out


_fixed = None


def _fixed_facts():
    """Things that are the same in every run, worked out once."""
    global _fixed
    if _fixed is None:
        from toontown.battle import SuitBattleGlobals
        from toontown.suit import SuitDNA
        from toontown.suit.SuitPlannerBase import SuitPlannerBase
        from toontown.toon import NPCToons
        cogs = {}
        for code in SuitDNA.suitHeadTypes:
            about = SuitBattleGlobals.getSuitAttributes(code)
            cogs[code] = {"name": world.clean(about.name), "dept": SuitDNA.getSuitDept(code),
                          "levels": [about.tier + 1, about.tier + 5]}
        streets = {}
        for info in SuitPlannerBase.SuitHoodInfo:
            streets[info[0]] = {"depts": dict(zip("clms", info[8])), "levels": list(info[9])}
        people = {}
        for spec in NPCToons.NPCToonDict.values():
            kind = {NPCToons.NPC_HQ: "hq", NPCToons.NPC_CLERK: "shop", NPCToons.NPC_PETCLERK: "pets",
                    NPCToons.NPC_FLIPPYTOONHALL: "flippy"}.get(spec[5])
            zone = spec[0]
            if kind and zone > 0 and routes.branch_of(zone) in routes.PLACES:
                people.setdefault(kind, set()).add(zone)
        _fixed = {"cogs": cogs, "streets": streets,
                  "people": {kind: sorted(zones) for kind, zones in people.items()}}
    return _fixed


def _checks(avatar):
    """(open checks as [name, kind, region], number still locked)."""
    from BaseClasses import MultiWorld
    from apworld.toontown import locations, test_location
    slot, out, locked = avatar.slotData, [], 0
    checked = set(avatar.getCheckedLocations())
    page = getattr(avatar, "locationPage", None)
    try:
        hidden = set(page.get_disabled_location_types())
    except Exception:
        hidden = set()
    events = {spot.name for spot in locations.BOSS_EVENT_DEFINITIONS}
    for spot in locations.LOCATION_DEFINITIONS:
        if locations.LOCATION_NAME_TO_ID[spot.name.value] in checked:
            continue
        try:
            if spot.name not in events and (
                    spot.type in hidden or not page.is_enabled_estate_location(spot)):
                continue
        except AttributeError:
            pass
        try:
            reachable = test_location(spot, avatar, MultiWorld, 1, slot)
        except Exception:
            reachable = False
        if reachable:
            out.append([spot.name.value, locations.ToontownLocationType(spot.type).name,
                        getattr(spot.region, "value", str(spot.region))])
        else:
            locked += 1
    return out, locked


def facts():
    """Everything the planner needs, except what `status` and `entities` already tell."""
    avatar = world.toon()
    slot = avatar.slotData or {}
    out = {**_fixed_facts(), "name": avatar.getName(), "connected": bool(slot),
           "tasks": [t for t in (_task(avatar, d) for d in avatar.quests) if t],
           "teleports": list(avatar.getTeleportAccess()), "goal_done": False, "goal": [],
           "checks": [], "checked": 0, "locked": 0, "seed": slot.get("seed", "offline"),
           "skill": {t: avatar.experience.getExp(i) for i, t in enumerate(world.TRACKS)},
           "tracks": [t for i, t in enumerate(world.TRACKS) if avatar.getTrackAccess()[i]]}
    if slot:
        out["goal"] = _goal(avatar)
        out["goal_done"] = bool(avatar.getWinCondition().satisfied())
        out["checked"] = len(avatar.getCheckedLocations())
        out["checks"], out["locked"] = _checks(avatar)
        out["options"] = {k: v for k, v in slot.items() if isinstance(v, (int, str, bool))}
    return out
