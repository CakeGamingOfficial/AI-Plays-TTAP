"""Decides what is worth doing next.

Everything the run offers (Archipelago checks in logic, ToonTasks, the win condition) becomes
a Goal with a value and an estimated cost in minutes. The best value for the time wins, less
whatever failed lately. Pure logic: no game needed, see tests/test_planner.py.
"""
from dataclasses import dataclass, field

HOODS = {"Toontown Central": 2000, "Donald's Dock": 1000, "Daisy Gardens": 5000,
         "Minnie's Melodyland": 4000, "The Brrrgh": 3000, "Donald's Dreamland": 9000,
         "Goofy Speedway": 8000, "Acorn Acres": 6000, "Sellbot HQ": 11000, "Cashbot HQ": 12000,
         "Lawbot HQ": 13000, "Bossbot HQ": 10000}
SHORT = {"TTC": 2000, "DD": 1000, "DG": 5000, "MML": 4000, "TB": 3000, "DDL": 9000}
STREETS = {"Barnacle": 1100, "Seaweed": 1200, "Lighthouse": 1300, "Silly": 2100, "Loopy": 2200,
           "Punchline": 2300, "Walrus": 3100, "Sleet": 3200, "Polar": 3300, "Alto": 4100,
           "Baritone": 4200, "Tenor": 4300, "Elm": 5100, "Maple": 5200, "Oak": 5300,
           "Lullaby": 9100, "Pajama": 9200}
DEPTS = {"Bossbot": "c", "Lawbot": "l", "Cashbot": "m", "Sellbot": "s"}
BOSSES = {"VP": 11000, "CFO": 12000, "CJ": 13000, "CEO": 10000}
BOSS_CHECKS = {"Sellbot": "VP", "Cashbot": "CFO", "Lawbot": "CJ", "Bossbot": "CEO"}
# What a fight needs before it is worth trying, easiest boss first.
BOSS_LAFF = {"VP": 60, "CFO": 70, "CJ": 80, "CEO": 100}
UNSUPPORTED = {"FACILITIES": "Cog facilities", "FLYING_PG": "flying treasures", "RACING": "kart racing",
               "GOLF": "golf", "PET_SHOP": "pet shop purchases", "GARDEN_FLOWER": "gardening",
               "GARDEN_TREE": "gardening", "SILLY": "oddities"}


@dataclass
class Want:
    """Cogs that are worth fighting: any filter left out matches every cog."""
    key: str
    value: float
    cog: str = None
    dept: str = None
    level: int = None           # at least this level ...
    exact: bool = False         # ... or exactly this level
    zone: int = None

    def matches(self, code, dept, level):
        return (self.cog in (None, code) and self.dept in (None, dept)
                and (self.level is None or (level == self.level if self.exact else level >= self.level)))


@dataclass
class Goal:
    key: str                    # "skill:details", also what the memory files it under
    value: float
    minutes: float
    args: dict = field(default_factory=dict)
    score: float = 0.0

    @property
    def skill(self):
        return self.key.split(":")[0]


def safe_level(laff, power=99):
    """The highest cog level to pick a fight with. `power`: the damage of the best gag."""
    by_laff = next(level for most, level in ((19, 2), (27, 3), (36, 4), (46, 5), (56, 6), (66, 7),
                                             (80, 8), (95, 10), (999, 12)) if laff <= most)
    by_power = 0 if power <= 0 else 3 if power < 10 else 5 if power < 20 else 7 if power < 40 else 12
    return min(by_laff, by_power)


def reachable_hood(facts, hood):
    """Can the toon get there? By teleport, or on foot from Toontown Central's neighbours."""
    return hood == 2000 or hood in facts["teleports"]


def wants(facts):
    """All reasons to fight particular cogs."""
    out = []
    by_name = {about["name"].lower().replace(" ", "").replace("-", ""): code
               for code, about in facts["cogs"].items()}
    boost = _boosts(facts)
    for name, kind, _ in facts["checks"]:
        if kind in ("GALLERY", "GALLERY_MAX"):
            code = by_name.get(name[name.index("(") + 1:-1].lower().replace(" ", "").replace("-", ""))
            if code:
                out.append(Want(f"check:{name}", 10 if kind == "GALLERY" else 4, cog=code))
        elif kind == "COG_LEVELS":
            out.append(Want(f"check:{name}", 10, level=int(name.split()[1]), exact=True))
    for task in facts["tasks"]:
        if task["kind"] in ("Cog", "CogNewbie", "CogTrack", "CogLevel", "RecoverItem") and not task["done"]:
            out.append(Want(f"task:{task['id']}", boost["task"] / max(1, task["count"]) ** 0.7,
                            cog=task.get("cog"), dept=task.get("dept"), level=task.get("level"),
                            zone=task.get("zone")))
    return out


def _boosts(facts):
    """The win condition makes some kinds of progress more valuable."""
    kinds = {part["kind"] for part in facts["goal"] if part["need"] > 0}
    return {"task": 30 if kinds & {"tasks", "hood_tasks"} else 18,
            "fish": 25 if "fish" in kinds else 8, "boss": 90 if "bosses" in kinds else 40,
            "train": 12 if "gag_tracks" in kinds else 0}


def cogs_on(street, about):
    """Yields (code, dept, level, chance) of the cogs that walk a street."""
    info = about["streets"][street]
    whole = sum(info["depts"].values()) or 1
    for dept, weight in info["depts"].items():
        for level in info["levels"]:
            codes = [c for c, cog in about["cogs"].items()
                     if cog["dept"] == dept and cog["levels"][0] <= level <= cog["levels"][1]]
            for code in codes:
                yield code, dept, level, weight / whole / len(info["levels"]) / len(codes)


