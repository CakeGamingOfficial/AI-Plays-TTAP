"""The arithmetic behind the boss fights; the fights themselves need the game."""
import math

import pytest

from ttap_ai.bridge.boss import cannon_shot


@pytest.mark.parametrize("target", [(60, 40, 14), (75, 0, 28), (59, -18, 5)])
def test_a_cannon_shot_lands_on_the_chair(target):
    start = (-40, 24, 3)
    heading, angle, seconds = cannon_shot(start, target)
    way = -math.sin(math.radians(heading)), math.cos(math.radians(heading))
    up, along = math.sin(math.radians(angle)), math.cos(math.radians(angle))
    reach = 6 * along + 80 * along * seconds
    assert start[0] + way[0] * reach == pytest.approx(target[0], abs=0.5)
    assert start[1] + way[1] * reach == pytest.approx(target[1], abs=0.5)
    assert start[2] + 6 * up + 80 * up * seconds - 16 * seconds ** 2 == pytest.approx(target[2], abs=1.5)


def test_no_shot_beyond_reach():
    assert cannon_shot((0, 0, 0), (400, 0, 0)) is None
