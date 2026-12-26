"""Improving the harness, one round at a time: the round itself, and the rule that keeps a new version or rolls it back.

A round is a LangGraph graph: measure the version in use, then let the improver call one tool after the other. Both of
its proposals stop the graph at an interrupt until a person decides. No model has a say in the rule.

A proposal, the decision on it and the verdict are each saved before the step that acts on them, so a stop at any moment
neither loses nor repeats one.
"""

import hashlib
import json
import time
import tomllib
from collections.abc import Callable
from contextvars import Context
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from difflib import unified_diff
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, TypedDict, cast, get_args

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    messages_from_dict,
    messages_to_dict,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from harness.agent import Emit
from harness.checkpoint import open_checkpoint
from harness.config import Config, Role, parse_config
from harness.cost import Spending
from harness.fence import ImproveSettings, refused_settings
from harness.grading import Split
from harness.improve_code import (
    CODER_CHANGED_NOTHING,
    PARTS,
    change_code,
    changed_session,
    clean_commit,
    code_runner,
    coder_config,
    committed,
    fenced_parts,
    part_files,
    refuse_other_code,
    refuse_without_sandbox,
    run_checks,
    write_pull_request,
)
from harness.improver import FAILED, Averages, Study, first_call, improver, improver_tools, instructions
from harness.parts.tool_repair import argument_error, repaired
from harness.parts.tools import ToolError, problems
from harness.purse import Cost, Purse, TooExpensive, spent, unpriced
from harness.results import MEASURES, RULED, UNGRADED, Outcome, average
from harness.rounds import NOTHING_TO_PROPOSE, Bench, Lab, RoundError, following
from harness.tools.shell import Runner
from harness.trace import Tracer, fan_out, run_meta

LESS_IS_BETTER = {"dollars_per_task", "minutes_per_task"}


@dataclass(frozen=True)
class Verdict:
    kept: bool
    reasons: list[str]
    """A sentence for each thing that decided it, and for each measure that could not be compared."""


def verdict(before: list[Outcome], after: list[Outcome], settings: ImproveSettings) -> Verdict:
    """Whether the version with the runs `after` replaces the one with the runs `before`, all on held-out tasks.

    It has to meet the objectives, get better by more than the noise in at least one measure and worse by more than the
    tolerance in none. What is known for only one of them counts against the new one, since it may be worse.
    """
    if not after or {o.task for o in before} != {o.task for o in after}:
        raise ValueError("two versions can only be compared on the same tasks")
    objectives, noise, tolerance = (
        table.model_dump() for table in (settings.objectives, settings.noise, settings.tolerance)
    )
    against: list[str] = []
    better: list[str] = []
    notes: list[str] = []
    if missing := sum(o.grade == UNGRADED for o in [*before, *after]):  # the averages would cover different answers
        against.append(f"judge_score: the judge could not grade {missing} of the answers")
    for name, measure in RULED.items():
        old, new = average(before, measure), average(after, measure)
        if old is None or new is None:
            if (old is None) == (new is None):
                notes.append(f"{name}: measured for neither version")
            else:
                which = "the version in use" if old is None else "the new version"
                against.append(f"{name}: not known for {which}")
            continue
        show = MEASURES[measure].show
        if name in objectives and _rounded(new) < objectives[name]:
            against.append(f"{name}: {show(new)} is below the objective of {show(objectives[name])}")
        change = f"{name}: {show(old)} to {show(new)}"
        gain = _rounded(old - new if name in LESS_IS_BETTER else new - old)
        if gain > noise[name]:
            better.append(f"{change}, better by more than the noise ({show(noise[name])})")
        if gain < -tolerance[name]:
            against.append(f"{change}, worse by more than the tolerance ({show(tolerance[name])})")
    if not better:
        against.append("no measure is better by more than its noise")
    return Verdict(not against, [*against, *better, *notes])


def _rounded(value: float) -> float:
    """Without the last digits of floating-point numbers, in which 0.65 - 0.6 is more than 0.05."""
    return round(value, 9)


