"""How each goal is carried out. A skill gets the brain and a goal, does a few actions and
returns True (made progress), False (did not work: try something else for now) or RUNNING
(fine so far, call again). A battle that starts on the way unwinds the skill; the state
machine fights it and the goal is taken up again afterwards.
"""
import random

from .bt import RUNNING
from .planner import BOSSES, HOODS, DEPTS, in_zone, reachable_hood, safe_level, wants

SHOPS = {2000: 2519, 1000: 1506, 3000: 3507, 4000: 4503, 5000: 5501, 9000: 9504}
TOON_HALL = 2513


def go(ai, zone):
    """Travels; True when there."""
    return bool(ai.do("travel", place=zone, seconds=600).get("arrived"))


def hood_of(zone):
    return zone // 1000 * 1000 if zone and zone < 20000 else None


# -- people -----------------------------------------------------------------------------
def pick_task(options):
    """The number of the offered ToonTask that looks quickest."""
    def effort(text):
        text = text.lower()
        heavy = ("building", 60), ("factory", 90), ("mint", 90), ("bossbot hq", 50), ("skelecog", 60), \
            ("foreman", 95), ("v.p", 99), ("friend", 99), ("level", 12), ("fish", 10), ("recover", 15), \
            ("trolley", -8), ("deliver", -10), ("visit", -12)
        count = next((int(w) for w in text.split() if w.isdigit()), 1)
        return sum(cost for word, cost in heavy if word in text) + count * 2
    return min(options, key=lambda number: effort(options[number]))


def talk(ai, name=None, role=None):
    """Talks to someone in this room and takes a task if one is offered. None: nobody here."""
    people = [p for p in ai.entities("npc") if role is None or p.get("role") == role]
    person = next((p for p in people if name and p["name"] == name), people[0] if people else None)
    if person is None:
        return None
    reply = ai.do("interact", ident=person["id"], seconds=200)
    for _ in range(4):
        menu = reply.get("menu")
        if menu == "task_choice":
            choice = pick_task(reply["options"])
            ai.note(f"Taking the task: {' '.join(reply['options'][choice].split())[:120]}")
            reply = ai.do("choose", option=choice)
        elif menu == "track_choice":
            buttons = [b for b in reply.get("buttons", []) if "ancel" not in str(b.get("text"))]
            if not buttons:
                break
            reply = ai.do("choose", option=buttons[0]["id"])
        else:
            break
    return reply


def new_task(ai, goal):
    if not go(ai, goal.args["zone"]):
        return False
    before = ai.state["tasks_carried"][0]
    talk(ai)
    ai.look(facts=True)
    if ai.state["tasks_carried"][0] > before:
        return True
    ai.memory.rest(goal.key, 900)       # nobody has work for us until something changes
    return True


def turn_in(ai, goal):
    zone = goal.args["zone"] or nearest_office(ai)
    if not go(ai, zone):
        return False
    before = ai.facts["tasks"]
    reply = talk(ai, goal.args["person"])
    ai.look(facts=True)
    if reply is None or ai.facts["tasks"] == before:
        return False
    for hood in SHOPS:      # finished tasks can open new ones
        ai.memory.wake(f"new_task:{hood}")
    return True


def nearest_office(ai):
    here = hood_of(ai.state.get("zone"))
    offices = [z for z in ai.facts["people"]["hq"] if reachable_hood(ai.facts, hood_of(z))]
    return next((z for z in offices if hood_of(z) == here), 2520)


def flippy(ai):
    """The run ends with a word with Flippy once the goal is met."""
    if not go(ai, TOON_HALL):
        return False
    return talk(ai, "Flippy") is not None


