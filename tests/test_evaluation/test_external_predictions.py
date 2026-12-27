"""Service tests for external prediction CSV evaluation (T30).

Covers the Qt-free contract: CSV parsing/validation/encoding, image mapping,
scope/coverage counts, plan construction, and the end-to-end
``prepare -> execute -> EvaluationStore`` path (including atomic rollback,
cancellation, worker-thread execution and unmodified annotations).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import uuid
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetNotFoundError
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.dataset.schema import SCHEMA_VERSION
from anylabeling.services.evaluation.external_predictions import (
    EXTERNAL_CSV_KEY_PREFIX,
    EXTERNAL_CSV_MODEL_TYPE,
    EXTERNAL_CSV_VERSION,
    MVP_TASKS,
    CsvIssue,
    ExternalPredictionCancelled,
    ExternalPredictionError,
    ExternalRunPlan,
    TargetImage,
    execute_external_run,
    external_csv_key,
    is_external_run,
    prepare_external_csv,
    suggest_task,
)
from anylabeling.services.evaluation.metrics import compute_metrics
from anylabeling.services.evaluation.snapshot import snapshot_hash
from anylabeling.services.evaluation.store import EvaluationStore

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIDENCE_NOTE = (
    "mAP is unavailable because at least one prediction has no confidence "
    "score."
)


# -- fixtures / helpers ----------------------------------------------------
@pytest.fixture
def workspace():
    root = (
        REPO_ROOT
        / "temporary"
        / "audit-20261227"
        / "t30-service"
        / f"case-{uuid.uuid4().hex[:10]}"
    )
    root.mkdir(parents=True, exist_ok=False)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _write_csv(directory, name, text, encoding="utf-8"):
    path = Path(directory) / name
    path.write_bytes(text.encode(encoding))
    return path


def _active_images():
    return [
        {
            "id": 1,
            "rel_path": "images/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 2,
            "rel_path": "images/b.png",
            "file_name": "b.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 3,
            "rel_path": "images/c.png",
            "file_name": "c.png",
            "width": 100,
            "height": 100,
        },
    ]


def _prepare(
    directory,
    text,
    *,
    task="detect",
    encoding="auto",
    write_encoding="utf-8",
    active=None,
    target_ids=None,
    categories=("bolt", "nut"),
    dataset_root=None,
    name="predictions.csv",
):
    csv_path = _write_csv(directory, name, text, encoding=write_encoding)
    return prepare_external_csv(
        csv_path,
        task=task,
        encoding=encoding,
        dataset_root=(
            directory if dataset_root is None else dataset_root
        ),
        active_images=_active_images() if active is None else active,
        target_image_ids=[1, 2, 3] if target_ids is None else target_ids,
        category_names=categories,
    )


def _prepare_from_repository(
    workspace, repository, csv_path, *, task="detect", target_ids=None
):
    active = repository.image_summaries()
    if target_ids is None:
        target_ids = [int(row["id"]) for row in active]
    categories = [str(row["name"]) for row in repository.list_categories()]
    return prepare_external_csv(
        csv_path,
        task=task,
        dataset_root=workspace,
        active_images=active,
        target_image_ids=target_ids,
        category_names=categories,
    )


@contextmanager
def _open_dataset(workspace):
    database = DatasetDatabase.create(workspace / "xanylabeling.db", name="t30")
    try:
        yield database, DatasetRepository(database)
    finally:
        database.close()


def _rect(label, x1, y1, x2, y2):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
        "difficult": False,
        "flags": {},
    }


def _polygon(label, points):
    return {
        "label": label,
        "shape_type": "polygon",
        "points": [list(point) for point in points],
        "difficult": False,
        "flags": {},
    }


def _reference_snapshot_hash(rows, annotations):
    """Copy of the pre-T30 ``evaluation_panel._snapshot_hash`` algorithm."""

    digest = hashlib.sha256()
    for row in sorted(rows, key=lambda item: int(item["id"])):
        digest.update(str(row["id"]).encode("utf-8"))
        digest.update(str(row.get("updated_at") or "").encode("utf-8"))
        digest.update(str(row.get("object_count") or 0).encode("utf-8"))
        annotation = annotations.get(int(row["id"]), {})
        digest.update(
            json.dumps(
                {
                    "shapes": annotation.get("shapes", []),
                    "flags": annotation.get("flags", {}),
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        )
    return digest.hexdigest()


def _evaluation_counts(database):
    counts = database.table_counts()
    return (
        counts["evaluation_run"],
        counts["evaluation_image"],
        counts["evaluation_prediction"],
    )


# -- snapshot hash ---------------------------------------------------------
def test_snapshot_hash_matches_panel_algorithm_and_is_locked():
    rows = [
        {"id": 2, "updated_at": "", "object_count": 0},
        {"id": 1, "updated_at": "", "object_count": 1},
    ]
    annotations = {
        1: {
            "shapes": [
                {
                    "label": "bolt",
                    "points": [[1.5, 2.0], [3.0, 4.0]],
                    "flags": {},
                }
            ],
            "flags": {"checked": True},
        },
        2: {"shapes": [], "flags": {}},
    }
    expected = _reference_snapshot_hash(rows, annotations)
    assert snapshot_hash(rows, annotations) == expected
    # Fixed digest: both the panel wrapper and the service helper must keep
    # producing exactly the pre-T30 hash for the same ground truth.
    assert expected == (
        "1658e50d4759d37f792c32856981e35e5c0c227910006596e544e8d3ab59a2c6"
    )


def test_snapshot_hash_is_order_independent_and_sensitive():
    rows = [
        {"id": 1, "updated_at": "", "object_count": 1},
        {"id": 2, "updated_at": "", "object_count": 0},
    ]
    annotations = {
        1: {
            "shapes": [{"label": "bolt", "points": [[0, 0], [1, 1]]}],
            "flags": {"checked": True},
        },
        2: {"shapes": [], "flags": {}},
    }
    base = snapshot_hash(rows, annotations)
    assert snapshot_hash(list(reversed(rows)), annotations) == base

    changed_flags = {
        1: {
            "shapes": annotations[1]["shapes"],
            "flags": {"checked": False},
        },
        2: annotations[2],
    }
    assert snapshot_hash(rows, changed_flags) != base

    changed_shapes = {
        1: {
            "shapes": [
                {"label": "bolt", "points": [[0, 0], [2, 2]]}
            ],
            "flags": {"checked": True},
        },
        2: annotations[2],
    }
    assert snapshot_hash(rows, changed_shapes) != base

    # Missing annotations hash as empty shapes/flags.
    solo_rows = [{"id": 9, "updated_at": "", "object_count": 0}]
    assert snapshot_hash(solo_rows, {}) == _reference_snapshot_hash(
        solo_rows, {}
    )
    # ``updated_at``/``object_count`` default like the panel helper.
    plain_rows = [{"id": 5}]
    assert snapshot_hash(plain_rows, {}) == _reference_snapshot_hash(
        plain_rows, {}
    )


def test_snapshot_hash_matches_panel_local_wrapper():
    # The panel keeps ``_snapshot_hash`` as a thin wrapper for existing
    # callers; it must delegate to the same shared algorithm.
    from anylabeling.views.labeling.widgets.evaluation_panel import (
        _snapshot_hash,
    )

    rows = [
        {"id": 2, "updated_at": "", "object_count": 0},
        {"id": 1, "updated_at": "", "object_count": 1},
    ]
    annotations = {
        1: {
            "shapes": [{"label": "bolt", "shape_type": "rectangle"}],
            "flags": {"checked": True},
        }
    }
    assert _snapshot_hash(rows, annotations) == snapshot_hash(
        rows, annotations
    )
    assert snapshot_hash(rows, annotations) == _reference_snapshot_hash(
        rows, annotations
    )


# -- identity helpers ------------------------------------------------------
def test_external_identity_helpers():
    assert EXTERNAL_CSV_MODEL_TYPE == "external_csv"
    assert EXTERNAL_CSV_KEY_PREFIX == "external_csv:"
    assert EXTERNAL_CSV_VERSION == 1
    assert MVP_TASKS == ("detect", "segment")

    digest = "AB" * 32
    assert external_csv_key("detect", digest) == (
        "external_csv:detect:" + "ab" * 8
    )
    assert external_csv_key("detection", digest) == (
        "external_csv:detect:" + "ab" * 8
    )
    assert external_csv_key("segment", digest) == (
        "external_csv:segment:" + "ab" * 8
    )
    with pytest.raises(ExternalPredictionError) as caught:
        external_csv_key("classify", digest)
    assert caught.value.issues[0].code == "unsupported_task"

    assert is_external_run({"model_type": "external_csv"}) is True
    assert is_external_run({"model_type": "yolo11"}) is False
    assert is_external_run({}) is False
    assert is_external_run(None) is False


# -- suggest_task ----------------------------------------------------------
def test_suggest_task_from_header(workspace):
    detect = _write_csv(
        workspace,
        "detect.csv",
        "filename,class,score,xmin,ymin,xmax,ymax\n",
    )
    segment = _write_csv(
        workspace, "segment.csv", "Image, Label, polygon\n"
    )
    both = _write_csv(
        workspace, "both.csv", "image,label,x1,y1,x2,y2,points\n"
    )
    neither = _write_csv(
        workspace, "neither.csv", "image,label,confidence\n"
    )
    leading = _write_csv(
        workspace, "leading.csv", "\n\nimage,label,x1,y1,x2,y2\n"
    )
    gbk = _write_csv(
        workspace,
        "gbk.csv",
        "image,label,points,备注\n",
        encoding="gb18030",
    )
    assert suggest_task(detect) == "detect"
    assert suggest_task(segment) == "segment"
    assert suggest_task(both) is None
    assert suggest_task(neither) is None
    assert suggest_task(leading) == "detect"
    assert suggest_task(gbk) == "segment"
    assert suggest_task(gbk, encoding="gb18030") == "segment"
    with pytest.raises(ExternalPredictionError):
        suggest_task(gbk, encoding="utf-8")

    with pytest.raises(ExternalPredictionError) as caught:
        suggest_task(workspace / "missing.csv")
    assert caught.value.issues[0].code == "file_not_found"

    empty = workspace / "empty.csv"
    empty.write_bytes(b"")
    with pytest.raises(ExternalPredictionError) as caught:
        suggest_task(empty)
    assert caught.value.issues[0].code == "empty_file"

    blanks = _write_csv(workspace, "blanks.csv", "\n   \n")
    with pytest.raises(ExternalPredictionError) as caught:
        suggest_task(blanks)
    assert caught.value.issues[0].code == "missing_header"


# -- detect parsing --------------------------------------------------------
def test_prepare_detect_aliases_order_extra_columns_and_payloads(workspace):
    active = [
        {
            "id": 1,
            "rel_path": "images/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 2,
            "rel_path": "images/b.png",
            "file_name": "b.png",
            "width": None,
            "height": None,
        },
        {
            "id": 3,
            "rel_path": "images/c.png",
            "file_name": "c.png",
            "width": 100,
            "height": 100,
        },
    ]
    plan = _prepare(
        workspace,
        "object_id,ymax,xmin,class,filename,confidence,ymin,xmax,note\n"
        "42,50,10,bolt,images/a.png,0.9,10,50,hello\n"
        "43,20,10,nut,images/b.png,,10,20,missing score\n"
        "44,90,60,bolt,images/a.png,0.8,60,90,second\n",
        active=active,
        target_ids=[1, 2, 3],
        categories=["bolt", "nut"],
    )
    assert plan.task == "detect"
    assert plan.geometry == "bbox_xyxy"
    assert plan.header == (
        "object_id",
        "ymax",
        "xmin",
        "class",
        "filename",
        "confidence",
        "ymin",
        "xmax",
        "note",
    )
    assert plan.encoding == "utf-8-sig"
    assert plan.csv_name == "predictions.csv"
    assert plan.csv_path == str(workspace / "predictions.csv")
    assert plan.csv_sha256 == hashlib.sha256(
        (workspace / "predictions.csv").read_bytes()
    ).hexdigest()
    assert plan.csv_size == (workspace / "predictions.csv").stat().st_size
    assert plan.extra_columns == ("object_id", "note")
    assert [target.id for target in plan.target_images] == [1, 2, 3]
    assert plan.target_images[1].width is None
    assert plan.target_images[1].height is None
    assert list(plan.predictions_by_image) == [1, 2, 3]
    assert plan.predictions_by_image[3] == []
    assert plan.confidence_available is False
    assert plan.counts["confidence_available"] is False

    first = plan.predictions_by_image[1][0]
    assert first == {
        "label": "bolt",
        "score": 0.9,
        "shape_type": "rectangle",
        "points": [[10.0, 10.0], [50.0, 10.0], [50.0, 50.0], [10.0, 50.0]],
        "difficult": False,
        "flags": {},
        "source": "evaluation",
        "source_model": "external_csv:predictions.csv",
    }
    assert plan.predictions_by_image[2][0]["score"] is None
    assert plan.counts["rows_total"] == 3
    assert plan.counts["rows_valid"] == 3
    assert plan.counts["rows_skipped"] == 0
    assert plan.counts["empty_marker_rows"] == 0
    assert plan.counts["missing_confidence"] == 1
    assert plan.counts["missing_confidence_rows"] == 1
    assert plan.counts["predictions"] == 3
    assert plan.counts["target_images"] == 3
    assert plan.counts["images_with_rows"] == 2
    assert plan.counts["images_without_rows"] == 1
    assert plan.counts["target_images_with_predictions"] == 2
    assert plan.counts["target_images_without_rows"] == 1
    assert plan.counts["extra_columns"] == 2
    assert plan.counts["bounds_unchecked_images"] == 1
    assert plan.counts["out_of_bounds"] == 0
    assert plan.issues == ()
    assert plan.unknown_labels == ()


def test_prepare_segment_points_forms_and_closing_duplicate(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,points\n"
        'images/a.png,scratch,0.9,"[[10,10],[50,10],[50,50],[10,50]]"\n'
        'images/b.png,scratch,0.8,"20,20;60,20;60,60;20,60"\n'
        'images/a.png,scratch,0.7,"[[60,60],[80,60],[80,80],[60,80],[60,60]]"\n'
        'images/b.png,scratch,0.6,"[[0,0],[10,10],[10,0],[0,10]]"\n',
        task="segment",
        target_ids=[1, 2, 3],
        categories=["scratch"],
    )
    assert plan.task == "segment"
    assert plan.geometry == "polygon_points"
    assert plan.confidence_available is True
    assert plan.counts["rows_total"] == 4
    assert plan.counts["rows_valid"] == 4
    assert plan.counts["rows_skipped"] == 0
    assert plan.counts["images_with_rows"] == 2
    assert plan.counts["images_without_rows"] == 1
    a_preds = plan.predictions_by_image[1]
    assert [p["shape_type"] for p in a_preds] == ["polygon", "polygon"]
    assert a_preds[0]["points"] == [
        [10.0, 10.0],
        [50.0, 10.0],
        [50.0, 50.0],
        [10.0, 50.0],
    ]
    # The closing duplicate point is dropped (5 -> 4 points).
    assert a_preds[1]["points"] == [
        [60.0, 60.0],
        [80.0, 60.0],
        [80.0, 80.0],
        [60.0, 80.0],
    ]
    b_preds = plan.predictions_by_image[2]
    assert b_preds[0]["points"] == [
        [20.0, 20.0],
        [60.0, 20.0],
        [60.0, 60.0],
        [20.0, 60.0],
    ]
    # Self-intersecting polygons are accepted (metrics buffers them).
    assert b_preds[1]["points"] == [
        [0.0, 0.0],
        [10.0, 10.0],
        [10.0, 0.0],
        [0.0, 10.0],
    ]
    assert plan.predictions_by_image[3] == []


def test_prepare_unquoted_semicolon_points_is_a_cell_count_error(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,points\n"
        "images/a.png,scratch,0.9,10,10;50,10;50,50;10,50\n",
        task="segment",
        target_ids=[1],
        categories=["scratch"],
    )
    assert plan.counts["rows_total"] == 1
    assert plan.counts["rows_valid"] == 0
    assert plan.counts["rows_skipped"] == 1
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (2, "invalid_cell_count")
    ]


def test_prepare_segment_geometry_errors_are_skipped(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,points\n"
        'images/a.png,scratch,0.9,"[[0,0],[10,0]]"\n'
        'images/a.png,scratch,0.9,"[[0,0],[10,0],[20,0]]"\n'
        'images/a.png,scratch,0.9,"[[0,0],[10,0],[0,0]]"\n'
        'images/a.png,scratch,0.9,"not-a-polygon"\n'
        'images/a.png,scratch,0.9,"0,0;10,0"\n'
        'images/a.png,scratch,0.9,"[[0,0],[10,0],[10,10],[0,10]]"\n',
        task="segment",
        target_ids=[1],
        categories=["scratch"],
    )
    assert plan.counts["rows_total"] == 6
    assert plan.counts["rows_valid"] == 1
    assert plan.counts["rows_skipped"] == 5
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (2, "invalid_geometry"),  # fewer than 3 points
        (3, "invalid_geometry"),  # collinear / zero area
        (4, "invalid_geometry"),  # only 2 distinct points
        (5, "invalid_geometry"),  # unparsable points cell
        (6, "invalid_geometry"),  # semicolon form with fewer than 3 points
    ]
    assert len(plan.predictions_by_image[1]) == 1
    assert plan.predictions_by_image[1][0]["points"] == [
        [0.0, 0.0],
        [10.0, 0.0],
        [10.0, 10.0],
        [0.0, 10.0],
    ]


def test_prepare_label_and_geometry_presence_rules(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,,0.9,,,,\n"
        "images/a.png,bolt,,10,10,20,20\n"
        "images/a.png,bolt,0.9,,,,\n",
        target_ids=[1],
        categories=["bolt"],
    )
    assert plan.counts["rows_total"] == 3
    assert plan.counts["rows_valid"] == 1
    assert plan.counts["rows_skipped"] == 2
    assert plan.counts["empty_marker_rows"] == 0
    assert plan.counts["missing_confidence"] == 1
    assert plan.confidence_available is False
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (2, "missing_label"),
        (4, "missing_geometry"),
    ]
    assert [p["label"] for p in plan.predictions_by_image[1]] == ["bolt"]


def test_prepare_accepts_large_polygon_cell_beyond_csv_cell_default(workspace):
    import csv

    # The stdlib csv reader defaults to 128 KiB per cell; the service raises
    # that limit so detailed polygons are parsed instead of failing the file.
    assert csv.field_size_limit() >= 64 * 1024 * 1024
    points = [[x, 0] for x in range(20000)] + [[19999, 100], [0, 100]]
    cell = json.dumps(points, separators=(",", ":"))
    assert len(cell) > 131072
    plan = _prepare(
        workspace,
        "image,label,confidence,points\n"
        f'images/a.png,scratch,0.9,"{cell}"\n',
        task="segment",
        active=[
            {
                "id": 1,
                "rel_path": "images/a.png",
                "file_name": "a.png",
                "width": 30000,
                "height": 30000,
            }
        ],
        target_ids=[1],
        categories=["scratch"],
    )
    assert plan.counts["rows_total"] == 1
    assert plan.counts["rows_valid"] == 1
    assert plan.counts["rows_skipped"] == 0
    assert plan.counts["out_of_bounds"] == 0
    assert len(plan.predictions_by_image[1][0]["points"]) == 20002


# -- encoding --------------------------------------------------------------
def test_prepare_encoding_bom_gb18030_fallback_and_failure(workspace):
    active = [
        {
            "id": 1,
            "rel_path": "images/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        }
    ]

    def prepare(path, encoding="auto"):
        return prepare_external_csv(
            path,
            task="detect",
            encoding=encoding,
            dataset_root=workspace,
            active_images=active,
            target_image_ids=[1],
            category_names=["bolt", "螺栓"],
        )

    bom = _write_csv(
        workspace,
        "bom.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,20,20\n",
        encoding="utf-8-sig",
    )
    plan = prepare(bom)
    assert plan.encoding == "utf-8-sig"
    assert plan.header[0] == "image"  # BOM is stripped by the decoder
    assert plan.confidence_available is True
    # Explicit "utf-8" also tolerates a BOM.
    assert prepare(bom, encoding="utf-8").encoding == "utf-8-sig"

    gbk = _write_csv(
        workspace,
        "gbk.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,螺栓,0.9,10,10,20,20\n",
        encoding="gb18030",
    )
    for encoding in ("auto", "gb18030", "gbk"):
        plan = prepare(gbk, encoding=encoding)
        assert plan.encoding == "gb18030"
        assert plan.predictions_by_image[1][0]["label"] == "螺栓"
        assert plan.counts["unmapped_label_rows"] == 0
    with pytest.raises(ExternalPredictionError) as caught:
        prepare(gbk, encoding="utf-8-sig")
    assert caught.value.issues[0].code == "encoding_error"

    # Strict decoding: invalid bytes must raise, never decode with U+FFFD.
    bad = workspace / "bad.csv"
    bad.write_bytes(
        b"image,label,confidence,x1,y1,x2,y2\n"
        b"\xff\xfe\x00\x81,bolt,0.9,10,10,20,20\n"
    )
    with pytest.raises(ExternalPredictionError) as caught:
        prepare(bad)
    assert caught.value.issues[0].code == "encoding_error"

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(gbk, encoding="utf-16")
    assert caught.value.issues[0].code == "unsupported_encoding"


# -- row-level errors ------------------------------------------------------
def test_prepare_row_errors_skipped_and_counted(workspace):
    text = (
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,20,20\n"
        "images/a.png,bolt,0.9,10,10,20\n"
        ",bolt,0.9,10,10,20,20\n"
        "images/a.png,bolt,0.9,abc,10,20,20\n"
        "images/a.png,bolt,0.9,nan,10,20,20\n"
        "images/a.png,bolt,inf,10,10,20,20\n"
        "images/a.png,bolt,abc,10,10,20,20\n"
        "images/a.png,bolt,0.9,30,10,20,20\n"
        "images/a.png,bolt,0.9,10,10,10,20\n"
        "images/a.png,bolt,0.9,10,,20,20\n"
        "images/a.png,,0.9,10,10,20,20\n"
        "images/a.png,bolt,,,,,\n"
        "images/a.png,bolt,0.9,,,,\n"
        "images/a.png,nut,,11,11,12,12\n"
    )
    plan = _prepare(
        workspace,
        text,
        target_ids=[1, 2, 3],
        categories=["bolt", "nut"],
    )
    assert plan.counts["rows_total"] == 14
    assert plan.counts["rows_valid"] == 2
    assert plan.counts["rows_skipped"] == 12
    assert (
        plan.counts["rows_skipped"]
        + plan.counts["rows_valid"]
        + plan.counts["empty_marker_rows"]
        + plan.counts["rows_outside_scope"]
        == plan.counts["rows_total"]
    )
    assert plan.counts["missing_confidence"] == 1
    assert plan.confidence_available is False
    assert plan.counts["images_with_rows"] == 1
    assert plan.counts["images_without_rows"] == 2
    assert len(plan.predictions_by_image[1]) == 2
    assert plan.predictions_by_image[1][0]["label"] == "bolt"
    assert plan.predictions_by_image[1][1] == {
        "label": "nut",
        "score": None,
        "shape_type": "rectangle",
        "points": [[11.0, 11.0], [12.0, 11.0], [12.0, 12.0], [11.0, 12.0]],
        "difficult": False,
        "flags": {},
        "source": "evaluation",
        "source_model": "external_csv:predictions.csv",
    }
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (3, "invalid_cell_count"),
        (4, "missing_image"),
        (5, "invalid_geometry"),
        (6, "invalid_geometry"),
        (7, "invalid_confidence"),
        (8, "invalid_confidence"),
        (9, "invalid_geometry"),
        (10, "invalid_geometry"),
        (11, "invalid_geometry"),
        (12, "missing_label"),
        (13, "missing_geometry"),
        (14, "missing_geometry"),
    ]


def test_prepare_empty_markers_and_zero_prediction_plans(workspace):
    active = _active_images()
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,,,,,,\n"
        "images/b.png,,,,,,\n"
        "images/a.png,,,,,,\n",
        active=active,
        target_ids=[1, 2],
        categories=["bolt"],
    )
    assert plan.counts["rows_total"] == 3
    assert plan.counts["rows_valid"] == 0
    assert plan.counts["rows_skipped"] == 0
    assert plan.counts["empty_marker_rows"] == 3
    assert plan.counts["duplicate_empty_markers"] == 1
    assert plan.counts["predictions"] == 0
    assert plan.counts["images_with_rows"] == 0
    assert plan.counts["images_without_rows"] == 2
    assert plan.predictions_by_image == {1: [], 2: []}
    # The confidence column exists and no valid prediction lacks a score.
    assert plan.confidence_available is True
    assert plan.counts["confidence_available"] is True
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (4, "duplicate_empty_marker")
    ]

    header_only = _prepare(
        workspace,
        "image,label,x1,y1,x2,y2\n",
        active=active,
        target_ids=[1, 2, 3],
        categories=["bolt"],
        name="header_only.csv",
    )
    assert header_only.counts["rows_total"] == 0
    assert header_only.counts["rows_valid"] == 0
    assert header_only.counts["predictions"] == 0
    assert header_only.counts["images_without_rows"] == 3
    assert header_only.predictions_by_image == {1: [], 2: [], 3: []}
    assert header_only.confidence_available is False
    assert header_only.issues == ()

    only_invalid = _prepare(
        workspace,
        "image,label,x1,y1,x2,y2\n"
        "images/a.png,bolt,30,10,20,20\n",
        active=active,
        target_ids=[1],
        categories=["bolt"],
        name="invalid.csv",
    )
    assert only_invalid.counts["rows_total"] == 1
    assert only_invalid.counts["rows_valid"] == 0
    assert only_invalid.counts["rows_skipped"] == 1
    assert only_invalid.counts["predictions"] == 0
    assert only_invalid.counts["images_without_rows"] == 1
    assert only_invalid.predictions_by_image == {1: []}


def test_prepare_duplicate_rows_kept_and_counted(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,20,20\n"
        "images/a.png,bolt,0.9,10,10,20,20\n"
        "images/a.png,bolt,0.8,10,10,20,20\n"
        "images/a.png,nut,0.9,10,10,20,20\n"
        "images/b.png,bolt,0.9,10,10,20,20\n",
        target_ids=[1, 2],
        categories=["bolt", "nut"],
    )
    assert plan.counts["rows_valid"] == 5
    assert plan.counts["predictions"] == 5
    assert plan.counts["duplicate_rows"] == 1
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (3, "duplicate_row")
    ]
    a_preds = plan.predictions_by_image[1]
    assert [p["label"] for p in a_preds] == ["bolt", "bolt", "bolt", "nut"]
    assert [p["score"] for p in a_preds] == [0.9, 0.9, 0.8, 0.9]
    assert len(plan.predictions_by_image[2]) == 1


# -- image mapping ---------------------------------------------------------
def test_prepare_image_mapping_scope_and_basenames(workspace):
    active = [
        {
            "id": 1,
            "rel_path": "images/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 2,
            "rel_path": "sub/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 3,
            "rel_path": "images/b.png",
            "file_name": "b.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 4,
            "rel_path": "images/c.png",
            "file_name": "c.png",
            "width": 100,
            "height": 100,
        },
    ]
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,20,20\n"
        "IMAGES\\A.PNG,bolt,0.9,11,11,21,21\n"
        "./images/a.png,bolt,0.9,12,12,22,22\n"
        "sub/a.png,bolt,0.9,13,13,23,23\n"
        "a.png,bolt,0.9,10,10,20,20\n"
        "b.png,bolt,0.9,14,14,24,24\n"
        "missing.png,bolt,0.9,10,10,20,20\n"
        "images/c.png,bolt,0.9,10,10,20,20\n"
        "images/../images/a.png,bolt,0.9,10,10,20,20\n"
        "dir/b.png,bolt,0.9,10,10,20,20\n",
        active=active,
        target_ids=[1, 2, 3],
        categories=["bolt"],
    )
    assert plan.counts["rows_total"] == 10
    assert plan.counts["rows_valid"] == 5
    assert plan.counts["rows_skipped"] == 4
    assert plan.counts["rows_outside_scope"] == 1
    assert plan.counts["ambiguous_image_rows"] == 1
    assert plan.counts["unknown_image_rows"] == 3
    assert plan.counts["images_with_rows"] == 3
    assert plan.counts["images_without_rows"] == 0
    assert plan.counts["target_images"] == 3
    assert len(plan.predictions_by_image[1]) == 3
    assert len(plan.predictions_by_image[2]) == 1
    assert len(plan.predictions_by_image[3]) == 1
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (6, "ambiguous_image"),
        (8, "unknown_image"),
        (10, "unknown_image"),
        (11, "unknown_image"),
    ]
    # Rows for an active image outside the scope are not errors.
    assert all(issue.line != 9 for issue in plan.issues)


def test_prepare_absolute_paths_inside_and_outside_root(workspace):
    dataset_root = workspace / "dataset"
    image_path = dataset_root / "images" / "a.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"x")
    outside = workspace / "elsewhere" / "a.png"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"x")
    active = [
        {
            "id": 1,
            "rel_path": "images/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 2,
            "rel_path": "images/b.png",
            "file_name": "b.png",
            "width": 100,
            "height": 100,
        },
    ]
    detour = dataset_root / "sub" / ".." / "images" / "a.png"
    text = (
        "image,label,confidence,x1,y1,x2,y2\n"
        f"{image_path},bolt,0.9,10,10,20,20\n"
        f"{detour},bolt,0.9,11,11,21,21\n"
        f"{dataset_root / 'images' / 'missing.png'},bolt,0.9,10,10,20,20\n"
        f"{outside},bolt,0.9,10,10,20,20\n"
        f"{image_path.as_posix()},bolt,0.9,12,12,22,22\n"
    )
    plan = _prepare(
        workspace,
        text,
        active=active,
        target_ids=[1, 2],
        categories=["bolt"],
        dataset_root=dataset_root,
        name="abs.csv",
    )
    assert plan.counts["rows_total"] == 5
    assert plan.counts["rows_valid"] == 3
    assert plan.counts["rows_skipped"] == 2
    assert plan.counts["unknown_image_rows"] == 2
    assert len(plan.predictions_by_image[1]) == 3
    assert plan.predictions_by_image[2] == []
    # Row 4: absolute path under the root but not an active image.
    # Row 5: absolute path outside the dataset root.
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (4, "unknown_image"),
        (5, "unknown_image"),
    ]


# -- bounds ----------------------------------------------------------------
def test_prepare_out_of_bounds_kept_and_missing_dimensions_unchecked(workspace):
    active = [
        {
            "id": 1,
            "rel_path": "images/a.png",
            "file_name": "a.png",
            "width": 100,
            "height": 100,
        },
        {
            "id": 2,
            "rel_path": "images/b.png",
            "file_name": "b.png",
            "width": None,
            "height": None,
        },
        {
            "id": 3,
            "rel_path": "images/c.png",
            "file_name": "c.png",
            "width": 100,
            "height": 100,
        },
    ]
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,101.5,50\n"
        "images/a.png,bolt,0.9,10,10,101,50\n"
        "images/a.png,bolt,0.9,-1,10,20,20\n"
        "images/a.png,bolt,0.9,-1.5,10,20,20\n"
        "images/b.png,bolt,0.9,10,10,5000,5000\n"
        "images/c.png,bolt,0.9,10,10,20,20\n",
        active=active,
        target_ids=[1, 2, 3],
        categories=["bolt"],
    )
    assert plan.counts["rows_valid"] == 6
    assert plan.counts["out_of_bounds"] == 2
    assert plan.counts["out_of_bounds_rows"] == 2
    assert plan.counts["out_of_bounds_images"] == 1
    assert plan.counts["bounds_unchecked_images"] == 1
    assert [
        (issue.line, issue.code)
        for issue in plan.issues
        if issue.code == "out_of_bounds"
    ] == [(2, "out_of_bounds"), (5, "out_of_bounds")]
    # Coordinates are kept exactly: no clipping.
    assert plan.predictions_by_image[1][0]["points"] == [
        [10.0, 10.0],
        [101.5, 10.0],
        [101.5, 50.0],
        [10.0, 50.0],
    ]
    assert plan.predictions_by_image[1][1]["points"][1] == [101.0, 10.0]
    assert plan.predictions_by_image[1][2]["points"][0] == [-1.0, 10.0]
    assert plan.predictions_by_image[1][3]["points"][0] == [-1.5, 10.0]
    # Unknown image dimensions skip the bounds check.
    assert plan.predictions_by_image[2][0]["points"][1] == [5000.0, 10.0]
    assert all(issue.line != 6 for issue in plan.issues)


def test_prepare_segment_out_of_bounds_kept(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,points\n"
        'images/a.png,scratch,0.9,"[[10,10],[50,10],[50,50],[10,50]]"\n'
        'images/a.png,scratch,0.9,"[[10,10],[102,10],[50,50],[10,50]]"\n'
        'images/a.png,scratch,0.9,"[[-1,10],[50,10],[50,50],[10,50]]"\n',
        task="segment",
        target_ids=[1],
        categories=["scratch"],
    )
    assert plan.counts["rows_valid"] == 3
    assert plan.counts["out_of_bounds"] == 1
    assert plan.counts["out_of_bounds_images"] == 1
    assert [
        (issue.line, issue.code)
        for issue in plan.issues
        if issue.code == "out_of_bounds"
    ] == [(3, "out_of_bounds")]
    assert plan.predictions_by_image[1][1]["points"][1] == [102.0, 10.0]
    assert plan.predictions_by_image[1][2]["points"][0] == [-1.0, 10.0]


# -- labels / confidence ---------------------------------------------------
def test_prepare_unmapped_labels_kept_and_counted(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,20,20\n"
        "images/a.png,BOLT,0.9,10,10,20,20\n"
        "images/a.png,widget,0.9,10,10,20,20\n"
        "images/a.png,widget,0.8,10,10,20,20\n"
        "images/b.png,bolt,0.9,10,10,20,20\n",
        target_ids=[1, 2],
        categories=["bolt"],
    )
    assert plan.counts["rows_valid"] == 5
    assert plan.counts["unmapped_label_rows"] == 3
    assert plan.counts["unknown_labels"] == 3
    assert plan.counts["duplicate_rows"] == 0
    assert plan.unknown_labels == ("BOLT", "widget")
    # One issue per distinct unmapped label, attached to its first row.
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (3, "unmapped_label"),
        (4, "unmapped_label"),
    ]
    assert [p["label"] for p in plan.predictions_by_image[1]] == [
        "bolt",
        "BOLT",
        "widget",
        "widget",
    ]
    # Category names may also be passed as a name mapping.
    mapped = _prepare(
        workspace,
        "image,label,x1,y1,x2,y2\nimages/a.png,bolt,10,10,20,20\n",
        target_ids=[1],
        categories={"bolt": "bolt"},
        name="mapping.csv",
    )
    assert mapped.counts["unmapped_label_rows"] == 0


def test_prepare_empty_dataset_categories_marks_all_labels_unmapped(workspace):
    plan = _prepare(
        workspace,
        "image,label,x1,y1,x2,y2\nimages/a.png,bolt,10,10,20,20\n",
        target_ids=[1],
        categories=[],
    )
    assert plan.counts["rows_valid"] == 1
    assert plan.counts["unmapped_label_rows"] == 1
    assert plan.unknown_labels == ("bolt",)
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (2, "unmapped_label")
    ]


def test_prepare_confidence_out_of_range_warns_without_clamping(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,1.5,10,10,20,20\n"
        "images/a.png,bolt,-0.2,11,11,21,21\n"
        "images/a.png,bolt,0,12,12,22,22\n"
        "images/a.png,bolt,1,13,13,23,23\n"
        "images/a.png,bolt,0.90,14,14,24,24\n",
        target_ids=[1],
        categories=["bolt"],
    )
    assert plan.confidence_available is True
    assert plan.counts["missing_confidence"] == 0
    assert plan.counts["confidence_out_of_range"] == 2
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (2, "confidence_out_of_range"),
        (3, "confidence_out_of_range"),
    ]
    assert [p["score"] for p in plan.predictions_by_image[1]] == [
        1.5,
        -0.2,
        0.0,
        1.0,
        0.9,
    ]


# -- structural errors -----------------------------------------------------
@pytest.mark.parametrize(
    ("header", "task", "code"),
    [
        ("image,label,IMAGE,x1,y1,x2,y2", "detect", "duplicate_header"),
        ("image,filename,label,x1,y1,x2,y2", "detect", "duplicate_semantic"),
        ("image,label,xmin,ymin,xmax,ymax,x1", "detect", "duplicate_semantic"),
        ("image,label,x1,y1,x2,y2,shape_type", "detect", "reserved_column"),
        ("image,label,x1,y1,x2,y2,holes", "detect", "reserved_column"),
        ("image,label,x1,y1,x2,y2,keypoints", "detect", "reserved_column"),
        ("image,label,x1,y1,x2,y2,flags", "detect", "reserved_column"),
        ("image,label,confidence", "detect", "missing_columns"),
        ("image,label,points", "detect", "geometry_mismatch"),
        ("image,label,x1,y1,x2,y2", "segment", "geometry_mismatch"),
        ("image,label,xmin,ymin,xmax", "segment", "geometry_mismatch"),
        ("image,label,points,x1,y1,x2,y2", "detect", "mixed_geometry"),
        ("image,label,points,x1,y1,x2,y2", "segment", "mixed_geometry"),
        ("image,label,confidence,x1,y1", "detect", "missing_columns"),
        ("image,label", "segment", "missing_columns"),
        ("label,x1,y1,x2,y2", "detect", "missing_columns"),
        ("image,x1,y1,x2,y2", "detect", "missing_columns"),
    ],
)
def test_prepare_structural_header_errors(workspace, header, task, code):
    csv_path = _write_csv(workspace, "bad.csv", header + "\n")
    with pytest.raises(ExternalPredictionError) as caught:
        prepare_external_csv(
            csv_path,
            task=task,
            dataset_root=workspace,
            active_images=_active_images(),
            target_image_ids=[1],
            category_names=["bolt"],
        )
    assert str(caught.value)
    assert len(caught.value.issues) == 1
    issue = caught.value.issues[0]
    assert isinstance(issue, CsvIssue)
    assert issue.code == code
    assert issue.line == 1


def test_structural_errors_name_the_conflicting_columns(workspace):
    cases = [
        ("image,label,x1,y1,x2,y2,shape_type,flags\n", "detect", "shape_type"),
        ("image,label,confidence\n", "detect", "x1"),
        ("image,label,points\n", "detect", "points"),
        ("image,label,x1,y1,x2,y2\n", "segment", "segment"),
        ("image,label,IMAGE,x1,y1,x2,y2\n", "detect", "IMAGE"),
    ]
    for index, (text, task, needle) in enumerate(cases):
        csv_path = _write_csv(workspace, f"bad-{index}.csv", text)
        with pytest.raises(ExternalPredictionError) as caught:
            prepare_external_csv(
                csv_path,
                task=task,
                dataset_root=workspace,
                active_images=_active_images(),
                target_image_ids=[1],
                category_names=["bolt"],
            )
        assert needle in str(caught.value)


def test_prepare_structural_file_scope_and_task_errors(workspace):
    valid = _write_csv(
        workspace,
        "valid.csv",
        "image,label,x1,y1,x2,y2\nimages/a.png,bolt,10,10,20,20\n",
    )

    def prepare(path=None, **overrides):
        kwargs = {
            "task": "detect",
            "encoding": "auto",
            "dataset_root": workspace,
            "active_images": _active_images(),
            "target_image_ids": [1],
            "category_names": ["bolt"],
        }
        kwargs.update(overrides)
        return prepare_external_csv(
            valid if path is None else path, **kwargs
        )

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(task="classify")
    assert caught.value.issues[0].code == "unsupported_task"

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(workspace / "nope.csv")
    assert caught.value.issues[0].code == "file_not_found"

    empty = workspace / "empty.csv"
    empty.write_bytes(b"")
    with pytest.raises(ExternalPredictionError) as caught:
        prepare(empty)
    assert caught.value.issues[0].code == "empty_file"

    blanks = _write_csv(workspace, "blanks.csv", "\n\n   \n")
    with pytest.raises(ExternalPredictionError) as caught:
        prepare(blanks)
    assert caught.value.issues[0].code == "missing_header"

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(encoding="utf-16")
    assert caught.value.issues[0].code == "unsupported_encoding"

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(target_image_ids=[])
    assert caught.value.issues[0].code == "empty_scope"

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(target_image_ids=[1, 99])
    assert caught.value.issues[0].code == "inactive_target_image"
    assert "99" in str(caught.value)

    with pytest.raises(ExternalPredictionError) as caught:
        prepare(target_image_ids=["not-an-id"])
    assert caught.value.issues[0].code == "inactive_target_image"

    # A directory is not a readable CSV file.
    with pytest.raises(ExternalPredictionError) as caught:
        prepare(workspace)
    assert caught.value.issues[0].code == "file_unreadable"


def test_prepare_reports_line_numbers_with_leading_blank_lines(workspace):
    plan = _prepare(
        workspace,
        "\n\nimage,label,x1,y1,x2,y2\n"
        "\n"
        "images/a.png,bolt,10,10,20,20\n"
        "images/a.png,bolt,30,10,20,20\n",
        target_ids=[1],
        categories=["bolt"],
    )
    assert plan.counts["rows_total"] == 2
    assert plan.counts["rows_valid"] == 1
    assert plan.counts["rows_skipped"] == 1
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (6, "invalid_geometry")
    ]

    bad = _write_csv(workspace, "bad-header.csv", "\n\nimage,label,shape_type\n")
    with pytest.raises(ExternalPredictionError) as caught:
        prepare_external_csv(
            bad,
            task="detect",
            dataset_root=workspace,
            active_images=_active_images(),
            target_image_ids=[1],
            category_names=["bolt"],
        )
    assert caught.value.issues[0].line == 3


def test_prepare_reports_start_line_for_multiline_quoted_cell(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,points\n"
        'images/a.png,scratch,0.9,"[[10,10],\n'
        '[50,10],[50,50],[10,50]]"\n'
        "images/a.png,scratch,0.9,not-a-polygon\n",
        task="segment",
        target_ids=[1],
        categories=["scratch"],
    )
    assert plan.counts["rows_total"] == 2
    assert plan.counts["rows_valid"] == 1
    assert plan.counts["rows_skipped"] == 1
    assert plan.predictions_by_image[1][0]["points"] == [
        [10.0, 10.0],
        [50.0, 10.0],
        [50.0, 50.0],
        [10.0, 50.0],
    ]
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (4, "invalid_geometry")
    ]


# -- supported formatting --------------------------------------------------
def test_prepare_crlf_quoted_fields_and_trailing_empty_column(workspace):
    plan = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2,note,\r\n"
        'images/a.png,"bolt,left",0.9,10,10,20,20,"hello, world",\r\n'
        "\r\n"
        "images/a.png,bolt,0.9,10,10,20,20,,,extra cell\r\n"
        "images/b.png,bolt,0.9,10,10,20,20,,\r\n",
        target_ids=[1, 2],
        categories=["bolt"],
    )
    assert plan.header[-1] == ""
    assert plan.extra_columns == ("note", "")
    assert plan.counts["extra_columns"] == 2
    assert plan.counts["rows_total"] == 3
    assert plan.counts["rows_valid"] == 2
    assert plan.counts["rows_skipped"] == 1
    assert plan.counts["unmapped_label_rows"] == 1
    assert plan.unknown_labels == ("bolt,left",)
    assert plan.predictions_by_image[1][0]["label"] == "bolt,left"
    assert plan.predictions_by_image[2][0]["label"] == "bolt"
    assert [(issue.line, issue.code) for issue in plan.issues] == [
        (2, "unmapped_label"),
        (4, "invalid_cell_count"),
    ]


def test_prepare_suspicious_coordinates_only_warn(workspace):
    normalized = _prepare(
        workspace,
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,0.1,0.2,0.5,0.6\n"
        "images/a.png,bolt,0.8,0.25,0.25,0.75,0.75\n",
        active=[
            {
                "id": 1,
                "rel_path": "images/a.png",
                "file_name": "a.png",
                "width": 640,
                "height": 480,
            }
        ],
        target_ids=[1],
        categories=["bolt"],
        name="normalized.csv",
    )
    assert normalized.counts["rows_valid"] == 2
    assert normalized.counts["out_of_bounds"] == 0
    assert normalized.predictions_by_image[1][0]["points"][0] == [0.1, 0.2]
    warnings = [
        issue
        for issue in normalized.issues
        if issue.code == "suspicious_coordinates"
    ]
    assert len(warnings) == 1
    assert warnings[0].line == 0
    assert "normalized" in warnings[0].message

    percent = _prepare(
        workspace,
        "image,label,x1,y1,x2,y2\nimages/big.png,bolt,10,10,90,90\n",
        active=[
            {
                "id": 7,
                "rel_path": "images/big.png",
                "file_name": "big.png",
                "width": 1000,
                "height": 800,
            }
        ],
        target_ids=[7],
        categories=["bolt"],
        name="percent.csv",
    )
    assert any(
        "percentage" in issue.message
        for issue in percent.issues
        if issue.code == "suspicious_coordinates"
    )

    rescaled = _prepare(
        workspace,
        "image,label,x1,y1,x2,y2\nimages/huge.png,bolt,100,100,950,950\n",
        active=[
            {
                "id": 8,
                "rel_path": "images/huge.png",
                "file_name": "huge.png",
                "width": 4000,
                "height": 3000,
            }
        ],
        target_ids=[8],
        categories=["bolt"],
        name="rescaled.csv",
    )
    assert any(
        "rescaled" in issue.message
        for issue in rescaled.issues
        if issue.code == "suspicious_coordinates"
    )


# -- prepare purity --------------------------------------------------------
def test_prepare_does_not_read_ground_truth_or_write_database(workspace):
    with _open_dataset(workspace) as (database, repository):
        image_id = repository.add_image(
            "images/a.png", width=100, height=100
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[_rect("bolt", 0, 0, 10, 10)],
                flags={"checked": True},
            ),
        )
        before_tables = database.table_counts()
        before_annotation = repository.load_annotation(image_id)
        csv_path = _write_csv(
            workspace,
            "predictions.csv",
            "image,label,confidence,x1,y1,x2,y2\n"
            "images/a.png,bolt,0.9,60,60,90,90\n",
        )
        plan = _prepare_from_repository(
            workspace, repository, csv_path, target_ids=[image_id]
        )
        after_tables = database.table_counts()
        assert after_tables == before_tables
        assert after_tables["evaluation_run"] == 0
        assert after_tables["evaluation_image"] == 0
        assert after_tables["evaluation_prediction"] == 0
        after_annotation = repository.load_annotation(image_id)
        assert after_annotation.shapes == before_annotation.shapes
        assert after_annotation.flags == before_annotation.flags
        assert repository.image_summaries()[0]["object_count"] == 1
        # prepare never reads GT: the CSV box differs from the GT box and is
        # carried into the plan unchanged.
        assert plan.predictions_by_image[image_id][0]["points"][0] == [
            60.0,
            60.0,
        ]
        assert plan.counts["rows_valid"] == 1


# -- execute: detect end-to-end --------------------------------------------
def test_execute_detect_end_to_end(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n"
        "images/a.png,ghost,0.7,60,60,90,90\n"
        "images/b.png,nut,0.8,60,60,90,90\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        c = repository.add_image("images/c.png", width=100, height=100)
        d = repository.add_image("images/d.png", width=100, height=100)
        repository.save_annotation(
            a,
            ImageAnnotation(
                shapes=[_rect("bolt", 10, 10, 50, 50)],
                flags={"checked": True},
            ),
            editor="tester",
            modified_at="2026-12-01T00:00:00Z",
        )
        repository.save_annotation(
            b, ImageAnnotation(shapes=[_rect("nut", 60, 60, 90, 90)])
        )
        repository.save_annotation(
            d, ImageAnnotation(shapes=[_rect("bolt", 5, 5, 15, 15)])
        )
        # c has no ground truth at all.
        active = repository.image_summaries()
        target_ids = [int(row["id"]) for row in active]
        assert target_ids == [a, b, c, d]
        categories = [row["name"] for row in repository.list_categories()]
        assert set(categories) == {"bolt", "nut"}

        snapshot_rows = []
        snapshot_annotations = {}
        for row in active:
            image_id = int(row["id"])
            annotation = repository.load_annotation(image_id)
            snapshot_annotations[image_id] = {
                "shapes": annotation.shapes,
                "flags": annotation.flags,
            }
            snapshot_rows.append(
                {
                    "id": image_id,
                    "updated_at": "",
                    "object_count": len(annotation.shapes),
                }
            )
        expected_snapshot = snapshot_hash(
            snapshot_rows, snapshot_annotations
        )
        assert expected_snapshot == _reference_snapshot_hash(
            snapshot_rows, snapshot_annotations
        )

        plan = prepare_external_csv(
            csv_path,
            task="detect",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=target_ids,
            category_names=categories,
        )
        assert plan.confidence_available is True
        assert plan.counts["rows_valid"] == 3
        assert plan.counts["unmapped_label_rows"] == 1
        assert plan.unknown_labels == ("ghost",)

        before_tables = database.table_counts()
        before_annotations = {
            image_id: repository.load_annotation(image_id).shapes
            for image_id in target_ids
        }
        before_summaries = {
            int(row["id"]): int(row["object_count"])
            for row in repository.image_summaries()
        }
        progress_calls = []
        result = execute_external_run(
            plan,
            workspace / "xanylabeling.db",
            progress=lambda done, total: progress_calls.append((done, total)),
        )

        assert progress_calls == [(1, 4), (2, 4), (3, 4), (4, 4)]
        assert set(result) == {
            "run_id",
            "model_key",
            "image_count",
            "metrics",
            "snapshot_hash",
        }
        assert result["image_count"] == 4
        assert result["snapshot_hash"] == expected_snapshot
        assert result["model_key"] == external_csv_key(
            "detect", plan.csv_sha256
        )
        run_id = result["run_id"]

        # -- metrics (independent hand calculation in comments) ------------
        # GT: a=bolt, b=nut, c=none, d=bolt.
        # Predictions: a bolt TP, a ghost FP, b nut TP; c/d have none.
        overall = result["metrics"]["overall"]
        assert (overall["tp"], overall["fp"], overall["fn"]) == (2, 1, 1)
        assert (
            overall["image_tn"],
            overall["image_fp"],
            overall["image_fn"],
            overall["image_tp"],
        ) == (1, 0, 1, 2)
        assert overall["num_images"] == 4
        assert overall["num_gt"] == 3
        assert overall["num_predictions"] == 3
        assert overall["precision"] == pytest.approx(2 / 3)
        assert overall["recall"] == pytest.approx(2 / 3)
        assert overall["f1"] == pytest.approx(2 / 3)
        # bolt: 1 TP out of 2 GT -> AP 51/101; nut: 1/1 -> 1.0; ghost has no
        # GT so it is excluded from mAP.
        assert overall["mAP50"] == pytest.approx(0.7524752475, abs=1e-9)
        assert overall["mAP50_95"] == pytest.approx(0.7524752475, abs=1e-9)
        per_class = result["metrics"]["per_class"]
        assert set(per_class) == {"bolt", "ghost", "nut"}
        assert (
            per_class["bolt"]["gt"],
            per_class["bolt"]["predictions"],
            per_class["bolt"]["tp"],
            per_class["bolt"]["fp"],
            per_class["bolt"]["fn"],
        ) == (2, 1, 1, 0, 1)
        assert per_class["bolt"]["ap50"] == pytest.approx(
            51 / 101, abs=1e-9
        )
        assert (
            per_class["ghost"]["gt"],
            per_class["ghost"]["predictions"],
            per_class["ghost"]["tp"],
            per_class["ghost"]["fp"],
            per_class["ghost"]["fn"],
        ) == (0, 1, 0, 1, 0)
        assert per_class["ghost"]["ap"] == 0.0
        assert per_class["ghost"]["ap50"] == 0.0
        assert per_class["nut"]["ap50"] == pytest.approx(1.0)
        notes = result["metrics"]["notes"]
        assert notes[:2] == [
            "TP/FP/FN are object-level; TN is image-level (no GT and no prediction).",
            "P/R/F1 use the fixed matching IoU recorded in match_iou.",
        ]
        # External note: the unmapped "ghost" label is disclosed in metrics.
        assert "unmapped" in notes[2].lower()
        assert "ghost" in notes[2]
        assert "No ground-truth objects" not in " ".join(notes)
        assert result["metrics"]["timing"]["total_ms"] == 0
        assert result["metrics"]["timing"]["model_load_ms"] == 0
        assert result["metrics"]["input_width"] is None
        assert result["metrics"]["input_height"] is None
        assert result["metrics"]["image_sizes"] == [[100, 100]]

        # -- run row / provenance ------------------------------------------
        store = EvaluationStore(database)
        run = store.get_run(run_id)
        assert is_external_run(run) is True
        assert run["status"] == "completed"
        assert run["model_type"] == EXTERNAL_CSV_MODEL_TYPE
        assert run["model_key"] == result["model_key"]
        assert run["model_name"] == "predictions.csv"
        assert run["model_path"] == str(csv_path)
        assert run["image_count"] == 4
        assert run["snapshot_hash"] == expected_snapshot
        assert run["duration_ms"] == 0
        assert run["model_load_ms"] == 0
        assert run["error"] == ""
        assert run["classes"] == ["bolt", "ghost", "nut"]
        assert run["metrics"] == result["metrics"]
        assert run["match_params"] == {
            "match_iou": 0.5,
            "tn_scope": "image",
            "task": "detect",
            "source": "external_csv",
        }
        params = run["params"]
        assert params["source"] == "external_csv"
        assert params["external_csv_version"] == EXTERNAL_CSV_VERSION
        assert params["task"] == "detect"
        assert params["confidence_available"] is True
        assert params["counts"] == plan.counts
        assert params["counts"]["confidence_available"] is True
        assert params["csv"] == {
            "path": str(csv_path),
            "name": "predictions.csv",
            "sha256": plan.csv_sha256,
            "size_bytes": csv_path.stat().st_size,
            "mtime_ns": csv_path.stat().st_mtime_ns,
            "encoding": "utf-8-sig",
            "header": [
                "image",
                "label",
                "confidence",
                "x1",
                "y1",
                "x2",
                "y2",
            ],
            "geometry": "bbox_xyxy",
            "layout": "pixel_xyxy",
        }
        assert params["scope"] == {
            "image_ids": target_ids,
            "image_count": 4,
        }
        assert params["extra_columns"] == []
        assert [
            (issue["line"], issue["code"]) for issue in params["issues"]
        ] == [(3, "unmapped_label")]
        assert params["unmapped_labels"] == ["ghost"]
        assert params["counts"]["unmapped_label_rows"] == 1
        assert isinstance(params["elapsed_ms"], float)
        assert params["elapsed_ms"] >= 0
        assert run["app_version"]

        # -- evaluation_image: every target image, including 0 predictions --
        assert store.counts_for_run(run_id) == {
            a: 2,
            b: 1,
            c: 0,
            d: 0,
        }
        image_rows = database.query(
            "SELECT image_id, status, error, object_count, duration_ms, "
            "result_json FROM evaluation_image WHERE run_id = ? "
            "ORDER BY image_id",
            (run_id,),
        )
        assert [int(row["image_id"]) for row in image_rows] == sorted(
            target_ids
        )
        for row in image_rows:
            assert row["status"] == "completed"
            assert row["error"] == ""
            assert row["duration_ms"] == 0
            assert json.loads(row["result_json"]) == {
                "flags": {},
                "tags": [],
                "description": "",
            }
        assert store.image_result(run_id, c)["object_count"] == 0
        assert store.image_result(run_id, c)["result"] == {
            "flags": {},
            "tags": [],
            "description": "",
        }
        assert store.image_result(run_id, a)["object_count"] == 2
        assert store.image_result(run_id, b)["object_count"] == 1
        assert store.image_result(run_id, d)["object_count"] == 0
        prediction_count = database.query_one(
            "SELECT COUNT(*) AS n FROM evaluation_prediction WHERE run_id = ?",
            (run_id,),
        )["n"]
        assert prediction_count == 3

        # -- prediction payloads (read back from the store) ----------------
        preds_a = store.predictions_for_image(run_id, a)
        assert [p["label"] for p in preds_a] == ["bolt", "ghost"]
        assert preds_a[0] == {
            "label": "bolt",
            "score": 0.9,
            "shape_type": "rectangle",
            "points": [
                [10.0, 10.0],
                [50.0, 10.0],
                [50.0, 50.0],
                [10.0, 50.0],
            ],
            "difficult": False,
            "flags": {},
            "source": "evaluation",
            "source_model": "external_csv:predictions.csv",
        }
        assert preds_a[1]["label"] == "ghost"
        assert preds_a[1]["score"] == 0.7
        preds_b = store.predictions_for_image(run_id, b)
        assert len(preds_b) == 1
        assert preds_b[0]["label"] == "nut"
        assert store.predictions_for_image(run_id, c) == []
        assert store.predictions_for_image(run_id, d) == []

        # Payloads still load through the read-only overlay shape loader.
        from anylabeling.views.labeling.shape import Shape

        loaded = Shape().load_from_dict(preds_a[0])
        assert loaded.label == "bolt"
        assert loaded.score == 0.9
        assert loaded.shape_type == "rectangle"
        assert [
            (round(point.x(), 6), round(point.y(), 6))
            for point in loaded.points
        ] == [
            (10.0, 10.0),
            (50.0, 10.0),
            (50.0, 50.0),
            (10.0, 50.0),
        ]
        assert loaded.other_data.get("source") == "evaluation"

        # -- annotations/categories/files were not touched -----------------
        for image_id, shapes in before_annotations.items():
            assert repository.load_annotation(image_id).shapes == shapes
        assert repository.load_annotation(a).flags == {"checked": True}
        after_summaries = {
            int(row["id"]): int(row["object_count"])
            for row in repository.image_summaries()
        }
        assert after_summaries == before_summaries
        assert [row["name"] for row in repository.list_categories()] == [
            "bolt",
            "nut",
        ]  # the unmapped "ghost" label is never created as a category
        after_tables = database.table_counts()
        assert set(after_tables) == set(before_tables)
        for table in (
            "annotation_object",
            "image_file",
            "category",
            "image_tag",
            "object_relation",
            "import_session",
        ):
            assert after_tables[table] == before_tables[table]
        assert after_tables["evaluation_run"] == before_tables["evaluation_run"] + 1
        assert after_tables["evaluation_image"] == before_tables["evaluation_image"] + 4
        assert after_tables["evaluation_prediction"] == before_tables["evaluation_prediction"] + 3
        assert (
            database.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
        )

        # -- source discovery/latest semantics ------------------------------
        assert store.latest_completed_run(run["model_key"])["id"] == run_id
        latest = store.latest_completed_runs_by_model()
        assert [item["id"] for item in latest] == [run_id]
        assert is_external_run(latest[0]) is True
        assert store.list_runs(status="completed")[0]["id"] == run_id


# -- execute: metrics parity with model records ----------------------------
def test_execute_metrics_match_equivalent_model_records(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n"
        "images/b.png,nut,0.8,60,60,90,90\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        repository.save_annotation(
            b, ImageAnnotation(shapes=[_rect("nut", 60, 60, 90, 90)])
        )
        plan = _prepare_from_repository(workspace, repository, csv_path)
        assert plan.unknown_labels == ()
        # Build the records a model evaluation would produce for the same GT
        # and the same prediction payloads.
        records = []
        for target in plan.target_images:
            annotation = repository.load_annotation(int(target.id))
            records.append(
                {
                    "image_id": int(target.id),
                    "duration_ms": 0.0,
                    "image_width": int(target.width),
                    "image_height": int(target.height),
                    "predictions": plan.predictions_by_image[int(target.id)],
                    "result": {
                        "flags": {},
                        "tags": [],
                        "description": "",
                    },
                    "ground_truth": annotation.shapes,
                    "ground_truth_flags": annotation.flags,
                }
            )
        expected = compute_metrics(
            records,
            "detect",
            model_load_ms=0.0,
            match_iou=0.5,
            confidence_available=True,
        )
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        assert result["metrics"] == expected
        # No external-only notes apply when every label is mapped and GT exists.
        assert result["metrics"]["notes"] == [
            "TP/FP/FN are object-level; TN is image-level (no GT and no prediction).",
            "P/R/F1 use the fixed matching IoU recorded in match_iou.",
        ]


def test_execute_all_images_without_gt_adds_convention_note(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        active = repository.image_summaries()
        categories = [row["name"] for row in repository.list_categories()]
        assert categories == []
        plan = prepare_external_csv(
            csv_path,
            task="detect",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=[a, b],
            category_names=categories,
        )
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        overall = result["metrics"]["overall"]
        assert overall["num_gt"] == 0
        assert (overall["tp"], overall["fp"], overall["fn"]) == (0, 1, 0)
        assert (
            overall["image_tn"],
            overall["image_fp"],
            overall["image_fn"],
            overall["image_tp"],
        ) == (1, 1, 0, 0)
        assert overall["mAP50"] == 0.0
        notes = result["metrics"]["notes"]
        assert any("No ground-truth objects" in note for note in notes)
        assert any("unmapped label" in note.lower() for note in notes)
        run = EvaluationStore(database).get_run(result["run_id"])
        assert run["params"]["unmapped_labels"] == ["bolt"]


# -- execute: segment end-to-end -------------------------------------------
def test_execute_segment_end_to_end(workspace):
    csv_path = _write_csv(
        workspace,
        "seg.csv",
        "image,label,confidence,points\n"
        'images/a.png,part,0.9,"[[10,10],[50,10],[50,50],[10,50]]"\n'
        'images/b.png,part,0.8,"[[0,0],[5,0],[5,5],[0,5]]"\n',
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        c = repository.add_image("images/c.png", width=100, height=100)
        repository.save_annotation(
            a,
            ImageAnnotation(
                shapes=[
                    _polygon(
                        "part", [[10, 10], [50, 10], [50, 50], [10, 50]]
                    )
                ]
            ),
        )
        repository.save_annotation(
            b,
            ImageAnnotation(
                shapes=[
                    _polygon(
                        "part", [[60, 60], [90, 60], [90, 90], [60, 90]]
                    )
                ]
            ),
        )
        active = repository.image_summaries()
        target_ids = [int(row["id"]) for row in active]
        categories = [row["name"] for row in repository.list_categories()]
        plan = prepare_external_csv(
            csv_path,
            task="segment",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=target_ids,
            category_names=categories,
        )
        assert plan.task == "segment"
        assert plan.geometry == "polygon_points"
        assert plan.confidence_available is True
        result = execute_external_run(plan, workspace / "xanylabeling.db")

        overall = result["metrics"]["overall"]
        assert (overall["tp"], overall["fp"], overall["fn"]) == (1, 1, 1)
        assert (
            overall["image_tn"],
            overall["image_fp"],
            overall["image_fn"],
            overall["image_tp"],
        ) == (1, 0, 0, 2)
        # One class with one TP + one FP out of two GT: 101-point AP 51/101.
        assert overall["mAP50"] == pytest.approx(51 / 101, abs=1e-9)
        assert overall["mAP50_95"] == pytest.approx(51 / 101, abs=1e-9)
        per_class = result["metrics"]["per_class"]["part"]
        assert (
            per_class["gt"],
            per_class["predictions"],
            per_class["tp"],
            per_class["fp"],
            per_class["fn"],
        ) == (2, 2, 1, 1, 1)

        store = EvaluationStore(database)
        run = store.get_run(result["run_id"])
        assert run["params"]["csv"]["geometry"] == "polygon_points"
        assert run["params"]["csv"]["layout"] == "pixel_points"
        assert run["classes"] == ["part"]
        assert store.counts_for_run(result["run_id"]) == {a: 1, b: 1, c: 0}
        preds_a = store.predictions_for_image(result["run_id"], a)
        assert len(preds_a) == 1
        assert preds_a[0]["shape_type"] == "polygon"
        assert preds_a[0]["points"] == [
            [10.0, 10.0],
            [50.0, 10.0],
            [50.0, 50.0],
            [10.0, 50.0],
        ]
        preds_b = store.predictions_for_image(result["run_id"], b)
        assert preds_b[0]["points"] == [
            [0.0, 0.0],
            [5.0, 0.0],
            [5.0, 5.0],
            [0.0, 5.0],
        ]


# -- execute: confidence absent / zero predictions --------------------------
def test_execute_without_confidence_reports_map_unavailable(workspace):
    csv_path = _write_csv(
        workspace,
        "noconf.csv",
        "image,label,x1,y1,x2,y2\n"
        "images/a.png,bolt,10,10,50,50\n"
        "images/a.png,nut,60,60,90,90\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        active = repository.image_summaries()
        categories = [row["name"] for row in repository.list_categories()]
        plan = prepare_external_csv(
            csv_path,
            task="detect",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=[a],
            category_names=categories,
        )
        assert plan.confidence_available is False
        assert plan.counts["missing_confidence"] == 2
        assert plan.counts["missing_confidence_rows"] == 2
        assert [p["score"] for p in plan.predictions_by_image[a]] == [
            None,
            None,
        ]
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        metrics = result["metrics"]
        assert metrics["overall"]["mAP50"] is None
        assert metrics["overall"]["mAP50_95"] is None
        for item in metrics["per_class"].values():
            assert item["ap"] is None
            assert item["ap50"] is None
            assert item["ap50_95"] is None
        # TP/FP/FN and P/R/F1 stay valid without confidence scores.
        assert (
            metrics["overall"]["tp"],
            metrics["overall"]["fp"],
            metrics["overall"]["fn"],
        ) == (1, 1, 0)
        assert metrics["overall"]["precision"] == pytest.approx(0.5)
        assert metrics["overall"]["recall"] == pytest.approx(1.0)
        assert CONFIDENCE_NOTE in metrics["notes"]
        store = EvaluationStore(database)
        run = store.get_run(result["run_id"])
        assert run["params"]["confidence_available"] is False
        assert run["params"]["counts"]["confidence_available"] is False
        assert run["params"]["counts"]["missing_confidence"] == 2
        stored = store.predictions_for_image(result["run_id"], a)
        assert [p["score"] for p in stored] == [None, None]

        # A confidence column with one blank cell also disables AP/mAP for
        # the whole run (never a score-1.0 fallback).
        mixed_csv = _write_csv(
            workspace,
            "mixed.csv",
            "image,label,confidence,x1,y1,x2,y2\n"
            "images/a.png,bolt,0.9,10,10,50,50\n"
            "images/a.png,nut,,60,60,90,90\n",
        )
        mixed_plan = prepare_external_csv(
            mixed_csv,
            task="detect",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=[a],
            category_names=categories,
        )
        assert mixed_plan.confidence_available is False
        assert mixed_plan.counts["missing_confidence"] == 1
        mixed_result = execute_external_run(
            mixed_plan, workspace / "xanylabeling.db"
        )
        assert mixed_result["metrics"]["overall"]["mAP50"] is None
        assert mixed_result["metrics"]["overall"]["mAP50_95"] is None
        assert mixed_result["metrics"]["overall"]["tp"] == 1
        assert mixed_result["metrics"]["overall"]["fp"] == 1
        mixed_run = store.get_run(mixed_result["run_id"])
        assert mixed_run["params"]["confidence_available"] is False
        mixed_preds = store.predictions_for_image(
            mixed_result["run_id"], a
        )
        assert [p["score"] for p in mixed_preds] == [0.9, None]


def test_execute_with_zero_predictions_writes_all_target_images(workspace):
    csv_path = _write_csv(
        workspace,
        "header_only.csv",
        "image,label,confidence,x1,y1,x2,y2\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        c = repository.add_image("images/c.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        repository.save_annotation(
            b, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        active = repository.image_summaries()
        target_ids = [int(row["id"]) for row in active]
        categories = [row["name"] for row in repository.list_categories()]
        plan = prepare_external_csv(
            csv_path,
            task="detect",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=target_ids,
            category_names=categories,
        )
        assert plan.counts["predictions"] == 0
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        assert result["image_count"] == 3
        store = EvaluationStore(database)
        assert store.counts_for_run(result["run_id"]) == {
            a: 0,
            b: 0,
            c: 0,
        }
        assert set(store.counts_for_run(result["run_id"])) == set(
            target_ids
        )
        overall = result["metrics"]["overall"]
        assert (overall["tp"], overall["fp"], overall["fn"]) == (0, 0, 2)
        assert (
            overall["image_tn"],
            overall["image_fp"],
            overall["image_fn"],
            overall["image_tp"],
        ) == (1, 0, 2, 0)
        # Existing convention for zero predictions with confidence available.
        assert overall["mAP50"] == 0.0
        assert overall["mAP50_95"] == 0.0
        run = store.get_run(result["run_id"])
        assert run["params"]["confidence_available"] is True
        assert run["params"]["counts"]["predictions"] == 0
        assert store.predictions_for_image(result["run_id"], a) == []
        assert store.predictions_for_image(result["run_id"], b) == []


def test_execute_scope_limits_written_rows_and_outside_rows_ignored(workspace):
    csv_path = _write_csv(
        workspace,
        "scope.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n"
        "images/b.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        repository.save_annotation(
            b, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        active = repository.image_summaries()
        categories = [row["name"] for row in repository.list_categories()]
        plan = prepare_external_csv(
            csv_path,
            task="detect",
            dataset_root=workspace,
            active_images=active,
            target_image_ids=[a],
            category_names=categories,
        )
        assert plan.counts["rows_outside_scope"] == 1
        assert plan.counts["rows_valid"] == 1
        assert plan.counts["target_images"] == 1
        assert list(plan.predictions_by_image) == [a]
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        store = EvaluationStore(database)
        assert store.counts_for_run(result["run_id"]) == {a: 1}
        assert store.image_result(result["run_id"], b) is None
        assert store.predictions_for_image(result["run_id"], b) == []
        assert result["image_count"] == 1
        run = store.get_run(result["run_id"])
        assert run["params"]["scope"] == {
            "image_ids": [a],
            "image_count": 1,
        }
        annotation = repository.load_annotation(a)
        assert run["snapshot_hash"] == snapshot_hash(
            [{"id": a, "updated_at": "", "object_count": 1}],
            {a: {"shapes": annotation.shapes, "flags": annotation.flags}},
        )
        # Only the target image is evaluated: b's GT does not add FN.
        overall = result["metrics"]["overall"]
        assert (overall["tp"], overall["fp"], overall["fn"]) == (1, 0, 0)
        assert overall["num_images"] == 1
        assert overall["num_gt"] == 1


# -- execute: source identity / re-import ----------------------------------
def test_execute_reimport_creates_new_run_and_content_change_new_source(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        store = EvaluationStore(database)
        plan1 = _prepare_from_repository(workspace, repository, csv_path)
        first = execute_external_run(plan1, workspace / "xanylabeling.db")
        plan2 = _prepare_from_repository(workspace, repository, csv_path)
        assert plan2.csv_sha256 == plan1.csv_sha256
        assert plan2.csv_size == plan1.csv_size
        second = execute_external_run(plan2, workspace / "xanylabeling.db")
        key = external_csv_key("detect", plan1.csv_sha256)
        assert first["model_key"] == second["model_key"] == key
        assert first["run_id"] != second["run_id"]
        assert store.latest_completed_run(key)["id"] == second["run_id"]
        assert len(store.list_runs(status="completed")) == 2
        assert len(store.latest_completed_runs_by_model()) == 1

        # Same path, different content -> new SHA-256 -> new source key.
        _write_csv(
            workspace,
            "predictions.csv",
            "image,label,confidence,x1,y1,x2,y2\n"
            "images/a.png,bolt,0.8,10,10,50,50\n",
        )
        plan3 = _prepare_from_repository(workspace, repository, csv_path)
        assert plan3.csv_sha256 != plan1.csv_sha256
        third = execute_external_run(plan3, workspace / "xanylabeling.db")
        third_key = external_csv_key("detect", plan3.csv_sha256)
        assert third["model_key"] == third_key != key
        assert store.latest_completed_run(key)["id"] == second["run_id"]
        assert store.latest_completed_run(third_key)["id"] == third["run_id"]
        assert len(store.list_runs(status="completed")) == 3
        assert len(store.latest_completed_runs_by_model()) == 2


# -- execute: cancellation / failure / runtime errors ----------------------
def test_execute_cancel_raises_and_leaves_no_run(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        store = EvaluationStore(database)
        plan = _prepare_from_repository(workspace, repository, csv_path)
        assert _evaluation_counts(database) == (0, 0, 0)

        # Cancelled before doing any work.
        with pytest.raises(ExternalPredictionCancelled):
            execute_external_run(
                plan,
                workspace / "xanylabeling.db",
                cancel_check=lambda: True,
            )
        assert _evaluation_counts(database) == (0, 0, 0)
        assert store.list_runs() == []

        # Cancelled after the GT/progress phase, before metrics/write.
        cancelled = {"flag": False}

        def progress(done, total):
            if done == total:
                cancelled["flag"] = True

        with pytest.raises(ExternalPredictionCancelled):
            execute_external_run(
                plan,
                workspace / "xanylabeling.db",
                progress=progress,
                cancel_check=lambda: cancelled["flag"],
            )
        assert _evaluation_counts(database) == (0, 0, 0)
        assert store.list_runs() == []

        # The DB connection was closed and nothing leaked: a normal run works.
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        assert _evaluation_counts(database) == (1, 1, 1)
        assert store.get_run(result["run_id"])["status"] == "completed"


def test_execute_failure_inside_transaction_rolls_back(workspace, monkeypatch):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        for rel_path in ("images/a.png", "images/b.png"):
            image_id = repository.add_image(
                rel_path, width=100, height=100
            )
            repository.save_annotation(
                image_id,
                ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)]),
            )
        plan = _prepare_from_repository(workspace, repository, csv_path)
        assert plan.counts["target_images"] == 2
        original = EvaluationStore.add_image_result
        calls = {"n": 0}

        def flaky(self, run_id, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated write failure")
            return original(self, run_id, **kwargs)

        monkeypatch.setattr(EvaluationStore, "add_image_result", flaky)
        with pytest.raises(RuntimeError, match="simulated write failure"):
            execute_external_run(plan, workspace / "xanylabeling.db")
        # create_run/finish_run and the first image result were rolled back.
        assert _evaluation_counts(database) == (0, 0, 0)
        assert EvaluationStore(database).list_runs() == []

        # The connection is closed on failure and the database is usable.
        monkeypatch.setattr(
            EvaluationStore, "add_image_result", original
        )
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        assert _evaluation_counts(database) == (1, 2, 1)
        assert EvaluationStore(database).get_run(result["run_id"])[
            "status"
        ] == "completed"


def test_execute_cancel_during_write_rolls_back(workspace, monkeypatch):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        for rel_path in ("images/a.png", "images/b.png"):
            image_id = repository.add_image(
                rel_path, width=100, height=100
            )
            repository.save_annotation(
                image_id,
                ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)]),
            )
        plan = _prepare_from_repository(workspace, repository, csv_path)
        original = EvaluationStore.add_image_result
        calls = {"n": 0}

        def cancelling(self, run_id, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise ExternalPredictionCancelled(
                    "cancelled during write"
                )
            return original(self, run_id, **kwargs)

        monkeypatch.setattr(
            EvaluationStore, "add_image_result", cancelling
        )
        with pytest.raises(ExternalPredictionCancelled):
            execute_external_run(plan, workspace / "xanylabeling.db")
        assert _evaluation_counts(database) == (0, 0, 0)
        assert EvaluationStore(database).list_runs() == []

        monkeypatch.setattr(
            EvaluationStore, "add_image_result", original
        )
        result = execute_external_run(plan, workspace / "xanylabeling.db")
        assert _evaluation_counts(database) == (1, 2, 1)
        assert result["image_count"] == 2


def test_execute_fails_when_target_image_was_deleted_after_prepare(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n"
        "images/b.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        for image_id in (a, b):
            repository.save_annotation(
                image_id,
                ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)]),
            )
        plan = _prepare_from_repository(workspace, repository, csv_path)
        assert repository.delete_image(a) is True

        with pytest.raises(ExternalPredictionError) as caught:
            execute_external_run(plan, workspace / "xanylabeling.db")
        assert caught.value.issues[0].code == "target_image_missing"
        assert "no longer active" in str(caught.value)
        assert _evaluation_counts(database) == (0, 0, 0)
        assert EvaluationStore(database).list_runs() == []


# -- execute: worker thread + invalid plans --------------------------------
def test_execute_runs_on_worker_thread_with_own_connection(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n"
        "images/b.png,nut,0.8,60,60,90,90\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        b = repository.add_image("images/b.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        repository.save_annotation(
            b, ImageAnnotation(shapes=[_rect("nut", 60, 60, 90, 90)])
        )
        plan = _prepare_from_repository(workspace, repository, csv_path)
        outcome = {}

        def worker():
            try:
                outcome["result"] = execute_external_run(
                    plan, str(workspace / "xanylabeling.db")
                )
            except BaseException as exc:  # noqa: BLE001 - reported below
                outcome["error"] = exc

        thread = threading.Thread(target=worker, name="t30-worker")
        thread.start()
        thread.join(timeout=60)
        assert not thread.is_alive()
        assert "error" not in outcome, outcome.get("error")
        result = outcome["result"]
        assert result["image_count"] == 2
        assert (result["metrics"]["overall"]["tp"], result["metrics"]["overall"]["fp"]) == (2, 0)
        # The worker's own connection wrote rows visible to the main one.
        store = EvaluationStore(database)
        run = store.get_run(result["run_id"])
        assert run["status"] == "completed"
        assert run["model_type"] == EXTERNAL_CSV_MODEL_TYPE
        assert store.counts_for_run(result["run_id"]) == {a: 1, b: 1}


def test_execute_rejects_plan_without_targets_or_unsupported_task(workspace):
    plan = ExternalRunPlan(
        csv_path=str(workspace / "x.csv"),
        csv_name="x.csv",
        csv_sha256="0" * 64,
        csv_size=0,
        encoding="utf-8-sig",
        task="detect",
        header=("image", "label", "x1", "y1", "x2", "y2"),
        geometry="bbox_xyxy",
        target_images=(),
        predictions_by_image={},
        counts={},
        issues=(CsvIssue(0, "sample", "sample issue"),),
        confidence_available=True,
    )
    with pytest.raises(ExternalPredictionError) as caught:
        execute_external_run(plan, workspace / "no-such-db.sqlite")
    assert caught.value.issues[0].code == "empty_scope"

    bad_task = replace(plan, task="classify")
    with pytest.raises(ExternalPredictionError) as caught:
        execute_external_run(bad_task, workspace / "no-such-db.sqlite")
    assert caught.value.issues[0].code == "unsupported_task"

    # A missing database fails when the service opens its own connection;
    # the underlying error propagates instead of being masked.
    with_target = replace(
        plan,
        target_images=(
            TargetImage(id=1, rel_path="a.png", file_name="a.png"),
        ),
        predictions_by_image={1: []},
    )
    with pytest.raises(DatasetNotFoundError):
        execute_external_run(with_target, workspace / "no-such-db.sqlite")


def test_execute_rejects_duplicate_target_images(workspace):
    csv_path = _write_csv(
        workspace,
        "predictions.csv",
        "image,label,confidence,x1,y1,x2,y2\n"
        "images/a.png,bolt,0.9,10,10,50,50\n",
    )
    with _open_dataset(workspace) as (database, repository):
        a = repository.add_image("images/a.png", width=100, height=100)
        repository.save_annotation(
            a, ImageAnnotation(shapes=[_rect("bolt", 10, 10, 50, 50)])
        )
        plan = _prepare_from_repository(workspace, repository, csv_path)
        duplicated = replace(
            plan,
            target_images=(plan.target_images[0], plan.target_images[0]),
        )
        with pytest.raises(ExternalPredictionError) as caught:
            execute_external_run(
                duplicated, workspace / "xanylabeling.db"
            )
        assert caught.value.issues[0].code == "duplicate_target_image"
        assert _evaluation_counts(database) == (0, 0, 0)
