"""The tools the model sees, and how each maps onto the bridge."""
import json

from ..client import BridgeError

ID = {"type": ["integer", "string"], "description": "Entity id from look()"}


def _tool(name, description, properties=None, required=()):
    return {"name": name, "description": description, "eager_input_streaming": True,
            "input_schema": {"type": "object", "properties": properties or {},
                             "required": list(required), "additionalProperties": False}}


TOOLS = [
    _tool("look", "See your status, tasks and what is around you: NPCs, cogs, doors, tunnels, treasures, "
                  "fishing docks, elevators, with ids and distances in feet.",
          {"radius": {"type": "number", "description": "Feet, default 150"},
           "kinds": {"type": "array", "items": {"type": "string"},
                     "description": "Only these kinds, e.g. [\"cog\", \"door\"]"}}),
    _tool("progress", "Archipelago progress: your goal, items received, every check that is in logic "
                      "right now, and the options of this run. Long; use it to plan, not every turn."),
    _tool("travel", "Go to a playground, street or building by teleport, tunnels and doors. The usual way "
                    "to get anywhere. Stops early if a cog pulls you into a battle; call it again after.",
          {"place": {"type": ["string", "integer"],
                     "description": "Place name (\"Silly Street\") or zone id such as a task's return_zone"}},
          ["place"]),
    _tool("goto", "Walk to an entity or to coordinates in the current area.",
          {"id": ID, "x": {"type": "number"}, "y": {"type": "number"},
           "avoid_cogs": {"type": "boolean", "description": "Default true"}}),
    _tool("interact", "Walk to an entity and use it: talk to an NPC, start a battle with a cog or join one, "
                      "enter a door or tunnel, board an elevator or trolley, pick up a treasure, "
                      "sit on a fishing dock, touch a knock knock door, barrel or button.",
          {"id": ID}, ["id"]),
    _tool("choose", "Pick an option of the task or shop menu an NPC offered, and continue the conversation. "
                    "A task menu that timed out is reopened for you.",
          {"option": {"type": "string", "description": "Option number, button id or text, or \"cancel\""}}, ["option"]),
    _tool("restock", "Refill gags and laff at a gag clerk (inside a Gag Shop) for jellybeans.",
          {"powerful": {"type": "boolean", "description": "Prefer strong gags over a balanced set"}}),
    _tool("gags", "Your gags: stock, power, accuracy, and whether each hits all cogs."),
    _tool("battle", "Choose your battle turn, then watch the round and see the result. "
                    "attack needs track and level, plus target when a single cog or toon must be picked. "
                    "auto plays the whole battle with simple built-in tactics, saving time in easy fights, "
                    "and hands back when laff falls to min_laff. When you take too long a turn is played "
                    "for you.",
          {"action": {"type": "string", "enum": ["attack", "auto", "pass", "run", "fire"]},
           "min_laff": {"type": "integer", "description": "For auto, default a third of your laff"},
           "track": {"type": "string",
                     "enum": ["toonup", "trap", "lure", "sound", "throw", "squirt", "drop"]},
           "level": {"type": "integer", "description": "1 (weakest) to 7"},
           "target": {"type": "integer", "description": "id of the cog or toon"}}, ["action"]),
    _tool("fish", "Cast repeatedly. Sit on a fishing dock with interact first; each cast costs jellybeans.",
          {"casts": {"type": "integer", "description": "1 to 40, default 10"}}),
    _tool("stop_fishing", "Leave the fishing dock."),
    _tool("say", "Chat. Text starting with ! is an Archipelago command, e.g. \"!hint Silly Street\".",
          {"text": {"type": "string"}}, ["text"]),
    _tool("read_screen", "All text and pressable buttons on screen, with ids. For any menu, dialog, "
                         "minigame or book page that has no tool of its own."),
    _tool("click", "Press a button found with read_screen.",
          {"button": {"type": "string", "description": "Button id or text"}}, ["button"]),
    _tool("type_text", "Type into a text box found with read_screen and press Enter.",
          {"box": {"type": "string"}, "text": {"type": "string"}}, ["box", "text"]),
    _tool("teammate", "Go to another player, by walking or by teleporting as from the friends list, and "
                      "join their battle if they are in one.",
          {"name": {"type": "string", "description": "Their toon's name; default: your teammate"}}),
    _tool("keys", "Hold movement keys, for minigames, facilities and bosses, or when stuck. "
                  "forward, reverse, turnLeft, turnRight, jump; other names are sent as key presses.",
          {"keys": {"type": "array", "items": {"type": "string"}},
           "seconds": {"type": "number", "description": "0.05 to 10, default 0.5"}}, ["keys"]),
    _tool("screenshot", "A picture of the game. Use when the structured view does not explain things."),
    _tool("wait", "Wait for elevators, loading or cutscenes until there is something to decide.",
          {"seconds": {"type": "number", "description": "At most this long, default 60"}}),
    _tool("write_notes", "Replace your long-term notes. They survive restarts and are shown to you at the "
                         "start of a session: plans, places worked out, what failed.",
          {"text": {"type": "string"}}, ["text"]),
]
SCHEMAS = {tool["name"]: tool["input_schema"] for tool in TOOLS}
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}


