"""The checkpoint file of a job: LangGraph keeps the step the job has reached in it, in a SQLite database."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from harness.repo import JobError

DAMAGED = {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_ERROR}
"""SQLite's codes for a file that is broken, is no database, or has other tables than expected. With any other code
the file may be fine: it is locked, for example, or on a full disk."""


def _saver(connection: sqlite3.Connection) -> SqliteSaver:
    # no allowed modules: the state is plain values, so the file never makes the harness load a class
    return SqliteSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=None))


@contextmanager
def open_checkpoint(file: Path) -> Iterator[SqliteSaver]:
    try:
        # LangGraph saves from a thread of its own, and `SqliteSaver` has a lock for that
        with closing(sqlite3.connect(file, check_same_thread=False)) as connection:
            yield _saver(connection)
    except sqlite3.Error as exc:
        raise unusable(file, exc) from exc


def unusable(file: Path, problem: sqlite3.Error) -> JobError:
    return JobError(
        f"the checkpoint {file} cannot be used: {problem}. If this does not go away, delete the file and, "
        f"if they are there, {file.name}-wal and {file.name}-shm beside it: the job then goes on from its record, "
        "with a new session for the feature in progress"
    )


def damage(file: Path, read: Callable[[SqliteSaver], object]) -> str:
    """Why `read` can never work on this file, or nothing if it does. A missing file is not damaged."""
    try:
        with closing(sqlite3.connect(file)) as connection:
            found = str(connection.execute("PRAGMA integrity_check(1)").fetchone()[0])
            if found != "ok":
                return found
            read(_saver(connection))
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorcode", sqlite3.SQLITE_ERROR)  # Python's own errors have none
        if code & 0xFF not in DAMAGED:
            raise unusable(file, exc) from exc
        return str(exc)
    except Exception as exc:  # what an unreadable value raises depends on the value
        return f"{type(exc).__name__}: {exc}"
    return ""


def delete_checkpoint(file: Path) -> None:
    # the database first: without it SQLite ignores the other two, but without them it may hold an older step
    for suffix in ("", "-wal", "-shm"):
        file.with_name(file.name + suffix).unlink(missing_ok=True)
