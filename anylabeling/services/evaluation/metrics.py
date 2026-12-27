"""Qt-free evaluation metrics for classification, detection, segmentation and pose.

The evaluator receives plain annotation-shape dictionaries (the same contract
as ``Shape.to_dict()``) and model predictions.  It intentionally does not
write annotations and does not depend on the GUI.

Metric conventions (also recorded in every report):

* TP/FP/FN are object-level for detect/seg/pose and class-flag-level for
  classification;
* precision/recall/F1 use a fixed matching IoU of 0.5 for object tasks;
* mAP@0.5 and mAP@0.5:0.95 are computed per class and averaged over classes
  that have ground truth; classification has no probabilities available in
  the adapter contract, so its mAP is reported as ``None``;
* when a caller knows that at least one prediction has no confidence score
  (external CSV imports), ``confidence_available=False`` reports per-class AP
  and overall mAP as ``None`` instead of falling back to score ``1.0`` while
  keeping TP/FP/FN/P/R/F1/TN unchanged; classification is unaffected because
  its mAP is already ``None``;
* TN is reported at image level for object tasks (no GT and no prediction)
  and per class for classification;
* pose matching uses the predicted/GT object box IoU at this first phase
  (keypoint-only matching is not part of the metric report yet).
"""

from __future__ import annotations

import math
import statistics
from typing import Any, Iterable

from shapely.geometry import Polygon

TASK_ALIASES = {
    "detect": "detect",
    "detection": "detect",
    "det": "detect",
    "segment": "segment",
    "segmentation": "segment",
    "seg": "segment",
    "classify": "classify",
    "classification": "classify",
    "cls": "classify",
    "pose": "pose",
    "obb": "obb",
}


def _norm_task(task: str) -> str:
    return TASK_ALIASES.get(str(task or "").strip().lower(), "detect")


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _positive_int(value: Any) -> int | None:
    number = _num(value)
    if number is None or number <= 0:
        return None
    return int(number)


def _points(shape: dict[str, Any]) -> list[tuple[float, float]]:
    result = []
    for point in shape.get("points") or []:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        x, y = _num(point[0]), _num(point[1])
        if x is None or y is None:
            continue
        result.append((x, y))
    return result


def _bbox(shape: dict[str, Any]):
    points = _points(shape)
    if not points:
        return None
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _box_iou(a, b):
    if a is None or b is None:
        return 0.0
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    intersection = iw * ih
    if intersection <= 0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union > 0 else 0.0


def _polygon(shape: dict[str, Any]):
    shape_type = str(shape.get("shape_type") or "")
    points = _points(shape)
    if not points:
        return None
    if shape_type == "rectangle" and len(points) == 2:
        x1, y1 = points[0]
        x2, y2 = points[1]
        points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if len(points) < 3:
        return None
    holes = []
    for ring in shape.get("holes") or []:
        hole = []
        for point in ring or []:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                hole = []
                break
            x, y = _num(point[0]), _num(point[1])
            if x is None or y is None:
                hole = []
                break
            hole.append((x, y))
        if len(hole) >= 3:
            holes.append(hole)
    try:
        polygon = Polygon(points, holes)
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        return polygon if not polygon.is_empty else None
    except Exception:  # noqa: BLE001 - malformed prediction/annotation
        return None


def _mask_iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    poly_a = _polygon(a)
    poly_b = _polygon(b)
    if poly_a is None or poly_b is None:
        return _box_iou(_bbox(a), _bbox(b))
    union = poly_a.union(poly_b).area
    if union <= 0:
        return 0.0
    return poly_a.intersection(poly_b).area / union


def _shape_iou(shape_a, shape_b, task):
    if task == "segment":
        return _mask_iou(shape_a, shape_b)
    return _box_iou(_bbox(shape_a), _bbox(shape_b))