HELD_OUT_RUNS = 2
"""How often each held-out task runs per version. The tasks to study run once."""
MAX_REPLIES = 60
"""Ends the round of an improver that gets nowhere."""
THREAD: RunnableConfig = {"configurable": {"thread_id": "round"}, "recursion_limit": 3 * MAX_REPLIES}
TOO_EXPENSIVE = "could not be measured within the round's limit"
"""The improver reads this, so it has no numbers: an estimate can come from a single held-out task."""
MAX_REPEATS = 3
"""So many proposals in a row that are the same, or change nothing, end the round."""
REFUSED = "refused, and nobody was asked: "
CHANGES_NOTHING = "it changes nothing"
EMPTY = {f"error: {REFUSED}{CHANGES_NOTHING}", f"error: {CODER_CHANGED_NOTHING}"}
"""The answers to a proposal that changes nothing."""
APPROVED = "Approved as "
PROPOSALS = {"propose_change", "propose_recipe"}
DESCRIBE = {"changed", "why"}
"""The arguments that only describe a proposal. The others are what it changes."""
BEGIN = "Begin the round. Go on with one tool call at a time until the round is over."
GO_ON = "Nothing was done, because you called no tool. Call exactly one."


class State(TypedDict, total=False):
    """A round as it is saved after every step. Plain values, so the file never makes the harness load a class."""

    started: str
    study: Literal["eval", "tiny"]
    """The split with the tasks that the improver may study."""
    level: Literal["config", "code"]
    """What the round improves. Missing in a round from before there was a choice."""
    commit: str
    """At level code: the commit that every change starts from."""
    version: str
    settings: str
    rules: str
    """The version in use when the round began, and the text of its two files."""
    recipe: str
    recipe_text: str
    limits: str
    """`improve.toml` as it was then."""
    messages: list[dict[str, Any]]
    replies: int
    proposal: dict[str, Any] | None
    """The one that waits for a person, or whose decision is not carried out yet."""
    tried: dict[str, Any] | None
    """The approved version."""
    verdict: dict[str, Any] | None
    written: bool
    """Whether the version was kept and is in use."""
    new_recipe: dict[str, str] | None
    decisions: list[dict[str, Any]]
    ended: str
    """Why the round is over."""


@dataclass(frozen=True)
class Decision:
    """A person's answer to a proposal."""

    proposal: str
    """Its id."""
    approved: bool
    by: str
    reason: str = ""


