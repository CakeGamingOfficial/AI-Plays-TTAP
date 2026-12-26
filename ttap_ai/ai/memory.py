"""What the AI remembers during a run and between sessions of the same run."""
import json
import time


class Memory:
    """Failures make a goal less attractive for a while, so the AI moves on instead of
    trying the same thing for ever, and comes back later: things change as items arrive."""

    def __init__(self, path=None, clock=time.time):
        self.path, self.clock = path, clock
        self.failures = {}      # key -> [count, time of the last one]
        self.tried = {}         # key -> not again before this time
        self.done = {}          # counters for the report: battles, tasks, ...
        if path and path.exists():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.failures, self.tried = saved["failures"], saved["tried"]
                self.done = saved["done"]
            except (ValueError, KeyError, TypeError):
                pass            # a damaged file only costs some repeated attempts

    def save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_suffix(".part")
            part.write_text(json.dumps(
                {"failures": self.failures, "tried": self.tried, "done": self.done}, indent=1),
                encoding="utf-8")
            part.replace(self.path)

    def failed(self, key, seconds=120):
        count = self.failures.get(key, [0, 0])[0] + 1
        self.failures[key] = [count, self.clock()]
        self.rest(key, min(3600, seconds * 2 ** (count - 1)))

    def succeeded(self, key):
        self.failures.pop(key, None)
        self.count(key.split(":")[0])

    def rest(self, key, seconds):
        self.tried[key] = self.clock() + seconds

    def wake(self, key):
        self.tried.pop(key, None)

    def resting(self, key):
        return self.tried.get(key, 0) > self.clock()

    def trust(self, key):
        """1 for something that never failed, less for each recent failure."""
        count, when = self.failures.get(key, (0, 0))
        forgiven = (self.clock() - when) / 1800      # half an hour each
        return 0.6 ** max(0, count - forgiven)

    def count(self, what, amount=1):
        self.done[what] = self.done.get(what, 0) + amount
