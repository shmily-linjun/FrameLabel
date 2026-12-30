"""T29 Batch 3c: JSON-only image-level ``checked`` is removed.

This module is the fast, Qt-light boundary for the checked removal:

* no checked action/menu/shortcut/status helper/source reference remains;
* an old XLABEL ``checked`` value is input-only and ignored by the importer;
* the dataset schema still has no ``checked`` column; T32 ``image_file.state``
  is allowed (schema v5) but never stores a legacy ``checked`` value;
* object-level ``review_status`` round-trips unchanged.

The window-level end-to-end checks live in ``test_check_status.py``.
"""

import dataclasses
import os
import pathlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from anylabeling.services.dataset.codec import (
    ImageAnnotation,
    parse_xlabel_data,
)
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.importer import import_xlabel_folder
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.dataset.schema import SCHEMA_VERSION
from anylabeling.views.labeling.utils.file_meta import FileMeta
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    write_image,
    write_xlabel_json,
)

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "anylabeling"


def _source(relative_path):
    return (_SRC / relative_path).read_text(encoding="utf-8")


# Tokens that only existed for the image-level checked feature.  Each file is
# checked for the tokens relevant to it so generic words (for example
# ``Qt.CheckState.Unchecked`` or ``review_status = "pending"``) stay allowed.
_REMOVED_TOKENS = {
    "views/labeling/actions/builder.py": (
        "toggle_annotation_checked",
        "clear_annotation_checked",
        "fail_annotation_checked",
        "open_next_unchecked",
        "open_prev_unchecked",
        "annotation_check_menu",
        "annotation_check_group",
        "Check Passed",
        "Check Failed",
        "Check Status",
        "Next Unchecked Image",
        "Prev Unchecked Image",
    ),
    "views/labeling/actions/menus.py": (
        "open_next_unchecked",
        "open_prev_unchecked",
        "annotation_check_menu",
    ),
    "views/labeling/actions/toolbar.py": ("annotation_check_menu",),
    "views/labeling/status.py": (
        "CHECKED_FIELD",
        "_annotation_checked",
        "_file_item_annotation_checked",
        "_label_file_checked",
        "_set_file_item_checked",
        "_sync_annotation_checked_state",
        "_update_annotation_checked_action",
        "_update_current_file_checked_item",
        "set_annotation_checked",
        "Check Passed",
        "Check Failed",
        "Unchecked",
    ),
    "views/labeling/label_widget.py": (
        "_annotation_checked",
        "_file_item_annotation_checked",
        "_label_file_checked",
        "_set_file_item_checked",
        "_sync_annotation_checked_state",
        "set_annotation_checked",
        "open_next_unchecked",
        "open_prev_unchecked",
        "annotation_check_menu",
    ),
    "views/labeling/file_session.py": (
        "CHECKED_FIELD",
        "_annotation_checked",
        "_file_item_annotation_checked",
        "_sync_annotation_checked_state",
        "_apply_dataset_ui_state",
        "open_next_unchecked",
        "open_prev_unchecked",
        "toggle_annotation_checked",
        "clear_annotation_checked",
        "fail_annotation_checked",
    ),
    "views/labeling/annotation_editor.py": (
        "CHECKED_FIELD",
        "_annotation_checked",
    ),
    "views/labeling/relations.py": (
        "CHECKED_FIELD",
        "_sync_annotation_checked_state",
    ),
    "views/labeling/auto_labeling_handoff.py": (
        "CHECKED_FIELD",
        "_sync_annotation_checked_state",
    ),
    "views/labeling/widgets/canvas_adjustment.py": (
        "status_changed",
        "status_buttons",
        "set_status",
        # fork.127 reintroduces review radios (T32 ``image_file.state``), not
        # the removed JSON ``checked``/Pending-Passed-Failed controls; the
        # legacy status API tokens above stay banned.
    ),
    "views/labeling/widgets/workspace.py": (
        "set_annotation_checked",
        "status_changed",
    ),
    "views/labeling/widgets/attributes_panel.py": (
        "CHECKED_FIELD",
        "_annotation_checked",
    ),
    "views/labeling/file_list/controller.py": (
        "meta.checked",
        "effective_checked",
        "_annotation_checked",
    ),
    "views/labeling/utils/file_meta.py": ("_normalize_checked",),
    "views/labeling/settings/schema.py": (
        "open_next_unchecked",
        "open_prev_unchecked",
        "toggle_annotation_checked",
        "clear_annotation_checked",
        "fail_annotation_checked",
        "Switch Next Unchecked Image",
        "Switch Prev Unchecked Image",
        "Check Passed",
        "Check Failed",
    ),
    "views/labeling/settings/runtime_applier.py": (
        "open_next_unchecked",
        "open_prev_unchecked",
        "toggle_annotation_checked",
        "clear_annotation_checked",
        "fail_annotation_checked",
    ),
    "views/labeling/settings/dialog.py": (
        "open_next_unchecked",
        "open_prev_unchecked",
        "unchecked image",
    ),
    "configs/xanylabeling_config.yaml": (
        "open_next_unchecked",
        "open_prev_unchecked",
        "toggle_annotation_checked",
        "clear_annotation_checked",
        "fail_annotation_checked",
    ),
}


def test_checked_symbols_are_removed_from_sources():
    """T29 Batch 3c: no checked action/menu/shortcut/status wiring is left."""

    for relative_path, tokens in _REMOVED_TOKENS.items():
        source = _source(relative_path)
        for token in tokens:
            assert token not in source, f"{token!r} still in {relative_path}"


