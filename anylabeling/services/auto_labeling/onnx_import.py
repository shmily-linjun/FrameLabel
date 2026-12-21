"""Inspect ONNX models and build auto-labeling model configurations.

The goal is to let a user pick a common Ultralytics YOLO or RF-DETR ONNX file
without writing a YAML first.  The service reads ONNX input/output shapes and
metadata, derives the adapter type, class list and input size where possible,
and returns a configuration dictionary compatible with ``ModelManager``.

It is deliberately Qt-free so it can run in a background inspection task and
be unit-tested without a GUI.  YAML remains the escape hatch for models whose
contract cannot be inferred.
"""

from __future__ import annotations

import ast
import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anylabeling.config import get_work_directory
from anylabeling.services.formats.yaml_io import save_yaml_config

from . import _CUSTOM_MODELS


class OnnxImportError(ValueError):
    """Raised when an ONNX file cannot be turned into a usable config."""


#: Adapter types that the direct ONNX import may produce.  The keys are
#: existing auto-labeling model types; values are the task used by the
#: evaluation service.
TYPE_TASKS = {
    "yolov5": "detect",
    "yolov5_seg": "segment",
    "yolov5_cls": "classify",
    "yolov6": "detect",
    "yolov7": "detect",
    "yolov8": "detect",
    "yolov8_seg": "segment",
    "yolov8_pose": "pose",
    "yolov8_cls": "classify",
    "yolov9": "detect",
    "yolov10": "detect",
    "yolo11": "detect",
    "yolo11_seg": "segment",
    "yolo11_pose": "pose",
    "yolo11_cls": "classify",
    "yolo12": "detect",
    "yolo26": "detect",
    "yolo26_seg": "segment",
    "yolo26_pose": "pose",
    "rfdetr": "detect",
    "rfdetr_seg": "segment",
}

_FAMILIES = (
    ("yolo26", "yolo26"),
    ("yolo12", "yolo12"),
    ("yolo11", "yolo11"),
    ("yolov10", "yolov10"),
    ("yolov9", "yolov9"),
    ("yolov8", "yolov8"),
    ("yolov7", "yolov7"),
    ("yolov6", "yolov6"),
    ("yolov5", "yolov5"),
)
_TASK_SUFFIX = {
    "detect": "",
    "segment": "_seg",
    "pose": "_pose",
    "classify": "_cls",
}
_TASK_ALIASES = {
    "detect": "detect",
    "detection": "detect",
    "det": "detect",
    "segment": "segment",
    "segmentation": "segment",
    "seg": "segment",
    "pose": "pose",
    "classify": "classify",
    "classification": "classify",
    "cls": "classify",
}


@dataclass
class OnnxInspection:
    path: str
    inputs: list[dict[str, Any]] = field(default_factory=list)
    outputs: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    names: list[str] | None = None
    family: str | None = None
    task: str | None = None
    suggested_type: str | None = None
    class_count: int | None = None
    input_width: int | None = None
    input_height: int | None = None
    kpt_shape: list[int] | None = None
    warnings: list[str] = field(default_factory=list)


def task_for_type(model_type: str) -> str:
    """Return the coarse task (detect/segment/pose/classify) of an adapter."""

    model_type = str(model_type or "")
    if model_type in TYPE_TASKS:
        return TYPE_TASKS[model_type]
    if model_type.endswith("_seg") or model_type.endswith("_seg_track"):
        return "segment"
    if model_type.endswith("_pose") or model_type.endswith("_pose_track"):
        return "pose"
    if model_type.endswith("_cls"):
        return "classify"
    return "detect"


def type_choices() -> list[tuple[str, str]]:
    """Return (adapter type, task) pairs available for ONNX import."""

    return [
        (model_type, task)
        for model_type, task in TYPE_TASKS.items()
        if model_type in _CUSTOM_MODELS
    ]


def _parse_names(value: str | None) -> list[str] | None:
    if not value:
        return None
    try:
        data = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return None
    if isinstance(data, dict):
        def key(item):
            text = str(item[0])
            return (0, int(text)) if text.isdigit() else (1, text)

        return [str(value) for _, value in sorted(data.items(), key=key)]
    if isinstance(data, (list, tuple)):
        return [str(value) for value in data]
    return None


def _parse_shape(value: str | None) -> list[int] | None:
    if not value:
        return None
    try:
        data = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return None
    if isinstance(data, (int, float)):
        data = [int(data), int(data)]
    if (
        isinstance(data, (list, tuple))
        and len(data) == 2
        and all(isinstance(item, int) for item in data)
    ):
        return list(data)
    return None


def _shape_from_value(value) -> list[Any]:
    result = []
    for dim in value.type.tensor_type.shape.dim:
        if dim.dim_value:
            result.append(int(dim.dim_value))
        elif dim.dim_param:
            result.append(str(dim.dim_param))
        else:
            result.append(None)
    return result


def _family_from_text(text: str) -> str | None:
    lower = text.lower()
    for marker, family in _FAMILIES:
        if marker in lower:
            return family
    return None


