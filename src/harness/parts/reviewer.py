"""An inferential sensor: a second agent that reviews finished work against a fixed rubric.

It sees only the task and the result (the diff, or the research answer), has no tools, and cannot
change anything. Agents grade their own work too kindly; a separate judge with clear criteria doesn't.
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal, NotRequired

from langchain_core.callbacks import dispatch_custom_event
from langchain_core.exceptions import ModelConnectionError, ModelError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.runtime import Runtime

from harness.parts.answer_gate import AnswerGate, GateState

Kind = Literal["code", "research"]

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


def reviewer_prompt(rubric: Sequence[str]) -> str:
    numbered = "\n".join(f"{i}. {item}" for i, item in enumerate(rubric, 1))
    return (
        "You are a strict reviewer. Judge the submitted work against this rubric:\n"
        f"{numbered}\n\n"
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


def review(model: BaseChatModel, rubric: Sequence[str], task: str, work: str) -> Review:
    if len(work) > MAX_DIFF_CHARS:
        work = work[:MAX_DIFF_CHARS] + "\n… [cut]"
    messages = [
        SystemMessage(reviewer_prompt(rubric)),
        HumanMessage(f"# Task\n{task}\n\n# Submitted work\n{work}"),
    ]
    try:
        reply = model.invoke(messages)
    except (ModelRateLimitError, ModelConnectionError):
        raise  # worth another try later; as a rejection the work would pass unreviewed in the end
    except ModelError as exc:
        return Review("reject", [f"The reviewer could not be reached ({exc})."])
    return replace(parse_review(reply.text), reply=reply)


NOTHING_TO_REVIEW: dict[Kind, str] = {
    "code": "You have not changed any file yet, so the task cannot be done. Make the change with the file tools.",
    "research": "Your answer is empty. Answer the question.",
}


class ReviewState(GateState):
    """How often the reviewer has rejected the work in this run."""

    review_rejections: NotRequired[int]


class Reviewer(AnswerGate[ReviewState]):
    """The agent may only finish when a second model approves its work.

    `work(answer)` returns what to review: a diff for code; by default the answer itself. `rubric` lists what must
    hold, by default the points in `RUBRICS` for the `kind`. After `rounds` rejections the work passes without another
    review. `call_record(reply)` describes the reviewer's model call in the "review" event, for example its cost.
    """

    state_schema = ReviewState

    def __init__(
        self,
        model: BaseChatModel,
        task: str,
        *,
        kind: Kind = "code",
        rubric: Sequence[str] = (),
        work: Callable[[str], str] = lambda answer: answer,
        rounds: int = 2,
        call_record: Callable[[AIMessage], dict[str, Any] | None] = lambda reply: None,
    ) -> None:
        super().__init__()
        self.model = model
        self.task = task
        self.kind: Kind = kind
        self.rubric = rubric or RUBRICS[kind]
        self.work = work
        self.rounds = rounds
        self.call_record = call_record

    def before_agent(self, state: ReviewState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return {**(super().before_agent(state, runtime) or {}), "review_rejections": 0}

    def judge(self, answer: str, state: ReviewState) -> dict[str, Any] | None:
        submitted = self.work(answer)
        if not submitted.strip():  # nothing changed: never accept, and no model call needed
            return {"last_feedback": NOTHING_TO_REVIEW[self.kind]}
        rejections = state.get("review_rejections", 0)
        if rejections >= self.rounds:
            dispatch_custom_event("review_passthrough", {"rounds": self.rounds})
            return None
        result = review(self.model, self.rubric, self.task, submitted)
        call = self.call_record(result.reply) if result.reply else None
        dispatch_custom_event("review", {"verdict": result.verdict, "reasons": result.reasons, "call": call})
        if result.approved:
            return None
        reasons = "\n".join(f"- {r}" for r in result.reasons) or "- (no reasons given)"
        return {
            "last_feedback": f"A reviewer rejected your work:\n{reasons}\n\n"
            "Address every point, then give your final answer again.",
            "review_rejections": rejections + 1,
        }
