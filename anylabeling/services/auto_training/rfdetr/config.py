"""RF-DETR training configuration facts (T16).

Framework-specific defaults live here: the model-variant table (class name,
task, resolution step), the default hyper-parameters and the validation that
must pass before a worker is started.  Nothing here imports ``rfdetr`` or Qt;
the worker and the dialog both read this module so the two cannot disagree.

Docs checked 2026-12-02 (rfdetr 1.12.1): ``train(**kwargs)`` forwards to
``TrainConfig``; ``dataset_dir`` is required; ``resolution`` must be divisible
by ``patch_size * num_windows`` — detected step 32, segmentation step 24
(``RFDETRSegNano``: 12).  ``None``/``0`` means "let RF-DETR use the variant
default", which is why no per-variant resolution is hardcoded here.
"""

import os
from dataclasses import dataclass

from anylabeling.config import get_work_directory

FRAMEWORK = "rfdetr"

_trainer_root_dir = None


def configure_trainer_root_dir(path=None):
    global _trainer_root_dir
    _trainer_root_dir = path


def get_trainer_root_dir():
    if _trainer_root_dir:
        return _trainer_root_dir
    return os.path.join(
        get_work_directory(), "xanylabeling_data", "trainer", "rfdetr"
    )


def get_training_weights_dir():
    return os.path.join(get_trainer_root_dir(), "weights")


def get_settings_config_path():
    return os.path.join(get_trainer_root_dir(), "settings.json")


def get_default_project_dir():
    return os.path.join(get_trainer_root_dir(), "runs")


@dataclass(frozen=True)
class ModelVariant:
    key: str
    class_name: str
    task: str
    resolution_step: int
    display_name: str


#: Resolution steps follow the docs: detection 32, segmentation 24, SegNano 12.
VARIANTS = {
    variant.key: variant
    for variant in (
        ModelVariant("det_nano", "RFDETRNano", "Detect", 32, "RF-DETR Nano"),
        ModelVariant("det_small", "RFDETRSmall", "Detect", 32, "RF-DETR Small"),
        ModelVariant(
            "det_medium", "RFDETRMedium", "Detect", 32, "RF-DETR Medium"
        ),
        ModelVariant("det_large", "RFDETRLarge", "Detect", 32, "RF-DETR Large"),
        ModelVariant(
            "det_xlarge", "RFDETRXLarge", "Detect", 32, "RF-DETR XLarge"
        ),
        ModelVariant(
            "det_2xlarge", "RFDETR2XLarge", "Detect", 32, "RF-DETR 2XLarge"
        ),
        ModelVariant(
            "seg_nano", "RFDETRSegNano", "Segment", 12, "RF-DETR Seg Nano"
        ),
        ModelVariant(
            "seg_small", "RFDETRSegSmall", "Segment", 24, "RF-DETR Seg Small"
        ),
        ModelVariant(
            "seg_medium", "RFDETRSegMedium", "Segment", 24, "RF-DETR Seg Medium"
        ),
        ModelVariant(
            "seg_large", "RFDETRSegLarge", "Segment", 24, "RF-DETR Seg Large"
        ),
        ModelVariant(
            "seg_xlarge", "RFDETRSegXLarge", "Segment", 24, "RF-DETR Seg XLarge"
        ),
        ModelVariant(
            "seg_2xlarge",
            "RFDETRSeg2XLarge",
            "Segment",
            24,
            "RF-DETR Seg 2XLarge",
        ),
    )
}

#: Segmentation is the primary task (user decision, 2026-12-02).
TASK_TYPES = ["Segment", "Detect"]
DEFAULT_VARIANTS = {"Segment": "seg_small", "Detect": "det_small"}

#: Common values from the docs, offered by the dialog as presets.
SUGGESTED_RESOLUTIONS = {
    "Detect": [384, 512, 576, 704],
    "Segment": [312, 384, 432, 504, 624, 768],
}

DEVICE_OPTIONS = ["", "cuda", "cpu", "mps"]