@dataclass
class Steps:
    """The steps of the graph. Each may run again after a stop, so whatever it writes can be written twice."""

    lab: Lab
    bench: Bench
    model: Callable[[Config], BaseChatModel]
    """The improver's, by the settings of the version in use."""
    study: Literal["eval", "tiny"] = "eval"
    show: Emit = lambda *_: None
    level: Literal["config", "code"] = "config"
    runner: Callable[[Lab, str, Path, Config], Runner] = code_runner
    """Runs the commands in a copy of the code."""

    def begin(self, state: State) -> State:
        recipe = self.lab.newest_recipe()
        recipe_text = recipe.read_text()
        # each file is read once, before the checks that take minutes: what is saved has to be what was looked at here
        limits, settings = (self.lab.root / "improve.toml").read_text(), self.lab.settings.read_text()
        rules, version = self.lab.rules.read_text(), self.lab.version_in_use()
        config = parse_config(settings, env={})
        if reasons := unsafe_urls(config):
            raise RoundError("harness.toml: " + "; ".join(reasons))
        if parse_settings(limits).round.spending_limit_usd and (names := unpriced(config)):
            raise RoundError(
                f"a round with spending_limit_usd needs a price in harness.toml for {', '.join(names)}; for models on "
                "your own machine set minutes_limit in improve.toml instead"
            )
        commit = self.checked_commit(config) if self.level == "code" else ""
        return {
            "started": now(),
            "study": self.study,
            "level": self.level,
            "commit": commit,
            "version": version,
            "settings": settings,
            "rules": rules,
            "recipe": recipe.stem,
            "recipe_text": recipe_text,
            "limits": limits,
            "messages": [],
            "replies": 0,
            "proposal": None,
            "tried": None,
            "verdict": None,
            "written": False,
            "new_recipe": None,
            "decisions": [],
            "ended": "",
        }

    def checked_commit(self, config: Config) -> str:
        """The commit to start from. Its own checks have to pass, or no change could ever pass them."""
        refuse_without_sandbox(config)
        commit = clean_commit(self.lab)
        self.model(config)  # a missing key is found before the checks, which take minutes
        self.bench.models(config)
        copy = self.lab.round_folder() / "unchanged"
        _, failed = run_checks(self.lab, commit, {}, copy, self.runner(self.lab, commit, copy, config), self.show)
        if failed:
            raise RoundError(
                f"the code as it is fails {failed.name}, so no change could pass. Correct and commit it first:\n"
                f"{failed.report}"
            )
        return commit

    def baseline(self, state: State) -> State:
        config = parse_config(state["settings"], env={})
        self.model(config)  # a missing key ends the round here, before anything is paid for
        self.bench.models(config)
        same_code(self.lab, state)
        try:
            scores = self.measured(state, state["version"], state["settings"], state["rules"])
        except TooExpensive as exc:
            self.trace("limit", {"detail": str(exc)})
            return {"ended": f"stopped: the version in use {TOO_EXPENSIVE}"}
        if all(outcome.passed for outcome in scores.study):
            return {"ended": f"{NOTHING_TO_PROPOSE}: {state['version']} passed every task that the improver may study"}
        return {}

    def think(self, state: State) -> State:
        try:
            self.purse(state).check()
        except TooExpensive as exc:
            return {"ended": f"stopped: {exc}"}
        started = time.monotonic()
        tools, config = self.tools(state, {}), parse_config(state["settings"], env={})
        model, system = self.model(config), SystemMessage(instructions(state["recipe_text"], is_code(state)))
        reply = improver(model, tools).invoke([system, HumanMessage(BEGIN), *messages(state)])
        call, seconds = Spending(config.prices).record(model, reply), round(time.monotonic() - started, 1)
        self.trace("model", {"content": encodable(reply.text), "call": call, "seconds": seconds})
        reply = first_call(repaired(reply, {tool.name for tool in tools}))
        new: list[AnyMessage] = [reply] if reply.tool_calls else [HumanMessage(GO_ON)]
        if not reply.tool_calls and reply.text.strip():
            new.insert(0, reply)
        update: State = {"messages": added(state, new), "replies": state["replies"] + 1}
        if not reply.tool_calls and update["replies"] >= MAX_REPLIES:
            update["ended"] = out_of_replies()
        return update

    def act(self, state: State) -> State:
        """The one call of the last reply. A proposal is only checked and saved; its answer comes from `apply`."""
        reply = cast(AIMessage, messages(state)[-1])
        call, update = reply.tool_calls[0], State()
        tools = {tool.name: tool for tool in self.tools(state, update)}
        if call["name"] not in tools:
            answer = f"error: unknown tool {call['name']!r}. Available: {', '.join(tools)}"
        elif error := argument_error(reply, call):
            answer = f"error: {error}"
        else:
            answer = str(tools[call["name"]].invoke(call["args"]))
        return update if update.get("proposal") else {**self.answered(state, answer), **update}

    def decide(self, state: State) -> None:
        """Waits for a person. `go_on` saves the decision as the outcome of this step."""
        interrupt((state["proposal"] or {})["id"])

    def apply(self, state: State) -> State:
        """Carry out the decision on the proposal."""
        proposal, decision = state["proposal"], state["decisions"][-1]
        assert proposal
        update: State = {"proposal": None}
        if not decision["approved"]:
            answer = f"Rejected by a person: {decision['reason']}"
        elif proposal["about"] == "version":
            name = self.lab.next_version()
            update["tried"] = {"name": name, "approved_by": decision["by"], **proposal["new"]}
            answer = f"{APPROVED}{name}. Measure it now with run_evaluation."
        else:
            name = proposal["new"]["name"]
            self.lab.write_recipe(name, proposal["new"]["text"])
            update["new_recipe"], update["ended"] = proposal["new"], "finished"
            answer = f"{APPROVED}{name}. The round is over."
        return {**self.answered(state, answer), **update}

    def write(self, state: State) -> State:
        """Make the version that was kept the one in use, or a branch if it changes the code."""
        assert state["tried"]
        unchanged(self.lab, state)
        if is_code(state):
            write_code(self.lab, state)
        else:
            self.lab.write_version(state["tried"], state["version"])
        return {"written": True}

    def answered(self, state: State, answer: str) -> State:
        """The end of a call: what the improver reads next."""
        call = cast(AIMessage, messages(state)[-1]).tool_calls[0]
        ok = not answer.startswith("error: ")
        data = {"name": call["name"], "arguments": call["args"], "ok": ok, "output": answer}
        self.trace("tool", data)
        update: State = {"messages": added(state, [ToolMessage(answer, tool_call_id=call["id"], name=call["name"])])}
        if state["replies"] >= MAX_REPLIES:
            update["ended"] = out_of_replies()
        measured = not state["tried"] or state["verdict"]  # an approved version is not dropped
        if measured and (reason := in_circles({**state, **update})):
            update["ended"] = f"{NOTHING_TO_PROPOSE}: {reason}"
        return update

    def record(self, state: State) -> None:
        write_record(self.lab, state)

    def tools(self, state: State, update: State) -> list[StructuredTool]:
        """The improver's tools in this state. What they decide goes into `update`."""

        def propose_change(changed: str, why: str, harness_toml: str, agents_md: str) -> str:
            if state["tried"]:
                raise ToolError("a version was approved already in this round, and a round measures only one")
            new = {
                "harness_toml": ended_line(harness_toml) or state["settings"],
                "agents_md": ended_line(agents_md) or state["rules"],
            }
            check_text(changed, why, *new.values())
            if reasons := self.refused(state, new["harness_toml"], new["agents_md"]):
                raise ToolError(REFUSED + "; ".join(reasons))
            shown = [
                *unified(state["settings"], new["harness_toml"], "harness.toml"),
                *unified(state["rules"], new["agents_md"], "AGENTS.md"),
            ]
            model = parse_config(state["settings"], env={}).model("improver").model
            text = f"{changed}\n\nWhy: {why}\n\n" + "\n".join(shown)
            new = {"changed": changed, "why": why, "model": model, **new}
            update["proposal"] = proposed("version", changed, text, new)
            return "It waits for a person."

        def propose_code(changed: str, why: str, task: str) -> str:
            if state["tried"]:
                raise ToolError("a version was approved already in this round, and a round measures only one")
            check_text(changed, why, task)
            same_code(self.lab, state)
            files, passed = self.checked_code(state, task)
            shown = [
                line
                for path, text in files.items()
                for line in unified(committed(self.lab, state["commit"], path), text, path)
            ]
            model = parse_config(state["settings"], env={}).model("improver").model
            text = f"{changed}\n\nWhy: {why}\n\nTask for the coder: {task}\n\nPassed: {passed}\n\n" + "\n".join(shown)
            new = {"changed": changed, "why": why, "model": model, "task": task, "files": files}
            update["proposal"] = proposed("version", changed, text, new)
            return "It waits for a person."

        def run_evaluation() -> str:
            if not (tried := state["tried"]):
                raise ToolError("there is no approved version; propose a change first")
            if state["verdict"]:
                raise ToolError("it is measured already; propose a better recipe now")
            same_code(self.lab, state)
            try:
                in_use = self.measured(state, state["version"], state["settings"], state["rules"])
                if is_code(state):
                    bench = self.changed_bench(state, tried["files"])
                    new = self.measured(state, tried["name"], state["settings"], state["rules"], bench)
                else:
                    new = self.measured(state, tried["name"], tried["harness_toml"], tried["agents_md"])
            except TooExpensive as exc:
                self.trace("limit", {"detail": str(exc)})
                update["verdict"] = {"kept": False, "reasons": [f"it {TOO_EXPENSIVE}"]}
                return f"{tried['name']} was rolled back, because it {TOO_EXPENSIVE}."
            limits = parse_settings(state["limits"])
            found = verdict(in_use.held_out, new.held_out, limits)
            update["verdict"] = {
                **asdict(found),
                "held_out": {"before": averages(in_use.held_out), "after": averages(new.held_out)},
                "study": {"before": averages(in_use.study), "after": averages(new.study)},
            }
            return (
                f"{tried['name']} was {'kept' if found.kept else 'rolled back'}. On the held-out tasks:\n"
                + "\n".join(f"- {reason}" for reason in found.reasons)
                + f"\n\nThe tasks you may study, before:\n{per_task(in_use.study)}\n"
                + f"\nWith {tried['name']}:\n{per_task(new.study)}"
            )

        def propose_recipe(why: str, recipe: str) -> str:
            if not state["verdict"]:
                raise ToolError("first propose a change and measure it; the recipe comes from what the round taught")
            text, name = ended_line(recipe), following(state["recipe"])
            check_text(why, text)
            shown = f"{name}\n\nWhy: {why}\n\n" + "\n".join(unified(state["recipe_text"], text, f"{name}.md"))
            update["proposal"] = proposed("recipe", why, shown, {"name": name, "why": why, "text": text})
            return "It waits for a person."

        def nothing_to_propose(why: str) -> str:
            if state["tried"] and not state["verdict"]:
                raise ToolError(f"{state['tried']['name']} is approved; measure it with run_evaluation first")
            read = failures_read(state)
            if unread := [run for run in known.failed if run not in read]:
                raise ToolError(f"first read every failed run; you have not read {', '.join(unread)}")
            check_text(why)
            update["ended"] = f"{NOTHING_TO_PROPOSE}: {' '.join(why.split())}"
            return "The round is over."

        known, propose = self.known(state), propose_code if is_code(state) else propose_change
        return improver_tools(known, propose, run_evaluation, propose_recipe, nothing_to_propose)

    def checked_code(self, state: State, task: str) -> tuple[dict[str, str], str]:
        """What the coder made of the task, by path, and the names of the checks that it passed."""
        config, limits = parse_config(state["settings"], env={}), parse_settings(state["limits"])
        commit = state["commit"]
        purse = self.purse(state)
        try:
            purse.check()
        except TooExpensive as exc:
            raise ToolError(str(exc)) from exc
        earlier = len(list(self.lab.round_folder().glob("coder-*")))
        folder = self.lab.round_folder() / f"coder-{earlier + 1}"  # a stopped one keeps its trace, as it cost money
        emit = fan_out(Tracer(folder, meta=run_meta(config, state["version"])).emit, self.show)
        copy, checks = folder / "workspace", folder / "checks"
        coder = coder_config(config, limits, purse.left())
        models = {role: model for role, model in self.bench.models(config).items() if role != "judge_model"}
        runner = self.runner(self.lab, commit, copy, config)
        # an empty context, or LangGraph would make the graph of the job a part of this one
        files = Context().run(change_code, self.lab, commit, task, copy, coder, models, limits, runner, emit)
        check_text(*files.values())
        runner = self.runner(self.lab, commit, checks, config)
        passed, failed = run_checks(self.lab, commit, files, checks, runner, emit)
        if failed:
            raise ToolError(f"nobody was asked, because the change fails {failed.name}:\n{failed.report}")
        return files, ", ".join(passed)

    def refused(self, state: State, harness_toml: str, rules: str) -> list[str]:
        """Why a proposal goes back without reaching a person."""
        current = parse_config(state["settings"], env={})
        try:
            proposed = parse_config(harness_toml, env={})
        except ValidationError as exc:
            return [f"harness.toml: {problem}" for problem in problems(exc)]
        except ValueError as exc:
            return [f"harness.toml: {exc}"]
        except RecursionError:
            return ["harness.toml: its values are nested too deeply"]
        if current == proposed and rules == state["rules"]:
            return [CHANGES_NOTHING]
        reasons = refused_settings(current, proposed, parse_settings(state["limits"])) + unsafe_urls(proposed)
        if "Budget" in current.harness.parts and "Budget" not in proposed.harness.parts:
            reasons.append('harness.parts: no proposal may drop "Budget", which limits every run')
        return reasons

    def changed_bench(self, state: State, files: dict[str, str]) -> Bench:
        """For a version that changes these files, in a new copy: the changed code ran in the one for the checks."""
        copy, config = self.lab.round_folder() / "evaluated", parse_config(state["settings"], env={})
        session = changed_session(self.lab, state["commit"], files, copy, config, self.bench.workers)
        return self.bench.with_code(files, session)

    def measured(self, state: State, name: str, settings: str, rules: str, bench: Bench | None = None) -> "Scores":
        config, bench = parse_config(settings, env={}), bench or self.bench

        purse, found = self.purse(state), []
        wanted: list[tuple[Split, int]] = [(state["study"], 1), ("held-out", HELD_OUT_RUNS)]
        for n, (split, repeat) in enumerate(wanted):
            purse.fits(config, sum(bench.missing(config, rules, *later) for later in wanted[n:]))
            # an empty context, or LangGraph would make the graphs of the jobs a part of this one
            found.append(Context().run(bench.measure, name, config, rules, split, repeat, purse.check))
        return Scores(*found)

    def purse(self, state: State) -> Purse:
        return Purse(self.lab, parse_settings(state["limits"]).round)

    def known(self, state: State) -> Study:
        """All that the improver may know: of the held-out tasks only the averages."""
        config = parse_config(state["settings"], env={})
        limits = parse_settings(state["limits"])
        texts = [limits_text(limits, config), self.money_text(state, config)]
        if is_code(state):
            fenced = ", ".join(fenced_parts(self.lab, state["commit"], limits))
            texts.append(f"Only the files in {PARTS}/ may change, but not {fenced}")
        study = [found.outcome for found in self.bench.found(config, state["rules"], state["study"], 1)]
        held_out = [found.outcome for found in self.bench.found(config, state["rules"], "held-out", HELD_OUT_RUNS)]
        if not held_out:
            raise RoundError("the code or the tasks were changed since the round began; end it with --stop")
        return Study(
            state["version"],
            state["settings"],
            state["rules"],
            "\n".join(texts),
            per_task(study),
            Averages(**averages(held_out)),
            self.bench.failures(config, state["rules"], state["study"]),
            earlier(self.lab.past()),
            part_files(self.lab, state["commit"]) if is_code(state) else None,
        )

    def money_text(self, state: State, config: Config) -> str:
        purse, splits = self.purse(state), self.lab.suite.splits()
        runs = len(splits[state["study"]]) + HELD_OUT_RUNS * len(splits["held-out"])
        estimate = purse.estimate(config, runs, state["study"])  # nothing about a held-out task
        cost = "unknown" if estimate is None else f"about {purse.show(estimate)} with the models of now"
        return f"Left of the round's limit: {purse.show(purse.left())}. Measuring a new version: {cost}"

    def trace(self, event: str, data: dict[str, Any]) -> None:
        Tracer(self.lab.round_folder()).emit(event, data)
        self.show(event, data)


