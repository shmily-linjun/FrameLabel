"""Qt thread adapter for the Qt-free evaluation engine."""

from __future__ import annotations

import copy

from PyQt6.QtCore import QThread, pyqtSignal

from anylabeling.services.auto_labeling.onnx_import import task_for_type
from anylabeling.services.evaluation.runner import EvaluationEngine


class EvaluationWorker(QThread):
    """Run one model over a list of image tasks in a Qt thread."""

    progress = pyqtSignal(int, int)
    status_message = pyqtSignal(str)
    image_result = pyqtSignal(dict)
    run_completed = pyqtSignal(dict)
    run_failed = pyqtSignal(str)

    def __init__(
        self,
        model_config,
        tasks,
        params,
        *,
        match_iou=0.5,
        parent=None,
    ):
        super().__init__(parent)
        self.model_config = copy.deepcopy(model_config)
        self.model_config.pop("model", None)
        self.tasks = list(tasks)
        self.params = dict(params or {})
        self.match_iou = float(match_iou)
        self.task = task_for_type(self.model_config.get("type", ""))
        self.model_name = str(
            self.model_config.get("name")
            or self.model_config.get("display_name")
            or ""
        )

    def run(self):
        try:
            engine = EvaluationEngine(
                self.model_config,
                self.tasks,
                self.params,
                match_iou=self.match_iou,
                on_progress=self.progress.emit,
                on_status=self.status_message.emit,
                on_image_result=self.image_result.emit,
                is_cancelled=self.isInterruptionRequested,
            )
            self.run_completed.emit(engine.run())
        except Exception as exc:  # noqa: BLE001 - surface model load failures
            self.run_failed.emit(str(exc))


__all__ = ["EvaluationWorker"]
