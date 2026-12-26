"""A small behavior tree.

A tree is ticked with a context object. Leaves do at most one game action per tick (which may
take seconds), so the whole tree is asked again after every action and always reacts to what
the world looks like now.
"""
import time

SUCCESS, FAILURE, RUNNING = "success", "failure", "running"


class Node:
    def __init__(self, name=None):
        self.name = name or type(self).__name__

    def tick(self, ctx):
        raise NotImplementedError


class Condition(Node):
    """Succeeds when `test(ctx)` is true."""

    def __init__(self, name, test):
        super().__init__(name)
        self.test = test

    def tick(self, ctx):
        return SUCCESS if self.test(ctx) else FAILURE


class Action(Node):
    """Runs `run(ctx)`: False means failure, RUNNING means more to do, anything else success."""

    def __init__(self, name, run):
        super().__init__(name)
        self.run = run

    def tick(self, ctx):
        ctx.doing(self.name)
        result = self.run(ctx)
        return result if result == RUNNING else FAILURE if result is False else SUCCESS


class _Composite(Node):
    def __init__(self, name, *children):
        super().__init__(name)
        self.children = children


class Selector(_Composite):
    """Tries its children in order until one does not fail: a list of priorities."""

    def tick(self, ctx):
        for child in self.children:
            status = child.tick(ctx)
            if status != FAILURE:
                return status
        return FAILURE


class Sequence(_Composite):
    """Runs its children in order while they succeed."""

    def tick(self, ctx):
        for child in self.children:
            status = child.tick(ctx)
            if status != SUCCESS:
                return status
        return SUCCESS


class When(Sequence):
    """`When(name, test, child)`: the child, but only while the test holds."""

    def __init__(self, name, test, child):
        super().__init__(name, Condition(name, test), child)


class Invert(Node):
    def __init__(self, child):
        super().__init__(f"not {child.name}")
        self.child = child

    def tick(self, ctx):
        status = self.child.tick(ctx)
        return {SUCCESS: FAILURE, FAILURE: SUCCESS}.get(status, status)


class Cooldown(Node):
    """Fails without running the child for `seconds` after the child failed (or succeeded)."""

    def __init__(self, seconds, child, after=(FAILURE,), clock=time.monotonic):
        super().__init__(child.name)
        self.seconds, self.child, self.after, self.clock = seconds, child, after, clock
        self.until = 0.0

    def tick(self, ctx):
        if self.clock() < self.until:
            return FAILURE
        status = self.child.tick(ctx)
        if status in self.after:
            self.until = self.clock() + self.seconds
        return status
