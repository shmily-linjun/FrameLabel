"""Qt-free evaluation engine.

The GUI wraps this engine in a QThread (``views.labeling.evaluation_worker``)
and forwards its callbacks to Qt signals.  All model loading and prediction go
through the shared :class:`InferenceSession`, so evaluation and auto-labeling
no longer duplicate model construction.
"""

from __future__ import annotations

import time

from anylabeling.core.image import load_image_array
from anylabeling.services.auto_labeling.onnx_import import task_for_type
from anylabeling.services.auto_labeling.provenance import tag_shape_source
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.inference.session import InferenceSession

from .metrics import compute_metrics


def _object_count(predictions, task):
    if task == "classify":
        return 0
    count = 0
    for shape in predictions:
        if shape.get("shape_type") in ("point", "line", "linestrip"):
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


class EvaluationEngine:
    """Run one model over a list of image tasks without any Qt dependency."""

    def __init__(
        self,
        model_config,
        tasks,
        params,
        *,
        match_iou=0.5,
        on_progress=None,
        on_status=None,
        on_image_result=None,
        is_cancelled=None,
    ):
        self.model_config = dict(model_config or {})
        self.tasks = list(tasks)
        self.params = dict(params or {})
        self.match_iou = float(match_iou)
        self.task = task_for_type(self.model_config.get("type", ""))
        self.model_name = str(
            self.model_config.get("name")
            or self.model_config.get("display_name")
            or ""
        )
        self.on_progress = on_progress
        self.on_status = on_status
        self.on_image_result = on_image_result
        self.is_cancelled = is_cancelled or (lambda: False)

    def run(self) -> dict:
        started_at = time.perf_counter()
        session = None
        try:
            session = InferenceSession(
                self.model_config,
                on_message=lambda message: self.on_status
                and self.on_status(str(message)),
            )
            model_load_ms = session.load_ms
            image_size_width = _positive_int(session.input_width)
            image_size_height = _positive_int(session.input_height)
            if image_size_width is None:
                image_size_width = _positive_int(
                    self.model_config.get("input_width")
                )
            if image_size_height is None:
                image_size_height = _positive_int(
                    self.model_config.get("input_height")
                )
            session.set_params(
                conf=self.params.get("conf"),
                iou=self.params.get("iou"),
            )
            records = []
            total = len(self.tasks)
            for index, task in enumerate(self.tasks):
                if self.is_cancelled():
                    return {
                        "status": "cancelled",
                        "model_load_ms": model_load_ms,
                        "duration_ms": (time.perf_counter() - started_at) * 1000.0,
                        "metrics": {},
                    }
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
                    image_array = load_image_array(image_path)
                    image_height, image_width = image_array.shape[:2]
                    result = session.predict(image_array, image_path)
                    if not isinstance(result, AutoLabelingResult):
                        raise ValueError("Model returned no AutoLabelingResult")
                    for shape in result.shapes or []:
                        tag_shape_source(shape, "evaluation", self.model_name)
                        predictions.append(shape.to_dict() if hasattr(shape, "to_dict") else dict(shape))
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
                    "ground_truth_flags": task.get("ground_truth_flags") or {},
                }
                records.append(record)
                if self.on_image_result:
                    self.on_image_result(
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
                if self.on_progress:
                    self.on_progress(index + 1, total)
            metrics = compute_metrics(
                records,
                self.task,
                model_load_ms=model_load_ms,
                match_iou=self.match_iou,
                input_width=image_size_width,
                input_height=image_size_height,
            )
            return {
                "status": "completed",
                "metrics": metrics,
                "model_load_ms": model_load_ms,
                "duration_ms": (time.perf_counter() - started_at) * 1000.0,
            }
        finally:
            if session is not None:
                session.unload()


__all__ = ["EvaluationEngine", "_object_count", "_positive_int"]