def _object_shapes(shapes: Iterable[dict], task: str) -> list[dict]:
    result = []
    for shape in shapes or []:
        if not isinstance(shape, dict):
            continue
        if shape.get("difficult"):
            continue
        shape_type = shape.get("shape_type")
        if task == "pose":
            if shape_type in ("rectangle", "rotation", "quadrilateral", "polygon"):
                result.append(shape)
        elif task == "segment":
            if shape_type in ("polygon", "rectangle", "rotation", "quadrilateral"):
                result.append(shape)
        else:
            if shape_type in (
                "rectangle",
                "rotation",
                "quadrilateral",
                "polygon",
                "circle",
            ):
                result.append(shape)
    return result


def _average_precision(tp_flags: list[bool], n_gt: int) -> float:
    if n_gt <= 0 or not tp_flags:
        return 0.0
    tp = 0
    fp = 0
    recalls = []
    precisions = []
    for is_tp in tp_flags:
        if is_tp:
            tp += 1
        else:
            fp += 1
        recalls.append(tp / n_gt)
        precisions.append(tp / (tp + fp) if tp + fp else 0.0)
    for index in range(len(precisions) - 2, -1, -1):
        precisions[index] = max(precisions[index], precisions[index + 1])
    total = 0.0
    index = 0
    for step in range(101):
        target = step / 100.0
        while index < len(recalls) and recalls[index] < target:
            index += 1
        total += precisions[index] if index < len(recalls) else 0.0
    return total / 101.0


def _matching_for_threshold(records, task, threshold):
    """Return per-class TP/FP/FN and AP at one IoU threshold."""

    classes = set()
    gt_by_image: dict[Any, dict[str, list[dict]]] = {}
    pred_by_image: dict[Any, dict[str, list[tuple[float, dict]]]] = {}
    for record in records:
        image_id = record.get("image_id")
        gt_map: dict[str, list[dict]] = {}
        for shape in _object_shapes(record.get("ground_truth"), task):
            label = str(shape.get("label") or "")
            gt_map.setdefault(label, []).append(shape)
            classes.add(label)
        pred_map: dict[str, list[tuple[float, dict]]] = {}
        for shape in _object_shapes(record.get("predictions"), task):
            label = str(shape.get("label") or "")
            score = _num(shape.get("score"))
            pred_map.setdefault(label, []).append(
                (score if score is not None else 1.0, shape)
            )
            classes.add(label)
        gt_by_image[image_id] = gt_map
        pred_by_image[image_id] = pred_map

    per_class: dict[str, dict[str, Any]] = {}
    for label in sorted(classes):
        n_gt = sum(
            len(gt_by_image[image_id].get(label, []))
            for image_id in gt_by_image
        )
        predictions = []
        for image_id, pred_map in pred_by_image.items():
            for score, shape in pred_map.get(label, []):
                predictions.append((image_id, score, shape))
        predictions.sort(key=lambda item: item[1], reverse=True)
        matched: dict[Any, set[int]] = {}
        tp_flags: list[bool] = []
        tp = fp = 0
        for image_id, _score, pred in predictions:
            gt_shapes = gt_by_image[image_id].get(label, [])
            used = matched.setdefault(image_id, set())
            best_index = None
            best_iou = -1.0
            for index, gt in enumerate(gt_shapes):
                if index in used:
                    continue
                iou = _shape_iou(pred, gt, task)
                if iou > best_iou:
                    best_iou = iou
                    best_index = index
            if best_index is not None and best_iou >= threshold:
                used.add(best_index)
                tp += 1
                tp_flags.append(True)
            else:
                fp += 1
                tp_flags.append(False)
        fn = max(0, n_gt - tp)
        per_class[label] = {
            "gt": n_gt,
            "predictions": len(predictions),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "ap": _average_precision(tp_flags, n_gt),
        }
    return per_class


