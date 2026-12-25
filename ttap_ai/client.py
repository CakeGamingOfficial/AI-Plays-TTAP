"""Talks to the bridge running inside the game."""
import json
import os
import socket
import time

DEFAULT_PORT = int(os.environ.get("TTAP_BRIDGE_PORT", "7300"))


class BridgeError(Exception):
    """The game refused or failed the request; the message says why."""


class BridgeClosed(Exception):
    """The game went away."""


class BridgeClient:
    def __init__(self, port=DEFAULT_PORT, wait=0.0):
        deadline = time.monotonic() + wait
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError as error:
                if time.monotonic() >= deadline:
                    raise BridgeClosed(
                        f"No game is listening on port {port}. Start it with `python -m ttap_ai game`."
                    ) from error
                time.sleep(1)
        self.reader = self.sock.makefile("rb")
        self.next_id = 0

    def call(self, method, timeout=180, **params):
        self.next_id += 1
        request = {"id": self.next_id, "method": method, "params": params, "timeout": timeout}
        # The game stops the action itself; the margin covers slow frames and loads.
        self.sock.settimeout(timeout + 60)
        try:
            self.sock.sendall(json.dumps(request).encode() + b"\n")
            while True:
                line = self.reader.readline()
                if not line:
                    raise BridgeClosed("The game closed the connection.")
                reply = json.loads(line)
                if reply["id"] == self.next_id:
                    break
        except OSError as error:
            raise BridgeClosed(f"Lost the game: {error}") from error
        if not reply["ok"]:
            raise BridgeError(reply["error"])
        return reply["result"]

    def close(self):
        self.reader.close()
        self.sock.close()