@dataclass(frozen=True)
class Scores:
    study: list[Outcome]
    held_out: list[Outcome]


def is_code(state: State) -> bool:
    return state.get("level") == "code"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_settings(text: str) -> ImproveSettings:
    return ImproveSettings.model_validate(tomllib.loads(text))


def messages(state: State) -> list[AnyMessage]:
    return cast(list[AnyMessage], messages_from_dict(state["messages"]))


def failures_read(state: State) -> set[str]:
    """The failed runs that the improver opened."""
    return {
        str(call["args"].get("run"))
        for reply, answer in pairwise(messages(state))
        if isinstance(reply, AIMessage) and isinstance(answer, ToolMessage) and answer.text.startswith(FAILED)
        for call in reply.tool_calls
        if call["name"] == "read_results"
    }


def in_circles(state: State) -> str:
    """Why more proposals would lead nowhere, if the last ones were all the same or changed nothing."""
    last: list[tuple[str, bool]] = []
    """The content of each proposal, and whether it changed nothing."""
    for reply, answer in pairwise(messages(state)):
        if not (isinstance(reply, AIMessage) and isinstance(answer, ToolMessage)):
            continue
        call = reply.tool_calls[0]
        measured = call["name"] == "run_evaluation" and not answer.text.startswith("error: ")
        if measured or answer.text.startswith(APPROVED):
            last = []
        elif call["name"] in PROPOSALS and not argument_error(reply, call):
            texts = {key: str(value or "").strip() for key, value in call["args"].items() if key not in DESCRIBE}
            content = sorted((key, text) for key, text in texts.items() if text)
            last.append((json.dumps(content), answer.text in EMPTY or not content))
    last = last[-MAX_REPEATS:]
    if len(last) < MAX_REPEATS:
        return ""
    if all(empty for _, empty in last):
        return f"the last {MAX_REPEATS} proposals changed nothing"
    return f"the last {MAX_REPEATS} proposals were all the same" if len({content for content, _ in last}) == 1 else ""


