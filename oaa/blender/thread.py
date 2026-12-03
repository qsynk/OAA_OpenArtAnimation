"""The single thread that owns Blender's `bpy` state."""

from __future__ import annotations

import importlib.util
import queue
import threading
from concurrent.futures import Future
from typing import Any, Callable, TypeVar

T = TypeVar("T")

_STOP = object()


def bpy_available() -> bool:
    """True if the `bpy` module can be imported in this interpreter."""
    return importlib.util.find_spec("bpy") is not None


class BlenderThread:
    """Runs callables one at a time on a dedicated thread that owns `bpy`.

    Use `submit()` to get a Future, or `call()` to wait for the result. Calls
    made from the Blender thread itself run immediately, so code running on the
    thread can use the same API without deadlocking.
    """

    _instance: BlenderThread | None = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._queue: queue.Queue[Any] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="OAA-Blender", daemon=True)
        self._thread.start()

    @classmethod
    def instance(cls) -> BlenderThread:
        with cls._instance_lock:
            if cls._instance is None or not cls._instance._thread.is_alive():
                cls._instance = cls()
            return cls._instance

    def is_current(self) -> bool:
        return threading.current_thread() is self._thread

    def submit(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
        future: Future[T] = Future()
        if self.is_current():
            _run_into(future, fn, args, kwargs)
        else:
            self._queue.put((future, fn, args, kwargs))
        return future

    def call(self, fn: Callable[..., T], *args: Any, timeout: float | None = None, **kwargs: Any) -> T:
        return self.submit(fn, *args, **kwargs).result(timeout=timeout)

    def shutdown(self, wait: bool = True) -> None:
        self._queue.put(_STOP)
        if wait and not self.is_current():
            self._thread.join()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            future, fn, args, kwargs = item
            if future.set_running_or_notify_cancel():
                _run_into(future, fn, args, kwargs)


def _run_into(future: Future[Any], fn: Callable[..., Any], args: tuple, kwargs: dict) -> None:
    try:
        future.set_result(fn(*args, **kwargs))
    except BaseException as exc:  # noqa: BLE001 - the caller receives it via the Future
        future.set_exception(exc)


def submit(fn: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
    """Run `fn` on the shared Blender thread and return a Future."""
    return BlenderThread.instance().submit(fn, *args, **kwargs)


def call(fn: Callable[..., T], *args: Any, timeout: float | None = None, **kwargs: Any) -> T:
    """Run `fn` on the shared Blender thread and wait for its result."""
    return BlenderThread.instance().call(fn, *args, timeout=timeout, **kwargs)
