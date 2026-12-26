"""What the rounds of `improve.py` keep on disk: versions, recipes, measurements and a record of every round.

Measurements are found again by what they measured, so nothing is run twice: not after a stop, and not when a version
that was kept becomes the one to beat.
"""

import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable, Collection, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from harness.agent import RunResult, run_session
from harness.config import Config, Role
from harness.evals import GRADER_OUTPUT, EvalConfig, run_eval
from harness.grading import Split, Suite, fresh_copy
from harness.improver import failed_run
from harness.results import UNGRADED, Outcome
from harness.tools.files import Workspace
from harness.trace import read_trace, redact, run_meta, secret_values
from harness.versions import CHECKOUT, code_version

SESSION_ROLES: tuple[Role, ...] = ("worker", "reviewer", "screener")
CONFIGURATION = "version"
"""What an eval in a round calls its only configuration."""
TRIES = 2
"""How often a run is made within one evaluation, if the judge cannot grade its answer."""


NOTHING_TO_PROPOSE = "nothing to propose"
"""How the end of a round begins in its record if the improver had no proposal. The reason follows."""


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
        return [json.loads(path.read_text()) for path in self._records()]

    def _records(self) -> list[Path]:
        return sorted(self.records.glob("r[0-9]*.json"))

    def newest_version(self) -> str:
        return max(folder.name for folder in (self.root / "versions").glob("v*"))

    def version_in_use(self) -> str:
        """The newest version, and whether somebody changed its files since."""
        name = self.newest_version()
        folder = self.root / "versions" / name
        copies = ((self.settings, folder / "harness.toml"), (self.rules, folder / "AGENTS.md"))
        same = all(used.read_text() == copy.read_text() for used, copy in copies)
        return name if same else f"{name} with changes by hand"

    def next_version(self) -> str:
        """A name that no version has had, those that were rolled back included."""
        tried = [record["tried"]["name"] for record in self.past() if record["tried"]]
        return following(max([self.newest_version(), *tried]))

    def newest_recipe(self) -> Path:
        return max((self.root / "recipes").glob("r*.md"))

    def round_folder(self) -> Path:
        """Of the round in progress, or of the next one."""
        return self.runs / "rounds" / following(max((path.stem for path in self._records()), default="r000"))

    def write_record(self, name: str, record: dict[str, Any]) -> Path:
        self.records.mkdir(parents=True, exist_ok=True)
        path = self.records / f"{name}.json"
        if path.exists():
            raise RoundError(f"{path} is there already, and a record is never overwritten")
        self.replace(path, json.dumps(redact(record, secret_values()), indent=1, ensure_ascii=False) + "\n")
        return path

    def replace(self, path: Path, text: str) -> None:
        """Write a file in one step, so that a stop never leaves half of it."""
        draft = self.root / f".{path.name}.new"  # not beside it, where it could count as one of the tasks' files
        draft.write_text(text)
        draft.replace(path)

    def write_recipe(self, name: str, text: str) -> None:
        path = self.root / "recipes" / f"{name}.md"
        refuse_other(path, {path: text})
        self.replace(path, text)

    def version_folder(self, name: str) -> Path:
        return self.root / "versions" / name

    def write_version(self, tried: dict[str, str], based_on: str, leave: Collection[Path] = ()) -> None:
        """Make this version the one in use, except for the files to `leave`.

        After a stop, doing it again finishes it.
        """
        folder = self.version_folder(tried["name"])
        texts = {"harness.toml": tried["harness_toml"], "AGENTS.md": tried["agents_md"]}
        refuse_other(folder, {folder / name: text for name, text in texts.items()})
        if not folder.exists():
            self._write_folder(folder, tried, based_on)
        for path in (self.settings, self.rules):
            if path not in leave:
                self.replace(path, texts[path.name])

    def _write_folder(self, folder: Path, tried: dict[str, str], based_on: str) -> None:
        draft = folder.with_name(f".{folder.name}.new")  # counts as a version only once it is complete
        shutil.rmtree(draft, ignore_errors=True)
        draft.mkdir()
        record = {
            "changed": tried["changed"],
            "why": tried["why"],
            "proposed_by": f"the improver ({tried['model']})",
            "approved_by": tried["approved_by"],
        }
        record = redact(record, secret_values())
        lines = [f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in record.items()]
        lines += [f"when = {date.today().isoformat()}", f'based_on = "{based_on}"']
        (draft / "version.toml").write_text("\n".join(lines) + "\n")
        (draft / "harness.toml").write_text(tried["harness_toml"])
        (draft / "AGENTS.md").write_text(tried["agents_md"])
        draft.rename(folder)


def refuse_other(target: Path, texts: dict[Path, str]) -> None:
    """Whatever somebody else put at the target since its name was chosen is not overwritten, and not taken for ours."""
    if target.exists() and any(
        not path.is_file() or path.read_text(errors="replace") != text for path, text in texts.items()
    ):
        raise RoundError(f"{target} is there already with other content; move it away")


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
    models: dict[str, str] = field(default_factory=dict)
    """Of the roles that work on a task, see `session_models`."""