def added(state: State, new: list[AnyMessage]) -> list[dict[str, Any]]:
    return [*state["messages"], *encodable(messages_to_dict(new))]


def encodable(value: Any) -> Any:
    """The same with `?` for each half of a surrogate pair, which a model may write but no file can hold."""
    if isinstance(value, str):
        return value.encode(errors="replace").decode()
    if isinstance(value, dict):
        return {encodable(key): encodable(item) for key, item in value.items()}
    return [encodable(item) for item in value] if isinstance(value, list) else value


def out_of_replies() -> str:
    return f"stopped: the improver used its {MAX_REPLIES} replies"


def proposed(about: Literal["version", "recipe"], changed: str, text: str, new: dict[str, Any]) -> dict[str, Any]:
    """A proposal as it is saved. Its id stands for the text that a person is shown."""
    what = f"a new {about}"
    short = hashlib.sha256(f"{what}\n{text}".encode()).hexdigest()[:8]
    return {"id": short, "about": about, "what": what, "changed": changed, "text": text, "new": new}


def unsafe_urls(config: Config) -> list[str]:
    """Every `base_url` that may hold a key, which would then be in records and messages. Never quotes one."""
    return [
        f"models.{role}.base_url: may only have a scheme, a host, a port and a path such as /v1 or /api/v1, "
        "since anything else can be a key; name the key's variable in api_key_env"
        for role in get_args(Role)
        if role in config.models and config.models[role].may_hide_a_key()
    ]


