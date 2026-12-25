"""Guides steer the agent *before* it acts: a map of the workspace (AGENTS.md) or any other short text.

Long documentation stays out of the prompt; the agent pulls it in with `read_doc` when it needs it.
Small models have small context windows, so a short map beats a long manual.
"""

import contextlib
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from harness.parts.tools import ToolError, make_tool, truncate


class DocArgs(BaseModel):
    name: str = Field(description="Document name, as listed in the system prompt")


class Guides(AgentMiddleware[Any, Any, Any]):
    """Adds `text` and the AGENTS.md in `root` to the system prompt, and serves `root`/docs/*.md with `read_doc`.

    Files that `may_read` refuses count as absent; by default those that lead outside `root`. The prompt is
    fixed when the part is built, so it stays the same for the whole run.
    """

    def __init__(
        self, root: Path | None = None, *, text: str = "", may_read: Callable[[Path], bool] | None = None
    ) -> None:
        super().__init__()
        self.root = root
        self.may_read = may_read or self._inside_root
        self.tools = [self._doc_tool()] if root else []
        self.prompt = "\n\n".join(filter(None, [text, self._map(), self._doc_list()]))

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(self._guided(request))

    async def awrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
    ) -> ModelResponse[Any]:
        return await handler(self._guided(request))

    def docs(self) -> dict[str, Path]:
        """The documents the agent may read now, by name."""
        if self.root is None:
            return {}
        folder = self.root / "docs"
        if not (self.may_read(folder) and folder.is_dir()):
            return {}
        paths = sorted(folder.glob("*.md"), key=lambda path: path.stem)
        return {path.stem: path for path in paths if self.may_read(path)}

    def doc_texts(self) -> set[str]:
        """What `read_doc` answers for the documents as they are now."""
        texts = set()
        for path in self.docs().values():
            with contextlib.suppress(OSError, UnicodeDecodeError):  # `read_doc` cannot hand it over either
                texts.add(truncate(path.read_text()))
        return texts

    def _guided(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        if not self.prompt:
            return request
        content = request.system_message.content if request.system_message else ""
        if isinstance(content, str):
            guided = SystemMessage(f"{content}\n\n{self.prompt}" if content else self.prompt)
        else:
            guided = SystemMessage([*content, {"type": "text", "text": self.prompt}])
        return request.override(system_message=guided)

    def _inside_root(self, path: Path) -> bool:
        return self.root is not None and Path(os.path.realpath(path)).is_relative_to(os.path.realpath(self.root))

    def _map(self) -> str:
        if self.root is None:
            return ""
        path = self.root / "AGENTS.md"
        if not (self.may_read(path) and path.is_file()):
            return ""
        return f"# Workspace guide (AGENTS.md)\n{path.read_text().strip()}"

    def _doc_list(self) -> str:
        docs = self.docs()
        return f"More documentation is available with read_doc: {', '.join(docs)}." if docs else ""

    def _doc_tool(self) -> StructuredTool:
        def read_doc(name: str) -> str:
            docs = self.docs()
            path = docs.get(name.removesuffix(".md"))
            if path is None:
                raise ToolError(f"no document '{name}'. Available: {', '.join(docs) or 'none'}")
            return path.read_text()

        return make_tool("read_doc", "Read a project document from docs/ by name.", DocArgs, read_doc)
