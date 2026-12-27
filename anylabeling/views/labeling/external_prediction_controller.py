"""Background runner for external prediction CSV evaluation runs (T30).

``services.evaluation.external_predictions.execute_external_run`` opens its
own database connection and writes the run in one transaction.  This module
drives it through the same ``ImportJob``/``ImportJobRunner`` pattern as the
dataset image importer, so the GUI thread only observes Qt signals and never
touches the worker thread or the database.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from anylabeling.services.dataset.import_job import ImportJob
from anylabeling.services.evaluation.external_predictions import (
    ExternalPredictionCancelled,
    execute_external_run,
)

from .import_job_runner import ImportJobRunner

#: Runners whose worker ignored a shutdown timeout.  Their signals are
#: disconnected and the runner is kept alive until its daemon thread exits so
#: that a parented QTimer is never destroyed from under a running job.
_ORPHANED_RUNNERS = []


class ExternalPredictionController(QObject):
    """Run one external CSV import at a time and forward Qt signals.

    Signals:

    * ``progress_changed(done, total)`` — forwarded progress events;
    * ``succeeded(result)`` — ``execute_external_run`` returned its result
      dict (``run_id``, ``model_key``, ...);
    * ``failed(message)`` — the worker raised;
    * ``cancelled()`` — the worker observed cancellation (no run is left).
    """

    progress_changed = pyqtSignal(int, int)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._runner = None
        self._plan = None
        self._db_path = None

    @property
    def plan(self):
        return self._plan

    def is_running(self) -> bool:
        runner = self._runner
        return runner is not None and runner.is_running()

    def start(self, plan, db_path) -> bool:
        """Start ``execute_external_run(plan, db_path)`` on a worker thread."""

        if self.is_running():
            return False
        job = self._make_job(plan, db_path)
        runner = ImportJobRunner(self)
        runner.progress_changed.connect(self.progress_changed)
        runner.finished.connect(self._on_finished)
        runner.failed.connect(self._on_failed)
        runner.cancelled.connect(self._on_cancelled)
        self._plan = plan
        self._db_path = str(db_path)
        self._runner = runner
        try:
            runner.start(job)
        except Exception:
            self._runner = None
            self._plan = None
            self._db_path = None
            runner.deleteLater()
            raise
        return True

    def cancel(self) -> bool:
        runner = self._runner
        if runner is None:
            return False
        return runner.cancel()

    def shutdown(self):
        """Cancel the job and wait for it; never leave a half-written run."""

        runner = self._runner
        if runner is None:
            return
        job = runner.current_job
        if job is not None:
            job.cancel()
            if not job.wait(5000):
                self._detach_runner(runner)
                return
        self._clear_runner(runner)

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _make_job(plan, db_path):
        def task(*, progress, cancel_check):
            return execute_external_run(
                plan,
                str(db_path),
                progress=progress,
                cancel_check=cancel_check,
            )

        def cancelled_result(result):
            # execute_external_run raises on cancellation; also accept a
            # status-tagged result for forward compatibility.
            return (
                isinstance(result, dict)
                and result.get("status") == "cancelled"
            )

        return ImportJob(
            task,
            name="external-prediction-import",
            cancel_exceptions=(ExternalPredictionCancelled,),
            cancelled_result=cancelled_result,
        )

    def _clear_runner(self, runner):
        self._disconnect_runner(runner)
        if self._runner is runner:
            self._runner = None
            self._plan = None
            self._db_path = None
        runner.deleteLater()

    @staticmethod
    def _disconnect_runner(runner):
        for signal in (
            runner.progress_changed,
            runner.finished,
            runner.failed,
            runner.cancelled,
        ):
            try:
                signal.disconnect()
            except (TypeError, RuntimeError):
                pass

    def _detach_runner(self, runner):
        self._disconnect_runner(runner)
        runner.setParent(None)
        _ORPHANED_RUNNERS.append(runner)
        if self._runner is runner:
            self._runner = None
            self._plan = None
            self._db_path = None

    def _on_finished(self, result):
        runner = self._runner
        if runner is not None:
            self._clear_runner(runner)
        self.succeeded.emit(result)

    def _on_failed(self, error):
        runner = self._runner
        if runner is not None:
            self._clear_runner(runner)
        message = str(error or "") or type(error).__name__
        self.failed.emit(message)

    def _on_cancelled(self, _payload=None):
        runner = self._runner
        if runner is not None:
            self._clear_runner(runner)
        self.cancelled.emit()