def ended_line(text: str) -> str:
    return f"{text.strip()}\n" if text.strip() else ""


def check_text(*texts: str) -> None:
    """A person decides by what the terminal shows, so nothing in it may be hidden."""
    if any(not (char.isprintable() or char in "\n\t") for text in texts for char in text):
        raise ToolError("use only printable characters, with line breaks and tabs")


def unified(old: str, new: str, name: str) -> list[str]:
    return list(unified_diff(old.splitlines(), new.splitlines(), f"now/{name}", f"proposed/{name}", lineterm=""))


def averages(outcomes: list[Outcome]) -> dict[str, float | None]:
    return {name: average(outcomes, measure) for name, measure in RULED.items()}


def per_task(outcomes: list[Outcome]) -> str:
    def value(outcome: Outcome, measure: str) -> str:
        found = MEASURES[measure].of(outcome)
        return "unknown cost" if found is None else MEASURES[measure].show(found)

    return "\n".join(
        f"- {o.task} ({o.kind}): {'passed' if o.passed else 'failed'}, {value(o, 'dollars')}, {value(o, 'minutes')}"
        + (f", judge {o.grade}" if o.grade else "")
        for o in outcomes
    )


def limits_text(limits: ImproveSettings, config: Config) -> str:
    tables = {
        "Objectives, the least to reach on held-out tasks": limits.objectives.model_dump(),
        "Noise, by more than which one measure has to get better": limits.noise.model_dump(),
        "Tolerance, by more than which none may get worse": limits.tolerance.model_dump(),
    }
    lines = [
        f"{title}: {', '.join(f'{name} {value:g}' for name, value in table.items())}" for title, table in tables.items()
    ]
    roles, models = ", ".join(limits.round.allowed_models) or "none", ", ".join(config.prices) or "none"
    return "\n".join([*lines, f"Roles whose model may change: {roles}; to one of: {models}"])