DEFAULT_TRAINING_CONFIG = {
    "epochs": 100,
    "batch_size": 4,  # or "auto" ("" is treated as auto too)
    "grad_accum_steps": 1,
    "resolution": 0,  # 0 = the variant default
    "device": "",
    "lr": 1e-4,
    "lr_encoder": 1.5e-4,
    "use_ema": True,
    "early_stopping": False,
    "early_stopping_patience": 100,
    "eval_interval": 1,
    "tensorboard": True,
}

TRAINING_STATUS_COLORS = {
    "idle": "#6c757d",
    "training": "#6f42c1",
    "completed": "#28a745",
    "error": "#ffc107",
}


def variants_for_task(task):
    return [v for v in VARIANTS.values() if v.task == task]


def get_variant(key):
    return VARIANTS.get(key)


def default_train_args(task="Segment"):
    variant = VARIANTS[DEFAULT_VARIANTS.get(task, "seg_small")]
    return {
        "task": task,
        "variant": variant.key,
        "class_name": variant.class_name,
        "dataset_dir": "",
        "output_dir": "",
        **DEFAULT_TRAINING_CONFIG,
    }


def normalize_batch_size(value):
    """``""``/``None`` mean RF-DETR's ``"auto"``; ints stay ints."""

    if value is None or value == "":
        return "auto"
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("", "auto"):
            return "auto"
        return int(text)
    return int(value)


def validate_train_args(args):
    """Return human-readable problems; an empty list means "start it"."""

    problems = []
    task = args.get("task")
    if task not in TASK_TYPES:
        problems.append(f"Unsupported task type: {task!r}")

    variant = get_variant(args.get("variant", ""))
    if variant is None:
        problems.append(f"Unknown model variant: {args.get('variant')!r}")
    elif task and variant.task != task:
        problems.append(
            f"{variant.display_name} cannot run the {task} task"
        )

    dataset_dir = (args.get("dataset_dir") or "").strip()
    if not dataset_dir:
        problems.append("Select the training dataset first")
    elif not os.path.isdir(dataset_dir):
        problems.append(f"Dataset directory not found: {dataset_dir}")
    elif not (
        os.path.isfile(os.path.join(dataset_dir, "data.yaml"))
        or os.path.isfile(os.path.join(dataset_dir, "data.yml"))
        or os.path.isdir(os.path.join(dataset_dir, "train"))
    ):
        problems.append(
            "The dataset needs a data.yaml (YOLO) or a train/ folder (COCO)"
        )

    try:
        epochs = int(args.get("epochs"))
        if epochs < 1:
            problems.append("Epochs must be at least 1")
    except (TypeError, ValueError):
        problems.append("Epochs must be an integer")

    try:
        batch_size = normalize_batch_size(args.get("batch_size"))
        if batch_size != "auto" and batch_size < 1:
            problems.append("Batch size must be at least 1, or 'auto'")
        elif batch_size == "auto" and (args.get("device") or "").strip() == "cpu":
            problems.append(
                "CPU training needs a concrete batch size, not 'auto'"
            )
    except (TypeError, ValueError):
        problems.append("Batch size must be an integer, or 'auto'")

    try:
        if int(args.get("grad_accum_steps")) < 1:
            problems.append("Gradient accumulation steps must be at least 1")
    except (TypeError, ValueError):
        problems.append("Gradient accumulation steps must be an integer")

    try:
        patience = int(args.get("early_stopping_patience", 100))
        if patience < 1:
            problems.append("Early stopping patience must be at least 1")
    except (TypeError, ValueError):
        problems.append("Early stopping patience must be an integer")

    if variant is not None:
        resolution = args.get("resolution") or 0
        try:
            resolution = int(resolution)
        except (TypeError, ValueError):
            problems.append("Resolution must be an integer")
        else:
            if resolution and resolution % variant.resolution_step:
                problems.append(
                    f"{variant.display_name} needs a resolution divisible by "
                    f"{variant.resolution_step} (got {resolution})"
                )

    output_dir = (args.get("output_dir") or "").strip()
    if not output_dir:
        problems.append("Select an output directory first")

    return problems
