"""Starts the game's own programs: servers (optional) and the client with the bridge."""
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


class LaunchError(Exception):
    pass


def check_game_dir(game_dir):
    path = Path(game_dir).expanduser().resolve()
    if not (path / "launch" / "launcher" / "launch.py").is_file():
        raise LaunchError(f"{path} is not a Toontown Archipelago source folder "
                          "(launch/launcher/launch.py is missing)")
    return path


def find_python(game_dir, explicit=None):
    """The Python 3.11 with the game's Panda3D: given, from PPYTHON_PATH, or ours."""
    if explicit:
        # The game runs from its own folder, so a relative path must be made absolute here.
        return str(Path(explicit).absolute()) if Path(explicit).is_file() else explicit
    system = {"Windows": "windows", "Darwin": "darwin"}.get(platform.system(), "linux")
    hint = game_dir / "launch" / system / "PPYTHON_PATH"
    if hint.is_file():
        value = hint.read_text().strip().strip('"')
        if value and (Path(value).is_file() or (game_dir / value).is_file()):
            return str(value if Path(value).is_file() else game_dir / value)
    return sys.executable


def _spawn(command, cwd, log_dir, name, env):
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / f"{name}.log", "w", encoding="utf-8") as log:
        # Windows would write the logs in a legacy encoding, where many characters are an error.
        output = {"PYTHONIOENCODING": "utf-8:replace", "PYTHONUNBUFFERED": "1"}
        return subprocess.Popen(command, cwd=cwd, env={**os.environ, **output, **env},
                                stdout=log, stderr=subprocess.STDOUT)


def start_servers(game_dir, python, log_dir):
    """Astron, the UberDOG and the district AI, on this computer only."""
    if platform.system() == "Windows":
        astron = "astrond.exe"
    elif platform.system() == "Darwin":
        astron = "astrond-arm" if platform.machine() == "arm64" else "astrond"
    else:
        astron = "astrond-linux-arm64" if platform.machine() in ("aarch64", "arm64") else "astrond-linux"
    common = {"MAX_CHANNELS": "999999", "STATESERVER": "4002", "ASTRON_IP": "127.0.0.1:7199",
              "EVENTLOGGER_IP": "127.0.0.1:7197", "WANT_ERROR_REPORTING": "false"}
    launcher = [python, "-m", "launch.launcher.launch"]
    running = [_spawn([str(game_dir / "astron" / astron), "--loglevel", "info", "config/astrond.yml"],
                      game_dir / "astron", log_dir, "astron", {})]
    time.sleep(2)
    running.append(_spawn(launcher, game_dir, log_dir, "uberdog",
                          {**common, "SERVICE_TO_RUN": "UD", "BASE_CHANNEL": "1000000"}))
    time.sleep(3)
    running.append(_spawn(launcher, game_dir, log_dir, "ai",
                          {**common, "SERVICE_TO_RUN": "AI", "BASE_CHANNEL": "401000000",
                           "DISTRICT_NAME": "Archipelago Avenue"}))
    return running


def start_client(game_dir, python, log_dir, player, server, port):
    env = {"TTOFF_LOGIN_TOKEN": player, "TTOFF_GAME_SERVER": server,
           "TTAP_BRIDGE_PORT": str(port)}
    return _spawn([python, str(HERE / "launch_client.py")], game_dir, log_dir, f"client-{port}", env)


def stop(processes):
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for process in processes:
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
