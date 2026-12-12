"""Keeps tests from using up this computer's memory.

Browsers and scanners run in containers with their own limits. What runs directly on this
computer (the API tester, the load test, Maestro, the Android emulator) is watched here:
a test tool that grows past the limit is stopped, heavy tests take turns, and a test does not
start while the computer is nearly out of memory.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import psutil

from ..config import settings

# Tests that start a lot of work at once. Others (a lint, a quick API call) run freely.
HEAVY = frozenset({"ui", "performance", "security"})

_slots = threading.BoundedSemaphore(max(1, settings.heavy_runs_at_once))


class NotEnoughMemory(Exception):
    """The computer has too little free memory to start this test safely."""


def free_mb() -> int | None:
    try:
        return int(psutil.virtual_memory().available // 1024**2)
    except (OSError, psutil.Error):
        return None


def tree_mb(pid: int) -> float | None:
    """Memory in use by a process and everything it started, or None when it is gone."""
    try:
        parent = psutil.Process(pid)
        total = parent.memory_info().rss
        for child in parent.children(recursive=True):
            try:
                total += child.memory_info().rss
            except psutil.Error:
                continue
    except psutil.Error:
        return None
    return total / 1024**2


def wait_for_memory(progress: Callable[[str], None], should_cancel: Callable[[], bool], *, patience_s: float = 60.0, poll_s: float = 3.0) -> None:
    """Wait for enough free memory; raise NotEnoughMemory if it does not come."""
    need = settings.min_free_memory_mb
    deadline = time.monotonic() + patience_s
    while True:
        free = free_mb()
        if free is None or free >= need:
            return
        if time.monotonic() >= deadline or should_cancel():
            raise NotEnoughMemory(f"Only {free} MB of memory is free (at least {need} MB is needed). Close other programs and start the test again.")
        progress(f"Waiting for free memory ({free} of {need} MB)")
        time.sleep(poll_s)


@contextmanager
def run_slot(capability: str, progress: Callable[[str], None], should_cancel: Callable[[], bool]) -> Iterator[None]:
    """Heavy tests take turns, and every test waits for enough free memory first."""
    heavy = capability in HEAVY
    if heavy and not _slots.acquire(blocking=False):
        progress("Waiting for another heavy test to finish")
        while not _slots.acquire(timeout=1.0):
            if should_cancel():
                raise NotEnoughMemory("Cancelled while waiting for another heavy test to finish.")
    try:
        wait_for_memory(progress, should_cancel)
        yield
    finally:
        if heavy:
            _slots.release()
