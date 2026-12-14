"""Run blocking network work off the UI thread."""
from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(object)
    progress = Signal(object)


class Task(QRunnable):
    def __init__(self, fn: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # report every failure to the UI thread
            log.debug("Task failed:\n%s", traceback.format_exc())
            self.signals.failed.emit(e)
        else:
            self.signals.done.emit(result)


class _Relay(QObject):
    """Lives on the UI thread so callbacks always run there (queued delivery)."""

    def __init__(self, task: "Task", on_done, on_failed):
        super().__init__()
        self.task, self.on_done, self.on_failed = task, on_done, on_failed
        task.signals.done.connect(self._done)
        task.signals.failed.connect(self._failed)

    def _done(self, result) -> None:
        _live.discard(self)
        if self.on_done:
            self.on_done(result)

    def _failed(self, err) -> None:
        _live.discard(self)
        if self.on_failed:
            self.on_failed(err)


_live: set[_Relay] = set()   # keep tasks and their signal objects alive until delivered


def run(fn: Callable[..., Any], *args, on_done=None, on_failed=None, **kwargs) -> Task:
    t = Task(fn, *args, **kwargs)
    t.setAutoDelete(False)
    _live.add(_Relay(t, on_done, on_failed))
    QThreadPool.globalInstance().start(t)
    return t
