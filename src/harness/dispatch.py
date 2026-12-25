"""The dispatcher: a LangGraph graph with no model that fans work out to several workers at once."""

import signal
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import Context
from functools import partial
from typing import Any, TypedDict

from langgraph.graph import START, StateGraph
from langgraph.types import Send


class Batch(TypedDict):
    items: Sequence[Any]


class Assignment(TypedDict):
    item: Any


def fan_out(batch: Batch) -> list[Send]:
    return [Send("worker", Assignment(item=item)) for item in batch["items"]]


def dispatch[T](items: Sequence[T], work: Callable[[T], None], workers: int, interrupt: Callable[[], None]) -> None:
    """Calls `work` with every item, up to `workers` at once, started in the order given.

    `work` handles what goes wrong with one item. When it raises, no further item starts, those at work end as usual,
    and the error is raised. Ctrl-C calls `interrupt`, which has to make those at work end now.
    """
    if workers == 1:  # in the calling thread, where Ctrl-C needs no help
        for item in items:
            work(item)
        return
    ends: list[BaseException] = []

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
    batch: Batch = {"items": items}
    run = partial(graph.compile().invoke, batch, {"max_concurrency": workers})
    # LangGraph waits for its threads before it lets Ctrl-C through, so it does not run in the calling thread
    with ThreadPoolExecutor(1, initializer=_leave_ctrl_c_to_the_main_thread) as pool:
        done = pool.submit(run)
        try:
            done.result()
        except BaseException as exc:
            ends.append(exc)
            interrupt()
            raise
    if ends:
        raise ends[0]


def _leave_ctrl_c_to_the_main_thread() -> None:
    """For this thread, those it starts and their programs: Ctrl-C in a terminal goes to every program at once, and
    a git command that it ends would look like a failure of the item."""
    signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGINT])
