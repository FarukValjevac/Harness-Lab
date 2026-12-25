"""What the rounds of `improve.py` keep on disk: versions, recipes, measurements and a record of every round.

Measurements are found again by what they measured, so nothing is run twice: not after a stop, and not when a version
that was kept becomes the one to beat.
"""

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from harness.config import Config
from harness.evals import GRADER_OUTPUT, EvalConfig, run_eval
from harness.fence import Round
from harness.grading import Split, Suite, fresh_copy
from harness.improver import failed_run
from harness.results import Outcome
from harness.tools.files import Workspace
from harness.trace import read_trace, run_meta
from harness.versions import CHECKOUT, code_version

CONFIGURATION = "version"
"""What an eval in a round calls its only configuration."""


class RoundError(Exception):
    """Why a round cannot go on. It stays where it is."""


@dataclass(frozen=True)
class Lab:
    """Where everything is in a checkout of harness-lab."""

    root: Path = CHECKOUT

    @property
    def settings(self) -> Path:
        return self.root / "harness.toml"

    @property
    def suite(self) -> Suite:
        return Suite(self.root / "practice/hard")

    @property
    def rules(self) -> Path:
        return self.suite.workspace / "AGENTS.md"

    @property
    def records(self) -> Path:
        return self.root / "results/rounds"

    @property
    def runs(self) -> Path:
        return self.root / "runs/improve"

    def past(self) -> list[dict[str, Any]]:
        """The record of every round that ended, oldest first."""
        return [json.loads(path.read_text()) for path in sorted(self.records.glob("r*.json"))]

    def newest_version(self) -> str:
        return max(folder.name for folder in (self.root / "versions").glob("v*"))

    def next_version(self) -> str:
        """A name that no version has had, those that were rolled back included."""
        tried = [record["tried"]["name"] for record in self.past() if record["tried"]]
        return following(max([self.newest_version(), *tried]))

    def newest_recipe(self) -> Path:
        return max((self.root / "recipes").glob("r*.md"))

    def round_folder(self) -> Path:
        """Of the round in progress, or of the next one."""
        return self.runs / "rounds" / f"r{len(self.past()) + 1:03}"

    def write_record(self, name: str, record: dict[str, Any]) -> Path:
        self.records.mkdir(parents=True, exist_ok=True)
        path = self.records / f"{name}.json"
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
        return path

    def write_version(self, tried: dict[str, str], based_on: str) -> None:
        """Make this version the one in use."""
        folder = self.root / "versions" / tried["name"]
        folder.mkdir(exist_ok=True)
        record = {
            "changed": tried["changed"],
            "why": tried["why"],
            "proposed_by": f"the improver ({tried['model']})",
            "approved_by": tried["approved_by"],
        }
        lines = [f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in record.items()]
        lines += [f"when = {date.today().isoformat()}", f'based_on = "{based_on}"']
        (folder / "version.toml").write_text("\n".join(lines) + "\n")
        for path in (folder / "harness.toml", self.settings):
            path.write_text(tried["harness_toml"])
        for path in (folder / "AGENTS.md", self.rules):
            path.write_text(tried["agents_md"])


def following(name: str) -> str:
    """`v002` after `v001`."""
    return f"{name[0]}{int(name[1:]) + 1:03}"


@contextmanager
def only_one(folder: Path) -> Iterator[None]:
    """Refuses a second process that works on the rounds, which would pay for the same runs again."""
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "lock.sqlite", timeout=0, isolation_level=None)) as connection:
        try:
            connection.execute("BEGIN EXCLUSIVE")  # ends with this process, however it ends
        except sqlite3.OperationalError as exc:
            raise RoundError(f"another `harness improve` is running ({exc}); stop it first with Ctrl-C") from exc
        yield


Models = Callable[[Config], dict[str, BaseChatModel | None]]
"""The models for an eval with this configuration, by the name of `run_eval`'s argument."""


@dataclass(frozen=True)
class Measured:
    outcome: Outcome
    folder: Path
    model: str = ""
    """The worker's."""


