"""The planner, the behavior tree, the state machine, the memory and the chat rules."""
import pytest

from ttap_ai.ai import bt, chat, planner
from ttap_ai.ai.brain import Brain
from ttap_ai.ai.fsm import Machine, State
from ttap_ai.ai.memory import Memory

COGS = {"cc": {"name": "Cold Caller", "dept": "s", "levels": [1, 5]},
        "tm": {"name": "Telemarketer", "dept": "s", "levels": [2, 6]},
        "sc": {"name": "Short Change", "dept": "m", "levels": [1, 5]},
        "bf": {"name": "Bottom Feeder", "dept": "l", "levels": [1, 5]},
        "f": {"name": "Flunky", "dept": "c", "levels": [1, 5]},
        "tbc": {"name": "The Big Cheese", "dept": "c", "levels": [8, 12]}}
STREETS = {"2100": {"depts": {"c": 0, "l": 0, "m": 25, "s": 75}, "levels": [1, 2, 3]},
           "2200": {"depts": {"c": 0, "l": 50, "m": 50, "s": 0}, "levels": [1, 2, 3]},
           "9100": {"depts": {"c": 100, "l": 0, "m": 0, "s": 0}, "levels": [6, 7, 8, 9]}}


def facts(**changes):
    out = {"cogs": COGS, "streets": STREETS, "people": {"hq": [2520, 1507], "pets": [2522]},
           "name": "Prince Ricky", "tasks": [], "teleports": [2000], "goal_done": False,
           "goal": [{"kind": "bosses", "need": 3}], "checks": [], "checked": 5, "locked": 90}
    return {**out, **changes}


def task(**changes):
    return {"id": 7, "kind": "Cog", "done": False, "count": 3, "text": "Defeat 3 Cogs", **changes}


def best(data, laff=30, power=12, slots=0, memory=None, here=None):
    return planner.rank(planner.goals(data, laff, power, slots), memory or Memory(), here)[0]


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


# -- planner ------------------------------------------------------------------------------
def test_a_finished_task_is_turned_in_first():
    data = facts(tasks=[task(done=True, to="Flippy", to_zone=2513)],
                 checks=[["TTC Treasure 1", "PLAYGROUND_1", "Toontown Central"]])
    goal = best(data)
    assert goal.skill == "turn_in" and goal.args == {"zone": 2513, "person": "Flippy"}


def test_hunts_where_the_wanted_cogs_walk():
    data = facts(tasks=[task(dept="s")], checks=[["Cog Gallery (Cold Caller)", "GALLERY", "Cog Gallery"]])
    assert best(data).key == "hunt:2100"
    data = facts(tasks=[task(dept="l")])
    assert best(data).key == "hunt:2200"


def test_a_task_bound_to_a_street_or_playground():
    assert best(facts(tasks=[task(zone=2200)])).key == "hunt:2200"
    assert planner.in_zone(2100, 2000) and not planner.in_zone(2100, 2200)


def test_does_not_hunt_beyond_its_strength_or_access():
    data = facts(tasks=[task(cog="tbc")], teleports=[2000, 9000])
    keys = {g.key: g for g in planner.goals(data, 25, 12)}
    assert "hunt:9100" not in keys
    assert "hunt:9100" in {g.key for g in planner.goals(data, 120, 80)}
    assert "hunt:9100" not in {g.key for g in planner.goals({**data, "teleports": [2000]}, 120, 80)}


def test_boss_only_when_in_logic_and_strong_enough():
    data = facts(checks=[["Sellbot VP", "BOSS_META", "Sellbot HQ"],
                         ["Sellbot Proof Bundle 1", "BOSSES_1", "Sellbot HQ"]])
    assert not [g for g in planner.goals(data, 40, 80) if g.skill == "boss"]
    assert best(data, laff=90, power=80).key == "boss:VP"


def test_new_tasks_need_a_free_slot():
    data = facts(checks=[["TTC Task 1", "TTC_TASKS", "Toontown Central"]])
    assert not [g for g in planner.goals(data, 30, 12, 0) if g.skill == "new_task"]
    assert best(data, slots=2).args["zone"] == 2520


def test_failures_make_room_for_other_goals_and_are_forgiven():
    clock = Clock()
    memory = Memory(clock=clock)
    data = facts(checks=[["A", "PLAYGROUND_1", "Toontown Central"], ["Silly Street Joke 1", "JOKE_1", "x"]])
    first = best(data, memory=memory)
    memory.failed(first.key)
    assert best(data, memory=memory).key != first.key
    clock.now += 4000
    assert best(data, memory=memory).key == first.key


