"""The player: a state machine with a behavior tree for every state, fed by a planner."""
import json
import time
from pathlib import Path

from ..client import BridgeError
from . import chat, planner, skills
from .bt import FAILURE, RUNNING, Action, Cooldown, Selector, Sequence, When
from .fsm import Machine, State

SAD = 0


class Interrupted(Exception):
    """The situation changed under a skill (a battle began): let the state machine look again."""


def _phase(*names):
    return lambda snapshot: snapshot["phase"] in names


def _venue(kind):
    return lambda snapshot: (snapshot.get("venue") or {}).get("kind") == kind


class Brain:
    def __init__(self, game, memory, team=None, log_path=None, out=print, clock=time.monotonic,
                 sleep=time.sleep):
        self.game, self.memory, self.team = game, memory, team
        self.out, self.clock, self.sleep = out, clock, sleep
        self.log_path = Path(log_path) if log_path else None
        self.state, self.facts = {"phase": "starting"}, None
        self.facts_at = 0.0
        self.plan, self.goal, self.last_note = "", None, ""
        self.follow_until = self.wait_until = 0
        self.finished = False
        self.same_since, self.same_mark = clock(), None
        self.events_seen = game.call("events")["last"]
        game.call("reflex", on=True)        # never let a battle timer run out
        self.machine = Machine(self._states(), self._changed_state)

    # -- the states and their trees ---------------------------------------------------------
    def _states(self):
        fight = Selector(
            "fight",
            When("too weak to stay", self._should_run, Action("run away", self._run_away)),
            Action("fight", self._fight))
        ride = Action("wait", lambda ai: ai.do("wait_ready", seconds=40) and True)
        return [
            State("BOSS", _venue("boss"), Selector(
                "boss",
                When("gag battle", lambda ai: ai.state["phase"] == "battle", Action("fight", self._stand)),
                Action("boss round", self._boss_round))),
            State("BATTLE", _phase("battle"), fight),
            State("BUILDING", _venue("building"), Selector(
                "building",
                When("on a floor", lambda ai: ai.state["phase"] == "walk", Action("next floor", self._next_floor)),
                ride)),
            State("FISHING", _phase("fishing"), Action("fish", skills.cast)),
            State("DIALOG", _phase("quest", "purchase"), Selector(
                "dialog", Action("answer", self._dialog), Action("cancel", self._cancel))),
            State("MINIGAME", _phase("minigame", "minigame_shop"), ride),
            State("EXPLORE", _phase("walk", "swimming"), Selector(
                "explore",
                When("stuck", lambda ai: ai.clock() - ai.same_since > 240, Action("get unstuck", self._unstick)),
                When("asked to wait", lambda ai: ai.clock() < ai.wait_until, Action("wait", self._idle)),
                When("goal met", lambda ai: ai.facts["goal_done"] and not ai.finished,
                     Cooldown(60, Action("tell Flippy", self._victory), clock=self.clock)),
                When("weak", self._weak, Action("recover", skills.recover)),
                When("teammate is away", self._should_join,
                     Cooldown(45, Action("join teammate", self._join), clock=self.clock)),
                Sequence("work", Action("pursue a goal", self._pursue)),
                Action("rest", self._idle))),
            State("RIDE", lambda snapshot: True, ride),      # elevators, tunnels, loading, movies
        ]

    # -- senses -------------------------------------------------------------------------------
    def look(self, facts=False):
        self.state = self.game.call("status")
        if "laff" in self.state and (facts or self.facts is None or self.clock() - self.facts_at > 60):
            old = self.facts
            self.facts, self.facts_at = self.game.call("facts"), self.clock()
            if old and self.facts["checked"] > old["checked"]:
                self.note(f"New checks: {self.facts['checked']} done, {len(self.facts['checks'])} open")
        mark = (self.state.get("zone"), tuple(self.state.get("position", ())), tuple(self.state.get("laff", ())),
                (self.facts or {}).get("checked"))
        if mark != self.same_mark:
            self.same_mark, self.same_since = mark, self.clock()
        return self.state

    def entities(self, *kinds, radius=None):
        found = self.game.call("entities", kinds=list(kinds), radius=radius)
        return [e for e in found if not self.memory.resting(f"entity:{e['id']}")]

    def attacks(self):
        """(uses left, uses at most, strongest damage) of what can hurt a cog.
        Traps only count together with a lure."""
        gags = self.game.call("gags")
        lures, traps = ([g for g in gags if g["track"] == track] for track in ("lure", "trap"))
        direct = [g for g in gags if g["track"] in ("throw", "squirt", "sound", "drop")]
        have, most = sum(g["have"] for g in direct), sum(g["max"] for g in direct)
        power = max((g["power"] for g in direct), default=0)
        if traps and lures:
            have += min(sum(g["have"] for g in traps), sum(g["have"] for g in lures))
            most += min(sum(g["max"] for g in traps), sum(g["max"] for g in lures))
            power = max(power, *(g["power"] for g in traps))
        return have, most, power

    def power(self):
        """Damage of the strongest attack the toon knows."""
        return self.attacks()[2]

    # -- acts ------------------------------------------------------------------------------------
    def do(self, method, seconds=240, **params):
        """One game action. Returns its result, or {} when the game refused."""
        started = self.clock()
        try:
            result = self.game.call(method, timeout=seconds, **params)
            result = result if isinstance(result, dict) else {"result": result}
        except BridgeError as error:
            result = {"error": str(error)}
        self._log(action=method, params=params, took=round(self.clock() - started, 1),
                  result={k: v for k, v in result.items() if k not in ("battle", "options", "buttons")})
        was = self.machine.current
        self.look()
        if was and was.name == "EXPLORE" and self.state["phase"] == "battle":
            raise Interrupted(method)
        return result

    def pause(self, seconds):
        self.sleep(seconds)

    def doing(self, name):
        """Called by the tree for every action it starts."""

    def note(self, text):
        if text != self.last_note:
            self.last_note = text
            self.out(text)
            self._log(note=text)

    def _log(self, **entry):
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as file:
                file.write(json.dumps({"time": time.strftime("%H:%M:%S"), **entry}, ensure_ascii=False,
                                      default=str) + "\n")

    def _changed_state(self, old, new):
        self._log(state=new, before=old)
        if new == "BATTLE":
            self.memory.count("battles")
        if new == "BOSS":
            self.note(f"In the boss fight: {self.state['venue']['name']}")

    # -- battle ----------------------------------------------------------------------------------
    def _should_run(self, _):
        """Only from street battles, only alone: a boss or building must be fought through."""
        toons = [t for t in self.state.get("battle", {}).get("toons", []) if t["laff"] > 0]
        laff, most = self.state["laff"]
        return laff <= max(3, most * 0.2) and len(toons) <= 1 and not self.state.get("venue")

    def _run_away(self, _):
        self.note("Running away: laff is low")
        return "error" not in self.do("battle", action="run", seconds=200)

    def _fight(self, _):
        self.do("battle_auto", min_laff=int(max(3, self.state["laff"][1] * 0.2)), seconds=1200)
        return True

    def _stand(self, _):
        self.do("battle_auto", min_laff=0, seconds=1800)
        return True

    def _boss_round(self, _):
        result = self.do("boss_play", seconds=1500)
        if result.get("over"):
            self.look(facts=True)
        if "error" in result:
            self.do("wait_ready", seconds=10)
        return True

    def _next_floor(self, _):
        lift = next(iter(self.game.call("entities", kinds=["elevator"])), None)
        if lift is None:
            return False
        return bool(self.do("interact", ident=lift["id"]).get("changed"))

    # -- dialogs ------------------------------------------------------------------------------------
    def _dialog(self, _):
        before = self.state["phase"]
        reply = self.do("converse", seconds=60)
        if reply.get("menu"):
            return False
        return self.state["phase"] != before

    def _cancel(self, _):
        self.do("choose", option="cancel")
        if self.state["phase"] in ("quest", "purchase"):
            self.do("wait_ready", seconds=15)
        return True

    # -- exploring --------------------------------------------------------------------------------
    def _weak(self, _):
        laff, most = self.state["laff"]
        have, room, _ = self.attacks()
        return laff < max(8, most * 0.45) or have < min(6, room * 0.4)

    def _unstick(self, _):
        self.note("Nothing has changed for a while: starting over from a playground")
        self.same_since = self.clock()
        if self.goal:
            self.memory.failed(self.goal.key, 600)
        self.do("keys", keys=["reverse", "jump"], seconds=1.0)
        self.do("teleport", place="Toontown Central")
        return True

    def _idle(self, _):
        self.pause(3)
        return True

    def _victory(self, _):
        self.note("The goal is met. Going to tell Flippy.")
        if not skills.flippy(self):
            return False
        self.finished = True
        self.note("Told Flippy: the run is won!")
        self.say("I did it! My goal is complete.")
        return True

    def _should_join(self, _):
        if not self.team:
            return False
        try:
            mate = self.game.call("teammate_status", name=self.team)
        except BridgeError:
            return False        # not in the game right now: play on alone
        if mate.get("in_battle") and not mate.get("same_battle"):
            return True
        return not mate["here"] or (mate.get("distance", 0) > 60 and self.clock() < self.follow_until)

    def _join(self, _):
        self.plan = f"going to {self.team}"
        return "error" not in self.do("teammate_join", name=self.team)

    def _pursue(self, _):
        """Works on the best goal; when that fails, on the next best, three at most."""
        for _ in range(3):
            goal = self._choose_goal()
            if goal is None:
                return False
            result = skills.SKILLS[goal.skill](self, goal)
            if result == RUNNING:
                return True
            self.goal = None
            if result is False:
                self.memory.failed(goal.key)
                self.note(f"That did not work out: {self.describe(goal)}")
            else:
                self.memory.succeeded(goal.key)
                return True
            self.memory.save()
        return False

    def _choose_goal(self):
        """Keeps the goal it has unless another one has become clearly better."""
        slots = self.state["tasks_carried"][1] - self.state["tasks_carried"][0]
        found = planner.rank(planner.goals(self.facts, self.state["laff"][1], self.power(), slots),
                             self.memory, self.state.get("zone"))
        if not found:
            return None
        best = found[0]
        now = next((g for g in found if self.goal and g.key == self.goal.key), None)
        if now and now.score > best.score * 0.6:
            now.args = {**now.args, **self.goal.args}
            self.goal = now
            return now
        self.goal, self.plan = best, self.describe(best)
        self.note(f"Plan: {self.plan}")
        self._log(ranking=[[g.key, round(g.score, 2)] for g in found[:6]])
        return best

    def describe(self, goal):
        where = goal.args.get("zone") or goal.args.get("street")
        name = skills.PLACE_NAMES.get(skills.hood_of(where), "") if where else ""
        street = next((s for s, zone in planner.STREETS.items() if zone == where), None)
        return {"hunt": f"fight cogs on {street}", "building": "take over a cog building",
                "boss": f"defeat the {goal.args.get('boss')}", "treasures": f"collect treasures in {name}",
                "jokes": f"hear knock knock jokes on {street}", "trolley": f"ride the trolley in {name}",
                "fish": "go fishing", "new_task": f"get a ToonTask in {name}",
                "turn_in": f"finish a ToonTask with {goal.args.get('person') or 'an HQ officer'}",
                "restock": "get gags"}[goal.skill]

    # -- people ---------------------------------------------------------------------------------------
    def say(self, text):
        self.do("say", text=text)

    def listen(self):
        news = self.game.call("events", since=self.events_seen)
        self.events_seen = news["last"]
        for line in news["events"]:
            self._log(heard=line)
            if self.facts is None or "laff" not in self.state:
                continue
            asked = chat.understand(line, self.facts["name"], self.team)
            if asked:
                self.note(line)
                reply = chat.answer(asked[1], self)
                if reply:
                    self.game.call("say", text=reply)

    # -- the loop -------------------------------------------------------------------------------------
    def step(self):
        self.look()
        self.listen()
        state = self.machine.update(self.state)
        try:
            status = state.tree.tick(self)
        except Interrupted:
            status = RUNNING
        if status == FAILURE:
            self.pause(2)       # nothing applies: do not spin
        return state.name

    def run(self, minutes=0, stop_when_won=True):
        end = self.clock() + minutes * 60 if minutes else None
        saved = 0.0
        while not (self.finished and stop_when_won):
            if end and self.clock() > end:
                break
            self.step()
            if self.clock() - saved > 30:
                saved = self.clock()
                self.memory.save()
        self.memory.save()
        self.report()

    def report(self):
        facts = self.facts or {}
        self.out(f"Checks done: {facts.get('checked', 0)}, open: {len(facts.get('checks', []))}, "
                 f"locked: {facts.get('locked', 0)}")
        if self.memory.done:
            self.out("So far: " + ", ".join(f"{n} {what.replace('_', ' ')}" for what, n in self.memory.done.items()))
        missing = planner.left_out(facts) if facts else {}
        if missing:
            self.out("Open checks this AI cannot do yet: "
                     + ", ".join(f"{n} {what}" for what, n in missing.items()))
