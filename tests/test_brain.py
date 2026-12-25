import json
from types import SimpleNamespace as NS

import pytest

from ttap_ai.brain.agent import Agent, AgentError
from ttap_ai.brain.tools import TOOLS, Toolbox, validate
from ttap_ai.bridge import tactics
from ttap_ai.client import BridgeError


class FakeGame:
    def __init__(self, done_after=99):
        self.calls, self.done_after = [], done_after

    def call(self, method, timeout=0, **params):
        self.calls.append((method, params))
        if method == "events":
            return {"last": 3, "events": ["Flippy: hello"] if params.get("since") else []}
        if method == "progress":
            return {"goal_done": len(self.calls) > self.done_after}
        if method == "travel":
            raise BridgeError("no route")
        if method == "screenshot":
            return {"media_type": "image/jpeg", "data": "AAAA"}
        if method in ("entities", "tasks"):
            return []
        return {"phase": "walk", "laff": [15, 15]}


def reply(stop, *blocks):
    usage = NS(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    return NS(stop_reason=stop, content=list(blocks), usage=usage)


def use(name, ident="t1", **given):
    return NS(type="tool_use", name=name, id=ident, input=given)


class FakeClient:
    """Answers with prepared replies and keeps a copy of every request."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.beta = NS(messages=NS(stream=self.stream))

    def stream(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        answer = self.replies.pop(0)
        outer = self

        class Stream:
            def __enter__(self):
                return NS(get_final_message=lambda: outer.finish(answer))

            def __exit__(self, *_):
                return False
        return Stream()

    @staticmethod
    def finish(answer):
        if isinstance(answer, Exception):
            raise answer
        return answer


def agent(tmp_path, game, client, turns=0):
    return Agent(game, "m", "low", turns, tmp_path / "notes.md", tmp_path / "log.jsonl",
                 client=client, out=lambda *_: None)


def test_results_go_back_in_one_message_and_history_only_grows(tmp_path):
    client = FakeClient(reply("tool_use", use("gags", "a"), use("travel", "b", place="x")),
                        reply("tool_use", use("screenshot", "c")), reply("end_turn"))
    agent(tmp_path, FakeGame(done_after=0), client).run()
    second, third = client.requests[1]["messages"], client.requests[2]["messages"]
    assert [r["tool_use_id"] for r in second[-1]["content"]] == ["a", "b"]
    assert second[-1]["content"][1]["is_error"] is True
    assert third[:len(second)] == second
    assert third[-1]["content"][0]["content"][0]["type"] == "image"


def test_unusable_replies_never_run_tools(tmp_path):
    game = FakeGame()
    client = FakeClient(reply("max_tokens", use("say", text="cut o")), ValueError("bad json"),
                        reply("schema_enforcement_failed", use("say", text="x")), reply("max_tokens"))
    with pytest.raises(AgentError):
        agent(tmp_path, game, client).run()
    assert not any(name == "say" for name, _ in game.calls)
    assert all(len(r["messages"]) == 1 for r in client.requests)


def test_keeps_nudging_then_stops(tmp_path):
    client = FakeClient(reply("end_turn"), reply("end_turn"), reply("end_turn"))
    agent(tmp_path, FakeGame(), client).run()
    assert len(client.requests) == 3


def test_notes_survive_into_the_next_session(tmp_path):
    client = FakeClient(reply("tool_use", use("write_notes", text="Clerk is north")))
    agent(tmp_path, FakeGame(), client, turns=1).run()
    client = FakeClient(reply("end_turn"))
    agent(tmp_path, FakeGame(done_after=0), client).run()
    assert "Clerk is north" in client.requests[0]["messages"][0]["content"]


def test_every_tool_runs(tmp_path):
    samples = {"string": "1", "integer": 1, "number": 1.0, "boolean": True, "array": ["cog"]}
    for tool in TOOLS:
        given = {}
        for key, spec in tool["input_schema"]["properties"].items():
            kind = spec["type"] if isinstance(spec["type"], str) else spec["type"][0]
            given[key] = spec["enum"][0] if "enum" in spec else samples[kind]
        assert validate(tool["name"], given) is None
        content, failed = Toolbox(FakeGame(), tmp_path / "n.md").run(tool["name"], given)
        assert content and failed == (tool["name"] == "travel"), (tool["name"], content)
        json.dumps(content)


def test_teammate_is_introduced_and_reported_only_on_change(tmp_path):
    client = FakeClient(reply("tool_use", use("gags", "a")), reply("tool_use", use("gags", "b")),
                        reply("end_turn"))
    player = Agent(FakeGame(done_after=0), "m", "low", 0, tmp_path / "n.md", tmp_path / "l.jsonl",
                   client=client, out=lambda *_: None, team="Flippy")
    player.run()
    sent = client.requests[-1]["messages"]
    assert "Flippy is your teammate" in sent[0]["content"]
    assert "Teammate:" in sent[2]["content"][0]["content"]
    assert "Teammate:" not in sent[4]["content"][0]["content"]


def test_validation():
    assert "missing" in validate("travel", {})
    assert "must be" in validate("battle", {"action": "dance"})
    assert "unknown field" in validate("look", {"range": 3})
    assert "must be" in validate("fish", {"casts": True})


def gag(track, level, power, accuracy=90, hits_all=False, have=5):
    return dict(track=track, level=level, power=power, accuracy=accuracy, hits_all=hits_all, have=have)


def fight(*cogs):
    return {"cogs": [{"id": n, "hp": hp, "level": 2, **more} for n, (hp, more) in enumerate(cogs, 10)],
            "toons": [dict(id=1, me=True, laff=10, max_laff=15)]}


def test_tactics_finish_with_the_cheapest_gag():
    choice = tactics.choose(fight((6, {})), [gag("throw", 1, 6), gag("throw", 4, 30)], 15)
    assert (choice["track"], choice["level"], choice["target"]) == ("throw", 1, 10)


def test_tactics_trap_then_lure_then_run():
    kit = [gag("trap", 1, 12, 100), gag("lure", 1, 40, 70)]
    assert tactics.choose(fight((12, {})), kit, 15)["track"] == "trap"
    assert tactics.choose(fight((12, {"trapped": True})), kit, 15)["track"] == "lure"
    assert tactics.choose(fight((12, {})), [], 15) == {"action": "run"}


def test_tactics_never_drop_on_lured():
    kit = [gag("drop", 1, 10), gag("squirt", 1, 4)]
    assert tactics.choose(fight((20, {"lured": True})), kit, 15)["track"] == "squirt"


def test_each_seed_has_its_own_notes():
    from ttap_ai.__main__ import _notes_path
    args = NS(notes=None, ap_slot="Colorful Toon", toon=0)
    paths = [_notes_path(NS(call=lambda _, s=seed: {"options": {"seed": s}}), args) for seed in (1, 2)]
    assert paths[0] != paths[1] and paths[0].name == "1-Colorful_Toon.md"


def test_tactics_do_not_lure_without_a_follow_up():
    kit = [gag("trap", 1, 12, 100), gag("lure", 1, 40, 70)]
    big = dict(level=6)
    assert tactics.choose(fight((42, big)), kit, 15)["track"] == "trap"
    assert tactics.choose(fight((42, big)), [gag("lure", 1, 40, 70)], 15) == {"action": "run"}


def test_tactics_stay_with_a_teammate():
    battle = fight((42, {}))
    battle["toons"].append(dict(id=2, me=False, laff=20, max_laff=20))
    assert tactics.choose(battle, [], 15) == {"action": "pass"}
    assert tactics.choose(battle, [gag("lure", 1, 40, 70)], 15)["track"] == "lure"
    assert tactics.choose(battle, [], 4) == {"action": "run"}