def test_runtime_checked_api_is_removed():
    from anylabeling.views.labeling.label_widget import LabelingWidget
    from anylabeling.views.labeling.status import DocumentStatus
    from anylabeling.views.labeling.widgets.canvas_adjustment import (
        CanvasAdjustmentWidget,
    )

    for name in (
        "_annotation_checked",
        "_annotation_checked_text",
        "_update_annotation_checked_action",
        "_update_current_file_checked_item",
        "_file_item_annotation_checked",
        "_label_file_checked",
        "_set_file_item_checked",
        "_sync_annotation_checked_state",
        "set_annotation_checked",
        "open_next_unchecked_image",
        "open_prev_unchecked_image",
    ):
        assert not hasattr(LabelingWidget, name), name
        assert not hasattr(DocumentStatus, name), name

    assert not hasattr(CanvasAdjustmentWidget, "status_changed")
    field_names = [field.name for field in dataclasses.fields(FileMeta)]
    assert "checked" not in field_names
    assert field_names == [
        "exists",
        "shape_count",
        "split",
        "import_time",
        "tags",
        "editor",
        # T32 appends the image-level triage state with an ``unlabeled``
        # default; ``checked`` stays absent.
        "state",
    ]


def test_legacy_codec_ignores_checked_and_keeps_review_status():
    for checked in (True, False, "failed"):
        annotation = parse_xlabel_data(
            {
                "version": "4.3.2",
                "flags": {"blurry": False},
                "checked": checked,
                "shapes": [
                    {
                        "label": "object_0",
                        "shape_type": "rectangle",
                        "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
                        "review_status": "missed",
                    }
                ],
            }
        )
        assert "checked" not in annotation.extra
        assert "checked" not in annotation.flags
        assert annotation.shapes[0]["review_status"] == "missed"


def test_import_ignores_legacy_checked_and_preserves_source_json(tmp_path):
    folder = tmp_path / "legacy"
    first = write_image(folder / "first.png", (32, 32), (255, 0, 0))
    second = write_image(folder / "second.png", (32, 32), (0, 0, 255))
    write_xlabel_json(
        first.with_suffix(".json"),
        {
            "version": "4.3.2",
            "flags": {},
            "checked": True,
            "shapes": [
                {
                    "label": "object_0",
                    "shape_type": "rectangle",
                    "points": [[1, 1], [20, 1], [20, 20], [1, 20]],
                    "review_status": "pending",
                }
            ],
        },
    )
    write_xlabel_json(
        second.with_suffix(".json"),
        {
            "version": "4.3.2",
            "flags": {},
            "checked": "failed",
            "shapes": [
                {
                    "label": "object_1",
                    "shape_type": "rectangle",
                    "points": [[2, 2], [21, 2], [21, 21], [2, 21]],
                    "review_status": "false_positive",
                }
            ],
        },
    )
    before = json_snapshot(folder)

    report = import_xlabel_folder(folder, name="checked-legacy")
    assert report.images == 2
    assert report.errors == []

    database = DatasetDatabase.open(folder / "xanylabeling.db")
    try:
        repository = DatasetRepository(database)
        assert not database.has_column("image_file", "checked")
        # T32 (schema v5) adds the triage state column; it never carries the
        # legacy ``checked`` value, and the old JSON input above stays ignored.
        assert database.has_column("image_file", "state")
        assert not database.has_column("annotation_object", "checked")
        assert database.has_column("annotation_object", "review_status")
        rows = database.query(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        assert "asset" not in {row["name"] for row in rows}

        statuses = {}
        for image in repository.list_images():
            annotation = repository.load_annotation(image["id"])
            assert "checked" not in annotation.extra
            assert "checked" not in annotation.flags
            statuses[image["file_name"]] = [
                shape["review_status"] for shape in annotation.shapes
            ]
        assert statuses == {
            "first.png": ["pending"],
            "second.png": ["false_positive"],
        }
    finally:
        database.close()

    # The JSON input is read-only and is never rewritten with/without checked.
    assert json_snapshot(folder) == before


def test_database_schema_has_no_checked_and_triage_state(tmp_path):
    root = tmp_path / "schema"
    root.mkdir()
    database = DatasetDatabase.create(root / "xanylabeling.db", name="schema")
    try:
        assert SCHEMA_VERSION == 7
        assert database.query("PRAGMA user_version")[0]["user_version"] == SCHEMA_VERSION
        assert not database.has_column("image_file", "checked")
        # T32 image-level triage state lives in image_file.state (schema v5);
        # it is managed by the triage service and is not a ``checked`` flag.
        assert database.has_column("image_file", "state")
        assert not database.has_column("annotation_object", "checked")
        assert database.has_column("annotation_object", "review_status")
        rows = database.query(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        tables = {row["name"] for row in rows}
        assert "asset" not in tables
    finally:
        database.close()


def test_object_review_status_round_trip_without_checked(tmp_path):
    root = tmp_path / "roundtrip"
    root.mkdir()
    database = DatasetDatabase.create(root / "xanylabeling.db", name="roundtrip")
    try:
        repository = DatasetRepository(database)
        image_id = repository.add_image(
            "images/a.png", width=32, height=32, split="train"
        )
        annotation = ImageAnnotation(
            shapes=[
                {
                    "label": "bolt",
                    "shape_type": "rectangle",
                    "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
                    "shape_id": "s1",
                    "review_status": "missed",
                }
            ],
            flags={"blurry": True},
            tags=["defect"],
            description="keep",
        )
        repository.save_annotation(image_id, annotation)

        loaded = repository.load_annotation(image_id)
        assert loaded.shapes[0]["review_status"] == "missed"
        assert loaded.flags == {"blurry": True}
        assert loaded.tags == ["defect"]
        assert loaded.description == "keep"
        assert "checked" not in loaded.extra
        assert "checked" not in loaded.flags
        assert "checked" not in loaded.shapes[0]
    finally:
        database.close()