def _task_from_metadata(metadata: dict[str, str]) -> str | None:
    raw = str(metadata.get("task") or "").strip().lower()
    return _TASK_ALIASES.get(raw)


def _task_from_name(text: str) -> str | None:
    stem = Path(text).stem.lower()
    for suffix, task in (("seg", "segment"), ("pose", "pose"), ("cls", "classify")):
        if re.search(rf"(?:^|[-_]){suffix}(?:[-_.]|$)", stem):
            return task
    return None


def _looks_like_rfdetr(outputs: list[dict[str, Any]]) -> bool:
    if len(outputs) < 2:
        return False
    first = outputs[0].get("shape") or []
    second = outputs[1].get("shape") or []
    return (
        len(first) == 3
        and len(second) == 3
        and first[-1] == 4
        and second[-1] not in (0, 4)
    )


def _class_count_from_outputs(
    inspection: OnnxInspection, task: str, family: str | None
) -> int | None:
    if not inspection.outputs:
        return None
    shape = inspection.outputs[0].get("shape") or []
    dims = [dim for dim in shape if isinstance(dim, int)]
    if task == "classify":
        for candidate in reversed(shape):
            if isinstance(candidate, int) and candidate > 1:
                return candidate
        return None
    if family in ("yolo26", "yolov10"):
        # End-to-end outputs often have no class-count channel.
        return None
    if len(shape) < 2:
        return None
    if task == "pose":
        return None
    if task == "segment":
        if len(shape) == 3 and isinstance(shape[1], int) and isinstance(shape[2], int):
            if family in ("yolov5", "yolov6", "yolov7"):
                # v5-style output uses 5 values (box + objectness) before nc.
                if shape[2] < shape[1] and shape[2] >= 5 + 32:
                    return max(0, shape[2] - 5 - 32)
            else:
                # v8/v11-seg channel layout: 4 box + nc + 32 mask
                # coefficients; the channel axis is the smaller axis.
                channel = min(shape[1], shape[2])
                if channel >= 4 + 32:
                    return max(0, channel - 4 - 32)
        return None
    if len(shape) == 3 and isinstance(shape[1], int) and isinstance(shape[2], int):
        if family in ("yolov5", "yolov6", "yolov7"):
            if shape[2] < shape[1] and shape[2] >= 6:
                return max(0, shape[2] - 5)
        else:
            channel = min(shape[1], shape[2])
            if channel >= 5:
                return max(0, channel - 4)
    return None


def inspect_onnx(path: str | Path) -> OnnxInspection:
    """Read basic graph metadata from an ONNX file without loading weights."""

    path = os.path.abspath(str(path))
    if not os.path.isfile(path):
        raise FileNotFoundError(f"ONNX model not found: {path}")
    try:
        import onnx

        model = onnx.load(path, load_external_data=False)
    except Exception as exc:  # noqa: BLE001 - caller reports the reason
        raise OnnxImportError(f"Could not read ONNX model: {exc}") from exc
    metadata = {item.key: item.value for item in model.metadata_props}
    inputs = [
        {
            "name": value.name,
            "shape": _shape_from_value(value),
        }
        for value in model.graph.input
    ]
    outputs = [
        {
            "name": value.name,
            "shape": _shape_from_value(value),
        }
        for value in model.graph.output
    ]
    inspection = OnnxInspection(
        path=path,
        inputs=inputs,
        outputs=outputs,
        metadata=metadata,
    )
    inspection.names = _parse_names(metadata.get("names"))
    inspection.kpt_shape = _parse_shape(metadata.get("kpt_shape"))
    text = " ".join(
        (
            path,
            metadata.get("description", ""),
            metadata.get("model_family", ""),
        )
    )
    inspection.family = _family_from_text(text)
    inspection.task = _task_from_metadata(metadata)
    if inspection.task is None:
        inspection.task = _task_from_name(path)
    if inspection.task is None and inspection.kpt_shape:
        inspection.task = "pose"
    if inspection.family is None and _looks_like_rfdetr(outputs):
        inspection.family = "rfdetr"
        if inspection.task is None:
            inspection.task = "segment" if len(outputs) >= 3 else "detect"
    if inspection.task is None:
        # Detection is the safest default; the import dialog still lets the
        # user pick a different adapter explicitly.
        inspection.task = "detect"
        inspection.warnings.append(
            "Task metadata not found; assuming detection."
        )
    if inspection.family is not None:
        if inspection.family == "rfdetr":
            inspection.suggested_type = (
                "rfdetr_seg" if inspection.task == "segment" else "rfdetr"
            )
        else:
            suffix = _TASK_SUFFIX.get(inspection.task)
            if suffix is None:
                inspection.suggested_type = None
            else:
                candidate = f"{inspection.family}{suffix}"
                inspection.suggested_type = (
                    candidate if candidate in _CUSTOM_MODELS else None
                )
    else:
        inspection.warnings.append(
            "Model family not found in metadata or file name; choose the adapter type manually."
        )
    input_shape = inputs[0].get("shape") if inputs else []
    if (
        len(input_shape) == 4
        and isinstance(input_shape[2], int)
        and isinstance(input_shape[3], int)
    ):
        inspection.input_height = input_shape[2]
        inspection.input_width = input_shape[3]
    elif metadata.get("imgsz"):
        size = _parse_shape(metadata.get("imgsz"))
        if size:
            inspection.input_height, inspection.input_width = size
    if inspection.names is not None:
        inspection.class_count = len(inspection.names)
    elif inspection.suggested_type == "rfdetr" or inspection.suggested_type == "rfdetr_seg":
        shape = outputs[1].get("shape") if len(outputs) > 1 else []
        if len(shape) >= 2 and isinstance(shape[-1], int):
            inspection.class_count = shape[-1]
    else:
        inspection.class_count = _class_count_from_outputs(
            inspection, inspection.task, inspection.family
        )
    if inspection.class_count is None:
        inspection.warnings.append(
            "Class count could not be inferred; provide class names in the import dialog."
        )
    return inspection