def earlier(records: list[dict[str, Any]]) -> str:
    """What earlier rounds tried, newest first, from their records. These hold only averages of held-out tasks."""
    texts = []
    for record in reversed(records):
        lines = [f"## {record['round']}, with recipe {record['recipe']}: {record['ended']}"]
        if tried := record["tried"]:
            lines.append(f"{tried['name']}, based on {record['version']}: {tried['changed']} Why: {tried['why']}")
        if found := record["verdict"]:
            kept = "kept, as a pull request" if record.get("level") == "code" else "kept"
            lines += [f"Verdict: {kept if found['kept'] else 'rolled back'}", *(f"- {r}" for r in found["reasons"])]
        lines += [
            f"Rejected {d['about']}: {d['changed']} Reason: {d['reason']}"
            for d in record["decisions"]
            if not d["approved"]
        ]
        texts.append("\n".join(lines))
    return "\n\n".join(texts) or "no earlier rounds"


def changed_by_hand(lab: Lab, state: State) -> list[Path]:
    """Those of the two files in use that somebody changed since the round began."""
    tried = state["tried"] or {}  # is in use already if it was kept
    files = (
        (lab.settings, state["settings"], tried.get("harness_toml")),
        (lab.rules, state["rules"], tried.get("agents_md")),
    )
    return [
        path for path, text, new in files if not path.is_file() or path.read_text(errors="replace") not in {text, new}
    ]


def unchanged(lab: Lab, state: State) -> None:
    """The round compares with these files and may replace them, so nobody else may have changed them."""
    for path in changed_by_hand(lab, state):
        raise RoundError(f"{path} was changed since the round began; change it back, or end the round with --stop")
    same_code(lab, state)


def same_code(lab: Lab, state: State) -> None:
    """A round that changes the code goes on only in the sandbox, and with the code and tasks that it began with."""
    if is_code(state):
        refuse_without_sandbox(parse_config(state["settings"], env={}))
        refuse_other_code(lab, state["commit"])


def write_code(lab: Lab, state: State) -> None:
    assert state["tried"] and state["verdict"]
    write_pull_request(lab, lab.round_folder().name, state["commit"], state["tried"], state["verdict"])


def write_record(lab: Lab, state: State) -> None:
    kept = {key: value for key, value in state.items() if key not in {"messages", "recipe_text", "proposal"}}
    name, costs = lab.round_folder().name, {part: asdict(cost) for part, cost in spent(lab).items()}
    lab.write_record(name, {"round": name, **kept, "spent": costs, "finished": now()})