def _classification_metrics(records):
    labels = set()
    counts: dict[str, dict[str, int]] = {}
    for record in records:
        gt_flags = record.get("ground_truth_flags") or {}
        pred_flags = (record.get("result") or {}).get("flags") or {}
        image_labels = set(gt_flags) | set(pred_flags)
        labels.update(image_labels)
        for label in image_labels:
            bucket = counts.setdefault(
                label, {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
            )
            gt = bool(gt_flags.get(label))
            pred = bool(pred_flags.get(label))
            if gt and pred:
                bucket["tp"] += 1
            elif pred and not gt:
                bucket["fp"] += 1
            elif gt and not pred:
                bucket["fn"] += 1
            else:
                bucket["tn"] += 1
    per_class = {}
    for label in sorted(labels):
        bucket = counts[label]
        tp, fp, fn = bucket["tp"], bucket["fp"], bucket["fn"]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        per_class[label] = {
            **bucket,
            "gt": tp + fn,
            "predictions": tp + fp,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "ap": None,
            "ap50": None,
            "ap50_95": None,
        }
    return per_class, {"mAP50": None, "mAP50_95": None}


def compute_metrics(
    records: list[dict[str, Any]],
    task: str = "detect",
    *,
    model_load_ms: float = 0.0,
    match_iou: float = 0.5,
    thresholds: Iterable[float] | None = None,
    input_width: int | None = None,
    input_height: int | None = None,
    confidence_available: bool = True,
) -> dict[str, Any]:
    """Compute P/R/mAP/TP-FP-FN/TN, timing and sizes from per-image records.

    Each record has ``image_id``, ``predictions`` (shape dicts),
    ``ground_truth`` (shape dicts), optional ``result`` (with flags for
    classification), ``ground_truth_flags`` and optional
    ``image_width``/``image_height``.  Model input dimensions are recorded
    when supplied by the caller.

    ``confidence_available=False`` keeps every count and P/R/F1/TN value
    unchanged but reports per-class ``ap``/``ap50``/``ap50_95`` and overall
    ``mAP50``/``mAP50_95`` as ``None`` and appends a note; the default
    ``True`` preserves the existing model-evaluation behavior.  Classification
    output is unaffected (its mAP is already ``None``).
    """

    task = _norm_task(task)
    thresholds = list(
        thresholds
        if thresholds is not None
        else [round(0.5 + 0.05 * step, 2) for step in range(10)]
    )
    if match_iou not in thresholds:
        thresholds.append(match_iou)
    record_list = list(records or [])
    durations = [
        _num(record.get("duration_ms")) or 0.0 for record in record_list
    ]
    image_size_pairs = set()
    for record in record_list:
        width = _positive_int(record.get("image_width"))
        height = _positive_int(record.get("image_height"))
        if width is not None and height is not None:
            image_size_pairs.add((width, height))
    image_sizes = [
        [width, height] for width, height in sorted(image_size_pairs)
    ]

    if task == "classify":
        per_class, map_values = _classification_metrics(record_list)
        overall_counts = {
            key: sum(item[key] for item in per_class.values())
            for key in ("tp", "fp", "fn", "tn")
        }
        predicted = sum(item["predictions"] for item in per_class.values())
        gt_count = sum(item["gt"] for item in per_class.values())
        tp, fp, fn = (
            overall_counts["tp"],
            overall_counts["fp"],
            overall_counts["fn"],
        )
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        overall = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": overall_counts["tn"],
            "mAP50": None,
            "mAP50_95": None,
            "num_images": len(record_list),
            "num_gt": gt_count,
            "num_predictions": predicted,
            "image_tn": None,
            "image_fp": None,
            "image_fn": None,
            "image_tp": None,
            "match_iou": match_iou,
        }
        notes = [
            "TN is class-flag-level for classification.",
            "mAP is unavailable because the adapter contract exports class flags without probabilities.",
        ]
    else:
        if confidence_available:
            results_by_threshold = {
                threshold: _matching_for_threshold(
                    record_list, task, threshold
                )
                for threshold in thresholds
            }
            base = results_by_threshold[match_iou]
            labels = sorted(
                set().union(
                    *(set(item) for item in results_by_threshold.values())
                )
                if results_by_threshold
                else set()
            )
        else:
            # AP/mAP are reported as unavailable.  Only the matching at
            # ``match_iou`` is needed for TP/FP/FN and P/R/F1/TN, so the
            # expensive per-threshold AP passes are skipped.
            base = _matching_for_threshold(record_list, task, match_iou)
            labels = sorted(base)
        per_class = {}
        for label in labels:
            item = base.get(label, {"tp": 0, "fp": 0, "fn": 0, "gt": 0, "predictions": 0})
            tp, fp, fn = item["tp"], item["fp"], item["fn"]
            precision = tp / (tp + fp) if tp + fp else 0.0
            recall = tp / (tp + fn) if tp + fn else 0.0
            f1 = (
                2 * precision * recall / (precision + recall)
                if precision + recall
                else 0.0
            )
            if confidence_available:
                ap_by_threshold = {
                    threshold: results_by_threshold[threshold]
                    .get(label, {})
                    .get("ap", 0.0)
                    for threshold in thresholds
                }
                ap = ap_by_threshold.get(0.5, 0.0)
                ap50 = ap_by_threshold.get(0.5, 0.0)
                ap50_95 = (
                    sum(
                        ap_by_threshold.get(threshold, 0.0)
                        for threshold in thresholds
                        if threshold >= 0.5
                    )
                    / max(
                        1,
                        sum(1 for threshold in thresholds if threshold >= 0.5),
                    )
                )
            else:
                ap = ap50 = ap50_95 = None
            per_class[label] = {
                "gt": item.get("gt", 0),
                "predictions": item.get("predictions", 0),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "ap": ap,
                "ap50": ap50,
                "ap50_95": ap50_95,
            }
        eval_labels = [
            label for label, item in per_class.items() if item["gt"] > 0
        ]
        if confidence_available:
            mAP50 = (
                sum(per_class[label]["ap50"] for label in eval_labels)
                / len(eval_labels)
                if eval_labels
                else 0.0
            )
            mAP50_95 = (
                sum(per_class[label]["ap50_95"] for label in eval_labels)
                / len(eval_labels)
                if eval_labels
                else 0.0
            )
        else:
            mAP50 = None
            mAP50_95 = None
        tp = sum(item["tp"] for item in per_class.values())
        fp = sum(item["fp"] for item in per_class.values())
        fn = sum(item["fn"] for item in per_class.values())
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        image_tn = image_fp = image_fn = image_tp = 0
        for record in record_list:
            gt_count = len(
                _object_shapes(record.get("ground_truth"), task)
            )
            pred_count = len(
                _object_shapes(record.get("predictions"), task)
            )
            if gt_count == 0 and pred_count == 0:
                image_tn += 1
            elif gt_count == 0 and pred_count > 0:
                image_fp += 1
            elif gt_count > 0 and pred_count == 0:
                image_fn += 1
            else:
                image_tp += 1
        overall = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "mAP50": mAP50,
            "mAP50_95": mAP50_95,
            "num_images": len(record_list),
            "num_gt": sum(item["gt"] for item in per_class.values()),
            "num_predictions": sum(
                item["predictions"] for item in per_class.values()
            ),
            "image_tn": image_tn,
            "image_fp": image_fp,
            "image_fn": image_fn,
            "image_tp": image_tp,
            "match_iou": match_iou,
        }
        notes = [
            "TP/FP/FN are object-level; TN is image-level (no GT and no prediction).",
            "P/R/F1 use the fixed matching IoU recorded in match_iou.",
        ]
        if task == "pose":
            notes.append(
                "Pose metrics currently match instances by bounding-box IoU; keypoint OKS is not reported yet."
            )
        if not confidence_available:
            notes.append(
                "mAP is unavailable because at least one prediction has no confidence score."
            )
    sorted_durations = sorted(durations)
    timing = {
        "model_load_ms": float(model_load_ms or 0.0),
        "total_ms": sum(durations),
        "mean_ms": (sum(durations) / len(durations)) if durations else 0.0,
        "median_ms": (
            statistics.median(sorted_durations) if sorted_durations else 0.0
        ),
        "max_ms": max(sorted_durations) if sorted_durations else 0.0,
    }
    return {
        "schema_version": 2,
        "task": task,
        "match_iou": match_iou,
        "iou_thresholds": thresholds,
        "overall": overall,
        "per_class": per_class,
        "timing": timing,
        "input_width": _positive_int(input_width),
        "input_height": _positive_int(input_height),
        "image_sizes": image_sizes,
        "notes": notes,
    }
