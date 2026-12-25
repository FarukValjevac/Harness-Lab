"""Ctrl-C for work in other threads. Python raises `KeyboardInterrupt` in the main thread only; what the other threads
wait for has to end some other way."""

import socket
import threading
from contextlib import suppress
from typing import Any, Protocol, runtime_checkable
from weakref import WeakSet


@runtime_checkable
class Interruptible(Protocol):
    """Something threads share and wait for, such as a model."""

    def interrupt(self) -> None:
        """Ends every wait for it, now and later: the thread that waits gets a `KeyboardInterrupt`."""


class Stop:
    """Ends the waits of other threads. Once set, it stays set."""

    def __init__(self) -> None:
        self._set = threading.Event()
        self._sockets: WeakSet[socket.socket] = WeakSet()
        self._lock = threading.Lock()

    def set(self) -> None:
        with self._lock:
            self._set.set()
            for connection in self._sockets:
                _hang_up(connection)

    def check(self) -> None:
        if self._set.is_set():
            raise KeyboardInterrupt

    def wait(self, seconds: float) -> None:
        self._set.wait(seconds)
        self.check()

    def watch(self, client: Any) -> None:
        """Lets `set` end the requests of an HTTP client (of httpx, or of httpx2, which the providers' SDKs use).

        A request that was under way fails with the client's own error; a later one is not sent.
        """
        client.event_hooks = {**client.event_hooks, "request": [*client.event_hooks["request"], self._before_request]}

    def _before_request(self, request: Any) -> None:
        self.check()
        request.extensions["trace"] = self._on_connection_event

    def _on_connection_event(self, event: str, info: dict[str, Any]) -> None:
        if event.endswith(("connect_tcp.complete", "start_tls.complete")):
            connection = info["return_value"].get_extra_info("socket")
            with self._lock:
                self._sockets.add(connection)
                if self._set.is_set():
                    _hang_up(connection)


def _hang_up(connection: socket.socket) -> None:
    """Wakes the thread that reads from it, which closing it would not."""
    with suppress(OSError):  # closed already
        socket.socket.shutdown(connection, socket.SHUT_RDWR)  # that of a TLS socket also changes what the thread uses
