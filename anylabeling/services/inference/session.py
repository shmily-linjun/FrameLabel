"""Shared, Qt-free inference session.

Both the auto-labeling controller and the evaluation worker use this class so
model resolution, construction, parameter setup, prediction and unloading
exist in exactly one place.
"""

from __future__ import annotations

import copy
import time

from anylabeling.core.logging import logger
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.inference.registry import get_model_class


class InferenceSession:
    """Own one loaded model adapter and expose its inference lifecycle."""

    def __init__(
        self,
        model_config,
        *,
        on_message=None,
        model_class=None,
        copy_config=True,
    ):
        config = (
            copy.deepcopy(model_config or {})
            if copy_config
            else model_config
        )
        config.pop("model", None)
        self.config = config
        self.model_type = config.get("type", "")
        self.on_message = on_message
        cls = model_class or get_model_class(self.model_type)
        started = time.perf_counter()
        self.model = cls(
            config,
            on_message=on_message or (lambda _message: None),
        )
        self.load_ms = (time.perf_counter() - started) * 1000.0
        self._loaded = True

    def set_params(self, conf=None, iou=None) -> None:
        if conf is not None and hasattr(self.model, "set_auto_labeling_conf"):
            self.model.set_auto_labeling_conf(float(conf))
        if iou is not None and hasattr(self.model, "set_auto_labeling_iou"):
            self.model.set_auto_labeling_iou(float(iou))

    def predict(self, image, filename=None, **kwargs) -> AutoLabelingResult:
        result = self.model.predict_shapes(image, filename, **kwargs)
        if isinstance(result, AutoLabelingResult):
            result.image_path = filename
        return result

    @property
    def input_width(self):
        return getattr(self.model, "input_width", None)

    @property
    def input_height(self):
        return getattr(self.model, "input_height", None)

    def unload(self) -> None:
        if not self._loaded:
            return
        self._loaded = False
        try:
            self.model.unload()
        except Exception as error:  # noqa: BLE001
            logger.warning("Error while unloading model: %s", error)


__all__ = ["InferenceSession"]
