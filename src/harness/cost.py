"""What a model call used and cost: the tokens and dollars of one reply. The only place a cost is computed."""

from collections.abc import Mapping
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from harness.config import Price


def call_record(model: BaseChatModel, reply: AIMessage, prices: Mapping[str, Price]) -> dict[str, Any]:
    """One model call for the trace. What is not known is None."""
    usage = reply.usage_metadata
    return {
        "model": model.name,
        "prompt_tokens": usage["input_tokens"] if usage else None,
        "completion_tokens": usage["output_tokens"] if usage else None,
        "cost": dollars(reply, prices.get(model.name or "")),
    }


def dollars(reply: AIMessage, price: Price | None) -> float | None:
    """The provider's own number if it reports one, else from the price table; None if neither is known."""
    reported = (reply.response_metadata.get("token_usage") or {}).get("cost")  # OpenRouter's `usage.cost`
    if reported is not None:
        return float(reported)
    if reply.response_metadata.get("model_provider") == "ollama":
        return 0.0
    usage = reply.usage_metadata
    if price is None or usage is None:
        return None
    return (usage["input_tokens"] * price.input + usage["output_tokens"] * price.output) / 1_000_000
