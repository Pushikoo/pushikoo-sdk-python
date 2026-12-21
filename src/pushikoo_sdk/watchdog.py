"""A separate thread still terminates a process with a blocked asyncio loop."""

import os
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Event, Lock, Thread
from time import monotonic

from .models import Call


class Draining(Exception):
    pass


class Watchdog:
    def __init__(self, *, terminate=os._exit):
        self._lock = Lock()
        self._active: dict[int, tuple[Call, float]] = {}
        self.draining = False
        self._exit_at = None
        self._stopped = Event()
        self._thread = Thread(target=self._run, name="pushikoo-watchdog", daemon=True)
        self._terminate = terminate

    def snapshot(self) -> list[Call]:
        with self._lock:
            return [c for c, _ in self._active.values()]

    @contextmanager
    def track(self, call: Call):
        with self._lock:
            if self.draining:
                raise Draining
            budget = max(0, (call.deadline - datetime.now(UTC)).total_seconds())
            self._active[id(call)] = (call, monotonic() + budget * 1.5)
        try:
            yield
        finally:
            with self._lock:
                self._active.pop(id(call))

    def tick(self, now: float) -> None:
        with self._lock:
            if not self.draining:
                if any(now >= cutoff for _, cutoff in self._active.values()):
                    self.draining = True
                    self._exit_at = now + 10
                return
            # Don't wait on the offending calls themselves.
            if now < self._exit_at and any(
                now < cutoff for _, cutoff in self._active.values()
            ):
                return
        self._terminate(1)

    def _run(self):
        while not self._stopped.wait(0.25):
            self.tick(monotonic())

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stopped.set()
        self._thread.join()
