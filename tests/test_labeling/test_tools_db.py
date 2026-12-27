"""T29 Batch 3c: core Tools are database-backed and never touch sidecars.

Overview, Shape Converter, Shape Manager and Group ID Manager used to read,
rewrite and delete ``<image>.json`` sidecars.  These tests pin the new
contract on real temporary datasets (never the platform database):

* the dataset database is the only source and target of range, statistics,
  conversion, group-id rewrite and add/remove-shape operations;
* legacy sidecars next to the images are ignored and stay byte-identical;
* without a dataset the tools refuse with an explicit message and touch
  nothing;
* unrelated objects, image-level fields, relations and attribution survive
  each rewrite.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.special_workspaces import SpecialWorkspaces
from anylabeling.views.labeling.utils import shape as shape_utils
from anylabeling.views.labeling.widgets.label_dialog import (
    GroupIDModifyDialog,
)
from anylabeling.views.labeling.widgets.overview_dialog import (
    OverviewDialog,
)
from anylabeling.views.labeling.widgets.shape_converter_dialog import (
    ShapeConverterDialog,
)
from anylabeling.views.labeling.widgets.shape_dialog import (
    ShapeModifyDialog,
)
from tests.test_labeling.db_ui_helpers import json_snapshot, make_dataset

AUTHOR = "alice"
STAMP = "2026-12-27T10:00:00+08:00"
SUPPORTED_SHAPES = [
    "rectangle",
    "polygon",
    "rotation",
    "circle",
    "quadrilateral",
    "line",
    "linestrip",
    "point",
    "cuboid",
]


@pytest.fixture()
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


# -- helpers --------------------------------------------------------------
def _shape(
    label,
    shape_id,
    shape_type="rectangle",
    points=None,
    **extra,
):
    if points is None:
        points = [[10.0, 10.0], [30.0, 10.0], [30.0, 20.0], [10.0, 20.0]]
    data = {
        "label": label,
        "shape_type": shape_type,
        "points": points,
        "score": None,
        "group_id": None,
        "difficult": False,
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "description": "",
        "shape_id": shape_id,
    }
    data.update(extra)
    return data


def _shape_obj(label, points, shape_type="rectangle", shape_id=None, **extra):
    data = {
        "label": label,
        "points": points,
        "shape_type": shape_type,
        "flags": {},
        "attributes": {},
        "kie_linking": [],
    }
    if shape_id:
        data["shape_id"] = shape_id
    data.update(extra)
    return Shape().load_from_dict(data, close=False)


def _make_repo(tmp_path, names, size=(64, 64), name="tools"):
    root = tmp_path / "dataset"
    root.mkdir()
    make_dataset(
        root,
        images=[(image_name, size) for image_name in names],
        name=name,
    )
    database = DatasetDatabase.open(root / "xanylabeling.db")
    repository = DatasetRepository(database)
    return database, repository, root


def _save(repository, name, annotation, **kwargs):
    image = repository.find_image(name)
    assert image is not None, name
    repository.save_annotation(int(image["id"]), annotation, **kwargs)
    return int(image["id"])


def _load(repository, name):
    image = repository.find_image(name)
    assert image is not None, name
    return repository.load_annotation(int(image["id"]))


def _paths(root, names):
    return [str(root / name) for name in names]


def _write_sidecar(root, name, payload=None):
    sidecar = root / f"{name}.json"
    sidecar.write_text(
        json.dumps(
            payload
            or {
                "version": "5.5.0",
                "shapes": [
                    {
                        "label": "legacy-only",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
                        "group_id": 99,
                    }
                ],
                "imagePath": name,
            }
        ),
        encoding="utf-8",
    )
    return sidecar


def _dispose(*widgets):
    for widget in widgets:
        if widget is not None:
            widget.close()
            widget.deleteLater()


class _FakeFileList:
    """Minimal file-table stand-in used by the dialog hosts."""

    def __init__(self, paths):
        self.paths = [str(path) for path in paths]
        self.table = QtWidgets.QTableWidget(len(self.paths), 1)
        self._rows = {
            path: index for index, path in enumerate(self.paths)
        }
        self.applied = []

    def path_at(self, row):
        if 0 <= row < len(self.paths):
            return self.paths[row]
        return ""

    def row_of(self, path):
        return self._rows.get(str(path))

    def apply_row_state(self, row, shape_count=None):
        self.applied.append((row, shape_count))


class _ToolHost(QtWidgets.QWidget):
    """Minimal ``LabelingWidget`` surface needed by the Tools dialogs."""

    def __init__(
        self, paths, repository=None, root=None, filename=None
    ):
        super().__init__()
        self.paths = [str(path) for path in paths]
        self.dataset_repository = repository
        self.dataset_root = str(root) if root is not None else None
        self.filename = (
            str(filename)
            if filename
            else (self.paths[0] if self.paths else None)
        )
        self.output_dir = None
        self.fn_to_index = {
            path: index for index, path in enumerate(self.paths)
        }
        self.files = _FakeFileList(self.paths)
        self.file_list_widget = self.files.table
        self.supported_shape = list(SUPPORTED_SHAPES)
        self.canvas = SimpleNamespace(selected_shapes=[])
        self.label_manager_widget = None
        self.loaded_files = []
        self.errors = []
        self.trashed_paths = []
        self._config = {}

    def tr(self, text):
        return text

    def error_message(self, title, message):
        self.errors.append((title, message))

    def load_file(self, filename):
        self.loaded_files.append(str(filename))
        return True

    def move_images_to_trash(self, paths):
        """Recycle-bin stand-in: remember the paths and soft-delete rows."""

        self.trashed_paths.extend(str(path) for path in paths)
        root = Path(self.dataset_root)
        moved = 0
        errors = []
        for path in paths:
            try:
                relative = (
                    Path(path).resolve().relative_to(root.resolve()).as_posix()
                )
            except ValueError:
                errors.append(f"{Path(path).name}: outside the dataset")
                continue
            image = self.dataset_repository.find_image(relative)
            if image is None:
                errors.append(f"{Path(path).name}: not in the dataset")
                continue
            if self.dataset_repository.delete_image(int(image["id"])):
                moved += 1
        return moved, errors


# -- Overview -------------------------------------------------------------
def test_overview_reads_database_and_ignores_legacy_sidecar(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"]
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[
                    _shape("car", "a-car"),
                    _shape(
                        "person",
                        "a-person",
                        shape_type="polygon",
                        points=[[1, 1], [5, 1], [5, 5]],
                    ),
                ]
            ),
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(shapes=[_shape("car", "b-car")]),
        )
        _save(repository, "c.png", ImageAnnotation())

        _write_sidecar(root, "a.png")
        before = json_snapshot(root)

        host = _ToolHost(
            _paths(root, ["a.png", "b.png", "c.png"]),
            repository=repository,
            root=root,
        )
        host.supported_shape = ["rectangle", "polygon"]
        with mock.patch.object(
            OverviewDialog, "exec", return_value=0
        ), mock.patch(
            "builtins.open",
            side_effect=AssertionError("Overview opened a file"),
        ) as opened:
            dialog = OverviewDialog(host)
            total_infos, _ = dialog.get_total_infos()
            _, shape_infos = dialog.get_label_infos()
            dialog.populate_table()
            opened.assert_not_called()
        try:
            assert dialog.image_file_list == host.paths
            assert total_infos[0] == [
                "Label",
                "rectangle",
                "polygon",
                "Total",
            ]
            rows = {row[0]: row for row in total_infos[1:-1]}
            assert rows["car"] == ["car", 2, 0, 2]
            assert rows["person"] == ["person", 0, 1, 1]
            assert "legacy-only" not in rows
            assert total_infos[-1] == ["Total", 2, 1, 3]
            assert [shape["label"] for shape in shape_infos] == [
                "car",
                "person",
                "car",
            ]
            assert [shape["filename"] for shape in shape_infos] == [
                "a.png",
                "a.png",
                "b.png",
            ]
            assert dialog.shape_to_image_file == [
                host.paths[0],
                host.paths[0],
                host.paths[1],
            ]

            # Range filtering keeps the existing From/To semantics.
            ranged, _ = dialog.get_total_infos(2, 2)
            ranged_rows = {row[0]: row for row in ranged[1:-1]}
            assert ranged_rows["car"] == ["car", 1, 0, 1]
            assert "person" not in ranged_rows
            assert ranged[-1] == ["Total", 1, 0, 1]

            # Shape view + double click navigate to the database image.
            dialog.toggle_info()
            assert dialog.showing_label_infos is False
            assert dialog.table.item(0, 0).text() == "a.png"
            dialog.on_cell_double_clicked(0, 0)
            assert host.loaded_files == [host.paths[0]]
            dialog.toggle_info()
            assert dialog.showing_label_infos is True

            dialog.from_input.setValue(2)
            dialog.to_input.setValue(3)
            dialog.update_range()
            assert dialog.start_index == 2
            assert dialog.end_index == 3
            ranged, _ = dialog.get_total_infos()
            ranged_rows = {row[0]: row for row in ranged[1:-1]}
            assert ranged_rows["car"] == ["car", 1, 0, 1]
            assert "person" not in ranged_rows
            dialog.from_input.setValue(1)
            dialog.to_input.setValue(3)
            dialog.update_range()

            # Export keeps writing CSV/classes/zip to the chosen directory only.
            export_dir = tmp_path / "export"
            export_dir.mkdir()
            with mock.patch(
                "anylabeling.views.labeling.widgets.overview_dialog.choose_directory",
                return_value=str(export_dir),
            ), mock.patch(
                "anylabeling.views.labeling.widgets.overview_dialog.Popup"
            ) as popup_cls:
                dialog.export_to_csv()
            assert popup_cls.call_args.args[0].endswith(
                str(export_dir / "export_data.zip")
            )
            import zipfile

            with zipfile.ZipFile(export_dir / "export_data.zip") as archive:
                assert sorted(archive.namelist()) == [
                    "classes.txt",
                    "label_infos.csv",
                    "shape_infos.csv",
                ]
                label_csv = archive.read("label_infos.csv").decode(
                    "utf-8-sig"
                )
                shape_csv = archive.read("shape_infos.csv").decode(
                    "utf-8-sig"
                )
                classes = archive.read("classes.txt").decode("utf-8")
            assert "car" in label_csv and "person" in label_csv
            assert "legacy-only" not in label_csv
            assert "a.png" in shape_csv and "b.png" in shape_csv
            assert set(classes.splitlines()) == {"car", "person"}
        finally:
            _dispose(dialog)

        assert json_snapshot(root) == before
        assert sorted(path.name for path in root.glob("*.json")) == [
            "a.png.json"
        ]
    finally:
        database.close()


def test_overview_empty_state_and_no_dataset_hint(tmp_path, qt_app):
    root = tmp_path / "dataset"
    root.mkdir()
    _write_sidecar(root, "a.png")
    before = json_snapshot(root)

    host = _ToolHost([root / "a.png"], repository=None, root=root)
    with mock.patch(
        "builtins.open", side_effect=AssertionError("Overview opened a file")
    ) as opened:
        dialog = OverviewDialog(host)
        opened.assert_not_called()
    try:
        assert dialog.repository is None
        assert dialog.image_file_list == []
        assert dialog.empty_state_label.text() == (
            QtCore.QCoreApplication.translate(
                "LabelingWidget",
                "Open a dataset before opening images.",
            )
        )
        assert not hasattr(dialog, "table")
    finally:
        _dispose(dialog)
    assert json_snapshot(root) == before

    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    make_dataset(empty_root, images=[], name="empty")
    empty_database = DatasetDatabase.open(
        empty_root / "xanylabeling.db"
    )
    empty_repository = DatasetRepository(empty_database)
    try:
        empty_host = _ToolHost(
            [], repository=empty_repository, root=empty_root
        )
        empty_dialog = OverviewDialog(empty_host)
        try:
            assert empty_dialog.entries == []
            assert empty_dialog.empty_state_label.text() == (
                QtCore.QCoreApplication.translate(
                    "LabelingWidget", "No dataset image is open."
                )
            )
        finally:
            _dispose(empty_dialog)
    finally:
        empty_database.close()


# -- Shape Converter ------------------------------------------------------
def test_shape_converter_rewrites_database_and_preserves_fields(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"]
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[
                    _shape(
                        "car",
                        "shape-rect",
                        attributes={"color": "red"},
                        flags={"occluded": True},
                        group_id=5,
                        difficult=True,
                        score=0.87,
                        description="keep me",
                        kie_linking=[[1, 2]],
                    ),
                    _shape(
                        "person",
                        "shape-poly",
                        shape_type="polygon",
                        points=[[1, 1], [20, 1], [20, 20], [1, 20]],
                        attributes={"pose": "stand"},
                    ),
                ],
                flags={"image_flag": True},
                tags=["alpha", "beta"],
                description="image description",
                split="train",
                relations=[
                    {
                        "subject_id": "shape-rect",
                        "object_id": "shape-poly",
                        "label": "holds",
                        "score": 0.5,
                    }
                ],
                extra={"custom_key": {"nested": 1}},
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[
                    _shape(
                        "person",
                        "b-poly",
                        shape_type="polygon",
                        points=[[2, 2], [8, 2], [8, 8], [2, 8]],
                    )
                ]
            ),
            editor="bob",
            modified_at=STAMP,
        )
        _save(
            repository,
            "c.png",
            ImageAnnotation(),
            editor="carol",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)
        b_updated_before = database.query_one(
            "SELECT updated_at FROM image_file WHERE id = ?",
            (repository.find_image("b.png")["id"],),
        )["updated_at"]

        host = _ToolHost(
            _paths(root, ["a.png", "b.png", "c.png"]),
            repository=repository,
            root=root,
            filename=_paths(root, ["a.png"])[0],
        )
        dialog = ShapeConverterDialog(host)
        dialog.source_combo.setCurrentText("rectangle")
        dialog.target_combo.setCurrentText("rotation")
        try:
            with mock.patch.object(
                ShapeConverterDialog,
                "_confirm_conversion",
                return_value=True,
            ), mock.patch(
                "anylabeling.views.labeling.widgets.shape_converter_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Shape Converter opened a file"),
            ) as opened:
                dialog._on_confirm_clicked()
                opened.assert_not_called()

            assert dialog.log_terminal.count() == 3
            assert dialog.progress_bar.value() == 3
            assert popup_cls.call_args.args[0] == (
                "Conversion completed successfully!"
            )
            assert host.loaded_files == [host.paths[0]]

            annotation = _load(repository, "a.png")
            car = annotation.shapes[0]
            person = annotation.shapes[1]
            assert car["shape_id"] == "shape-rect"
            assert car["label"] == "car"
            assert car["shape_type"] == "rotation"
            assert car["direction"] in (0, 0.0)
            assert car["points"] == [
                [10.0, 10.0],
                [30.0, 10.0],
                [30.0, 20.0],
                [10.0, 20.0],
            ]
            assert car["attributes"] == {"color": "red"}
            assert car["flags"] == {"occluded": True}
            assert car["group_id"] == 5
            assert car["difficult"] is True
            assert car["score"] == 0.87
            assert car["description"] == "keep me"
            assert car["kie_linking"] == [[1, 2]]
            assert car["review_status"] == "pending"
            assert person["shape_id"] == "shape-poly"
            assert person["shape_type"] == "polygon"
            assert person["attributes"] == {"pose": "stand"}
            assert annotation.flags == {"image_flag": True}
            assert annotation.tags == ["alpha", "beta"]
            assert annotation.description == "image description"
            assert annotation.split == "train"
            assert annotation.extra == {"custom_key": {"nested": 1}}
            assert annotation.editor == AUTHOR
            assert annotation.modified_at == STAMP
            assert annotation.relations == [
                {
                    "subject_id": "shape-rect",
                    "object_id": "shape-poly",
                    "label": "holds",
                    "score": 0.5,
                }
            ]

            other = _load(repository, "b.png")
            assert other.shapes[0]["shape_type"] == "polygon"
            assert other.shapes[0]["shape_id"] == "b-poly"
            assert other.editor == "bob"
            b_updated_after = database.query_one(
                "SELECT updated_at FROM image_file WHERE id = ?",
                (repository.find_image("b.png")["id"],),
            )["updated_at"]
            assert b_updated_after == b_updated_before

            empty = _load(repository, "c.png")
            assert empty.shapes == []
            assert empty.editor == "carol"
            assert empty.modified_at == STAMP
        finally:
            _dispose(dialog)

        assert json_snapshot(root) == before
        assert sorted(path.name for path in root.glob("*.json")) == [
            "a.png.json"
        ]
    finally:
        database.close()


def test_shape_converter_refuses_without_dataset(tmp_path, qt_app):
    root = tmp_path / "dataset"
    root.mkdir()
    _write_sidecar(root, "a.png")
    before = json_snapshot(root)
    host = _ToolHost([root / "a.png"], repository=None, root=root)

    shape_utils.open_shape_converter(host)
    shape_utils.shape_conversion(host, "rectangle_to_rotation")
    assert host.errors == [
        ("Shape Converter", "Open a dataset before opening images."),
        ("Shape Converter", "Open a dataset before opening images."),
    ]

    dialog = ShapeConverterDialog(host)
    try:
        with mock.patch.object(
            QtWidgets.QMessageBox, "information"
        ) as information, mock.patch(
            "builtins.open",
            side_effect=AssertionError("Shape Converter opened a file"),
        ) as opened:
            dialog._on_confirm_clicked()
            opened.assert_not_called()
        information.assert_called_once()
        args = information.call_args.args
        assert args[1] == "Shape Converter"
        assert args[2] == "Open a dataset before opening images."
        assert dialog.log_terminal.count() == 0
    finally:
        _dispose(dialog)
    assert json_snapshot(root) == before


def test_legacy_shape_conversion_helper_uses_database(tmp_path, qt_app):
    database, repository, root = _make_repo(
        tmp_path, ["a.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[
                    _shape(
                        "car",
                        "rect-1",
                        points=[[4, 4], [40, 4], [40, 30], [4, 30]],
                    )
                ]
            ),
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)
        host = _ToolHost(
            _paths(root, ["a.png"]),
            repository=repository,
            root=root,
            filename=_paths(root, ["a.png"])[0],
        )
        with mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ), mock.patch.object(
            shape_utils, "Popup"
        ) as popup_cls, mock.patch(
            "builtins.open",
            side_effect=AssertionError("shape conversion opened a file"),
        ) as opened:
            shape_utils.shape_conversion(host, "rectangle_to_rotation")
            opened.assert_not_called()
        annotation = _load(repository, "a.png")
        assert annotation.shapes[0]["shape_type"] == "rotation"
        assert annotation.shapes[0]["shape_id"] == "rect-1"
        assert popup_cls.call_args.args[0] == (
            "Conversion completed successfully!"
        )
        assert host.loaded_files == [host.paths[0]]
        assert json_snapshot(root) == before
    finally:
        database.close()


# -- Shape Manager --------------------------------------------------------
def test_shape_manager_clear_annotations_keeps_metadata_and_sidecars(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[
                    _shape("car", "a1"),
                    _shape(
                        "person",
                        "a2",
                        shape_type="polygon",
                        points=[[1, 1], [5, 1], [5, 5]],
                    ),
                ],
                flags={"img": True},
                tags=["keep"],
                description="desc",
                split="train",
                relations=[
                    {"subject_id": "a1", "object_id": "a2", "label": "rel"}
                ],
                extra={"k": 1},
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(shapes=[_shape("car", "b1")]),
            editor="bob",
            modified_at=STAMP,
        )
        _save(
            repository,
            "c.png",
            ImageAnnotation(shapes=[_shape("car", "c1")]),
            editor="carol",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)

        host = _ToolHost(
            _paths(root, ["a.png", "b.png", "c.png"]),
            repository=repository,
            root=root,
        )
        dialog = ShapeModifyDialog(host)
        try:
            assert dialog.image_file_list == host.paths
            dialog.delete_annotations_cb.setChecked(True)
            dialog.from_input.setValue(1)
            dialog.to_input.setValue(2)
            with mock.patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.StandardButton.Yes,
            ), mock.patch(
                "anylabeling.views.labeling.widgets.shape_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Shape Manager opened a file"),
            ) as opened:
                dialog.accept()
                opened.assert_not_called()
            assert popup_cls.call_args.args[0] == "Removed 3 shapes"
        finally:
            _dispose(dialog)

        cleared = _load(repository, "a.png")
        assert cleared.shapes == []
        assert cleared.relations == []
        assert cleared.flags == {"img": True}
        assert cleared.tags == ["keep"]
        assert cleared.description == "desc"
        assert cleared.split == "train"
        assert cleared.extra == {"k": 1}
        assert cleared.editor == AUTHOR
        assert cleared.modified_at == STAMP

        second = _load(repository, "b.png")
        assert second.shapes == []
        assert second.editor == "bob"
        assert second.modified_at == STAMP

        untouched = _load(repository, "c.png")
        assert [shape["shape_id"] for shape in untouched.shapes] == ["c1"]
        assert host.files.applied == [(0, 0), (1, 0)]
        assert json_snapshot(root) == before
    finally:
        database.close()


def test_shape_manager_removes_selected_shapes_from_database(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png"], size=(64, 64)
    )
    try:
        match_points = [
            [4.0, 4.0],
            [32.0, 4.0],
            [32.0, 24.0],
            [4.0, 24.0],
        ]
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[
                    _shape("car", "a-match", points=match_points),
                    _shape(
                        "person",
                        "a-keep",
                        shape_type="polygon",
                        points=[[1, 1], [8, 1], [8, 8]],
                    ),
                ],
                tags=["t"],
                description="d",
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[
                    _shape("car", "b-match", points=match_points),
                    _shape(
                        "car",
                        "b-other",
                        points=[[1, 1], [9, 1], [9, 9], [1, 9]],
                    ),
                ]
            ),
            editor="bob",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)

        host = _ToolHost(
            _paths(root, ["a.png", "b.png"]),
            repository=repository,
            root=root,
        )
        host.canvas.selected_shapes = [
            _shape_obj("car", match_points)
        ]
        dialog = ShapeModifyDialog(host)
        try:
            with mock.patch(
                "anylabeling.views.labeling.widgets.shape_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Shape Manager opened a file"),
            ) as opened:
                dialog.remove_selected_shapes_in_range(1, 2)
                opened.assert_not_called()
            assert popup_cls.call_args.args[0] == "Removed 2 shapes"
        finally:
            _dispose(dialog)

        first = _load(repository, "a.png")
        assert [shape["shape_id"] for shape in first.shapes] == ["a-keep"]
        assert first.tags == ["t"]
        assert first.description == "d"
        assert first.editor == AUTHOR
        assert first.modified_at == STAMP
        second = _load(repository, "b.png")
        assert [shape["shape_id"] for shape in second.shapes] == [
            "b-other"
        ]
        assert second.editor == "bob"
        assert host.files.applied == [(0, 1), (1, 1)]
        assert json_snapshot(root) == before
    finally:
        database.close()


def test_shape_manager_adds_selected_shapes_with_fresh_ids(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"], size=(64, 64)
    )
    try:
        new_points = [
            [5.0, 5.0],
            [25.0, 5.0],
            [25.0, 25.0],
            [5.0, 25.0],
        ]
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[_shape("existing", "a-existing")],
                tags=["keep"],
                description="d",
                split="val",
                extra={"k": 2},
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[
                    _shape(
                        "new", "b-new", points=new_points, group_id=7
                    )
                ]
            ),
            editor="bob",
            modified_at=STAMP,
        )
        _save(
            repository,
            "c.png",
            ImageAnnotation(),
            editor="carol",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)

        host = _ToolHost(
            _paths(root, ["a.png", "b.png", "c.png"]),
            repository=repository,
            root=root,
        )
        host.canvas.selected_shapes = [
            _shape_obj(
                "new",
                new_points,
                shape_id="selected-uuid",
                group_id=7,
                attributes={"a": 1},
                flags={"f": True},
            ),
            _shape_obj(
                "oob",
                [
                    [60.0, 60.0],
                    [70.0, 60.0],
                    [70.0, 70.0],
                    [60.0, 70.0],
                ],
                shape_id="selected-oob",
            ),
        ]
        dialog = ShapeModifyDialog(host)
        try:
            with mock.patch(
                "anylabeling.views.labeling.widgets.shape_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Shape Manager opened a file"),
            ) as opened:
                dialog.add_selected_shapes_to_range(1, 3)
                opened.assert_not_called()
            assert popup_cls.call_args.args[0] == (
                "Added 2 shapes and skipped 3 out-of-bounds shapes"
            )
        finally:
            _dispose(dialog)

        first = _load(repository, "a.png")
        assert [shape["label"] for shape in first.shapes] == [
            "existing",
            "new",
        ]
        added = first.shapes[1]
        assert added["shape_id"] not in ("selected-uuid", "a-existing")
        assert added["group_id"] == 7
        assert added["attributes"] == {"a": 1}
        assert added["flags"] == {"f": True}
        assert first.tags == ["keep"]
        assert first.description == "d"
        assert first.split == "val"
        assert first.extra == {"k": 2}
        assert first.editor == AUTHOR
        assert first.modified_at == STAMP

        second = _load(repository, "b.png")
        assert [shape["shape_id"] for shape in second.shapes] == ["b-new"]
        assert second.editor == "bob"
        assert second.modified_at == STAMP

        third = _load(repository, "c.png")
        assert [shape["label"] for shape in third.shapes] == ["new"]
        assert third.shapes[0]["shape_id"] not in (
            "selected-uuid",
            added["shape_id"],
        )
        assert third.editor == "carol"
        assert third.modified_at == STAMP
        assert host.files.applied == [(0, 2), (2, 1)]
        assert json_snapshot(root) == before
    finally:
        database.close()


def test_shape_manager_delete_images_uses_recycle_bin_not_json(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"], size=(64, 64)
    )
    try:
        for name in ("a.png", "b.png", "c.png"):
            _save(
                repository,
                name,
                ImageAnnotation(
                    shapes=[_shape("car", f"{name}-car")]
                ),
            )
        _write_sidecar(root, "a.png")
        _write_sidecar(root, "b.png")
        before = json_snapshot(root)
        host = _ToolHost(
            _paths(root, ["a.png", "b.png", "c.png"]),
            repository=repository,
            root=root,
            filename=_paths(root, ["a.png"])[0],
        )
        dialog = ShapeModifyDialog(host)
        try:
            dialog.delete_images_cb.setChecked(True)
            dialog.from_input.setValue(2)
            dialog.to_input.setValue(3)
            with mock.patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.StandardButton.Yes,
            ) as question, mock.patch(
                "anylabeling.views.labeling.widgets.shape_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Shape Manager opened a file"),
            ) as opened:
                dialog.accept()
                opened.assert_not_called()
            confirmation = question.call_args.args[2]
            assert (
                "Delete All Images with Annotations" in confirmation
            )
            assert "2" in confirmation and "3" in confirmation
            assert popup_cls.call_args.args[0] == (
                "Moved 2 image(s) to the recycle bin."
            )
            assert dialog.need_reload is False
            assert host.trashed_paths == [
                host.paths[1],
                host.paths[2],
            ]
        finally:
            _dispose(dialog)

        assert [
            row["rel_path"] for row in repository.list_images()
        ] == ["a.png"]
        assert host.loaded_files == []
        assert json_snapshot(root) == before
    finally:
        database.close()


def test_shape_and_group_dialogs_without_dataset_touch_nothing(
    tmp_path, qt_app
):
    root = tmp_path / "dataset"
    root.mkdir()
    _write_sidecar(root, "a.png")
    before = json_snapshot(root)
    host = _ToolHost([root / "a.png"], repository=None, root=root)

    shape_dialog = ShapeModifyDialog(host)
    gid_dialog = GroupIDModifyDialog(host)
    try:
        with mock.patch(
            "builtins.open",
            side_effect=AssertionError("tool opened a file"),
        ) as opened:
            shape_dialog.delete_annotations_in_range(1, 1)
            shape_dialog.delete_images_in_range(1, 1)
            shape_dialog.remove_selected_shapes_in_range(1, 1)
            shape_dialog.add_selected_shapes_to_range(1, 1)
            assert gid_dialog.image_file_list == []
            assert gid_dialog.gid_info == []
            assert (
                gid_dialog.modify_group_id(
                    {1: {"new_gid": 2}}, [], 1, 1
                )
                is False
            )
            assert gid_dialog.confirm_changes(1, 1) is None
            opened.assert_not_called()
        assert host.errors == []
    finally:
        _dispose(shape_dialog, gid_dialog)
    assert json_snapshot(root) == before


def test_tool_managers_cancel_without_writing(tmp_path, qt_app):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[_shape("car", "a1", group_id=1)],
                tags=["keep"],
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[_shape("car", "b1", group_id=1)]
            ),
            editor="bob",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)
        snapshot = {
            name: [dict(shape) for shape in _load(repository, name).shapes]
            for name in ("a.png", "b.png")
        }
        host = _ToolHost(
            _paths(root, ["a.png", "b.png"]),
            repository=repository,
            root=root,
        )
        shape_dialog = ShapeModifyDialog(host)
        gid_dialog = GroupIDModifyDialog(host)
        try:
            with mock.patch(
                "builtins.open",
                side_effect=AssertionError("tool opened a file"),
            ) as opened:
                shape_dialog.delete_annotations_cb.setChecked(True)
                shape_dialog.from_input.setValue(1)
                shape_dialog.to_input.setValue(2)
                shape_dialog.reject()

                rows = _group_rows(gid_dialog)
                line_edit = rows["1"][1]
                line_edit.setText("9")
                rows["1"][2].setChecked(True)
                gid_dialog.reject()
                opened.assert_not_called()
        finally:
            _dispose(shape_dialog, gid_dialog)

        for name, expected in snapshot.items():
            assert [
                dict(shape) for shape in _load(repository, name).shapes
            ] == expected
        assert json_snapshot(root) == before
    finally:
        database.close()


# -- Group ID Manager -----------------------------------------------------
def _group_rows(dialog):
    rows = {}
    for row in range(dialog.table_widget.rowCount()):
        old_gid = dialog.table_widget.item(row, 0).text()
        container = dialog.table_widget.cellWidget(row, 1)
        line_edit = container.layout().itemAt(0).widget()
        delete_container = dialog.table_widget.cellWidget(row, 2)
        delete_box = delete_container.layout().itemAt(0).widget()
        rows[old_gid] = (row, line_edit, delete_box)
    return rows


def test_group_id_manager_rewrites_database_and_preserves_fields(
    tmp_path, qt_app
):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[
                    _shape("car", "a1", group_id=1),
                    _shape("person", "a2", group_id=2),
                    _shape("dog", "a3"),
                ],
                flags={"img": True},
                tags=["keep"],
                description="desc",
                split="train",
                extra={"k": 3},
                relations=[
                    {"subject_id": "a1", "object_id": "a3", "label": "holds"}
                ],
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[
                    _shape("car", "b1", group_id=1),
                    _shape("truck", "b2", group_id=3),
                ]
            ),
            editor="bob",
            modified_at=STAMP,
        )
        _save(
            repository,
            "c.png",
            ImageAnnotation(
                shapes=[_shape("bus", "c1", group_id=3)]
            ),
            editor="carol",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)

        host = _ToolHost(
            _paths(root, ["a.png", "b.png", "c.png"]),
            repository=repository,
            root=root,
            filename=_paths(root, ["a.png"])[0],
        )
        dialog = GroupIDModifyDialog(host)
        try:
            assert dialog.gid_info == [1, 2, 3]
            assert dialog.image_file_list == host.paths
            rows = _group_rows(dialog)
            assert set(rows) == {"1", "2", "3"}
            _row, line_edit, _delete = rows["1"]
            line_edit.setText("10")
            _row, _line_edit, delete = rows["3"]
            delete.setChecked(True)

            with mock.patch(
                "anylabeling.views.labeling.widgets.label_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Group ID Manager opened a file"),
            ) as opened:
                dialog.confirm_changes(1, 2)
                opened.assert_not_called()
            assert popup_cls.call_args.args[0] == (
                "Group IDs modified successfully!"
            )
        finally:
            _dispose(dialog)

        first = _load(repository, "a.png")
        assert [shape["shape_id"] for shape in first.shapes] == [
            "a1",
            "a2",
            "a3",
        ]
        assert [shape["group_id"] for shape in first.shapes] == [
            10,
            2,
            None,
        ]
        assert first.flags == {"img": True}
        assert first.tags == ["keep"]
        assert first.description == "desc"
        assert first.split == "train"
        assert first.extra == {"k": 3}
        assert first.editor == AUTHOR
        assert first.modified_at == STAMP
        assert first.relations == [
            {
                "subject_id": "a1",
                "object_id": "a3",
                "label": "holds",
                "score": None,
            }
        ]

        second = _load(repository, "b.png")
        assert [shape["shape_id"] for shape in second.shapes] == ["b1"]
        assert second.shapes[0]["group_id"] == 10
        assert second.editor == "bob"
        assert second.modified_at == STAMP

        third = _load(repository, "c.png")
        assert [shape["shape_id"] for shape in third.shapes] == ["c1"]
        assert third.shapes[0]["group_id"] == 3
        assert third.editor == "carol"
        assert third.modified_at == STAMP
        assert json_snapshot(root) == before
        assert sorted(path.name for path in root.glob("*.json")) == [
            "a.png.json"
        ]
    finally:
        database.close()


def test_group_id_manager_noop_does_not_rewrite(tmp_path, qt_app):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[_shape("car", "a1", group_id=1)]
            ),
            editor=AUTHOR,
            modified_at=STAMP,
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[_shape("car", "b1", group_id=1)]
            ),
            editor="bob",
            modified_at=STAMP,
        )
        _write_sidecar(root, "a.png")
        before = json_snapshot(root)
        updated_before = {
            name: database.query_one(
                "SELECT updated_at FROM image_file WHERE id = ?",
                (repository.find_image(name)["id"],),
            )["updated_at"]
            for name in ("a.png", "b.png")
        }
        host = _ToolHost(
            _paths(root, ["a.png", "b.png"]),
            repository=repository,
            root=root,
        )
        dialog = GroupIDModifyDialog(host)
        try:
            with mock.patch(
                "anylabeling.views.labeling.widgets.label_dialog.Popup"
            ) as popup_cls, mock.patch(
                "builtins.open",
                side_effect=AssertionError("Group ID Manager opened a file"),
            ) as opened:
                dialog.confirm_changes(1, 2)
                opened.assert_not_called()
            assert popup_cls.call_args.args[0] == (
                "Group IDs modified successfully!"
            )
        finally:
            _dispose(dialog)
        for name in ("a.png", "b.png"):
            annotation = _load(repository, name)
            assert [shape["group_id"] for shape in annotation.shapes] == [1]
            updated_after = database.query_one(
                "SELECT updated_at FROM image_file WHERE id = ?",
                (repository.find_image(name)["id"],),
            )["updated_at"]
            assert updated_after == updated_before[name]
        assert json_snapshot(root) == before
    finally:
        database.close()


def test_group_id_inventory_follows_current_file_list(tmp_path, qt_app):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png", "c.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[_shape("car", "a1", group_id=1)]
            ),
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[_shape("car", "b1", group_id=3)]
            ),
        )
        _save(
            repository,
            "c.png",
            ImageAnnotation(
                shapes=[_shape("car", "c1", group_id=9)]
            ),
        )
        # The file list is filtered to a.png/b.png; the inventory and range
        # follow the visible list just like the legacy dialog did.
        host = _ToolHost(
            _paths(root, ["a.png", "b.png"]),
            repository=repository,
            root=root,
        )
        dialog = GroupIDModifyDialog(host)
        try:
            assert dialog.image_file_list == _paths(
                root, ["a.png", "b.png"]
            )
            assert dialog.gid_info == [1, 3]
            assert (
                dialog.modify_group_id({}, [3], 1, 2)
                is True
            )
        finally:
            _dispose(dialog)
        assert [
            shape["group_id"] for shape in _load(repository, "a.png").shapes
        ] == [1]
        assert _load(repository, "b.png").shapes == []
        assert [
            shape["group_id"] for shape in _load(repository, "c.png").shapes
        ] == [9]
    finally:
        database.close()


# -- action entry points --------------------------------------------------
def test_tool_actions_prompt_without_dataset(qt_app):
    host = _ToolHost([], repository=None, root=None)
    workspaces = SpecialWorkspaces(host)
    with mock.patch(
        "anylabeling.views.labeling.special_workspaces.OverviewDialog"
    ) as overview_dialog, mock.patch(
        "anylabeling.views.labeling.special_workspaces.GroupIDModifyDialog"
    ) as gid_dialog, mock.patch(
        "anylabeling.views.labeling.special_workspaces.ShapeModifyDialog"
    ) as shape_dialog:
        workspaces.overview()
        workspaces.gid_manager()
        workspaces.shape_manager()
    overview_dialog.assert_not_called()
    gid_dialog.assert_not_called()
    shape_dialog.assert_not_called()
    assert host.errors == [
        ("Overview", "Open a dataset before opening images."),
        ("Group ID Manager", "Open a dataset before opening images."),
        ("Shape Manager", "Open a dataset before opening images."),
    ]


def test_tool_actions_open_close_and_reload(tmp_path, qt_app):
    database, repository, root = _make_repo(
        tmp_path, ["a.png", "b.png"], size=(64, 64)
    )
    try:
        _save(
            repository,
            "a.png",
            ImageAnnotation(
                shapes=[_shape("car", "a1", group_id=1)]
            ),
        )
        _save(
            repository,
            "b.png",
            ImageAnnotation(
                shapes=[_shape("car", "b1", group_id=2)]
            ),
        )
        host = _ToolHost(
            _paths(root, ["a.png", "b.png"]),
            repository=repository,
            root=root,
            filename=_paths(root, ["a.png"])[0],
        )
        host.label_manager_widget = mock.Mock()
        workspaces = SpecialWorkspaces(host)

        # Overview opens/closes through its modal exec.
        with mock.patch.object(
            OverviewDialog, "exec", return_value=0
        ):
            workspaces.overview()
        assert host.errors == []

        # Group ID Manager: reject -> no reload; accept -> reload current.
        with mock.patch.object(
            GroupIDModifyDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Rejected,
        ):
            workspaces.gid_manager()
        assert host.loaded_files == []
        with mock.patch.object(
            GroupIDModifyDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Accepted,
        ):
            workspaces.gid_manager()
        assert host.loaded_files == [host.paths[0]]

        # Shape Manager: reject -> no reload; accept -> reload + invalidate.
        with mock.patch.object(
            ShapeModifyDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Rejected,
        ):
            workspaces.shape_manager()
        assert host.loaded_files == [host.paths[0]]
        host.label_manager_widget.invalidate.reset_mock()
        with mock.patch.object(
            ShapeModifyDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Accepted,
        ):
            workspaces.shape_manager()
        assert host.loaded_files == [host.paths[0], host.paths[0]]
        host.label_manager_widget.invalidate.assert_called_once()

        # Shape Converter action route opens/closes without touching JSON.
        with mock.patch.object(
            ShapeConverterDialog, "exec", return_value=0
        ):
            shape_utils.open_shape_converter(host)
        assert host.errors == []
    finally:
        database.close()


def test_actions_require_current_image_for_overview(tmp_path, qt_app):
    database, repository, root = _make_repo(tmp_path, ["a.png"])
    try:
        _save(repository, "a.png", ImageAnnotation())
        host = _ToolHost(
            _paths(root, ["a.png"]),
            repository=repository,
            root=root,
            filename=None,
        )
        host.filename = None
        workspaces = SpecialWorkspaces(host)
        with mock.patch(
            "anylabeling.views.labeling.special_workspaces.OverviewDialog"
        ) as overview_dialog:
            workspaces.overview()
        overview_dialog.assert_not_called()
        assert host.errors == [
            ("Overview", "No dataset image is open.")
        ]
    finally:
        database.close()
