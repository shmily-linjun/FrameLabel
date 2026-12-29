"""Qt-free preparation and creation of model evaluation runs (T35).

Previously ``EvaluationPanel.run_evaluation()`` loaded every ground-truth
annotation from the repository, assembled worker task dictionaries, hashed
the snapshot and called ``EvaluationStore.create_run()`` inside the widget.
Moving those steps here keeps the Qt widget responsible only for collecting
widget inputs, updating panel caches/progress and reporting messages in its
own translation context, while making the run-creation use case unit-testable
without Qt or ``views``.

Execution stays on the caller's thread with the caller-supplied ``store``
connection; callers must pass a store backed by a database connection owned
by that same thread.
"""

from __future__ import annotations

import os.path as osp
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable, Mapping

from .snapshot import snapshot_hash

if TYPE_CHECKING:
    from .store import EvaluationStore

__all__ = [
    "NoMatchingEvaluationImagesError",
    "PreparedModelRun",
    "prepare_model_run",
]


class NoMatchingEvaluationImagesError(ValueError):
    """No valid task images could be prepared; no ``evaluation_run`` created."""

    def __init__(
        self, *, load_errors: Iterable[str] = ()
    ) -> None:
        super().__init__("No matching dataset images were found.")
        self.load_errors = tuple(load_errors or ())


@dataclass
class PreparedModelRun:
    """Result of preparing GT tasks and creating an ``evaluation_run`` row."""

    run: dict[str, Any]
    tasks: list[dict[str, Any]]
    params: dict[str, Any]
    snapshot_hash: str
    load_errors: tuple[str, ...] = ()

    @property
    def image_count(self) -> int:
        return len(self.tasks)


def prepare_model_run(
    repository: Any,
    store: "EvaluationStore",
    *,
    paths: Iterable[str],
    path_to_id: Mapping[str, int],
    model_key: str,
    config: Mapping[str, Any],
    conf: float,
    app_version: str = "",
) -> PreparedModelRun:
    """Read saved ground truth, build tasks/snapshot and create the run row.

    Only persisted database annotations are read (never unsaved canvas state)
    and annotation tables are never written.  Paths absent from ``path_to_id``
    (``normcase(abspath(path))`` keys) or whose ``load_annotation`` fails are
    skipped and recorded in ``load_errors``.  Raises
    :class:`NoMatchingEvaluationImagesError` before any DB write when no task
    survives; exceptions from ``store.create_run`` propagate unchanged.
    """

    tasks: list[dict[str, Any]] = []
    annotations: dict[int, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    load_errors: list[str] = []
    for path in paths:
        image_id = path_to_id.get(osp.normcase(osp.abspath(str(path))))
        if image_id is None:
            continue
        try:
            annotation = repository.load_annotation(image_id)
        except Exception as exc:  # noqa: BLE001 - skip unreadable like panel
            load_errors.append(str(exc))
            continue
        annotations[image_id] = {
            "shapes": annotation.shapes,
            "flags": annotation.flags,
        }
        tasks.append(
            {
                "image_id": image_id,
                "path": str(path),
                "ground_truth": annotation.shapes,
                "ground_truth_flags": annotation.flags,
            }
        )
        rows.append(
            {
                "id": image_id,
                "updated_at": "",
                "object_count": len(annotation.shapes),
            }
        )
    if not tasks:
        raise NoMatchingEvaluationImagesError(load_errors=load_errors)

    params = {
        "conf": conf,
        "iou": (
            config.get("iou_threshold")
            or config.get("nms_threshold")
            or config.get("iou")
        ),
    }
    snapshot = snapshot_hash(rows, annotations)
    run = store.create_run(
        model_key=model_key,
        model_name=str(config.get("display_name") or model_key),
        model_type=str(config.get("type") or ""),
        model_path=str(config.get("model_path") or ""),
        classes=config.get("classes"),
        params=params,
        match_params={"match_iou": 0.5, "tn_scope": "image"},
        snapshot_hash=snapshot,
        image_count=len(tasks),
        app_version=app_version,
    )
    return PreparedModelRun(
        run=run,
        tasks=tasks,
        params=params,
        snapshot_hash=snapshot,
        load_errors=tuple(load_errors),
    )
