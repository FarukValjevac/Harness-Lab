from pathlib import Path

import pytest

from harness.agent import run_agent
from harness.checks import (
    CheckResult,
    CommandCheck,
    ImportRuleCheck,
    check_after_edit,
    checks_gate,
    load_import_rules,
    standard_checks,
)
from harness.model import FakeModel, ToolCall, call, say
from harness.tools import Toolbox
from harness.tools.files import Workspace, file_tools
from harness.tools.shell import LocalRunner, Outcome


class Scripted:
    """A runner that returns prepared outcomes in order."""

    def __init__(self, *outcomes: Outcome) -> None:
        self.outcomes = list(outcomes)
        self.commands: list[list[str]] = []

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        self.commands.append(argv)
        return self.outcomes.pop(0)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    pkg = tmp_path / "src" / "shop"
    (pkg / "domain").mkdir(parents=True)
    (pkg / "web").mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "domain" / "__init__.py").write_text("")
    (pkg / "domain" / "order.py").write_text("from dataclasses import dataclass\n\n__all__ = ['dataclass']\n")
    (pkg / "web" / "views.py").write_text("from shop.domain.order import dataclass\n\n__all__ = ['dataclass']\n")
    (tmp_path / "harness-rules.toml").write_text(
        '[[imports]]\nmodule = "shop.domain"\nmust_not_import = ["shop.web", "httpx"]\n'
    )
    return Workspace(tmp_path)


def test_import_rules(ws: Workspace) -> None:
    assert ImportRuleCheck(ws).run().ok
    (ws.root / "src/shop/domain/order.py").write_text("import httpx.client\nfrom shop.web import views\n")
    result = ImportRuleCheck(ws).run()
    assert not result.ok
    assert result.report.splitlines() == [
        "src/shop/domain/order.py: shop.domain must not import httpx (httpx.client)",
        "src/shop/domain/order.py: shop.domain must not import shop.web (shop.web)",
    ]


def test_command_check_keeps_the_pytest_summary(ws: Workspace) -> None:
    output = "\n".join(f"line {i}" for i in range(100)) + "\nFAILED tests/test_x.py::test_a"
    check = CommandCheck("pytest", ["pytest"], ws, Scripted(Outcome(1, output)), tail=True)
    result = check.run()
    assert not result.ok and result.report.endswith("FAILED tests/test_x.py::test_a")
    assert CommandCheck("ruff", ["ruff"], ws, Scripted(Outcome(0, "")), fast=True).run() == CheckResult("ruff", True)


def test_agent_cannot_finish_while_checks_fail(ws: Workspace) -> None:
    runner = Scripted(Outcome(1, "1 failed"), Outcome(0, "1 passed"))
    checks = [CommandCheck("pytest", ["pytest"], ws, runner)]
    model = FakeModel([say("done"), call("list_files"), say("done now")])
    result = run_agent("t", model=model, tools=Toolbox(file_tools(ws)), system="s", gate=checks_gate(checks))
    assert result.ok and result.answer == "done now"
    feedback = model.calls[1][-1]["content"]
    assert "## pytest failed\n1 failed" in feedback and feedback.startswith("Your work is not done yet")


def test_fast_checks_run_after_each_edit(ws: Workspace) -> None:
    tools = Toolbox(check_after_edit(file_tools(ws), [ImportRuleCheck(ws)]))
    ok = tools.execute(ToolCall("c", "write_file", {"path": "src/shop/domain/a.py", "content": "x = 1\n"}))
    assert ok.text.endswith("(checks after edit: imports ok)")
    bad = tools.execute(ToolCall("c", "write_file", {"path": "src/shop/domain/b.py", "content": "import httpx\n"}))
    assert "must not import httpx" in bad.text
    assert "checks after edit" not in tools.execute(ToolCall("c", "list_files", {})).text


def test_standard_checks_by_name(ws: Workspace) -> None:
    checks = standard_checks(["ruff", "imports"], ws, LocalRunner())
    assert [c.name for c in checks] == ["ruff", "imports"]
    assert all(c.fast for c in checks)
    assert all(r.ok for r in (c.run() for c in checks))  # real ruff on a clean workspace


def test_import_check_reads_only_files_inside_the_workspace(
    ws: Workspace, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (outside / "client.py").write_text("import httpx\n")
    (ws.root / "src/shop/domain/client.py").symlink_to(outside / "client.py")
    assert ImportRuleCheck(ws).run().ok


def test_import_rules_outside_the_workspace_are_not_read(
    ws: Workspace, tmp_path_factory: pytest.TempPathFactory
) -> None:
    rules = ws.root / "harness-rules.toml"
    assert load_import_rules(ws)
    rules.rename(outside := tmp_path_factory.mktemp("outside") / "rules.toml")
    rules.symlink_to(outside)
    assert load_import_rules(ws) == []


def test_import_check_leaves_out_links_into_a_closed_folder(ws: Workspace, no_entry: Path) -> None:
    (ws.root / "src/shop/domain/client.py").symlink_to(no_entry)
    assert ImportRuleCheck(ws).run().ok
    (ws.root / "harness-rules.toml").unlink()
    (ws.root / "harness-rules.toml").symlink_to(no_entry)
    assert load_import_rules(ws) == []
