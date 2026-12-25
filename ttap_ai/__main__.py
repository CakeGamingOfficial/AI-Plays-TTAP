"""Command line: python -m ttap_ai {game,play,call,autopilot}"""
import argparse
import json
import re
import signal
import sys
import time
from pathlib import Path

from . import launch
from .client import DEFAULT_PORT, BridgeClient, BridgeClosed, BridgeError


def _game(args):
    game_dir = launch.check_game_dir(args.game_dir)
    python = launch.find_python(game_dir, args.python)
    log_dir = Path(args.logs).resolve()
    running = []
    # Being told to stop must also stop the game and servers we started.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        if args.servers:
            print("Starting Astron, UberDOG and AI servers ...")
            running += launch.start_servers(game_dir, python, log_dir)
            _wait_for_text(log_dir / "ai.log", "District is now ready", running, 180)
        client = launch.start_client(game_dir, python, log_dir, args.player, args.server, args.port)
        running.append(client)
        print(f"Game started with {python}; logs in {log_dir}. Close the game or press Ctrl+C to stop.")
        while client.poll() is None:
            time.sleep(1)
        print(f"The game exited with code {client.returncode}.")
        return client.returncode
    except KeyboardInterrupt:
        return 0
    finally:
        launch.stop(running)


def _wait_for_text(path, text, running, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for process in running:
            if process.poll() is not None:
                raise launch.LaunchError(f"a server stopped early; see the logs next to {path}")
        if path.exists() and text in path.read_text(encoding="utf-8", errors="replace"):
            return
        time.sleep(1)
    print("The district is taking long to start; continuing anyway.", file=sys.stderr)


def _connect(args):
    return BridgeClient(args.port, wait=args.wait)


def _prepare(game, args):
    """Brings the toon into the world and onto the multiworld."""
    print("Entering the game ...")
    state = game.call("enter_game", slot=args.toon, timeout=240)
    if args.ap_slot and not state.get("connected"):
        print(f"Connecting to Archipelago as {args.ap_slot} ...")
        state = game.call("connect_archipelago", slot=args.ap_slot, address=args.ap_address,
                          password=args.ap_password)
    if not state.get("connected"):
        print("Warning: not connected to Archipelago; pass --ap-slot to connect.", file=sys.stderr)
    return state


def _notes_path(game, args):
    """Notes belong to one seed and player: what is true in one run misleads in the next."""
    if args.notes:
        return Path(args.notes)
    seed = game.call("progress").get("options", {}).get("seed", "offline")
    name = f"{seed}-{args.ap_slot or f'toon{args.toon}'}"
    return Path("notes") / (re.sub(r"[^A-Za-z0-9_-]+", "_", name) + ".md")


def _play(args):
    from .brain.agent import Agent, AgentError
    game = _connect(args)
    try:
        _prepare(game, args)
        Agent(game, model=args.model, effort=args.effort, max_turns=args.max_turns,
              notes_path=_notes_path(game, args), log_path=Path(args.log or f"logs/play-{args.port}.jsonl"),
              team=args.team).run()
    except AgentError as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. The game keeps running; start `play` again to continue.")
    finally:
        try:
            game.close()
        except OSError:
            pass
    return 0


def _autopilot(args):
    from .autopilot import run
    game = _connect(args)
    _prepare(game, args)
    try:
        run(game, minutes=args.minutes)
    except KeyboardInterrupt:
        pass
    return 0


def _call(args):
    game = _connect(args)
    params = json.loads(args.params) if args.params else {}
    result = game.call(args.method, timeout=args.timeout, **params)
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ttap_ai", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    game = commands.add_parser("game", help="start the game with the AI bridge inside")
    game.add_argument("--game-dir", required=True, help="Toontown Archipelago source folder")
    game.add_argument("--python", help="the game's Python (default: launch/<os>/PPYTHON_PATH)")
    game.add_argument("--servers", action="store_true", help="also run the game servers here")
    game.add_argument("--server", default="127.0.0.1", help="game server address")
    game.add_argument("--player", default="ai-player", help="login name; one name, one set of toons")
    game.add_argument("--logs", default="logs")
    game.add_argument("--port", type=int, default=DEFAULT_PORT)
    game.set_defaults(run=_game)

    def common(sub):
        sub.add_argument("--port", type=int, default=DEFAULT_PORT)
        sub.add_argument("--wait", type=float, default=120, help="seconds to wait for the game")

    def run_options(sub):
        common(sub)
        sub.add_argument("--toon", type=int, default=0, help="toon slot, made if empty (0-5)")
        sub.add_argument("--ap-slot", help="your slot (player) name in the multiworld")
        sub.add_argument("--ap-address", default="archipelago.gg:38281", help="host:port")
        sub.add_argument("--ap-password")

    play = commands.add_parser("play", help="let Claude play")
    run_options(play)
    play.add_argument("--model", default="claude-opus-5-6")
    play.add_argument("--effort", default="medium", choices=("low", "medium", "high", "xhigh", "max"))
    play.add_argument("--with", dest="team", metavar="TOON", help="name of a toon to play together with")
    play.add_argument("--max-turns", type=int, default=0, help="stop after this many replies (0: no limit)")
    play.add_argument("--notes", help="file for the AI's long-term notes (default: one per seed in notes/)")
    play.add_argument("--log", help="record of every action (default: logs/play-PORT.jsonl)")
    play.set_defaults(run=_play)

    auto = commands.add_parser("autopilot", help="simple scripted player, needs no API access")
    run_options(auto)
    auto.add_argument("--minutes", type=float, default=30)
    auto.set_defaults(run=_autopilot)

    call = commands.add_parser("call", help="run one bridge command by hand")
    common(call)
    call.add_argument("method")
    call.add_argument("params", nargs="?", help='JSON, e.g. \'{"place": "Silly Street"}\'')
    call.add_argument("--timeout", type=float, default=180)
    call.set_defaults(run=_call, wait=0)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (launch.LaunchError, BridgeClosed, BridgeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
