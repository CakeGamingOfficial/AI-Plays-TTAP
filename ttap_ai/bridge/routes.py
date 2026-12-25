"""How Toontown's playgrounds and streets connect on foot. Panda-free."""
from collections import deque

PLACES = {
    1000: "Donald's Dock", 2000: "Toontown Central", 3000: "The Brrrgh",
    4000: "Minnie's Melodyland", 5000: "Daisy Gardens", 6000: "Acorn Acres",
    8000: "Goofy Speedway", 9000: "Donald's Dreamland", 10000: "Bossbot HQ",
    11000: "Sellbot HQ", 12000: "Cashbot HQ", 13000: "Lawbot HQ", 17000: "Golf Zone",
    1100: "Barnacle Boulevard", 1200: "Seaweed Street", 1300: "Lighthouse Lane",
    2100: "Silly Street", 2200: "Loopy Lane", 2300: "Punchline Place",
    3100: "Walrus Way", 3200: "Sleet Street", 3300: "Polar Place",
    4100: "Alto Avenue", 4200: "Baritone Boulevard", 4300: "Tenor Terrace",
    5100: "Elm Street", 5200: "Maple Street", 5300: "Oak Street",
    9100: "Lullaby Lane", 9200: "Pajama Place",
}

# From the linktunnel_* nodes in the game's DNA files.
_LINKS = [
    (1000, 1100), (1000, 1200), (1000, 1300), (1000, 6000), (1100, 2300), (1200, 5200),
    (1300, 3100), (2000, 2100), (2000, 2200), (2000, 2300), (2000, 8000), (2100, 5100),
    (2200, 4100), (3000, 3100), (3000, 3200), (3000, 3300), (3200, 4200), (4000, 4100),
    (4000, 4200), (4000, 4300), (4300, 9100), (5000, 5100), (5000, 5200), (5000, 5300),
    (6000, 17000), (9000, 9100), (9000, 9200),
    (17000, 10000), (5300, 11000), (9200, 12000), (3300, 13000),
]
LINKS = {}
for _a, _b in _LINKS:
    LINKS.setdefault(_a, []).append(_b)
    LINKS.setdefault(_b, []).append(_a)

COG_HQS = (10000, 11000, 12000, 13000)


def branch_of(zone):
    """The playground or street a zone belongs to (2514 -> 2000, 2132 -> 2100)."""
    return zone - zone % 100 if zone % 1000 < 500 else zone - 500 - (zone - 500) % 100


def hood_of(zone):
    return zone - zone % 1000


def is_interior(zone):
    return zone % 1000 >= 500


def door_block(zone):
    """Building number whose door leads into an interior zone (2514 -> 14)."""
    return zone - 500 - branch_of(zone)


def walk_route(start, goal, allowed=None):
    """Shortest list of branches from start to goal inclusive, or None.

    allowed: when given, only playgrounds in it (and their streets) may be entered.
    """
    queue, parent = deque([start]), {start: None}
    while queue:
        here = queue.popleft()
        if here == goal:
            path = []
            while here is not None:
                path.append(here)
                here = parent[here]
            return path[::-1]
        for following in LINKS.get(here, ()):
            if following in parent:
                continue
            if allowed is not None and hood_of(following) not in allowed and following != 17000:
                continue
            if following in COG_HQS and following != goal:
                continue
            parent[following] = here
            queue.append(following)
    return None


def plan(start, goal, teleports, allowed=None):
    """Best mix of one teleport and walking.

    Returns (hood to teleport to or None, [branches to walk through]).
    """
    options = []
    direct = walk_route(start, goal, allowed)
    if direct:
        options.append((len(direct) - 1, None, direct))
    for hood in teleports:
        route = walk_route(hood, goal, allowed)
        if route:
            options.append((len(route) - 0.5, hood, route))
    if not options:
        return None
    _, hood, route = min(options, key=lambda option: option[0])
    return hood, route


def find_place(name):
    """Zone id from a number or a (partial) place name."""
    if isinstance(name, int) or str(name).isdigit():
        return int(name)
    wanted = str(name).lower().replace("the ", "").strip()
    aliases = {"ttc": 2000, "dd": 1000, "dg": 5000, "mml": 4000, "mm": 4000, "tb": 3000,
               "brrrgh": 3000, "ddl": 9000, "gs": 8000, "aa": 6000, "sbhq": 11000,
               "cbhq": 12000, "lbhq": 13000, "bbhq": 10000}
    if wanted in aliases:
        return aliases[wanted]
    hits = [zone for zone, title in PLACES.items() if wanted in title.lower()]
    return hits[0] if len(hits) == 1 else None