@dataclass(frozen=True)
class Bench:
    """Measures versions on the hard tasks."""

    lab: Lab
    round: str
    models: Models
    workers: int = 1
    progress: Callable[[Outcome], None] = lambda _: None

    def missing(self, config: Config, rules: str, split: Split, repeat: int) -> int:
        """How many runs are not there yet."""
        wanted = repeat * len(self.lab.suite.splits()[split])
        return wanted - len(self.found(config, rules, split, repeat))

    def measure(
        self,
        name: str,
        config: Config,
        rules: str,
        split: Split,
        repeat: int,
        after_run: Callable[[], None] = lambda: None,
    ) -> list[Outcome]:
        """Run each task of the split `repeat` times, except what is there from before.

        `after_run` may raise to stop: no further run starts then, and those that have ended are kept.
        """
        tasks = self.lab.suite.splits()[split]
        if not tasks:
            raise RoundError(f"there are no tasks in the split {split}")
        for folder in self._folders(config, rules, split, repeat):
            done = {found.outcome.task for found in measured(folder)}
            if left := [task for task in tasks if task not in done]:
                self._run(folder, name, config, rules, split, left, after_run)
        return [found.outcome for found in self.found(config, rules, split, repeat)]

    def found(self, config: Config, rules: str, split: Split, repeat: int) -> list[Measured]:
        return [found for folder in self._folders(config, rules, split, repeat) for found in measured(folder)]

    def failures(self, config: Config, rules: str, split: Split) -> dict[str, str]:
        """What happened in each failed run, for the improver. Never for held-out tasks."""
        if split == "held-out":
            raise ValueError("nothing but the scores of held-out tasks may be shown")
        texts = {}
        for found in self.found(config, rules, split, 1):
            if not found.outcome.passed:
                output = found.folder / GRADER_OUTPUT
                texts[found.outcome.task] = failed_run(
                    found.outcome.detail,
                    output.read_text() if output.exists() else "",
                    read_trace(found.folder / "trace.jsonl"),
                )
        return texts

    def _folders(self, config: Config, rules: str, split: Split, repeat: int) -> list[Path]:
        """One for each time that the tasks run. The name says what is measured, by everything that decides it."""
        found = self.lab.runs / "measured" / fingerprint(self.lab, config, rules)
        return [found / f"{split}-{n}" for n in range(1, repeat + 1)]

    def _run(
        self,
        folder: Path,
        name: str,
        config: Config,
        rules: str,
        split: Split,
        tasks: list[str],
        after_run: Callable[[], None],
    ) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{self.round}-{len(list(folder.glob('r*-*'))) + 1}"  # a stopped run's traces stay as they are
        project = fresh_copy(self.lab.suite, out / "project")
        (project / "AGENTS.md").write_text(rules)

        def keep(outcome: Outcome) -> None:
            place = f"{out.name}/{CONFIGURATION}/{outcome.task}"
            run = {"folder": place, "model": config.model().model, "outcome": asdict(outcome)}
            with (folder / "outcomes.jsonl").open("a") as file:
                file.write(json.dumps(run) + "\n")
            self.progress(outcome)
            after_run()

        run_eval(
            Suite(self.lab.suite.root, project),
            [EvalConfig(CONFIGURATION, config.harness)],
            config,
            out=out,
            tasks=tasks,
            progress=keep,
            workers=self.workers,
            meta={**run_meta(config, f"{name} at {code_version()}"), "split": split},
            **self.models(config),  # type: ignore[arg-type]
        )


def measured(folder: Path) -> list[Measured]:
    file = folder / "outcomes.jsonl"
    lines = file.read_text().splitlines() if file.exists() else []
    runs = [json.loads(line) for line in lines]
    return [Measured(Outcome(**run["outcome"]), folder / run["folder"], run["model"]) for run in runs]


class TooExpensive(Exception):
    """What does not fit into the round's limit, in a sentence."""


@dataclass(frozen=True)
class Cost:
    """Of one part of a round. The minutes of runs at the same time add up."""

    dollars: float | None = 0.0
    """None: the cost of at least one call is not known."""
    minutes: float = 0.0

    def __add__(self, other: "Cost") -> "Cost":
        known = self.dollars is not None and other.dollars is not None
        return Cost((self.dollars or 0) + (other.dollars or 0) if known else None, self.minutes + other.minutes)