def test_reports_what_it_cannot_do():
    data = facts(checks=[["Mint", "FACILITIES", "Cashbot HQ"], ["Catalog 1", "CATALOG_1", "The Estate"],
                         ["Trolley", "TROLLEY", "Toontown Central"]])
    assert planner.left_out(data) == {"Cog facilities": 1, "the Cattlelog": 1}


def test_win_conditions_shift_the_plan():
    data = facts(goal=[{"kind": "fish", "need": 20}], checks=[["A", "PLAYGROUND_1", "Toontown Central"]])
    assert "fish:any" in {g.key for g in planner.goals(data, 30, 12)}


@pytest.mark.parametrize("laff,power,level", [(15, 99, 2), (20, 99, 3), (60, 99, 7), (137, 99, 12), (137, 8, 3)])
def test_safe_level(laff, power, level):
    assert planner.safe_level(laff, power) == level


# -- tree and machine -----------------------------------------------------------------------
class Quiet:
    def doing(self, name):
        pass


def leaf(result, log=None, name="leaf"):
    return bt.Action(name, lambda ctx: (log.append(name) if log is not None else None, result)[1])


def test_selector_and_sequence():
    log = []
    tree = bt.Selector("root", leaf(False, log, "a"), leaf(True, log, "b"), leaf(True, log, "c"))
    assert tree.tick(Quiet()) == bt.SUCCESS and log == ["a", "b"]
    log.clear()
    tree = bt.Sequence("root", leaf(True, log, "a"), leaf(bt.RUNNING, log, "b"), leaf(True, log, "c"))
    assert tree.tick(Quiet()) == bt.RUNNING and log == ["a", "b"]


def test_when_and_invert():
    assert bt.When("never", lambda c: False, leaf(True)).tick(Quiet()) == bt.FAILURE
    assert bt.Invert(leaf(False)).tick(Quiet()) == bt.SUCCESS


def test_cooldown_after_failure():
    clock, log = Clock(), []
    node = bt.Cooldown(10, leaf(False, log), clock=clock)
    node.tick(Quiet()), node.tick(Quiet())
    assert len(log) == 1
    clock.now += 11
    node.tick(Quiet())
    assert len(log) == 2


def test_machine_reports_changes_once():
    seen = []
    machine = Machine([State("A", lambda s: s == 1, None), State("B", lambda s: True, None)],
                      lambda old, new: seen.append((old, new)))
    for snapshot in (1, 1, 2, 1):
        machine.update(snapshot)
    assert seen == [(None, "A"), ("A", "B"), ("B", "A")]


def test_memory_survives_a_restart_and_a_damaged_file(tmp_path):
    path = tmp_path / "m" / "run.json"
    memory = Memory(path)
    memory.failed("boss:VP")
    memory.count("battles", 3)
    memory.save()
    again = Memory(path)
    assert again.resting("boss:VP") and again.done["battles"] == 3
    path.write_text("{broken")
    assert not Memory(path).resting("boss:VP")


def test_each_seed_has_its_own_memory():
    from types import SimpleNamespace as NS
    from ttap_ai.__main__ import _memory_path
    args = NS(ap_slot="Colorful Toon", toon=0)
    paths = [_memory_path(NS(call=lambda _, s=seed: {"seed": s}), args) for seed in (1, 2)]
    assert paths[0] != paths[1] and paths[0].name == "1-Colorful_Toon.json"


# -- chat --------------------------------------------------------------------------------------
@pytest.mark.parametrize("line,team,expected", [
    ("Buddy: follow me please", "Buddy", ("Buddy", "follow")),
    ("Stranger: follow me please", "Buddy", None),
    ("Stranger: hi Ricky", None, ("Stranger", "hello")),
    ("Buddy: how far are you?", "Buddy", ("Buddy", "progress")),
    ("[archipelago] hello Ricky", None, None),
    ("Prince Ricky: hello", None, None),
    ("Buddy: purple", "Buddy", None)])
def test_understand(line, team, expected):
    assert chat.understand(line, "Prince Ricky", team) == expected


