"""The loop that lets Claude play: model reply -> tool calls -> results -> repeat."""
import json
import time

import anthropic

from ..client import BridgeClosed
from . import prompt
from .tools import TOOLS, Toolbox

MAX_TOKENS = 16000          # compaction needs at least this much room
BETAS = ["compact-2026-01-12", "server-side-fallback-2026-07-01"]


class AgentError(Exception):
    pass


class Agent:
    def __init__(self, game, model, effort, max_turns, notes_path, log_path, client=None, out=print,
                 team=None):
        self.game = game
        self.model, self.effort, self.max_turns = model, effort, max_turns
        self.notes_path, self.log_path = notes_path, log_path
        self.client = client or anthropic.Anthropic(max_retries=5)
        self.out = out
        self.team = team
        self.toolbox = Toolbox(game, notes_path, team)
        self.messages = []
        self.tokens = {"input": 0, "cached": 0, "output": 0}

    # -- the loop -------------------------------------------------------------
    def run(self):
        notes = self.notes_path.read_text(encoding="utf-8") if self.notes_path.exists() else ""
        self._add_user(prompt.opening(json.dumps(self.game.call("status")), notes, self.team))
        turns = idle = failures = 0
        while not self.max_turns or turns < self.max_turns:
            turns += 1
            reply = self._ask()
            if reply is None or reply.stop_reason in ("schema_enforcement_failed", "max_tokens"):
                # Nothing usable: the reply is dropped and the same request sent again.
                failures += 1
                if failures >= 4:
                    raise AgentError("The model kept returning unusable replies; stopping.")
                continue
            failures = 0
            if reply.stop_reason == "refusal":
                raise AgentError("The model declined to continue. Start `play` again to resume from its notes.")
            self.messages.append({"role": "assistant", "content": reply.content})
            self._show(reply)
            if reply.stop_reason == "pause_turn":
                continue
            if reply.stop_reason == "tool_use":
                idle = 0
                self._run_tools(reply)
                continue
            if self._goal_done():
                self.out("The goal is complete!")
                break
            idle += 1
            if idle >= 3:
                self.out("The AI stopped on its own.")
                break
            self._add_user(prompt.NUDGE)
        self.out(f"Tokens used: {self.tokens['input']} new input, {self.tokens['cached']} cached input, "
                 f"{self.tokens['output']} output.")

    def _goal_done(self):
        return bool(self.game.call("progress").get("goal_done"))

    def _add_user(self, text):
        self.messages.append({"role": "user", "content": text})
        self._log("user", text)

    # -- model ------------------------------------------------------------------
    def _ask(self):
        """One request. None when the streamed reply could not be parsed."""
        try:
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=prompt.SYSTEM,
                tools=TOOLS,
                messages=self.messages,
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"},
                context_management={"edits": [{"type": "compact_20260112"}]},
                betas=BETAS,
                fallbacks="default",
            ) as stream:
                reply = stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise AgentError("No valid Anthropic credentials: run `ant auth login` or set "
                             "ANTHROPIC_API_KEY.") from error
        except anthropic.NotFoundError as error:
            raise AgentError(f"Model {self.model!r} is not available to this account.") from error
        except anthropic.RateLimitError as error:
            raise AgentError("Rate limited even after retries; try again later.") from error
        except anthropic.APIStatusError as error:
            raise AgentError(f"The API refused the request ({error.status_code}): {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise AgentError(f"Could not reach the API: {error}") from error
        except TypeError as error:
            # How the SDK reports that no credentials were found at all.
            if "authentication" not in str(error):
                raise
            raise AgentError("No Anthropic credentials found: run `ant auth login` or set "
                             "ANTHROPIC_API_KEY.") from error
        except ValueError:
            return None
        usage = reply.usage
        self.tokens["input"] += usage.input_tokens + (usage.cache_creation_input_tokens or 0)
        self.tokens["cached"] += usage.cache_read_input_tokens or 0
        self.tokens["output"] += usage.output_tokens
        return reply

    # -- tools --------------------------------------------------------------------
    def _run_tools(self, reply):
        results = []
        for block in reply.content:
            if block.type != "tool_use":
                continue
            self.out(f"  > {block.name} {json.dumps(block.input, ensure_ascii=False)}")
            try:
                content, failed = self.toolbox.run(block.name, block.input)
            except BridgeClosed as error:
                raise AgentError(f"{error} Start the game again, then `play` to resume.") from error
            text = content if isinstance(content, str) else "[screenshot]"
            self.out("    " + text[:300].replace("\n", "\n    "))
            self._log("tool", {"name": block.name, "input": block.input, "result": text, "error": failed})
            result = {"type": "tool_result", "tool_use_id": block.id, "content": content}
            if failed:
                result["is_error"] = True
            results.append(result)
        self.messages.append({"role": "user", "content": results})

    # -- reporting ------------------------------------------------------------------
    def _show(self, reply):
        for block in reply.content:
            text = {"text": "text", "thinking": "thinking"}.get(block.type)
            text = getattr(block, text, "") if text else ""
            if text and text.strip():
                self.out(f"{'AI' if block.type == 'text' else 'AI (thinking)'}: {text.strip()}")
                self._log(block.type, text.strip())

    def _log(self, kind, data):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                  "data": data}, ensure_ascii=False) + "\n")