def _placeholder_names(count: int) -> list[str]:
    return [f"class_{index}" for index in range(int(count))]


def _classes_config(
    model_type: str,
    names: list[str] | None,
    class_count: int | None,
    kpt_shape: list[int] | None,
):
    task = task_for_type(model_type)
    if names is None:
        if class_count is None:
            return None
        names = _placeholder_names(class_count)
    names = [str(name) for name in names]
    if not names:
        return None
    if task == "classify" or model_type in ("rfdetr", "rfdetr_seg"):
        return {index: name for index, name in enumerate(names)}
    if task == "pose":
        keypoint_count = (
            int(kpt_shape[0])
            if kpt_shape and isinstance(kpt_shape[0], int) and kpt_shape[0] > 0
            else 17
        )
        keypoints = [f"kpt_{index}" for index in range(keypoint_count)]
        return {name: list(keypoints) for name in names}
    return names


def _model_name(path: str, display_name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(display_name).stem).strip("._")
    digest = hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()[:10]
    return f"onnx_{stem or 'model'}_{digest}"


def build_model_config(
    path: str | Path,
    *,
    model_type: str | None = None,
    class_names: list[str] | None = None,
    display_name: str | None = None,
    inspection: OnnxInspection | None = None,
) -> dict[str, Any]:
    """Build a model config dictionary from an ONNX file."""

    path = os.path.abspath(str(path))
    inspection = inspection or inspect_onnx(path)
    model_type = model_type or inspection.suggested_type
    if model_type not in _CUSTOM_MODELS:
        raise OnnxImportError(
            "Unable to determine a supported model type; choose one explicitly."
        )
    if model_type not in TYPE_TASKS:
        raise OnnxImportError(
            f"Model type '{model_type}' is not supported by direct ONNX import."
        )
    task = task_for_type(model_type)
    if class_names is not None:
        names = [str(name) for name in class_names if str(name).strip()]
        class_count = len(names)
    else:
        names = inspection.names
        class_count = inspection.class_count
    classes = _classes_config(
        model_type, names, class_count, inspection.kpt_shape
    )
    if classes is None:
        raise OnnxImportError(
            "Class names are missing and the class count could not be inferred."
        )
    display_name = display_name or Path(path).stem
    config: dict[str, Any] = {
        "type": model_type,
        "name": _model_name(path, display_name),
        "provider": "Imported ONNX",
        "display_name": display_name,
        "model_path": path,
        "classes": classes,
    }
    if task == "classify":
        pass
    elif model_type == "rfdetr":
        config["conf_threshold"] = 0.5
    elif model_type == "rfdetr_seg":
        config["conf_threshold"] = 0.5
        config["epsilon"] = 0.001
    elif task == "pose":
        config["conf_threshold"] = 0.5
        config["iou_threshold"] = 0.6
        config["kpt_threshold"] = 0.25
        config["has_visible"] = True
    else:
        config["conf_threshold"] = 0.25
        config["iou_threshold"] = 0.45
    width = inspection.input_width
    height = inspection.input_height
    if model_type in ("rfdetr", "rfdetr_seg") and (
        width is None or height is None
    ):
        default = 432 if model_type == "rfdetr_seg" else 560
        width = width or default
        height = height or default
    elif width is None or height is None:
        width = width or 640
        height = height or 640
    config["input_width"] = int(width)
    config["input_height"] = int(height)
    return config


def write_generated_config(
    config: dict[str, Any], directory: str | Path | None = None
) -> str:
    """Persist a generated YAML so existing model loading can consume it."""

    target_dir = Path(
        directory
        if directory is not None
        else Path(get_work_directory()) / "xanylabeling_data" / "generated_models"
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{config['name']}.yaml"
    if not save_yaml_config(config, str(target)):
        raise OSError(f"Could not write model config: {target}")
    return str(target)
