"""The agent loop: ask the model, run the tools it calls, feed the results back, repeat.

Everything that makes the agent *reliable* lives outside this file, in the harness parts
that plug in through `gate` (may the agent finish?) and `emit` (what happened?).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from harness.model import Message, Model, ModelError, RateLimited
from harness.tools import Toolbox

Status = Literal["done", "max_steps", "timeout", "model_error", "rate_limited", "reset"]

Emit = Callable[[str, dict[str, Any]], None]
Gate = Callable[[str], str | None]
"""Called with the agent's final answer. Return None to accept it, or feedback to send it back to work."""

NUDGE = "You replied with nothing. Call a tool, or give your final answer as plain text."
HANDOFF = (
    "Your context is almost full, so this session ends now and a fresh one continues your work. "
    "Write a short handoff note for it: what is done, what is left, and anything you learned "
    "(file names, errors, decisions). Reply with the note only, no tool calls."
)
REPEAT_LIMIT = 2
SAME_ANSWER = (
    "You gave the same answer again, so it will be rejected again for the same reason. "
    "Do something different first: use a tool to get what is missing, then answer."
)
STUCK = (
    "You made the same failing call {n} times in a row. It will not work. Stop and change your approach: "
    "read the relevant file first, look at the error message, or use a different tool."
)


@dataclass(frozen=True)
class Limits:
    max_steps: int = 40
    max_seconds: float = 900.0
    reset_at_tokens: int | None = None
    """End the session with a handoff note once a prompt reaches this many tokens."""


@dataclass
class RunResult:
    status: Status
    answer: str = ""
    steps: int = 0
    reason: str = ""
    messages: list[Message] = field(default_factory=list)
    last_feedback: str = ""
    """The last reason the work was sent back, so a handoff can carry the real state."""

    @property
    def ok(self) -> bool:
        return self.status == "done"


MAX_HISTORY_CHARS = 1_500
"""Long prose from the model (often repetition) is cut in the history so the context stays useful."""


def trimmed(message: Message) -> Message:
    content = message.get("content") or ""
    if len(content) <= MAX_HISTORY_CHARS:
        return message
    cut = len(content) - MAX_HISTORY_CHARS
    return {**message, "content": f"{content[:MAX_HISTORY_CHARS]}\n… [{cut} characters of your reply cut]"}


def _ignore(event: str, data: dict[str, Any]) -> None:
    pass


def run_agent(
    task: str,
    *,
    model: Model,
    tools: Toolbox,
    system: str,
    limits: Limits = Limits(),
    gate: Gate | None = None,
    emit: Emit = _ignore,
    clock: Callable[[], float] = time.monotonic,
) -> RunResult:
    messages: list[Message] = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    started = clock()
    last_failure, repeats = "", 0
    last_feedback, rejected_answer = "", ""
    emit("start", {"system": system, "task": task, "model": model.name})

    def stop(status: Status, reason: str, steps: int, answer: str = "") -> RunResult:
        emit("stop", {"status": status, "reason": reason, "steps": steps})
        return RunResult(status, answer, steps, reason, messages, last_feedback)

    for step in range(1, limits.max_steps + 1):
        if clock() - started > limits.max_seconds:
            return stop("timeout", f"time limit of {limits.max_seconds:.0f}s reached", step - 1)
        try:
            reply = model.chat(messages, tools.specs)
        except RateLimited as exc:
            return stop("rate_limited", str(exc), step - 1)
        except ModelError as exc:
            return stop("model_error", str(exc), step - 1)
        emit(
            "model",
            {
                "step": step,
                "content": reply.content,
                "tool_calls": len(reply.tool_calls),
                "prompt_tokens": reply.usage.prompt_tokens,
                "completion_tokens": reply.usage.completion_tokens,
            },
        )
        messages.append(trimmed(reply.as_message()))

        if not reply.tool_calls:
            if not reply.content.strip():
                messages.append({"role": "user", "content": NUDGE})
            else:
                feedback = gate(reply.content) if gate else None
                if feedback is None:
                    return stop("done", "final answer accepted", step, reply.content)
                emit("gate", {"step": step, "feedback": feedback})
                if reply.content.strip() == rejected_answer:  # same answer, same rejection: break the loop
                    emit("stuck", {"step": step, "repeats": 2})
                    feedback = f"{feedback}\n\n{SAME_ANSWER}"
                messages.append({"role": "user", "content": feedback})
                last_feedback, rejected_answer = feedback, reply.content.strip()
        else:
            for call in reply.tool_calls:
                result = tools.execute(call)
                emit(
                    "tool",
                    {
                        "step": step,
                        "name": call.name,
                        "arguments": call.arguments,
                        "ok": result.ok,
                        "output": result.text,
                    },
                )
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result.text})
                signature = f"{call.name}:{sorted(call.arguments.items())!r}"
                repeats = repeats + 1 if not result.ok and signature == last_failure else int(not result.ok)
                last_failure = signature if not result.ok else ""
            if repeats >= REPEAT_LIMIT:
                emit("stuck", {"step": step, "repeats": repeats})
                messages.append({"role": "user", "content": STUCK.format(n=repeats)})

        # Finish the step, then hand off before the context window overflows and the model loses the start.
        if limits.reset_at_tokens and reply.usage.prompt_tokens >= limits.reset_at_tokens:
            messages.append({"role": "user", "content": HANDOFF})
            try:
                note = model.chat(messages).content.strip()
            except ModelError as exc:
                note = f"(no handoff note: {exc})"
            emit("reset", {"step": step, "prompt_tokens": reply.usage.prompt_tokens, "note": note})
            return stop("reset", f"context reached {reply.usage.prompt_tokens} tokens", step, note)

    return stop("max_steps", f"step limit of {limits.max_steps} reached", limits.max_steps)
