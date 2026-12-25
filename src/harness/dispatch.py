"""The dispatcher: a LangGraph graph with no model that fans work out to several workers at once."""

import threading
import time
from collections.abc import Callable, Sequence
from contextvars import Context
from typing import Any, TypedDict

from langgraph.graph import START, StateGraph
from langgraph.types import Send

from harness.tools.shell import STOP_CHECK_S


class Batch(TypedDict):
    items: Sequence[Any]


class Assignment(TypedDict):
    item: Any


def fan_out(batch: Batch) -> list[Send]:
    return [Send("worker", Assignment(item=item)) for item in batch["items"]]


def dispatch[T](items: Sequence[T], work: Callable[[T], None], workers: int, interrupt: Callable[[], None]) -> None:
    """Calls `work` with every item, up to `workers` at once, started in the order given.

    `work` handles what goes wrong with one item. When it raises, no further item starts, those at work end as usual,
    and the error is raised. Ctrl-C calls `interrupt` and is raised without waiting for those at work.
    """
    if workers == 1:  # in the calling thread, where Ctrl-C needs no help
        for item in items:
            work(item)
        return
    ends: list[BaseException] = []
    over = threading.Event()

    def worker(state: Assignment) -> None:
        if ends:
            return
        try:
            # an empty context, or LangGraph would make the graphs of the work a part of this one
            Context().run(work, state["item"])
        except BaseException as exc:  # raised here, it would only be seen once every item has had its turn
            ends.append(exc)

    graph = StateGraph(Batch)
    graph.add_node("worker", worker)
    graph.add_conditional_edges(START, fan_out, ["worker"])
    compiled = graph.compile()

    def run() -> None:
        try:
            compiled.invoke({"items": items}, {"max_concurrency": workers})
        except BaseException as exc:
            ends.append(exc)
        finally:
            over.set()

    try:
        # LangGraph waits for its threads before it lets Ctrl-C through, so it does not run in the calling thread
        threading.Thread(target=run, daemon=True).start()
        while not over.is_set():  # two signals at once may both reach another thread, which wakes no endless wait here
            time.sleep(STOP_CHECK_S)
    except BaseException as exc:
        ends.append(exc)
        interrupt()
        raise
    if ends:
        raise ends[0]
