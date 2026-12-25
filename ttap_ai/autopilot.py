"""A small scripted player: no AI, no API. Good for checking an installation.

It collects playground treasures, keeps up to four ToonTasks, fights weak cogs on
the streets of its first playground and turns tasks in. It does not try to finish a run.
"""
import time

from .client import BridgeError

HQ, SHOP, STREETS = 2520, 2519, ("Silly Street", "Loopy Lane", "Punchline Place")


class Autopilot:
    def __init__(self, game, out=print):
        self.game, self.out = game, out
        self.no_offers_until = 0.0
        self.skipped = {}
        self.street = 0

    def do(self, method, **params):
        self.out(f"> {method} {params}")
        try:
            result = self.game.call(method, timeout=600, **params)
        except BridgeError as error:
            self.out(f"  failed: {error}")
            return {}
        note = {k: result[k] for k in ("reason", "note", "menu", "played", "said", "arrived", "laff")
                if isinstance(result, dict) and result.get(k)}
        self.out(f"  {note}")
        return result if isinstance(result, dict) else {"result": result}

    def entities(self, *kinds, radius=None):
        now = time.monotonic()
        return [e for e in self.game.call("entities", kinds=list(kinds), radius=radius)
                if self.skipped.get(e["id"], 0) < now]

    def skip(self, entity, seconds=120):
        self.skipped[entity["id"]] = time.monotonic() + seconds

    def step(self):
        """Does the most useful next thing."""
        state = self.game.call("status")
        if state["phase"] == "battle":
            return self.do("battle_auto", min_laff=0)
        if state["phase"] != "walk":
            if state["phase"] == "quest":
                return self.do("choose", option="cancel")
            return self.do("wait_ready", seconds=20)
        laff, most = state["laff"]
        weapons = sum(g["have"] for g in self.game.call("gags") if g["track"] != "toonup")
        if laff < most * 0.5 or weapons < 5:
            return self.recover()
        tasks = self.game.call("tasks")
        done = next((t for t in tasks if t["done"]), None)
        if done:
            return self.visit(done.get("return_zone") or HQ, done["return_to"].split(" in ")[0])
        if len(tasks) < state["tasks_carried"][1] and time.monotonic() > self.no_offers_until:
            return self.visit(HQ, None)
        treasure = next((e for e in self.entities("treasure") if "Archi" in e["name"]), None)
        if treasure:
            self.skip(treasure)
            return self.do("interact", ident=treasure["id"])
        return self.hunt(most)

    def recover(self):
        if not self.do("travel", place=SHOP).get("arrived"):
            return
        reply = self.do("restock")
        if not reply.get("jellybeans_spent"):
            self.do("wait_ready", seconds=5)
            self.do("travel", place="Toontown Central")
            for treasure in self.entities("treasure")[:3]:
                self.do("interact", ident=treasure["id"])

    def visit(self, zone, name):
        if not self.do("travel", place=zone).get("arrived"):
            return
        people = self.entities("npc")
        person = next((p for p in people if name and p["name"] == name), people[0] if people else None)
        if person is None:
            self.no_offers_until = time.monotonic() + 120
            return
        reply = self.do("interact", ident=person["id"])
        if reply.get("menu") == "task_choice":
            self.do("choose", option="1")
        elif reply.get("menu") is None and name is None:
            self.no_offers_until = time.monotonic() + 300

    def hunt(self, laff):
        limit = 2 if laff < 25 else 4 if laff < 40 else 6
        if self.game.call("status").get("place") not in STREETS:
            self.street = (self.street + 1) % len(STREETS)
            return self.do("travel", place=STREETS[self.street])
        cog = next((c for c in self.entities("cog") if c.get("level", 99) <= limit), None)
        if cog is None:
            self.street = (self.street + 1) % len(STREETS)
            return self.do("travel", place=STREETS[self.street])
        if self.do("fight", ident=cog["id"]).get("battle") is False:
            self.skip(cog, 20)


def run(game, minutes, out=print):
    pilot, end = Autopilot(game, out), time.monotonic() + minutes * 60
    start = game.call("progress").get("checked", 0)
    while time.monotonic() < end:
        pilot.step()
    out(f"Checks sent: {game.call('progress').get('checked', 0) - start}")
