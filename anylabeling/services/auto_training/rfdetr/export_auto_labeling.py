"""Register a trained RF-DETR ONNX model as an auto-labeling model (T16).

The Ultralytics window already had this step (``create_auto_labeling_config``):
after export, write a config next to the artifact and hand it to
``auto_labeling_widget.load_custom_model_config()``.  RF-DETR needs its own
writer because the inference adapter has a different schema:

* ``type`` is ``rfdetr`` (detection) or ``rfdetr_seg`` (segmentation);
* ``classes`` is a mapping of **model class index to name** — RF-DETR logits are
  0-based, so the writer emits ``{0: name0, 1: name1, ...}`` (the shipped COCO
  configs use COCO category ids, which is a different convention);
* no ``input_width/height`` is written: the ONNX adapter reads the static input
  shape and only falls back to the config/defaults when the graph is dynamic.
"""

import os
import re
import time

from ...formats.yaml_io import save_yaml_config

#: Task -> auto-labeling model type.
_TASK_TYPES = {"Segment": "rfdetr_seg", "Detect": "rfdetr"}


def trained_class_names(mapping, fallback_names=()):
    """Ordered, de-duplicated training classes from the data page mapping.

    ``DatasetPanel.class_mapping_plan()`` returns
    ``{source: {"target": str, "enabled": bool}}``; excluded sources must not
    reach the exported model, and merged sources collapse to one class.
    """

    ordered = []
    for info in (mapping or {}).values():
        if not isinstance(info, dict) or not info.get("enabled", True):
            continue
        target = (info.get("target") or "").strip()
        if target and target not in ordered:
            ordered.append(target)
    return ordered or [name for name in fallback_names if name]


def _safe_model_name(source):
    base = os.path.basename(os.path.normpath(source or "rfdetr")) or "rfdetr"
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-._") or "rfdetr"
    return f"{base}-{time.strftime('%Y%m%d-%H%M%S')}"


def create_rfdetr_auto_labeling_config(
    output_dir,
    model_path,
    class_names,
    task,
    display_name="",
):
    """Write the auto-labeling YAML for a trained RF-DETR ONNX model.

    Returns the YAML path; raises ``ValueError``/``FileNotFoundError`` when the
    inputs cannot produce a usable config.
    """

    model_type = _TASK_TYPES.get(task)
    if model_type is None:
        raise ValueError(f"Unsupported task for RF-DETR export: {task!r}")

    class_names = [name for name in class_names if name]
    if not class_names:
        raise ValueError("训练类别为空，无法注册自动标注模型")

    if not os.path.isfile(model_path):
        raise FileNotFoundError(f"ONNX model not found: {model_path}")
    if not os.path.isdir(output_dir):
        raise FileNotFoundError(f"Output directory not found: {output_dir}")

    config_path = os.path.join(output_dir, _safe_model_name(output_dir) + ".yaml")
    config = {
        "type": model_type,
        "name": os.path.splitext(os.path.basename(config_path))[0],
        "provider": "X-AnyLabeling",
        "display_name": display_name or f"RF-DETR ({task})",
        "model_path": os.path.relpath(model_path, output_dir),
        "conf_threshold": 0.50,
        "classes": {index: name for index, name in enumerate(class_names)},
    }
    if not save_yaml_config(config, config_path):
        raise OSError(f"Could not write auto-labeling config: {config_path}")
    return config_path
