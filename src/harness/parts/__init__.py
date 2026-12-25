"""Harness parts as LangChain middleware, reusable in any `create_agent`.

Nothing in this package imports from the rest of harness-lab, so another project can depend on
`harness.parts` alone. Each part is a middleware in the list, so the evals can measure it by
dropping it. See `examples/drop_in.py` for the smallest possible use.

What a part does is reported as a LangChain custom event ("checks", "gate", "review", ...): read them with
`on_custom_event` of a callback handler, or with `astream_events`.
"""

from harness.parts.answer_gate import AnswerGate
from harness.parts.budget import Budget
from harness.parts.check_gate import Check, CheckGate, CheckResult
from harness.parts.citations import CitationGuard
from harness.parts.context_reset import ContextReset
from harness.parts.guides import Guides
from harness.parts.loop_breaker import LoopBreaker
from harness.parts.reviewer import Reviewer
from harness.parts.screener import Screener
from harness.parts.tool_errors import ToolErrors
from harness.parts.tool_repair import ToolRepair
from harness.parts.trim_history import TrimHistory

__all__ = [
    "AnswerGate",
    "Budget",
    "Check",
    "CheckGate",
    "CheckResult",
    "CitationGuard",
    "ContextReset",
    "Guides",
    "LoopBreaker",
    "Reviewer",
    "Screener",
    "ToolErrors",
    "ToolRepair",
    "TrimHistory",
]