def hunt_goals(facts, laff, power):
    """One goal per street: what the cogs there are worth, all wants taken together."""
    limit, reasons, out = safe_level(laff, power), wants(facts), []
    need_training = _boosts(facts)["train"] or 0.5
    for street in facts["streets"]:
        hood = int(street) // 1000 * 1000
        if not reachable_hood(facts, hood):
            continue
        worth, fine = 0.0, 0.0
        for code, dept, level, chance in cogs_on(street, facts):
            if level > limit:
                continue
            fine += chance
            worth += chance * (need_training * level / 4 + sum(
                want.value for want in reasons
                if want.matches(code, dept, level) and in_zone(int(street), want.zone)))
        if fine > 0.15:
            out.append(Goal(f"hunt:{street}", worth, 1.5 + 0.7 / fine, {"street": int(street)}))
    return out


def in_zone(street, zone):
    """A task's place is a street, a playground (then all its streets count) or None."""
    return zone is None or zone == street or (zone % 1000 == 0 and zone == street // 1000 * 1000)


def _task_goals(facts):
    boost, out = _boosts(facts), []
    for task in facts["tasks"]:
        key = f"{task['id']}"
        value = boost["task"]
        ready = task["done"] or task["kind"] in ("Visit", "DeliverItem", "TrackChoice") \
            or (task["kind"] == "DeliverGag" and task.get("enough"))
        if ready:
            out.append(Goal(f"turn_in:{key}", value * 1.5, 1.5,
                            {"zone": task.get("to_zone"), "person": task.get("to")}))
        elif task["kind"] == "Fish":
            out.append(Goal(f"fish:{task.get('zone') or 2000}", value, 5, {"zone": task.get("zone") or 2000}))
        elif task["kind"] in ("Trolley", "MinigameNewbie"):
            out.append(Goal("trolley:2000", value, 4, {"zone": 2000}))
        elif task["kind"] in ("Building", "BuildingNewbie"):
            out.append(Goal(f"building:{key}", value, 12 + 6 * task["count"],
                            {"dept": task.get("dept"), "floors": task.get("floors", 1),
                             "zone": task.get("zone")}))
        elif task["kind"] == "DeliverGag":
            out.append(Goal("restock:gags", value / 2, 3, {}))
    return out


def _first(text, table):
    return next((value for word, value in table.items() if text.startswith(word)), None)


def goals(facts, laff, power, free_task_slots=0):
    """Everything that could be done now, unscored."""
    boost = _boosts(facts)
    found = {}

    def add(key, value, minutes, **args):
        goal = found.setdefault(key, Goal(key, 0, minutes, args))
        goal.value += value
    offices, tasks_in = facts["people"]["hq"], {}
    for name, kind, region in facts["checks"]:
        hood = HOODS.get(region)
        if kind.startswith("PLAYGROUND_") and hood:
            add(f"treasures:{hood}", 10, 2.5, zone=hood)
        elif kind.startswith("JOKE_"):
            street = _first(name, STREETS)
            if street:
                add(f"jokes:{street}", 10, 4, zone=street)
        elif kind == "TROLLEY" and hood:
            add(f"trolley:{hood}", 10, 5, zone=hood)
        elif kind.startswith("FISHING"):
            add("fish:any", boost["fish"] / 4, 6, zone=None)
        elif kind == "BUILDINGS":
            dept = _first(name, DEPTS)
            add(f"building:{dept or hood}", 14, 15, dept=dept, zone=hood, floors=1)
        elif kind.endswith("_TASKS"):
            tasks_in[SHORT[kind[:-6]]] = tasks_in.get(SHORT[kind[:-6]], 0) + 1
        elif kind == "BOSS_META" or kind.startswith("BOSSES_"):
            boss = _first(name, BOSS_CHECKS)
            if boss:
                add(f"boss:{boss}", boost["boss"] if kind == "BOSS_META" else 8, 25, boss=boss)
    if free_task_slots > 0:
        for hood, count in tasks_in.items():
            where = next((zone for zone in offices if zone // 1000 * 1000 == hood), None)
            if where and reachable_hood(facts, hood):
                add(f"new_task:{hood}", boost["task"] * 0.8 + min(count, 5), 2, zone=where)
    if any(part["kind"] == "fish" and part["need"] > 0 for part in facts["goal"]):
        add("fish:any", boost["fish"], 6, zone=None)
    out = [g for g in found.values() if g.skill != "boss" or laff >= BOSS_LAFF[g.args["boss"]]]
    # A building is only for toons who can take several strong cogs in a row.
    out = [g for g in out + _task_goals(facts) if g.skill != "building" or laff >= 40 + 10 * g.args["floors"]]
    return out + hunt_goals(facts, laff, power)


def rank(found, memory, here=None):
    """Best first. `here`: the playground or street the toon is in; staying is cheaper."""
    for goal in found:
        zone = goal.args.get("zone") or goal.args.get("street")
        near = zone is not None and here is not None and int(zone) // 100 == int(here) // 100
        goal.score = goal.value / (goal.minutes + (0 if near else 1.5)) * memory.trust(goal.key)
    return sorted((g for g in found if not memory.resting(g.key)), key=lambda g: -g.score)


def left_out(facts):
    """Open checks this AI has no skill for, as {what: how many}."""
    out = {}
    for _, kind, _ in facts["checks"]:
        what = UNSUPPORTED.get(kind) or ("the Cattlelog" if kind.startswith("CATALOG") else None)
        if what:
            out[what] = out.get(what, 0) + 1
    return out