@dataclass(frozen=True)
class Purse:
    """What a round may spend and has spent, read from the traces: these also have what a stopped run cost."""

    lab: Lab
    limits: Round

    def spent(self) -> dict[str, Cost]:
        """By part of the round."""
        folder = self.lab.round_folder()
        spent = {"improver": cost(folder / "trace.jsonl")[0], "evaluations": Cost(), "judge": Cost()}
        # never deeper: the workspace of a run is next to its trace, with files of the agent in it
        for trace in self.lab.runs.glob(f"measured/*/*/{folder.name}-*/{CONFIGURATION}/*/trace.jsonl"):
            run, judge = cost(trace)
            spent["evaluations"] += run
            spent["judge"] += judge
        return spent

    def left(self) -> float:
        """In the unit of the limit."""
        total = sum(self.spent().values(), Cost())
        if self.limits.minutes_limit is not None:
            return self.limits.minutes_limit - total.minutes
        assert self.limits.spending_limit_usd is not None
        if total.dollars is None:
            raise RoundError(
                "the cost of a model call is not known, so spending_limit_usd cannot be kept. Give each hosted model "
                "a price in harness.toml and end this round with --stop, or set minutes_limit instead"
            )
        return self.limits.spending_limit_usd - total.dollars

    def show(self, amount: float) -> str:
        return f"${amount:.2f}" if self.limits.minutes_limit is None else f"{amount:.0f} minutes"

    def check(self) -> None:
        if (left := self.left()) <= 0:
            raise TooExpensive(f"the round's limit is used up ({self.show(-left)} over)")

    def estimate(self, config: Config, runs: int) -> float | None:
        """What so many runs would cost at the highest cost per task seen. None: nothing was measured so far."""
        per_model: dict[str, list[float]] = {}
        for file in self.lab.runs.glob("measured/*/*/outcomes.jsonl"):
            for found in measured(file.parent):
                if (paid := self._paid(found, config)) is not None:
                    per_model.setdefault(found.model, []).append(paid)
        # with no runs of this model yet, those of any other one, at this one's price
        seen = per_model.get(config.model().model) or [paid for found in per_model.values() for paid in found]
        return runs * max(seen) if seen else None

    def _paid(self, found: Measured, config: Config) -> float | None:
        """For one task, in the unit of the limit and at the prices of this configuration's worker."""
        outcome = found.outcome
        if self.limits.minutes_limit is not None:
            return outcome.seconds / 60
        if outcome.dollars is None or outcome.judge_dollars is None:
            return None
        return outcome.dollars * price_ratio(config, found.model) + outcome.judge_dollars

    def fits(self, config: Config, runs: int) -> None:
        """Raises unless so many runs fit into what is left."""
        self.check()
        estimate, left = self.estimate(config, runs), self.left()
        if runs and estimate is not None and estimate > left:
            raise TooExpensive(
                f"{runs} runs would cost about {self.show(estimate)}, and {self.show(left)} of the round's limit is left"
            )


def price_ratio(config: Config, seen: str) -> float:
    """How much more a token of this configuration's worker costs than one of the model seen, at most."""
    new, old = config.prices.get(config.model().model), config.prices.get(seen)
    if config.model().model == seen or not new or not old:
        return 1.0
    pairs = ((new.input, old.input), (new.output, old.output))
    return max((now / before for now, before in pairs if before), default=1.0)


def cost(trace: Path) -> tuple[Cost, Cost]:
    """What a traced run cost: the run itself, and the judge."""
    parts = {False: Cost(), True: Cost()}
    clock = 0.0
    for record in read_trace(trace) if trace.exists() else []:
        judge = record["event"] == "judge"
        call = record.get("call")
        seconds = record.get("seconds", max(0.0, record["elapsed_s"] - clock))
        clock = record["elapsed_s"]
        parts[judge] += Cost(call["cost"] if call else 0.0, seconds / 60)
    return parts[False], parts[True]


def fingerprint(lab: Lab, config: Config, rules: str) -> str:
    """The same only for the same settings, rules, tasks and code."""
    digest = hashlib.sha256(json.dumps([config.model_dump(), rules]).encode())
    code, tasks = Path(__file__).parent, lab.suite.root
    for folder in (code, tasks):
        for path in Workspace(folder).files(folder):
            if path.suffix != ".pyc" and path != lab.rules.resolve():
                digest.update(json.dumps([str(path.relative_to(folder.resolve()))]).encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]
