"""An inferential sensor: a second agent that reviews finished work against a fixed rubric.

It sees only the task and the result (the diff, or the research answer), has no tools, and cannot
change anything. Agents grade their own work too kindly; a separate judge with clear criteria doesn't.
"""

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Literal

from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from harness.guides import Kind
from harness.job import KEEP_OUT_OF_NESTED, git, owns_repo, stage
from harness.models import RateLimited
from harness.tools.files import Workspace

RUBRICS: dict[Kind, list[str]] = {
    "code": [
        "Every acceptance criterion of the task is met by the change.",
        "New or changed behaviour is covered by tests.",
        "There are no unrelated changes, debug leftovers or commented-out code.",
        "The code is simple and readable; names say what things do.",
    ],
    "research": [
        "The answer addresses the question that was asked.",
        "Every claim is supported by a cited source.",
        "The answer is concise and contains no filler or speculation presented as fact.",
    ],
}

MAX_DIFF_CHARS = 12_000


@dataclass
class Review:
    verdict: Literal["approve", "reject"]
    reasons: list[str] = field(default_factory=list)
    reply: AIMessage | None = None
    """The model's reply that was read, to record what the review cost."""

    @property
    def approved(self) -> bool:
        return self.verdict == "approve"


def reviewer_prompt(kind: Kind) -> str:
    rubric = "\n".join(f"{i}. {item}" for i, item in enumerate(RUBRICS[kind], 1))
    return (
        "You are a strict reviewer. Judge the submitted work against this rubric:\n"
        f"{rubric}\n\n"
        "Reply with JSON only, no other text:\n"
        '{"verdict": "approve" or "reject", "reasons": ["what is wrong and how to fix it", ...]}\n'
        "Approve only if every rubric item holds. Reasons must be specific and actionable."
    )


_JSON = re.compile(r"\{.*\}", re.DOTALL)


def parse_review(text: str) -> Review:
    match = _JSON.search(text)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or data.get("verdict") not in ("approve", "reject"):
        return Review("reject", ["The reviewer reply was not valid JSON with a verdict; treat this as a rejection."])
    reasons = [str(r) for r in data.get("reasons") or []]
    return Review(data["verdict"], reasons)


def review(model: BaseChatModel, kind: Kind, task: str, work: str) -> Review:
    if len(work) > MAX_DIFF_CHARS:
        work = work[:MAX_DIFF_CHARS] + "\n… [cut]"
    messages = [
        SystemMessage(reviewer_prompt(kind)),
        HumanMessage(f"# Task\n{task}\n\n# Submitted work\n{work or '(no changes)'}"),
    ]
    try:
        reply = model.invoke(messages)
    except RateLimited:
        raise  # pauses the job; as a rejection the work would pass unreviewed in the end
    except ModelError as exc:
        return Review("reject", [f"The reviewer could not be reached ({exc})."])
    return replace(parse_review(reply.text), reply=reply)


def workspace_diff(ws: Workspace) -> str:
    """All changes since the last commit, including new files. The harness owns git, not the agent."""
    if not owns_repo(ws.root):
        return ""
    stage(ws.root, "--intent-to-add")
    diff = git(ws.root, "diff", "HEAD", KEEP_OUT_OF_NESTED, "--").stdout
    return os.fsencode(diff).decode(errors="replace")  # a model only takes valid text


NO_CHANGES = "You have not changed any file yet, so the task cannot be done. Make the change with the file tools."


def reviewer_gate(
    model: BaseChatModel,
    kind: Kind,
    task: str,
    work: Callable[[str], str],
    rounds: int = 2,
    on_review: Callable[[Review], None] = lambda _: None,
    on_passthrough: Callable[[], None] = lambda: None,
) -> Callable[[str], str | None]:
    """A finish gate. `work(answer)` returns what to review: the diff for code, the answer for research.

    After `rounds` rejections the work passes without another review, and `on_passthrough` is called.
    """
    rejections = 0

    def gate(answer: str) -> str | None:
        nonlocal rejections
        submitted = work(answer)
        if kind == "code" and not submitted.strip():  # nothing changed: never accept, and no model call needed
            return NO_CHANGES
        if rejections >= rounds:
            on_passthrough()
            return None
        result = review(model, kind, task, submitted)
        on_review(result)
        if result.approved:
            return None
        rejections += 1
        reasons = "\n".join(f"- {r}" for r in result.reasons) or "- (no reasons given)"
        return f"A reviewer rejected your work:\n{reasons}\n\nAddress every point, then give your final answer again."

    return gate


def all_gates(*gates: Callable[[str], str | None] | None) -> Callable[[str], str | None]:
    """Combine gates in order; the first one that objects wins. Cheap checks should come first."""
    active = [g for g in gates if g is not None]

    def gate(answer: str) -> str | None:
        for g in active:
            if (feedback := g(answer)) is not None:
                return feedback
        return None

    return gate
