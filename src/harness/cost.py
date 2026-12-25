"""What model calls used and cost, in tokens and dollars. The only place a cost is computed."""

from collections.abc import Mapping
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from harness.config import Price


class Spending:
    """Records model calls and adds up what they cost."""

    def __init__(self, prices: Mapping[str, Price] = {}, dollars: float | None = 0.0) -> None:
        self.prices = prices
        self.dollars = dollars
        """None once a call of unknown cost was made: then the sum is not known either."""

    def record(self, model: BaseChatModel, reply: AIMessage) -> dict[str, Any]:
        """The call for the trace, see `call_record`."""
        call = call_record(model, reply, self.prices)
        self.add(call["cost"])
        return call

    def add(self, cost: float | None) -> None:
        if self.dollars is not None:
            self.dollars = None if cost is None else self.dollars + cost


def call_record(model: BaseChatModel, reply: AIMessage, prices: Mapping[str, Price]) -> dict[str, Any]:
    """One model call for the trace. What is not known is None."""
    prompt, completion = counts = token_counts(reply)
    cost = 0.0 if getattr(model, "free", False) else dollars(reply, counts, prices.get(model.name or ""))
    return {"model": model.name, "prompt_tokens": prompt, "completion_tokens": completion, "cost": cost}


def token_counts(reply: AIMessage) -> tuple[int | None, int | None]:
    """Prompt and completion tokens. LangChain turns a count that the provider left out into 0."""
    usage, sent = reply.usage_metadata, reply.response_metadata.get("token_usage")
    if not usage or not usage["input_tokens"] or (sent and sent.get("completion_tokens") is None):
        return None, None
    return usage["input_tokens"], usage["output_tokens"]


def dollars(reply: AIMessage, counts: tuple[int | None, int | None], price: Price | None) -> float | None:
    """The provider's own number if it reports one, else from the price table; None if neither is known."""
    reported = (reply.response_metadata.get("token_usage") or {}).get("cost")  # OpenRouter's `usage.cost`
    if isinstance(reported, int | float):  # another provider may send something else under this name
        return float(reported)
    prompt, completion = counts
    if price is None or prompt is None or completion is None:
        return None
    read, written = cached_tokens(reply)
    cache_read = price.input if price.cache_read is None else price.cache_read
    cache_write = price.input if price.cache_write is None else price.cache_write
    fresh = prompt - read - written
    paid = fresh * price.input + read * cache_read + written * cache_write + completion * price.output
    return paid / 1_000_000


def cached_tokens(reply: AIMessage) -> tuple[int, int]:
    """How many of the prompt's tokens were read from the provider's cache, and how many written to it."""
    usage = reply.usage_metadata
    details: Mapping[str, Any] = usage.get("input_token_details") or {} if usage else {}
    written = ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")  # by lifetime, if known
    return details.get("cache_read") or 0, sum(details.get(name) or 0 for name in written)
