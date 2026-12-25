"""The in-game half: a tiny JSON-lines RPC server living on the game's main loop.

Everything runs on the game's main thread from one task, so handlers can touch
game objects freely. A handler is either a plain function (answers at once) or a
generator (an *action* that is resumed once per frame until it returns). One
action runs at a time; plain queries keep working while it does.

Wire format, one JSON object per line:
    -> {"id": 1, "method": "goto", "params": {...}}
    <- {"id": 1, "ok": true, "result": ...}
    <- {"id": 1, "ok": false, "error": "message"}
"""
import inspect
import json
import socket
import time
import traceback
from collections import deque


class GameError(Exception):
    """A problem worth telling the player about, not a bug."""


class Bridge:
    def __init__(self, port, handlers, on_frame=()):
        self.handlers = handlers
        self.on_frame = on_frame
        self.queue = deque()
        self.current = None      # (client, id, generator, deadline, method)
        self.clients = {}        # socket -> bytearray
        self.outgoing = {}       # socket -> bytearray
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", port))   # never reachable from outside
        self.listener.listen(4)
        self.listener.setblocking(False)
        self.port = self.listener.getsockname()[1]

    # -- main loop ----------------------------------------------------------
    def frame(self):
        self._accept()
        for client in list(self.clients):
            self._read(client)
        self._run_action()
        for hook in self.on_frame:
            try:
                hook()
            except Exception:
                traceback.print_exc()
        for client in list(self.outgoing):
            self._flush(client)

    def _run_action(self):
        if self.current is None and self.queue:
            client, request_id, method, generator, limit = self.queue.popleft()
            self.current = (client, request_id, generator, time.monotonic() + limit, method)
        if self.current is None:
            return
        client, request_id, generator, deadline, method = self.current
        try:
            if client not in self.clients:
                self._stop()
                return
            if time.monotonic() > deadline:
                self._stop()
                self._reply(client, request_id, error=f"{method} timed out")
                return
            next(generator)
        except StopIteration as done:
            self.current = None
            self._reply(client, request_id, result=done.value)
        except GameError as error:
            self.current = None
            self._reply(client, request_id, error=str(error))
        except Exception as error:
            self.current = None
            traceback.print_exc()
            self._reply(client, request_id, error=f"{type(error).__name__}: {error}")

    def _stop(self):
        generator, self.current = self.current[2], None
        generator.close()   # runs the action's finally blocks: releases keys

    def cancel(self):
        """Abort the running action and everything queued behind it."""
        stopped = []
        if self.current:
            client, request_id, _, _, method = self.current
            self._stop()
            stopped.append(method)
            self._reply(client, request_id, error=f"{method} was cancelled")
        while self.queue:
            client, request_id, method, generator, _ = self.queue.popleft()
            generator.close()
            stopped.append(method)
            self._reply(client, request_id, error=f"{method} was cancelled")
        return stopped

    # -- requests -----------------------------------------------------------
    def _dispatch(self, client, line):
        request_id = None
        try:
            request = json.loads(line)
            request_id = request.get("id")
            method, params = request["method"], request.get("params") or {}
            if method == "cancel":
                self._reply(client, request_id, result=self.cancel())
                return
            handler = self.handlers.get(method)
            if handler is None:
                raise GameError(f"unknown method {method!r}")
            try:
                inspect.signature(handler).bind(**params)
            except TypeError as error:
                raise GameError(f"bad arguments for {method}: {error}")
            outcome = handler(**params)
            if inspect.isgenerator(outcome):
                limit = float(request.get("timeout") or 180)
                self.queue.append((client, request_id, method, outcome, limit))
            else:
                self._reply(client, request_id, result=outcome)
        except GameError as error:
            self._reply(client, request_id, error=str(error))
        except Exception as error:
            traceback.print_exc()
            self._reply(client, request_id, error=f"{type(error).__name__}: {error}")

    # -- sockets ------------------------------------------------------------
    def _accept(self):
        while True:
            try:
                client, _ = self.listener.accept()
            except (BlockingIOError, OSError):
                return
            client.setblocking(False)
            self.clients[client] = bytearray()
            self.outgoing[client] = bytearray()

    def _drop(self, client):
        self.clients.pop(client, None)
        self.outgoing.pop(client, None)
        client.close()

    def _read(self, client):
        buffer = self.clients[client]
        while True:
            try:
                chunk = client.recv(65536)
            except BlockingIOError:
                break
            except OSError:
                chunk = b""
            if not chunk:
                self._drop(client)
                return
            buffer += chunk
        while b"\n" in buffer:
            line, _, rest = bytes(buffer).partition(b"\n")
            buffer[:] = rest
            if line.strip():
                self._dispatch(client, line)
            if client not in self.clients:
                return

    def _reply(self, client, request_id, result=None, error=None):
        if client not in self.outgoing:
            return
        message = {"id": request_id, "ok": error is None}
        message["result" if error is None else "error"] = result if error is None else error
        self.outgoing[client] += json.dumps(message, default=str).encode() + b"\n"

    def _flush(self, client):
        data = self.outgoing[client]
        while data:
            try:
                sent = client.send(data[:262144])
            except BlockingIOError:
                return
            except OSError:
                self._drop(client)
                return
            del data[:sent]
