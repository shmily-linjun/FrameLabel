"""Controller for running evaluation workers and persisting their results.

The panel owns the Qt widgets; this controller owns the worker lifecycle and
the ``EvaluationStore`` writes.  Inference itself stays in the Qt-free
``services.evaluation.runner`` engine.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from anylabeling.core.logging import logger
from anylabeling.views.labeling.evaluation_worker import EvaluationWorker

_ORPHANED_WORKERS = []


class EvaluationController(QObject):
    """Run one evaluation at a time and forward progress to the view."""

    progress_changed = pyqtSignal(int, int)
    status_message = pyqtSignal(str)
    save_failed = pyqtSignal(str)
    image_result_saved = pyqtSignal(int)
    run_completed = pyqtSignal(dict)
    run_failed = pyqtSignal(str)
    worker_finished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.store = None
        self._worker = None
        self._pending_run_id = None
        self._id_to_path = {}

    @property
    def worker(self):
        return self._worker

    @property
    def pending_run_id(self):
        return self._pending_run_id

    def start(
        self,
        *,
        store,
        run_id,
        config,
        tasks,
        params,
        id_to_path,
        match_iou=0.5,
    ):
        if self._worker is not None:
            return False
        self.store = store
        self._pending_run_id = int(run_id)
        self._id_to_path = dict(id_to_path or {})
        worker = EvaluationWorker(
            config,
            tasks,
            params,
            match_iou=match_iou,
            parent=self.parent(),
        )
        self._worker = worker
        worker.status_message.connect(self.status_message)
        worker.progress.connect(self.progress_changed)
        worker.image_result.connect(self._on_image_result)
        worker.run_completed.connect(self._on_run_completed)
        worker.run_failed.connect(self._on_run_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()
        return True

    def cancel(self):
        if self._worker is not None:
            self._worker.requestInterruption()

    def shutdown(self):
        worker = self._worker
        if worker is None:
            return
        worker.requestInterruption()
        if not worker.wait(3000) and worker.isRunning():
            # Never let a parented QThread be destroyed while running.
            # Detach it and keep a module-level reference until it exits.
            logger.warning(
                "Evaluation worker did not stop within 3s; detaching it"
            )
            worker.setParent(None)
            worker.finished.connect(worker.deleteLater)
            _ORPHANED_WORKERS.append(worker)
            self._worker = None

    def _on_image_result(self, result):
        run_id = self._pending_run_id
        if self.store is None or run_id is None:
            return
        try:
            self.store.add_image_result(
                run_id,
                image_id=int(result["image_id"]),
                status=result.get("status", "completed"),
                error=result.get("error", ""),
                object_count=int(result.get("object_count", 0)),
                duration_ms=float(result.get("duration_ms", 0.0)),
                result=result.get("result") or {},
                predictions=result.get("predictions") or [],
            )
        except Exception as exc:  # noqa: BLE001
            self.save_failed.emit(str(exc))
        self.image_result_saved.emit(run_id)

    def _on_run_completed(self, payload):
        run_id = self._pending_run_id
        if self.store is None or run_id is None:
            return
        status = payload.get("status", "completed")
        try:
            self.store.finish_run(
                run_id,
                status=status,
                metrics=payload.get("metrics") or {},
                duration_ms=float(payload.get("duration_ms", 0.0)),
                model_load_ms=float(payload.get("model_load_ms", 0.0)),
            )
        except Exception as exc:  # noqa: BLE001 - slot must not abort Qt
            logger.exception("Could not finish evaluation run")
            self._pending_run_id = None
            self.run_failed.emit(str(exc))
            return
        self._pending_run_id = None
        self.run_completed.emit(payload)

    def _on_run_failed(self, message):
        run_id = self._pending_run_id
        if self.store is not None and run_id is not None:
            try:
                self.store.finish_run(
                    run_id, status="failed", error=str(message)
                )
            except Exception:  # noqa: BLE001 - slot must not abort Qt
                logger.exception("Could not record failed evaluation run")
        self._pending_run_id = None
        self.run_failed.emit(str(message))

    def _on_worker_finished(self):
        worker = self._worker
        self._worker = None
        self.worker_finished.emit()
        if worker is not None:
            worker.deleteLater()
