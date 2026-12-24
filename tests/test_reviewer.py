import subprocess
from pathlib import Path

from conftest import NestedRepo
from scripted import ScriptedModel, say

from harness.reviewer import Review, all_gates, parse_review, review, reviewer_gate, workspace_diff
from harness.tools.files import Workspace


def test_parse_review() -> None:
    assert parse_review('{"verdict": "approve", "reasons": []}') == Review("approve", [])
    assert parse_review('Sure!\n```json\n{"verdict": "reject", "reasons": ["no tests"]}\n```').reasons == ["no tests"]
    for bad in ("looks good to me", '{"verdict": "maybe"}', "{broken"):
        assert not parse_review(bad).approved


def test_reviewer_sees_task_and_work_but_has_no_tools() -> None:
    model = ScriptedModel([say('{"verdict": "approve"}')])
    assert review(model, "code", "Add slugify", "+def slugify(): ...").approved
    system, user = model.calls[0]
    assert "covered by tests" in system["content"]
    assert "# Task\nAdd slugify" in user["content"] and "+def slugify" in user["content"]


def test_rejection_sends_work_back_until_rounds_are_used_up() -> None:
    model = ScriptedModel([say('{"verdict": "reject", "reasons": ["missing test"]}')] * 2)
    seen: list[Review] = []
    passed_through: list[bool] = []
    gate = reviewer_gate(
        model, "code", "task", lambda _: "diff", 2, seen.append, on_passthrough=lambda: passed_through.append(True)
    )
    first = gate("done")
    assert first is not None and "- missing test" in first
    assert gate("done") is not None
    assert not passed_through
    assert gate("done") is None  # rounds used up: accepted, and recorded as let through
    assert len(seen) == 2 and len(passed_through) == 1


def test_unreachable_reviewer_counts_as_rejection() -> None:
    assert not review(ScriptedModel([]), "research", "q", "answer").approved


def test_all_gates_stops_at_first_objection() -> None:
    calls: list[str] = []

    def ok(_: str) -> None:
        calls.append("ok")

    def no(_: str) -> str:
        calls.append("no")
        return "fix it"

    assert all_gates(ok, None, no, ok)("x") == "fix it"
    assert calls == ["ok", "no"]


def test_workspace_diff_includes_new_files(tmp_path: Path) -> None:
    assert workspace_diff(Workspace(tmp_path)) == ""
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    (tmp_path / "a.py").write_text("x = 1\n")
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    (tmp_path / "a.py").write_text("x = 2\n")
    (tmp_path / "b.py").write_text("y = 1\n")
    diff = workspace_diff(Workspace(tmp_path))
    assert "+x = 2" in diff and "+y = 1" in diff


def test_workspace_diff_is_valid_text_for_a_model(nested: NestedRepo) -> None:
    (nested.job.root / "a.txt").write_bytes(b"caf\xe9\n")
    assert "+caf\ufffd" in workspace_diff(Workspace(nested.job.root))


def test_workspace_diff_stays_out_of_nested_repositories(nested: NestedRepo) -> None:
    ws = Workspace(nested.job.root)
    assert "+two" in workspace_diff(ws)
    assert not nested.was_entered()
    nested.add_nested_commit()
    assert "+Subproject commit" in workspace_diff(ws)
    assert not nested.was_entered()


def test_code_without_changes_is_never_accepted() -> None:
    gate = reviewer_gate(ScriptedModel([]), "code", "task", lambda _: "", rounds=0)
    feedback = gate("done")
    assert feedback is not None and "not changed any file" in feedback