def round_graph(steps: Steps, checkpointer: SqliteSaver) -> CompiledStateGraph[State, None, State, State]:
    def after(state: State) -> str:
        if state["proposal"]:
            return "decide"
        if (found := state["verdict"]) and found["kept"] and not state["written"]:
            return "write"
        if state["ended"]:
            return "record"
        last = state["messages"][-1]
        return "act" if last["type"] == "ai" and last["data"]["tool_calls"] else "think"

    graph = StateGraph(State)
    for step in (
        steps.begin,
        steps.baseline,
        steps.think,
        steps.act,
        steps.decide,
        steps.apply,
        steps.write,
        steps.record,
    ):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "begin")
    graph.add_edge("begin", "baseline")
    graph.add_conditional_edges("baseline", lambda state: "record" if state["ended"] else "think", ["think", "record"])
    graph.add_conditional_edges("think", after, ["act", "think", "record"])
    graph.add_conditional_edges("act", after, ["decide", "write", "think", "record"])
    graph.add_edge("decide", "apply")
    graph.add_conditional_edges("apply", after, ["think", "record"])
    graph.add_conditional_edges("write", after, ["think", "record"])
    graph.add_edge("record", END)
    return graph.compile(checkpointer)


@dataclass(frozen=True)
class Status:
    """Where a round stands."""

    round: str
    state: State
    waiting: dict[str, Any] | None
    """The proposal that waits for a person."""
    spent: dict[str, Cost]


def checkpoint(lab: Lab) -> Path:
    return lab.round_folder() / "checkpoint.sqlite"


def status(steps: Steps) -> Status | None:
    """The round in progress, if there is one."""
    if not checkpoint(steps.lab).exists():
        return None
    with open_checkpoint(checkpoint(steps.lab)) as checkpointer:
        return _status(steps, round_graph(steps, checkpointer))


def _status(steps: Steps, graph: CompiledStateGraph[State, None, State, State]) -> Status | None:
    saved = graph.get_state(THREAD)
    if "started" not in saved.values:
        return None
    waiting, state = saved.values["proposal"] if saved.next == ("decide",) else None, cast(State, saved.values)
    return Status(steps.lab.round_folder().name, state, waiting, spent(steps.lab))


def go_on(steps: Steps, decision: Decision | None = None) -> Status:
    """Work on the round in progress, or on a new one, until it waits for a person or is over."""
    file = checkpoint(steps.lab)
    file.parent.mkdir(parents=True, exist_ok=True)
    with open_checkpoint(file) as checkpointer:
        graph = round_graph(steps, checkpointer)
        found = _status(steps, graph)
        waiting = found.waiting if found else None
        if decision and not waiting:
            raise RoundError("no proposal waits for a decision")
        if decision and waiting and decision.proposal != waiting["id"]:
            raise RoundError(
                f"nothing was decided: the proposal that waits is {waiting['id']}, not {decision.proposal}"
            )
        if found and waiting and not decision:
            return found
        if found:
            unchanged(steps.lab, found.state)
        if found and waiting and decision:
            # saved in one write as the end of `decide`; after a crash, `Command(resume=…)` would replay an older answer
            made = {"about": waiting["about"], "changed": waiting["changed"], **asdict(decision), "when": now()}
            decisions = [*found.state["decisions"], made]
            graph.update_state(THREAD, {"decisions": decisions}, as_node="decide")
        # "sync": a step starts only once the end of the one before is saved
        graph.invoke(None if found else {"ended": ""}, THREAD, durability="sync")
        after = _status(steps, graph)
        assert after
        # from its own folder: once a round is over, its record is there and the lab names the folder of the next one
        return replace(after, round=file.parent.name, spent=spent(steps.lab, file.parent))


def stop(steps: Steps) -> Status:
    """End the round where it is, once what was decided is carried out. A version without a verdict changes nothing.

    It goes by what the state holds: after a crash, LangGraph may name no next step though there is something to do.
    """
    if not (found := status(steps)):
        raise RoundError("there is no round in progress")
    state, lab = found.state, steps.lab
    last = state["decisions"][-1] if state["decisions"] else None
    if (proposal := state["proposal"]) and last and last["approved"] and last["proposal"] == proposal["id"]:
        state = cast(State, {**state, **steps.apply(state)})
    ended = state["ended"] or "stopped by a person"
    tried, result = state["tried"], state["verdict"]
    if tried and result and result["kept"] and not state["written"] and is_code(state):
        write_code(lab, state)
        state = cast(State, {**state, "written": True})
    elif tried and result and result["kept"] and not state["written"]:
        by_hand = changed_by_hand(lab, state)
        names = " and ".join(path.name for path in by_hand)
        if by_hand and not lab.version_folder(tried["name"]).exists():
            ended += f" before the new version was in use, because {names} was changed by hand"
        else:
            lab.write_version(tried, state["version"], leave=by_hand)
            state = cast(State, {**state, "written": True})
            if by_hand:
                ended += f"; {tried['name']} is in versions/, but {names} was changed by hand and stays as it is"
    state = cast(State, {**state, "ended": ended})
    write_record(lab, state)
    return replace(found, state=state)
