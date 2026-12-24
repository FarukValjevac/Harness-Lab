"""What a model call used and cost: the tokens and dollars of one reply. The only place a cost is computed."""

from collections.abc import Mapping
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from harness.config import Price


def call_record(model: BaseChatModel, reply: AIMessage, prices: Mapping[str, Price]) -> dict[str, Any]:
    """One model call for the trace. What is not known is None."""
    usage = reply.usage_metadata
    # no prompt is empty: an input of 0 is how LangChain passes on counts that the provider left out
    counts = (usage["input_tokens"], usage["output_tokens"]) if usage and usage["input_tokens"] else None
    prompt, completion = counts or (None, None)
    cost = dollars(reply, counts, prices.get(model.name or ""))
    return {"model": model.name, "prompt_tokens": prompt, "completion_tokens": completion, "cost": cost}


def dollars(reply: AIMessage, counts: tuple[int, int] | None, price: Price | None) -> float | None:
    """The provider's own number if it reports one, else from the price table; None if neither is known."""
    reported = (reply.response_metadata.get("token_usage") or {}).get("cost")  # OpenRouter's `usage.cost`
    if isinstance(reported, int | float):  # another provider may send something else under this name
        return float(reported)
    if reply.response_metadata.get("model_provider") == "ollama":
        return 0.0
    if price is None or counts is None:
        return None
    return (counts[0] * price.input + counts[1] * price.output) / 1_000_000
