"""Register an exported training run as an auto-labeling model.

This is the one place where the training side *writes into* the inference side's
contract: after a run is exported to ONNX, this module reads the run's
``args.yaml`` + ONNX metadata and writes ``<project>/<experiment>.yaml`` in the
format ``services/auto_labeling`` consumes.

It lives next to the exporter (not inside it) so the export orchestration and
the auto-labeling registration can be read, tested and changed separately
(2026-12-02 split).  It only depends on data files plus the auto-labeling model
type table; it does not load a model.
"""

import ast
import os
import re

from ...formats.yaml_io import load_yaml_config, save_yaml_config

_MODEL_FAMILIES = (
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
_TASK_SUFFIXES = {
    "detect": "",
    "segment": "_seg",
    "pose": "_pose",
    "obb": "_obb",
    "classify": "_cls",
}


def _load_onnx_metadata(model_path):
    try:
        import onnx

        model = onnx.load(model_path, load_external_data=False)
        return {item.key: item.value for item in model.metadata_props}
    except Exception:
        return {}


def _ordered_names(names):
    if isinstance(names, list):
        return [str(name) for name in names]
    if not isinstance(names, dict) or not names:
        return []

    def sort_key(value):
        try:
            return 0, int(value)
        except (TypeError, ValueError):
            return 1, str(value)

    return [str(names[key]) for key in sorted(names, key=sort_key)]


def _resolve_model_type(model_hint, task):
    family = next(
        (
            model_type
            for marker, model_type in _MODEL_FAMILIES
            if marker in model_hint.lower()
        ),
        None,
    )
    if family is None:
        raise ValueError(
            "Unable to determine the Ultralytics model family from the "
            "training experiment"
        )

    suffix = _TASK_SUFFIXES.get(task)
    if suffix is None:
        raise ValueError(f"Unsupported training task: {task}")
    model_type = f"{family}{suffix}"

    from anylabeling.services.auto_labeling import _CUSTOM_MODELS

    if model_type not in _CUSTOM_MODELS:
        raise ValueError(
            f"X-AnyLabeling does not support loading {family} {task} models"
        )
    return model_type


def create_auto_labeling_config(
    project_path, exported_path, pose_config_path=None
):
    project_path = os.path.abspath(project_path)
    exported_path = os.path.abspath(exported_path)
    if not os.path.isfile(exported_path):
        raise ValueError(f"Exported ONNX model not found: {exported_path}")

    training_args = load_yaml_config(os.path.join(project_path, "args.yaml"))
    if not isinstance(training_args, dict):
        training_args = {}
    metadata = _load_onnx_metadata(exported_path)
    task = str(metadata.get("task") or training_args.get("task") or "").lower()
    model_hint = " ".join(
        (
            str(training_args.get("model", "")),
            str(metadata.get("description", "")),
        )
    )
    model_type = _resolve_model_type(model_hint, task)

    metadata_names = metadata.get("names")
    try:
        names = ast.literal_eval(metadata_names) if metadata_names else None
    except (SyntaxError, ValueError):
        names = None
    if not names:
        data_path = str(training_args.get("data", ""))
        if os.path.isdir(data_path):
            classes_path = os.path.join(data_path, "train")
            classes_path = (
                classes_path if os.path.isdir(classes_path) else data_path
            )
            names = sorted(
                entry.name
                for entry in os.scandir(classes_path)
                if entry.is_dir()
            )
        else:
            data_config = load_yaml_config(data_path)
            names = (
                data_config.get("names")
                if isinstance(data_config, dict)
                else None
            )

    experiment_name = os.path.basename(project_path)
    config_name = re.sub(r"[^A-Za-z0-9._-]+", "_", experiment_name).strip("._")
    config = {
        "type": model_type,
        "name": config_name or "trained-model",
        "provider": "Ultralytics",
        "display_name": experiment_name,
        "model_path": os.path.relpath(exported_path, project_path).replace(
            os.sep, "/"
        ),
    }

    if task == "pose":
        pose_config = load_yaml_config(pose_config_path or "")
        pose_classes = (
            pose_config.get("classes")
            if isinstance(pose_config, dict)
            else None
        )
        if not isinstance(pose_classes, dict) or not pose_classes:
            raise ValueError(
                "A valid pose configuration is required to load this model"
            )
        config.update(
            {
                "conf_threshold": 0.5,
                "iou_threshold": 0.6,
                "kpt_threshold": 0.25,
                "has_visible": bool(pose_config.get("has_visible", True)),
                "classes": pose_classes,
            }
        )
    elif task == "classify":
        class_names = _ordered_names(names)
        if not class_names:
            raise ValueError("Unable to determine the model classes")
        config["classes"] = dict(enumerate(class_names))
    else:
        class_names = _ordered_names(names)
        if not class_names:
            raise ValueError("Unable to determine the model classes")
        config.update(
            {
                "conf_threshold": 0.25,
                "iou_threshold": 0.45,
                "max_det": 300,
                "classes": class_names,
            }
        )

    config_path = os.path.join(project_path, f"{experiment_name}.yaml")
    if not save_yaml_config(config, config_path):
        raise OSError(f"Failed to save model configuration: {config_path}")
    return config_path
