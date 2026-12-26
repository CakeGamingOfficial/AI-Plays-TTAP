# AI-Plays-TTAP

A program that plays [Toontown Archipelago](https://github.com/toontown-archipelago/toontown-archipelago),
the Toontown randomizer, by itself in the real game client. It is a hand-built game AI: no language model,
no account and no fees.

- **The bridge** (`ttap_ai/bridge`) runs inside the game. It reads what is around the toon and turns
  simple commands (`travel`, `interact`, `battle`, ...) into walking and button presses. The game's files
  are not changed, and it uses no magic words or teleport cheats.
- **The AI** (`ttap_ai/ai`) is a separate program that decides what to do:
  - a **state machine** (`fsm.py`) picks the situation: exploring, battle, building, boss, fishing, riding ...
  - a **behavior tree** (`bt.py`, built in `brain.py`) picks the action for that situation
  - a **planner** (`planner.py`) weighs every open check, ToonTask and the win condition by value and time
  - a **memory** (`memory.py`) per seed sets aside what failed and tries it again later

## You need

- The Toontown Archipelago **source code**, set up so that you can start the game from its `launch` folder
  (Python 3.11 with the project's own Panda3D). The packaged release will not work.
- An Archipelago seed with a Toontown slot for the AI.

The AI itself needs nothing but Python 3.11; the game's own Python is fine.

## Play

Run both from this folder, in two terminals.

    # 1. Start the game. --servers also starts the game servers on this computer.
    python -m ttap_ai game --game-dir path/to/toontown-archipelago --servers

    # 2. Let the AI play.
    python -m ttap_ai play --ap-slot "Your Slot" --ap-address archipelago.gg:12345

If the wrong Python is found, add `--python path/to/the/games/python`. To join a server that is already
running, leave out `--servers` and pass `--server ADDRESS`.

`play` makes a toon if the slot is empty, connects it to Archipelago and starts. Ctrl+C stops it; running
`play` again continues. Everything it does is recorded in `logs/play-7300.jsonl`.

| Option of `play` | Meaning |
| --- | --- |
| `--toon 0` to `5` | Which toon slot to use |
| `--minutes N` | Stop after N minutes; without it, play until the run is won |
| `--ap-password` | Password of the multiworld |

### On Windows

Tested on Windows with the game's Panda3D package in its own Python environment. You need Python 3.11 and the file
ending in `win_amd64.whl` from the game's [Panda3D page](https://github.com/toontown-archipelago/panda3d/releases/latest).
In this folder:

    py -3.11 -m venv venv
    venv\Scripts\python -m pip install C:\path\to\panda3d-1.11.0-cp311-cp311-win_amd64.whl
    venv\Scripts\python -m pip install -r C:\path\to\toontown-archipelago\requirements.txt

Then use `venv\Scripts\python` instead of `python` everywhere here, and tell `game` to use it too:

    venv\Scripts\python -m ttap_ai game --game-dir C:\path\to\toontown-archipelago --python venv\Scripts\python.exe --servers

**A new seed needs a new toon.** The game ties a toon to one seed, so pick another `--toon` slot (or type
`~ap reset` in the game, which wipes that toon). The AI keeps a separate memory for each seed in `memory/`.

**Playing together:** people and AIs can share a multiworld and a game server, each with their own toon and
slot. Start your own game as usual, connected to the same game server, and tell the AI who you are:

    python -m ttap_ai play --ap-slot "AI Slot" --ap-address archipelago.gg:12345 --with "Your Toon's Name"

It then comes to you when you leave the area, joins your battles and helps there, and answers a few requests in
chat: *follow me*, *wait*, *continue*, *what are you doing*, *progress*, *laff*, *help*. These are fixed
phrases, not a conversation. Without `--with` it plays for itself. Ask before bringing a bot to somebody else's server.

**Several AI runs at once:** give each its own `--port`, `--player` and slot. Start the servers only once:

    python -m ttap_ai game --game-dir path/to/toontown-archipelago --servers --player ai-one --port 7300
    python -m ttap_ai game --game-dir path/to/toontown-archipelago --player ai-two --port 7301
    python -m ttap_ai play --port 7300 --ap-slot "First Slot" --ap-address archipelago.gg:12345
    python -m ttap_ai play --port 7301 --ap-slot "Second Slot" --ap-address archipelago.gg:12345

Use a terminal for each. Every run opens a game window. The runs can be in the same
multiworld or in different ones.

## Single commands

While the game is running you can send it commands yourself:

    python -m ttap_ai call status
    python -m ttap_ai call travel '{"place": "Silly Street"}'
    python -m ttap_ai call entities '{"kinds": ["cog"]}'

## Updates

The game and this program are updated separately: `git pull` in each folder. The game's files are never changed,
so there is nothing to patch again. The bridge does depend on how the game works inside, so a large game update
can break some actions until this program is updated too. It was tested with v0.21.1 Alpha. Finish a long run
before updating either one.

## What it can and cannot do yet

- **Works, tried in the real game:** treasures, ToonTasks, cog battles, gag shops, fishing, trolley, knock knock
  doors, going from place to place, and the V.P. fight from the pies to the end.
- **Being built:** the C.F.O., C.J. and C.E.O. fights and cog buildings. So **no full run has been finished yet**.
- **Not supported:** facilities (factory, mints ...), golf, racing, gardening, pet shop and Cattlelog purchases.
  The AI leaves those checks out and says so when it stops.

## Good to know

- The bridge only accepts connections from your own computer.

Run the tests with `python -m pytest tests`.
