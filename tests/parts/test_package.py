"""Tests for `harness.parts` as a whole: other projects can use it without the rest of harness-lab."""

import ast
import subprocess
import sys
from pathlib import Path
from typing import get_args

import pytest
from langchain.agents.middleware import AgentMiddleware

import harness.parts
from harness.checks import imported_modules
from harness.config import Part

MODULES = sorted(Path(harness.parts.__path__[0]).rglob("*.py"))


@pytest.mark.parametrize("path", MODULES, ids=lambda path: path.stem)
def test_a_part_imports_nothing_from_harness_outside_parts(path: Path) -> None:
    source = path.read_text()
    ours = {name for name in imported_modules(source) if name.split(".")[0] == "harness"}
    assert {name for name in ours if name.split(".")[1:2] != ["parts"]} == set()
    assert not any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(ast.parse(source)))


def test_the_parts_import_with_the_rest_of_harness_blocked() -> None:
    code = """
import importlib, pkgutil, sys

class Blocked:
    def find_spec(self, name, path=None, target=None):
        if name.startswith("harness.") and name.split(".")[1] != "parts":
            raise ImportError(f"{name} is outside harness.parts")

sys.meta_path.insert(0, Blocked())
import harness.parts
for module in pkgutil.iter_modules(harness.parts.__path__):
    importlib.import_module(f"harness.parts.{module.name}")
try:
    import harness.config
except ImportError as exc:
    print(exc)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert (done.stdout.strip(), done.stderr) == ("harness.config is outside harness.parts", "")


def test_the_settings_know_every_part_by_its_class_name() -> None:
    exported = {name: getattr(harness.parts, name) for name in harness.parts.__all__}
    middleware = {name for name, value in exported.items() if issubclass(value, AgentMiddleware)}
    assert set(get_args(Part)) == middleware - {"AnswerGate"}  # the base of those that judge an answer