# -- laff, gags, jellybeans -----------------------------------------------------------------
def recover(ai):
    """Gags and laff from a gag shop; treasures, the trolley and a rest when out of beans."""
    here = hood_of(ai.state.get("zone"))
    if ai.state["jellybeans"][0] >= 15 and not ai.memory.resting("shop"):
        if go(ai, SHOPS.get(here, SHOPS[2000])):
            before = ai.state["laff"][0], ai.attacks()[0]
            ai.do("restock", powerful=ai.state["laff"][1] >= 50)
            ai.look()
            if (ai.state["laff"][0], ai.attacks()[0]) != before:
                return True
        ai.memory.rest("shop", 90)
    if hood_of(ai.state.get("zone")) not in SHOPS or ai.state["zone"] % 1000 >= 100:
        if not go(ai, here if here in SHOPS else 2000):
            return False
    if ai.state["laff"][0] < ai.state["laff"][1] * 0.8:
        for treasure in [t for t in ai.entities("treasure") if "Fly" not in t["name"]][:1]:
            ai.memory.rest(f"entity:{treasure['id']}", 60)
            ai.do("interact", ident=treasure["id"])
            return True
    if ai.state["jellybeans"][0] < 60 and ai.state["laff"][0] > 5 and ride_trolley(ai):
        return True
    ai.do("wait_ready", seconds=10)
    ai.pause(6)
    return True


# -- fighting ---------------------------------------------------------------------------------
def cog_worth(ai, cog, street):
    """How much we want this very cog (0: not at all, None: too strong)."""
    level = cog.get("level", 99)
    if level > safe_level(ai.state["laff"][1], ai.power()):
        return None
    code, about = next(((c, a) for c, a in ai.facts["cogs"].items() if a["name"] == cog["name"]),
                       (None, {}))
    return 1 + sum(w.value for w in wants(ai.facts)
                   if w.matches(code, about.get("dept"), level) and in_zone(street, w.zone))


def hunt(ai, goal):
    street = goal.args["street"]
    if ai.state.get("zone", 0) // 100 != street // 100 and not go(ai, street):
        return False
    seen = []
    for cog in ai.entities("cog"):
        worth = cog_worth(ai, cog, street)
        if worth is not None:
            seen.append((worth / (60 + cog["distance"]), cog))
    if seen:
        cog = max(seen, key=lambda pair: pair[0])[1]
        ai.note(f"Fighting {cog['name']}, level {cog.get('level')}")
        if ai.do("fight", ident=cog["id"]).get("battle") is False:
            ai.memory.rest(f"entity:{cog['id']}", 25)
        return RUNNING
    return patrol(ai, goal)


def patrol(ai, goal, most=8):
    """Walks on along the street: only what is near is known to the game."""
    trips = goal.args["trips"] = goal.args.get("trips", 0) + 1
    if trips > most:
        return False
    spots = [e for e in ai.entities("door", "tunnel", "knock_knock_door") if e["distance"] > 45]
    fresh = [e for e in spots if not ai.memory.resting(f"passed:{e['id']}")] or spots
    if not fresh:
        return False
    # Far enough to see new parts of the street, near enough to react on the way.
    spot = min(fresh, key=lambda e: abs(e["distance"] - 130) + random.random() * 30)
    ai.memory.rest(f"passed:{spot['id']}", 240)
    ai.do("goto", id=spot["id"], stop=12, avoid_cogs=False)
    return RUNNING


def ready_for_big_fight(ai):
    laff, most = ai.state["laff"]
    have, room, _ = ai.attacks()
    return laff >= most * 0.85 and have >= room * 0.7


def building(ai, goal):
    if not ready_for_big_fight(ai):
        return recover(ai) and RUNNING
    hood = goal.args.get("zone")
    streets = [int(s) for s in ai.facts["streets"]
               if reachable_hood(ai.facts, hood_of(int(s))) and in_zone(int(s), hood)
               and (not goal.args.get("dept") or ai.facts["streets"][s]["depts"].get(goal.args["dept"]))]
    street = ai.state["zone"] // 100 * 100
    if street not in streets:
        fresh = [s for s in streets if not ai.memory.resting(f"searched:{s}")]
        if not fresh:
            return False
        return go(ai, min(fresh)) and RUNNING
    dept = next((name for name, d in DEPTS.items() if d == goal.args.get("dept")), "")
    for door in ai.entities("elevator"):
        floors = next((int(w) for w in door["name"].split() if w.isdigit()), 1)
        if dept in door["name"] and goal.args["floors"] <= floors <= ai.state["laff"][1] // 25:
            ai.note(f"Entering a cog building: {door['name']}")
            ai.memory.rest(f"entity:{door['id']}", 300)
            return bool(ai.do("interact", ident=door["id"]).get("changed")) and RUNNING
    if patrol(ai, goal, 6) is False:
        ai.memory.rest(f"searched:{street}", 900)
        goal.args["trips"] = 0
    return RUNNING