# -- the whole brain against a pretend game ------------------------------------------------------
class Game:
    """Just enough of the bridge for the brain to live in."""

    def __init__(self, **status):
        self.calls, self.facts = [], facts()
        self.status = {"phase": "walk", "zone": 2000, "place": "Toontown Central", "position": [0, 0, 0],
                       "laff": [30, 30], "gags": [20, 20], "jellybeans": [40, 40],
                       "tasks_carried": [0, 1], **status}
        self.around, self.on, self.heard, self.gags = [], {}, [], None

    def call(self, method, timeout=0, **params):
        self.calls.append((method, params))
        if method == "events":
            heard, self.heard = self.heard, []
            return {"last": 0, "events": heard}
        if method in self.on:
            return self.on[method](**params)
        return {"status": lambda: dict(self.status), "facts": lambda: self.facts,
                "entities": lambda: [e for e in self.around if e["kind"] in params["kinds"]],
                "gags": lambda: self.gags or [{"track": "throw", "have": 5, "max": 10, "power": 12}],
                "travel": lambda: {"arrived": True}}.get(method, dict)()

    def named(self, method):
        return [params for name, params in self.calls if name == method]


def brain(game, **options):
    return Brain(game, Memory(), out=lambda text: None, sleep=lambda s: None, **options)


def test_fights_when_in_battle_and_runs_when_nearly_sad():
    game = Game(phase="battle", battle={"toons": [{"laff": 30, "me": True}]})
    assert brain(game).step() == "BATTLE" and game.named("battle_auto")
    game = Game(phase="battle", laff=[4, 30], battle={"toons": [{"laff": 4, "me": True}]})
    brain(game).step()
    assert game.named("battle") == [{"action": "run"}]


def test_boss_fights_are_fought_to_the_end():
    game = Game(phase="battle", laff=[4, 90], venue={"kind": "boss", "name": "SellbotBoss"},
                battle={"toons": [{"laff": 4, "me": True}]})
    assert brain(game).step() == "BOSS" and game.named("battle_auto") == [{"min_laff": 0}]
    game = Game(phase="finalBattle", venue={"kind": "boss", "name": "SellbotBoss"})
    brain(game).step()
    assert game.named("boss_play")


def test_tells_flippy_when_the_goal_is_met():
    game = Game()
    game.facts = facts(goal_done=True)
    game.around = [{"id": 1, "kind": "npc", "name": "Flippy", "distance": 9}]
    player = brain(game)
    player.run()
    assert player.finished and {"place": 2513} in game.named("travel") and {"ident": 1} in game.named("interact")


def test_recovers_before_anything_else():
    game = Game(laff=[6, 30])
    game.facts = facts(checks=[["A", "PLAYGROUND_1", "Toontown Central"]])
    brain(game).step()
    assert {"place": 2519} in game.named("travel") and game.named("restock")


def test_a_battle_on_the_way_interrupts_the_goal_without_blaming_it():
    game = Game()
    game.facts = facts(checks=[["A", "PLAYGROUND_1", "Toontown Central"]])

    def ambush(place):
        game.status.update(phase="battle", battle={"toons": []})
        return {"arrived": False}
    game.on["travel"] = ambush
    player = brain(game)
    player.step()
    assert not player.memory.failures and player.step() == "BATTLE"


def test_answers_a_teammate_and_waits_when_asked():
    game = Game()
    game.heard = ["Buddy: wait a second"]
    player = brain(game, team="Buddy")
    game.on["teammate_status"] = lambda name: {"here": True, "distance": 5}
    game.heard = ["Buddy: wait a second"]
    player.look()
    player.step()
    assert "wait here" in game.named("say")[0]["text"] and not game.named("travel")


def test_goes_to_a_teammate_in_battle():
    game = Game()
    game.on["teammate_status"] = lambda name: {"here": True, "distance": 90, "in_battle": True, "same_battle": False}
    brain(game, team="Buddy").step()
    assert game.named("teammate_join") == [{"name": "Buddy"}]


def test_traps_without_a_lure_are_no_weapon():
    game = Game()
    game.gags = [{"track": "trap", "have": 6, "max": 10, "power": 18}, {"track": "lure", "have": 0, "max": 10, "power": 40}]
    assert brain(game).attacks() == (0, 10, 18)
    brain(game).step()
    assert game.named("restock")
    game.gags = game.gags[:1]
    assert brain(game).power() == 0 and planner.safe_level(100, 0) == 0
