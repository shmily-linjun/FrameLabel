"""QTimer polling adapter for dataset image import jobs.

The service layer (:mod:`anylabeling.services.dataset.import_job`) runs image
scans and imports on a worker thread and publishes events to a queue.  This
adapter is the only Qt-aware part of that flow: it polls the queue with a
``QTimer`` on the GUI thread and re-emits Qt signals, so callers never touch
worker threads or the raw queue.
"""

from __future__ import annotations

from PyQt6 import QtCore

from ...services.dataset.import_job import (
    ImportJob,
    ImportJobEventKind,
)

DEFAULT_POLL_INTERVAL_MS = 30


class ImportJobRunner(QtCore.QObject):
    """Drive one :class:`ImportJob` from the Qt event loop.

    Signals:

    * ``progress_changed(done, total)`` — forwarded progress events;
    * ``finished(result)`` — the task returned normally;
    * ``failed(error)`` — the task raised, ``error`` is the exception;
    * ``cancelled(payload)`` — the task observed cancellation; ``payload``
      is the result when the task returned one (e.g. a cancelled import
      report), otherwise the cancellation exception.

    The runner does not delete itself; callers may call ``deleteLater()``
    once they received a terminal signal.  Starting another job from a
    terminal-signal slot is supported: the previous job is cleared and its
    timer stopped before the signal is emitted.
    """

    progress_changed = QtCore.pyqtSignal(int, int)
    finished = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(object)
    cancelled = QtCore.pyqtSignal(object)

    def __init__(self, parent=None, interval_ms=DEFAULT_POLL_INTERVAL_MS):
        super().__init__(parent)
        self._interval_ms = max(1, int(interval_ms))
        self._job: ImportJob | None = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(self._interval_ms)
        self._timer.timeout.connect(self._poll)

    @property
    def current_job(self) -> ImportJob | None:
        return self._job

    def is_running(self) -> bool:
        """True while the runner still owns a job to deliver."""
        return self._job is not None

    def start(self, job: ImportJob) -> "ImportJobRunner":
        """Start ``job`` and begin polling its event queue."""
        if self._job is not None:
            raise RuntimeError("an import job is already running")
        job.start()
        self._job = job
        self._timer.start(self._interval_ms)
        return self

    def cancel(self) -> bool:
        """Forward a cancellation request to the current job."""
        job = self._job
        if job is None:
            return False
        return job.cancel()

    def _poll(self) -> None:
        job = self._job
        if job is None:
            self._timer.stop()
            return
        for event in job.drain():
            if event.kind == ImportJobEventKind.PROGRESS:
                self.progress_changed.emit(event.done, event.total)
                continue
            self._job = None
            self._timer.stop()
            if event.kind == ImportJobEventKind.FINISHED:
                self.finished.emit(event.result)
            elif event.kind == ImportJobEventKind.CANCELLED:
                payload = event.result
                if payload is None:
                    payload = event.error
                self.cancelled.emit(payload)
            else:
                self.failed.emit(event.error)
            return
