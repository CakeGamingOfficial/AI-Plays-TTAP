# AI-Plays-TTAP

Lets Claude play a run of [Toontown Archipelago](https://github.com/toontown-archipelago/toontown-archipelago),
the Toontown randomizer, in the real game client.

- **The bridge** (`ttap_ai/bridge`) runs inside the game. It reads what is around the toon and turns
  simple commands (`travel`, `interact`, `battle`, ...) into walking and button presses. The game's files
  are not changed, and it uses no magic words or teleport cheats.
- **The brain** (`ttap_ai/brain`) is a separate program. Claude looks at the game, decides, and calls
  those commands until the goal is complete.

## You need

- The Toontown Archipelago **source code**, set up so that you can start the game from its `launch` folder
  (Python 3.11 with the project's own Panda3D). The packaged release will not work.
- Access to the Claude API. It is billed by use, and a full run is long: thousands of decisions.
- An Archipelago seed with a Toontown slot for the AI.

Install the brain's one dependency in Python 3.11 (the game's own Python is fine):

    python -m pip install -r requirements.txt
    ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart

## Play

Run both from this folder, in two terminals.

    # 1. Start the game. --servers also starts the game servers on this computer.
    python -m ttap_ai game --game-dir path/to/toontown-archipelago --servers

    # 2. Let Claude play.
    python -m ttap_ai play --ap-slot "Your Slot" --ap-address archipelago.gg:12345

If the wrong Python is found, add `--python path/to/the/games/python`. To join a server that is already
running, leave out `--servers` and pass `--server ADDRESS`.

`play` makes a toon if the slot is empty, connects it to Archipelago and starts. Ctrl+C stops it; running
`play` again continues. Everything it does is recorded in `logs/play-7300.jsonl`.

| Option of `play` | Meaning |
| --- | --- |
| `--toon 0` to `5` | Which toon slot to use |
| `--model`, `--effort` | Another Claude model, or how hard it thinks (`low` is cheaper) |
| `--max-turns N` | Stop after N replies, to limit cost |
| `--ap-password` | Password of the multiworld |

### On Windows

Install the game's [Panda3D build](https://github.com/toontown-archipelago/panda3d/releases/latest) and start the
game once with its own scripts in `launch\windows`, which installs what it needs. Then close it, servers included,
and use the game's Python for everything here. Adjust the path if you installed Panda3D elsewhere:

    C:\Panda3D-1.11.0-x64\python\ppython.exe -m pip install -r requirements.txt
    C:\Panda3D-1.11.0-x64\python\ppython.exe -m ttap_ai game --game-dir C:\path\to\toontown-archipelago --servers
    C:\Panda3D-1.11.0-x64\python\ppython.exe -m ttap_ai play --ap-slot "Your Slot" --ap-address archipelago.gg:12345

This program was tested on Linux only. Windows should work but has not been tried.

**A new seed needs a new toon.** The game ties a toon to one seed, so pick another `--toon` slot (or type
`~ap reset` in the game, which wipes that toon). The AI keeps separate notes for each seed in `notes/`.

**Playing together:** people and AIs can share a multiworld and a game server, each with their own toon and
slot. Start your own game as usual, connected to the same game server, and tell the AI who you are:

    python -m ttap_ai play --ap-slot "AI Slot" --ap-address archipelago.gg:12345 --with "Your Toon's Name"

It then stays near you, teleports to you when you leave, joins your battles, heals you, and listens to your
chat. Without `--with` it plays for itself. Ask before bringing a bot to somebody else's server.

**Several AI runs at once:** give each its own `--port`, `--player` and slot. Start the servers only once:

    python -m ttap_ai game --game-dir path/to/toontown-archipelago --servers --player ai-one --port 7300
    python -m ttap_ai game --game-dir path/to/toontown-archipelago --player ai-two --port 7301
    python -m ttap_ai play --port 7300 --ap-slot "First Slot" --ap-address archipelago.gg:12345
    python -m ttap_ai play --port 7301 --ap-slot "Second Slot" --ap-address archipelago.gg:12345

Use a terminal for each. Every run opens a game window and is billed separately. The runs can be in the same
multiworld or in different ones.

## Check your setup without the API

    python -m ttap_ai autopilot --ap-slot "Your Slot" --ap-address localhost:38281 --minutes 10

This is a simple scripted player that does tasks and fights weak cogs. It cannot finish a run. You can also
send single commands while the game is running:

    python -m ttap_ai call status
    python -m ttap_ai call travel '{"place": "Silly Street"}'
    python -m ttap_ai call entities '{"kinds": ["cog"]}'

## Updates

The game and this program are updated separately: `git pull` in each folder. The game's files are never changed,
so there is nothing to patch again. The bridge does depend on how the game works inside, so a large game update
can break some actions until this program is updated too. It was tested with v0.21.1 Alpha. Finish a long run
before updating either one.

## Good to know

- Battle turns are timed. If Claude is still thinking when time runs out, a simple built-in move is played.
- Cog buildings, facilities, bosses, minigames, golf and racing have no dedicated commands. The AI has to
  manage there with screenshots, on-screen buttons and movement keys.
- The bridge only accepts connections from your own computer.

Run the tests with `python -m pytest tests`.
