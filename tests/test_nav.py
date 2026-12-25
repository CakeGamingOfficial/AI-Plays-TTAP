import math

from ttap_ai.bridge import routes
from ttap_ai.bridge.nav import NavGrid


def floor(x0, y0, x1, y1, z=0.0, z1=None):
    z1 = z if z1 is None else z1
    return [(x0, y0, z), (x1, y0, z1), (x1, y1, z1), (x0, y1, z)]


def wall(x0, y0, x1, y1, low=0.0, high=10.0):
    return [(x0, y0, low), (x1, y1, low), (x1, y1, high), (x0, y0, high)]


def room():
    grid = NavGrid()
    grid.add_floor(floor(0, 0, 60, 60))
    return grid


def test_straight_line_is_one_leg():
    path, exact = room().find_path((5, 5, 0), (50, 50, 0))
    assert exact
    assert len(path) == 2


def test_walks_around_a_wall():
    grid = room()
    grid.add_wall(wall(0, 30, 45, 30))
    path, exact = grid.find_path((10, 10, 0), (10, 50, 0))
    assert exact
    assert max(p[0] for p in path) > 45
    for a, b in zip(path, path[1:]):
        for t in range(101):
            x, y = a[0] + (b[0] - a[0]) * t / 100, a[1] + (b[1] - a[1]) * t / 100
            assert not (abs(y - 30) < 1.0 and x < 45), "path clips the wall"


def test_unreachable_goal_gives_closest_point():
    grid = room()
    grid.add_wall(wall(0, 30, 60, 30))
    path, exact = grid.find_path((10, 10, 0), (10, 50, 0))
    assert not exact
    assert path[-1][1] < 30


def test_ramp_is_climbed_and_bridge_is_separate():
    grid = NavGrid()
    grid.add_floor(floor(0, 0, 80, 10))                   # ground
    grid.add_floor(floor(0, 20, 40, 30, 0, 12))           # ramp up
    grid.add_floor(floor(0, 9, 6, 21))                    # link to the ramp's foot
    grid.add_floor(floor(39, 0, 49, 30, 12))              # bridge over the ground
    path, exact = grid.find_path((45, 5, 0), (45, 5, 12))
    assert exact
    assert path[0][2] < 1 and path[-1][2] > 11
    assert min(p[0] for p in path) < 10


def test_wall_above_head_does_not_block():
    grid = room()
    grid.add_wall(wall(0, 30, 60, 30, low=8, high=12))
    assert grid.find_path((10, 10, 0), (10, 50, 0))[1]


def test_avoids_cogs_when_there_is_room():
    path, exact = room().find_path((5, 30, 0), (55, 30, 0), avoid=[(30, 30, 8)])
    assert exact
    for a, b in zip(path, path[1:]):
        for t in range(101):
            x, y = a[0] + (b[0] - a[0]) * t / 100, a[1] + (b[1] - a[1]) * t / 100
            assert math.hypot(x - 30, y - 30) > 6.5


def test_does_not_cross_other_triggers():
    grid = room()
    grid.add_trigger(30, 30, 6, "door_trigger_1")
    path, _ = grid.find_path((5, 30, 0), (55, 30, 0))
    for a, b in zip(path, path[1:]):
        for t in range(101):
            x, y = a[0] + (b[0] - a[0]) * t / 100, a[1] + (b[1] - a[1]) * t / 100
            assert math.hypot(x - 30, y - 30) > 4.5


def test_zone_helpers():
    assert routes.branch_of(2514) == 2000 and routes.door_block(2514) == 14
    assert routes.branch_of(2132) == 2100 and routes.branch_of(2605) == 2100
    assert routes.door_block(2605) == 5
    assert routes.hood_of(9234) == 9000
    assert routes.is_interior(2514) and not routes.is_interior(2132)


def test_links_are_symmetric_and_routes_make_sense():
    assert all(a in routes.LINKS[b] for a, nexts in routes.LINKS.items() for b in nexts)
    assert routes.walk_route(2000, 5000) == [2000, 2100, 5100, 5000]
    assert routes.walk_route(2000, 5000, allowed=[2000]) is None
    assert routes.walk_route(2000, 2300, allowed=[2000]) == [2000, 2300]


def test_plan_prefers_teleport_when_shorter():
    assert routes.plan(2300, 9200, [2000, 9000]) == (9000, [9000, 9200])
    assert routes.plan(2000, 2100, [2000]) == (None, [2000, 2100])
    assert routes.plan(None, 2100, [2000]) == (2000, [2000, 2100])
    assert routes.plan(None, 5000, [], [2000]) is None


def test_find_place_by_name():
    assert routes.find_place("silly") == 2100
    assert routes.find_place("The Brrrgh") == 3000
    assert routes.find_place("2514") == 2514
    assert routes.find_place("ttc") == 2000
    assert routes.find_place("street") is None