def boss(ai, goal):
    """Gets into the boss's elevator; the state machine takes over from there."""
    if not ready_for_big_fight(ai):
        return recover(ai) and RUNNING
    hq = BOSSES[goal.args["boss"]]
    zone = ai.state["zone"]
    if zone // 1000 * 1000 != hq and not go(ai, hq):
        return False
    if ai.state["zone"] % 1000 < 100:
        for door in ai.entities("door"):
            if ai.do("interact", ident=door["id"], seconds=200).get("zone", hq) % 1000 >= 100:
                return RUNNING
            tries = goal.args["tries"] = goal.args.get("tries", 0) + 1
            if tries % 3 == 0:
                ai.memory.rest(f"entity:{door['id']}", 300)
            return RUNNING
        return False
    lift = next(iter(ai.entities("elevator")), None)
    if lift is None:
        return go(ai, hq) and False     # some other room: leave it
    ai.note(f"Off to fight the {goal.args['boss']}")
    return bool(ai.do("interact", ident=lift["id"], seconds=200).get("changed")) and RUNNING


# -- quieter ways to earn checks --------------------------------------------------------------
def treasures(ai, goal):
    if not go(ai, goal.args["zone"]):
        return False
    found = [t for t in ai.entities("treasure") if t["name"] == "ArchiTreasure"]
    if not found:
        ai.memory.rest(goal.key, 1200)
        return True
    before = ai.facts["checked"]
    ai.memory.rest(f"entity:{found[0]['id']}", 1200)
    ai.do("interact", ident=found[0]["id"])
    ai.look(facts=True)
    return True if ai.facts["checked"] > before else RUNNING


def jokes(ai, goal):
    street = goal.args["zone"]
    if ai.state["zone"] // 100 != street // 100 and not go(ai, street):
        return False
    door = next(iter(ai.entities("knock_knock_door")), None)
    if door is None:
        return patrol(ai, goal)
    before = ai.facts["checked"]
    ai.memory.rest(f"entity:{door['id']}", 3600)
    ai.do("interact", ident=door["id"])
    ai.pause(4)     # the joke is told first
    ai.look(facts=True)
    return True if ai.facts["checked"] > before else RUNNING


def ride_trolley(ai):
    trolley = next(iter(ai.entities("trolley")), None)
    return trolley is not None and bool(ai.do("interact", ident=trolley["id"]).get("changed"))


def trolley(ai, goal):
    return go(ai, goal.args["zone"]) and ride_trolley(ai)


def fish(ai, goal):
    if ai.state["jellybeans"][0] < 20:
        ai.memory.rest(goal.key, 600)
        return True
    zone = goal.args["zone"]
    if zone is None:        # other waters, other fish: take turns
        ponds = [h for h in SHOPS if reachable_hood(ai.facts, h)]
        zone = ponds[ai.memory.done.get("fish", 0) % len(ponds)]
    if not go(ai, zone):
        return False
    dock = next((e for e in ai.entities("fishing_spot") if not e.get("occupied")), None)
    if dock is None:
        return False
    ai.do("interact", ident=dock["id"])
    return ai.state["phase"] == "fishing"


def cast(ai):
    """At the dock: fish until the bucket is full or enough casts are made."""
    result = ai.do("fish", casts=12, seconds=600)
    ai.look(facts=True)
    ai.do("stop_fishing")
    ai.look()
    if result.get("bucket_full") or result.get("bucket", [0, 20])[0] >= 15:
        sell_fish(ai)
    return True


def sell_fish(ai):
    here = hood_of(ai.state["zone"])
    shop = next((z for z in ai.facts["people"]["pets"] if hood_of(z) == here), 2522)
    if go(ai, shop):
        reply = talk(ai)
        for button in (reply or {}).get("buttons", []):
            if "fish" in str(button.get("text", "")).lower() or "sell" in str(button.get("text", "")).lower():
                ai.do("choose", option=button["id"])
                return


def restock(ai, goal):
    return recover(ai)


SKILLS = {"hunt": hunt, "building": building, "boss": boss, "treasures": treasures, "jokes": jokes,
          "trolley": trolley, "fish": fish, "new_task": new_task, "turn_in": turn_in, "restock": restock}
PLACE_NAMES = {zone: name for name, zone in HOODS.items()}
