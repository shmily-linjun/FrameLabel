"""Background evaluation runner for the GUI.

The runner loads one model adapter, runs inference over the selected dataset
images and emits per-image results.  It never writes annotations; the caller
persists results through :class:`EvaluationStore`.
"""

from __future__ import annotations

import copy
import time

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

from anylabeling.services.auto_labeling.model_manager import _get_model_class
from anylabeling.services.auto_labeling.onnx_import import task_for_type
from anylabeling.services.auto_labeling.provenance import tag_shape_source
from anylabeling.services.auto_labeling.types import AutoLabelingResult

from .metrics import compute_metrics


def _object_count(predictions, task):
    if task == "classify":
        # Classification stores predicted positives in result.flags; this
        # value is set by the caller from the flags payload.
        return 0
    count = 0
    for shape in predictions:
        if shape.get("shape_type") in (
            "point",
            "line",
            "linestrip",
        ):
            continue
        count += 1
    return count


def _positive_int(value):
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


class EvaluationWorker(QThread):
    """Run one model over a list of image tasks."""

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
        model = None
        started_at = time.perf_counter()
        try:
            model_cls = _get_model_class(self.model_config["type"])
            model = model_cls(
                self.model_config,
                on_message=lambda message: self.status_message.emit(
                    str(message)
                ),
            )
            model_load_ms = (time.perf_counter() - started_at) * 1000.0
            input_width = _positive_int(getattr(model, "input_width", None))
            input_height = _positive_int(getattr(model, "input_height", None))
            if input_width is None:
                input_width = _positive_int(
                    self.model_config.get("input_width")
                )
            if input_height is None:
                input_height = _positive_int(
                    self.model_config.get("input_height")
                )
            conf = self.params.get("conf")
            iou = self.params.get("iou")
            if conf is not None and hasattr(model, "set_auto_labeling_conf"):
                model.set_auto_labeling_conf(float(conf))
            if iou is not None and hasattr(model, "set_auto_labeling_iou"):
                model.set_auto_labeling_iou(float(iou))
            records = []
            total = len(self.tasks)
            for index, task in enumerate(self.tasks):
                if self.isInterruptionRequested():
                    self.run_completed.emit(
                        {
                            "status": "cancelled",
                            "model_load_ms": model_load_ms,
                            "duration_ms": (time.perf_counter() - started_at)
                            * 1000.0,
                            "metrics": {},
                        }
                    )
                    return
                image_id = task["image_id"]
                image_path = task["path"]
                start = time.perf_counter()
                image_width = 0
                image_height = 0
                predictions = []
                result_payload = {}
                error = ""
                status = "completed"
                try:
                    image = QImage(image_path)
                    if image.isNull():
                        raise ValueError(f"Cannot read image: {image_path}")
                    image_width = image.width()
                    image_height = image.height()
                    result = model.predict_shapes(image, image_path)
                    if not isinstance(result, AutoLabelingResult):
                        raise ValueError(
                            "Model returned no AutoLabelingResult"
                        )
                    for shape in result.shapes or []:
                        tag_shape_source(shape, "evaluation", self.model_name)
                        predictions.append(shape.to_dict())
                    result_payload = {
                        "flags": dict(result.flags or {}),
                        "tags": list(result.tags or []),
                        "description": str(result.description or ""),
                    }
                except Exception as exc:  # noqa: BLE001 - per-image failure
                    status = "failed"
                    error = str(exc)
                duration_ms = (time.perf_counter() - start) * 1000.0
                object_count = _object_count(predictions, self.task)
                if self.task == "classify":
                    object_count = sum(
                        1
                        for value in (result_payload.get("flags") or {}).values()
                        if value
                    )
                record = {
                    "image_id": image_id,
                    "duration_ms": duration_ms,
                    "image_width": image_width,
                    "image_height": image_height,
                    "predictions": predictions,
                    "result": result_payload,
                    "ground_truth": task.get("ground_truth") or [],
                    "ground_truth_flags": task.get("ground_truth_flags")
                    or {},
                }
                records.append(record)
                self.image_result.emit(
                    {
                        "image_id": image_id,
                        "status": status,
                        "error": error,
                        "object_count": object_count,
                        "duration_ms": duration_ms,
                        "result": result_payload,
                        "predictions": predictions,
                    }
                )
                self.progress.emit(index + 1, total)
            metrics = compute_metrics(
                records,
                self.task,
                model_load_ms=model_load_ms,
                match_iou=self.match_iou,
                input_width=input_width,
                input_height=input_height,
            )
            self.run_completed.emit(
                {
                    "status": "completed",
                    "metrics": metrics,
                    "model_load_ms": model_load_ms,
                    "duration_ms": (time.perf_counter() - started_at)
                    * 1000.0,
                }
            )
        except Exception as exc:  # noqa: BLE001 - model load failure
            self.run_failed.emit(str(exc))
        finally:
            if model is not None:
                try:
                    model.unload()
                except Exception:  # noqa: BLE001
                    pass
