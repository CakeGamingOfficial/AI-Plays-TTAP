"""The state machine: which situation the toon is in, each with its own behavior tree."""


class State:
    """`applies(snapshot)` says whether the game is in this state; `tree` is what to do in it."""

    def __init__(self, name, applies, tree):
        self.name, self.applies, self.tree = name, applies, tree


class Machine:
    """The game, not the AI, decides most transitions (a cog can walk into the toon at any
    moment), so the state is read from every new snapshot: the first state that applies wins."""

    def __init__(self, states, on_change=lambda old, new: None):
        self.states, self.on_change = states, on_change
        self.current = None
        self.ticks_here = 0

    def update(self, snapshot):
        state = next(s for s in self.states if s.applies(snapshot))
        if state is not self.current:
            self.on_change(self.current and self.current.name, state.name)
            self.current, self.ticks_here = state, 0
        self.ticks_here += 1
        return state

    def tick(self, ctx):
        return self.update(ctx.state).tree.tick(ctx)
