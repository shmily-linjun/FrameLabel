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
from .metrics import compute_metrics

if TYPE_CHECKING:
    from .store import EvaluationStore

__all__ = [
    "NoMatchingEvaluationImagesError",
    "PreparedModelRun",
    "LatestModelSummary",
    "build_latest_model_summary",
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


@dataclass
class LatestModelSummary:
    """Read-only merged per-image latest view for one model (not persisted).

    ``run`` keeps the latest completed run's metadata shape but carries
    ``image_count`` = number of images covered by the merged view and freshly
    computed merged ``metrics`` (recomputed via ``compute_metrics`` on merged
    predictions, never an average of run mAP values).  ``counts_by_image`` and
    ``predictions_by_image`` drive the file table's Inference column and the
    canvas evaluation overlay respectively.
    """

    run: dict[str, Any]
    counts_by_image: dict[int, int]
    predictions_by_image: dict[int, list[dict[str, Any]]]
    run_id_by_image: dict[int, int]


def build_latest_model_summary(
    repository: Any,
    store: "EvaluationStore",
    model_key: str,
) -> LatestModelSummary | None:
    """Assemble per-image latest results across completed runs of a model.

    Ground truth is read read-only via ``repository.load_annotation``; images
    whose GT cannot be loaded still contribute overlay/counts but are skipped
    in metric records (same policy as ``prepare_model_run``).
    """

    latest_run = store.latest_completed_run(model_key)
    if latest_run is None:
        return None
    rows = store.latest_image_results_for_model(model_key)
    if not rows:
        return None

    counts_by_image: dict[int, int] = {}
    predictions_by_image: dict[int, list[dict[str, Any]]] = {}
    run_id_by_image: dict[int, int] = {}
    records: list[dict[str, Any]] = []
    for row in rows:
        image_id = int(row["image_id"])
        counts_by_image[image_id] = int(row["object_count"])
        predictions_by_image[image_id] = list(row["predictions"])
        run_id_by_image[image_id] = int(row["run_id"])
        try:
            annotation = repository.load_annotation(image_id)
        except Exception:  # noqa: BLE001 - skip unreadable GT in metrics only
            continue
        records.append(
            {
                "image_id": image_id,
                "duration_ms": float(row["duration_ms"] or 0.0),
                "image_width": row["image_width"],
                "image_height": row["image_height"],
                "predictions": list(row["predictions"]),
                "result": row["result"] or {},
                "ground_truth": annotation.shapes or [],
                "ground_truth_flags": annotation.flags or {},
            }
        )

    meta = latest_run.get("metrics") or {}
    timing = meta.get("timing") or {}
    params_match = (latest_run.get("match_params") or {}).get("match_iou")
    match_iou = meta.get("match_iou") or params_match or 0.5
    metrics = compute_metrics(
        records,
        str(meta.get("task") or "detect"),
        model_load_ms=float(
            timing.get("model_load_ms") or latest_run.get("model_load_ms") or 0.0
        ),
        match_iou=float(match_iou),
        input_width=meta.get("input_width"),
        input_height=meta.get("input_height"),
    )
    view_run = dict(latest_run)
    view_run["metrics"] = metrics
    view_run["image_count"] = len(counts_by_image)
    view_run["_merged_latest_per_image"] = True
    return LatestModelSummary(
        run=view_run,
        counts_by_image=counts_by_image,
        predictions_by_image=predictions_by_image,
        run_id_by_image=run_id_by_image,
    )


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
