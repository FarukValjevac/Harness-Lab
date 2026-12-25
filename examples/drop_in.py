"""Harness-lab parts dropped into a plain LangChain agent.

The parts in `harness.parts` are ordinary LangChain middleware, so any agent built with
`create_agent` can use them without the rest of harness-lab: loop breaking, a call budget and
tool errors handed back to the model instead of crashing the run.

Run it against your own model:

    uv run python examples/drop_in.py
"""

from typing import Any

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from harness.parts import Budget, LoopBreaker, ToolErrors


@tool
def count_words(text: str) -> int:
    """Count the words in a piece of text."""
    return len(text.split())


def build_agent(model: BaseChatModel) -> CompiledStateGraph[Any, Any, Any, Any]:
    """A plain `create_agent` with three harness-lab parts as middleware."""
    return create_agent(
        model,
        tools=[count_words],
        system_prompt="You answer questions about text. Use the count_words tool when it helps.",
        middleware=[LoopBreaker(), Budget(max_calls=10), ToolErrors()],  # type: ignore[list-item]
    )


def main() -> None:
    from langchain_openai import ChatOpenAI
    from pydantic import SecretStr

    ollama = ChatOpenAI(model="qwen2.5-coder:3b", base_url="http://localhost:11434/v1", api_key=SecretStr("unused"))
    agent = build_agent(ollama)
    result = agent.invoke({"messages": [{"role": "user", "content": "How many words are in the quick brown fox?"}]})
    print(result.get("reason") or result["messages"][-1].content)  # the reason if the budget ended the run


if __name__ == "__main__":
    main()