@dataclass(frozen=True)
class Bench:
    """Measures versions on the hard tasks."""

    lab: Lab
    round: str
    models: Models
    workers: int = 1
    progress: Callable[[Outcome], None] = lambda _: None
    files: dict[str, str] = field(default_factory=dict)
    """Those of the harness's own code that the version changes, by path."""
    session: Callable[..., RunResult] = run_session

    def with_code(self, files: dict[str, str], session: Callable[..., RunResult]) -> "Bench":
        """To measure a version that differs in these files, with a session that runs them."""
        other = replace(self, files=files, session=session)
        if other.code_and_tasks != self.code_and_tasks:
            raise RoundError("the code or the tasks were changed meanwhile, so two versions cannot be compared")
        return other

    @cached_property
    def code_and_tasks(self) -> str:
        """As they were when this process first needed them: it goes on with the code it has loaded."""
        return fingerprint(self.lab)

    def missing(self, config: Config, rules: str, split: Split, repeat: int) -> int:
        """How many runs `measure` would start, if the judge can grade each."""
        found = self.found(config, rules, split, repeat)
        return repeat * len(self.lab.suite.splits()[split]) - sum(run.outcome.grade != UNGRADED for run in found)

    def measure(
        self,
        name: str,
        config: Config,
        rules: str,
        split: Split,
        repeat: int,
        check: Callable[[], None] = lambda: None,
    ) -> list[Outcome]:
        """Run each task of the split `repeat` times, except what is there from before.

        A run that the judge could not grade is made again, here and whenever this is measured. `check` is called
        whenever a further run would start, and may raise to stop; those that have ended are kept.
        """
        tasks = self.lab.suite.splits()[split]
        if not tasks:
            raise RoundError(f"there are no tasks in the split {split}")
        for folder in self._folders(config, rules, split, repeat):
            for _ in range(TRIES):
                done = {found.outcome.task for found in measured(folder) if found.outcome.grade != UNGRADED}
                if left := [task for task in tasks if task not in done]:
                    check()
                    self._run(folder, name, config, rules, split, left, check)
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
        changed = [sorted(self.files.items())] if self.files else []
        key = json.dumps([self.code_and_tasks, config.model_dump(), rules, *changed])
        found = self.lab.runs / "measured" / hashlib.sha256(key.encode()).hexdigest()[:16]
        return [found / f"{split}-{n}" for n in range(1, repeat + 1)]

    def _run(
        self,
        folder: Path,
        name: str,
        config: Config,
        rules: str,
        split: Split,
        tasks: list[str],
        check: Callable[[], None],
    ) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{self.round}-{len(list(folder.glob('r*-*'))) + 1}"  # a stopped run's traces stay as they are
        project = fresh_copy(self.lab.suite, out / "project")
        (project / "AGENTS.md").write_text(rules)

        waiting = list(tasks)

        def keep(outcome: Outcome) -> None:
            if fingerprint(self.lab) != self.code_and_tasks:
                raise RoundError("the code or the tasks were changed during a run, so it does not count")
            place = f"{out.name}/{CONFIGURATION}/{outcome.task}"
            run = {"folder": place, "models": session_models(config), "outcome": asdict(outcome)}
            with (folder / "outcomes.jsonl").open("a") as file:
                file.write("\n" + json.dumps(run))  # on a line of its own, even after one that was cut short
            self.progress(outcome)
            waiting.pop()
            if len(waiting) >= self.workers:  # else all others are at work already
                check()

        run_eval(
            Suite(self.lab.suite.root, project),
            [EvalConfig(CONFIGURATION, config.harness)],
            config,
            out=out,
            tasks=tasks,
            progress=keep,
            workers=self.workers,
            session=self.session,
            meta={**run_meta(config, f"{name} at {code_version()}"), "split": split},
            **self.models(config),  # type: ignore[arg-type]
        )


def session_models(config: Config) -> dict[str, str]:
    """The model of each role that works on a task."""
    return {role: config.model(role).model for role in SESSION_ROLES}


def measured(folder: Path) -> list[Measured]:
    """The last run of each task. A line that was cut short, as by a full disk, is no run."""
    file = folder / "outcomes.jsonl"
    lines = file.read_text().splitlines() if file.exists() else []
    runs = [json.loads(line) for line in lines if is_json(line)]
    last = {run["outcome"]["task"]: run for run in runs}
    return [Measured(Outcome(**run["outcome"]), folder / run["folder"], run["models"]) for run in last.values()]


def is_json(line: str) -> bool:
    try:
        json.loads(line)
    except ValueError:
        return False
    return True


def fingerprint(lab: Lab) -> str:
    """The same only for the same tasks and code. The rules are not in it, as a round replaces them."""
    digest = hashlib.sha256()
    code, tasks = Path(__file__).parent, lab.suite.root
    for folder in (code, tasks):
        for path in Workspace(folder).files(folder):
            if path.suffix != ".pyc" and path != lab.rules.resolve():
                digest.update(json.dumps([str(path.relative_to(folder.resolve()))]).encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()
