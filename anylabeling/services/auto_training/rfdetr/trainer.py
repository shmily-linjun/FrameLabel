"""RF-DETR worker command helpers (Qt-free service layer)."""

from __future__ import annotations

from ...training.runtime.environment import build_app_worker_command
from .environment import get_worker_script_path

#: Same wire protocol as the Ultralytics training worker (plain JSON lines).
TRAINING_WORKER_EVENT_PREFIX = "__XANYLABELING_TRAIN_EVENT__="


def build_training_worker_command(
    payload_path: str,
    python_executable=None,
    external=False,
):
    return build_app_worker_command(
        payload_path,
        "rfdetr-worker",
        script_path=get_worker_script_path() if external else None,
        python_executable=python_executable,
        external=external,
    )


__all__ = ["TRAINING_WORKER_EVENT_PREFIX", "build_training_worker_command"]
