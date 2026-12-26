"""The turn chosen in gag battles."""
from ttap_ai.bridge import tactics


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