def validate(name, given):
    """Error text for bad input, or None. Streamed inputs arrive unchecked."""
    schema = SCHEMAS.get(name)
    if schema is None:
        return f"there is no tool {name!r}"
    if not isinstance(given, dict):
        return "input must be an object"
    for key in schema["required"]:
        if key not in given:
            return f"missing {key!r}"
    for key, value in given.items():
        spec = schema["properties"].get(key)
        if spec is None:
            return f"unknown field {key!r}; expected {sorted(schema['properties'])}"
        kinds = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        if not any(isinstance(value, _TYPES[k]) and (k == "boolean" or not isinstance(value, bool))
                   for k in kinds):
            return f"{key!r} must be {' or '.join(kinds)}"
        if "enum" in spec and value not in spec["enum"]:
            return f"{key!r} must be one of {spec['enum']}"
    return None


class Toolbox:
    """Runs tool calls against the game."""

    def __init__(self, game, notes_path, team=None):
        self.game = game
        self.team, self.team_seen = team, None
        self.notes_path = notes_path
        self.seen_events = game.call("events")["last"]
        game.call("reflex", on=True)

    def run(self, name, given):
        """Returns (content for the tool_result, is_error)."""
        problem = validate(name, given)
        if problem:
            return f"Invalid input: {problem}", True
        try:
            result = getattr(self, f"_{name}", None)
            result = result(**given) if result else self.game.call(name, **given)
            failed = False
        except BridgeError as error:
            result, failed = f"Error: {error}", True
        if isinstance(result, dict) and result.get("media_type"):
            return [{"type": "image", "source": {"type": "base64", **result}}], False
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False,
                                                                separators=(",", ":"))
        return text + self._team_news() + self._news(), failed

    def _teammate(self, name=None):
        name = name or self.team
        if not name:
            raise BridgeError("say which player: name is missing")
        return self.game.call("teammate_join", name=name)

    def _team_news(self):
        """One line about the teammate, only when something about them changed."""
        if not self.team:
            return ""
        try:
            state = self.game.call("teammate_status", name=self.team)
        except BridgeError as error:
            state = {"problem": str(error)}
        seen = {k: v for k, v in state.items() if k != "distance" or v > 40}
        if "distance" in seen:
            seen["distance"] = "far"
        if seen == self.team_seen:
            return ""
        self.team_seen = seen
        return "\n\nTeammate: " + json.dumps(state, ensure_ascii=False, separators=(",", ":"))

    def _news(self):
        news = self.game.call("events", since=self.seen_events)
        self.seen_events = news["last"]
        lines = news["events"][-25:]
        return "\n\nHeard since last time:\n" + "\n".join(f"- {line}" for line in lines) if lines else ""

    def _look(self, radius=150, kinds=None):
        out = {"status": self.game.call("status")}
        if out["status"]["phase"] in ("starting", "loading", "choose_toon", "make_a_toon", "minigame", "minigame_shop"):
            return out
        out["tasks"] = self.game.call("tasks")
        around = self.game.call("entities", radius=radius, kinds=kinds)
        out["around"] = around[:50]
        if len(around) > 50:
            out["more"] = f"{len(around) - 50} more; narrow with kinds or radius"
        return out

    def _travel(self, place):
        return self.game.call("travel", place=place, timeout=600)

    def _goto(self, **given):
        return self.game.call("goto", timeout=240, **given)

    def _interact(self, id):
        return self.game.call("interact", ident=id, timeout=400)

    def _choose(self, option):
        return self.game.call("choose", option=option)

    def _battle(self, action, track=None, level=None, target=None, min_laff=None):
        if action == "auto":
            if min_laff is None:
                min_laff = self.game.call("status").get("laff", [0, 15])[1] // 3
            return self.game.call("battle_auto", min_laff=min_laff, timeout=1200)
        if action == "attack" and (track is None or level is None):
            raise BridgeError("attack needs track and level")
        return self.game.call("battle", action=action, track=track, level=level, target=target,
                              timeout=300)

    def _fish(self, casts=10):
        return self.game.call("fish", casts=casts, timeout=60 + 45 * casts)

    def _read_screen(self):
        return self.game.call("ui")

    def _click(self, button):
        return {**self.game.call("click", target=button), "now": self.game.call("status")["phase"]}

    def _type_text(self, box, text):
        return self.game.call("type", target=box, text=text)

    def _wait(self, seconds=60):
        seconds = max(1, min(300, seconds))
        return self.game.call("wait_ready", seconds=seconds, timeout=seconds + 30)

    def _write_notes(self, text):
        self.notes_path.parent.mkdir(parents=True, exist_ok=True)
        self.notes_path.write_text(text, encoding="utf-8")
        return "Saved."
