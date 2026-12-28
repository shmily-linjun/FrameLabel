"""T10: non-YOLO upload handlers against real temporary datasets.

Every test drives the real upload handler with real ``UploadFolderDialog`` /
``UploadConfirmDialog`` widgets (only the modal ``exec`` calls and the native
file picker are replaced) and the real ``format_import`` service against a
temporary SQLite dataset.  The scope is always every active image of the
dataset, so these tests also pin:

* database writes only: source files stay byte-identical and no
  ``<image>.json`` sidecar appears;
* ``preserve_existing`` merges with the stored objects or replaces them;
* the summary counts (written/unmatched/no_annotation/failed) and the
  file-table/statistics/current-image refresh;
* cancellation leaves the database and the view untouched.
"""

import hashlib
import json
import os
import os.path as osp
from contextlib import contextmanager
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image, ImageDraw
from PyQt6 import QtWidgets

from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.utils import upload as upload_module
from anylabeling.views.labeling.utils.qt import new_icon_path

OK = QtWidgets.QMessageBox.StandardButton.Ok
CANCEL = QtWidgets.QMessageBox.StandardButton.Cancel
ACCEPTED = QtWidgets.QDialog.DialogCode.Accepted
REJECTED = QtWidgets.QDialog.DialogCode.Rejected


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
@pytest.fixture()
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


@pytest.fixture()
def make_dataset():
    """Create a temporary dataset with real images; close it afterwards."""

    databases = []

    def create(
        root,
        rel_images=("images/train/a.png",),
        *,
        name="t10-upload",
        size=(100, 80),
    ):
        root.mkdir(parents=True, exist_ok=True)
        database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
        databases.append(database)
        repository = DatasetRepository(database)
        image_ids = {}
        for rel_path in rel_images:
            image_path = root / rel_path
            image_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", size, (40, 40, 40)).save(image_path)
            image_ids[rel_path] = repository.add_image(
                rel_path,
                width=size[0],
                height=size[1],
                content_sha256=sha256_file(image_path),
            )
        return repository, image_ids

    yield create
    for database in databases:
        database.close()


@pytest.fixture()
def make_host(qt_app):
    hosts = []

    def create(
        root, repository, *, current=None, image_list=(), rows=None
    ):
        host = _UploadHost(
            root,
            repository,
            current=current,
            image_list=image_list,
            rows=rows,
        )
        hosts.append(host)
        return host

    yield create
    for host in hosts:
        host.close()
    qt_app.processEvents()


class _FakeFileTable:
    """Records the refresh hooks of ``_refresh_after_dataset_upload``."""

    def __init__(self, rows=None):
        self.rows = dict(rows or {})
        self.applied = []
        self.invalidated = 0

    def row_of(self, image_path):
        return self.rows.get(image_path)

    def apply_row_state(self, row, shape_count):
        self.applied.append((row, shape_count))

    def invalidate_label_manager(self):
        self.invalidated += 1


class _UploadHost(QtWidgets.QWidget):
    """Minimal ``LabelingWidget`` surface used by the upload handlers."""

    def __init__(
        self,
        root,
        repository,
        *,
        current=None,
        image_list=(),
        rows=None,
    ):
        super().__init__()
        self.dataset_root = str(root)
        self.dataset_repository = repository
        self.filename = str(current) if current else ""
        self.image_list = [str(path) for path in image_list]
        self.output_dir = None
        self.files = _FakeFileTable(rows)
        self.loaded = []
        self.statistics_refreshed = 0

    def load_file(self, filename):
        self.loaded.append(str(filename))
        return True

    def _refresh_statistics_if_visible(self):
        self.statistics_refreshed += 1

    def tr(self, text):
        return text


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows_for(root, *rel_paths):
    """Fake file-table row handles keyed by the target absolute paths."""

    return {
        osp.abspath(str(root / rel_path)): f"row:{rel_path}"
        for rel_path in rel_paths
    }


def source_snapshot(root):
    """Hashes of every non-database file below the dataset root."""

    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".db" not in path.name
    }


def json_files(root):
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*.json")
    )


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def load_annotation(repository, rel_path):
    row = repository.find_image(rel_path)
    assert row is not None, f"image not registered: {rel_path}"
    return repository.load_annotation(row["id"])


def labels(repository, rel_path):
    return [
        shape["label"]
        for shape in load_annotation(repository, rel_path).shapes
    ]


@contextmanager
def file_dialog_upload(picks, *, preserve=False, accept=True):
    """Drive a file-based upload: real confirm dialog, stubbed picker."""

    outcome = OK if accept else CANCEL

    def confirm_exec(dialog):
        checkbox = dialog.checkBox()
        if checkbox is not None:
            checkbox.setChecked(bool(preserve))
        return outcome

    with (
        mock.patch.object(
            upload_module, "choose_open_file", side_effect=list(picks)
        ),
        mock.patch.object(QtWidgets.QMessageBox, "exec", new=confirm_exec),
        mock.patch.object(upload_module, "Popup") as popup,
    ):
        yield popup


@contextmanager
def _drive_folder_upload(
    folder,
    *,
    picks=(),
    preserve=False,
    selected=None,
    thresholds=None,
    accept=True,
):
    """Drive a folder-based upload: real dialogs, stubbed modal loops."""

    real_folder_cls = upload_module.UploadFolderDialog
    real_section_cls = upload_module.UploadCategorySection
    sections = []

    def section_factory(class_names):
        section = real_section_cls(class_names)
        sections.append(section)
        return section

    def folder_factory(parent, **kwargs):
        dialog = real_folder_cls(parent, **kwargs)
        dialog.path_edit.setText(str(folder))
        if dialog.preserve_checkbox is not None:
            dialog.preserve_checkbox.setChecked(bool(preserve))
        if sections and (selected is not None or thresholds):
            section = sections[-1]
            for name, (checkbox, spin) in section._rows.items():
                checked = selected is None or name in selected
                checkbox.setChecked(checked)
                if checked and thresholds and name in thresholds:
                    spin.setValue(float(thresholds[name]))
        return dialog

    with (
        mock.patch.object(
            upload_module, "choose_open_file", side_effect=list(picks)
        ),
        mock.patch.object(
            upload_module,
            "UploadCategorySection",
            side_effect=section_factory,
        ),
        mock.patch.object(
            upload_module, "UploadFolderDialog", side_effect=folder_factory
        ),
        mock.patch.object(
            QtWidgets.QDialog,
            "exec",
            return_value=ACCEPTED if accept else REJECTED,
        ),
        mock.patch.object(
            QtWidgets.QMessageBox, "exec", return_value=OK
        ),
        mock.patch.object(upload_module, "Popup") as popup,
    ):
        yield popup


def summary_lines(popup):
    popup.assert_called_once()
    return popup.call_args.args[0].splitlines()


def assert_summary(popup, *, written, objects, unmatched, no_annotation, failed):
    lines = summary_lines(popup)
    assert lines[:4] == [
        f"Uploaded: {written} images, {objects} objects.",
        f"Skipped (not in the dataset): {unmatched} images.",
        f"Skipped (no matching annotation): {no_annotation} images.",
        f"Failed: {failed} images.",
    ]
    expected_icon = new_icon_path(
        "copy-green" if written else "error", "svg"
    )
    assert popup.call_args.kwargs["icon"] == expected_icon
    return lines


def voc_xml(image_name, objects, width=100, height=80):
    """Build a VOC XML with both bndbox and polygon for every object."""

    lines = [
        "<annotation>",
        f"  <filename>{image_name}</filename>",
        "  <size>",
        f"    <width>{width}</width>",
        f"    <height>{height}</height>",
        "    <depth>3</depth>",
        "  </size>",
    ]
    for label, (xmin, ymin, xmax, ymax) in objects:
        lines += [
            "  <object>",
            f"    <name>{label}</name>",
            "    <difficult>0</difficult>",
            "    <bndbox>",
            f"      <xmin>{xmin}</xmin>",
            f"      <ymin>{ymin}</ymin>",
            f"      <xmax>{xmax}</xmax>",
            f"      <ymax>{ymax}</ymax>",
            "    </bndbox>",
            "    <polygon>",
            f"      <x1>{xmin}</x1>",
            f"      <y1>{ymin}</y1>",
            f"      <x2>{xmax}</x2>",
            f"      <y2>{ymin}</y2>",
            f"      <x3>{xmax}</x3>",
            f"      <y3>{ymax}</y3>",
            f"      <x4>{xmin}</x4>",
            f"      <y4>{ymax}</y4>",
            "    </polygon>",
            "  </object>",
        ]
    lines.append("</annotation>")
    return "\n".join(lines) + "\n"


def write_coco(path, image_specs, categories=("person", "car")):
    """Write a COCO detection file from ``{rel_path: [(label, bbox), ...]}``."""

    category_ids = {
        name: index + 1 for index, name in enumerate(categories)
    }
    images = []
    annotations = []
    annotation_id = 1
    for image_id, (rel_path, objects) in enumerate(
        image_specs.items(), 1
    ):
        images.append(
            {
                "id": image_id,
                "width": 100,
                "height": 80,
                "file_name": rel_path,
            }
        )
        for label, bbox in objects:
            annotations.append(
                {
                    "id": annotation_id,
                    "image_id": image_id,
                    "category_id": category_ids[label],
                    "bbox": list(bbox),
                    "segmentation": [],
                    "ignore": 0,
                }
            )
            annotation_id += 1
    return write_json(
        path,
        {
            "images": images,
            "annotations": annotations,
            "categories": [
                {"id": category_id, "name": name}
                for name, category_id in category_ids.items()
            ],
        },
    )


# ---------------------------------------------------------------------------
# COCO
# ---------------------------------------------------------------------------
def test_coco_detect_upload_writes_database_and_summary(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        (
            "images/train/a.png",
            "images/train/b.png",
            "images/train/c.png",
        ),
        name="coco-detect",
    )
    coco = write_coco(
        root / "inputs" / "coco.json",
        {
            "images/train/a.png": [
                ("person", (10, 10, 20, 20)),
                ("car", (30, 30, 20, 20)),
            ],
            "images/train/b.png": [("person", (5, 5, 10, 10))],
            "images/train/x.png": [("person", (1, 1, 5, 5))],
        },
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(
            root,
            "images/train/a.png",
            "images/train/b.png",
            "images/train/c.png",
        ),
    )

    with file_dialog_upload([str(coco)]) as popup:
        upload_module.upload_coco_annotation(host, "rectangle")

    assert labels(repository, "images/train/a.png") == ["person", "car"]
    assert labels(repository, "images/train/b.png") == ["person"]
    assert labels(repository, "images/train/c.png") == []
    assert [
        shape["shape_type"]
        for shape in load_annotation(
            repository, "images/train/a.png"
        ).shapes
    ] == ["rectangle", "rectangle"]
    lines = assert_summary(
        popup,
        written=2,
        objects=3,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert len(lines) == 4
    assert host.files.applied == [
        ("row:images/train/a.png", 2),
        ("row:images/train/b.png", 1),
    ]
    assert host.files.invalidated == 1
    assert host.statistics_refreshed == 1
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == ["inputs/coco.json"]


def test_coco_polygon_upload_writes_polygon_shapes(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root, ("images/train/a.png",), name="coco-polygon"
    )
    coco = write_json(
        root / "coco.json",
        {
            "images": [
                {
                    "id": 1,
                    "width": 100,
                    "height": 80,
                    "file_name": "images/train/a.png",
                }
            ],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [10, 10, 30, 30],
                    "segmentation": [[10, 10, 40, 10, 40, 40, 10, 40]],
                    "ignore": 0,
                }
            ],
            "categories": [{"id": 1, "name": "person"}],
        },
    )
    before = source_snapshot(root)
    host = make_host(
        root,
        repository,
        current=str(root / "images/train/a.png"),
        rows=rows_for(root, "images/train/a.png"),
    )

    with file_dialog_upload([str(coco)]) as popup:
        upload_module.upload_coco_annotation(host, "polygon")

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [shape["shape_type"] for shape in shapes] == ["polygon"]
    assert [shape["label"] for shape in shapes] == ["person"]
    assert len(shapes[0]["points"]) == 4
    assert_summary(
        popup,
        written=1,
        objects=1,
        unmatched=0,
        no_annotation=0,
        failed=0,
    )
    assert source_snapshot(root) == before
    assert json_files(root) == ["coco.json"]


def test_coco_pose_upload_writes_bbox_and_keypoints(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root, ("images/train/a.png",), name="coco-pose"
    )
    coco = write_json(
        root / "coco.json",
        {
            "images": [
                {
                    "id": 1,
                    "width": 100,
                    "height": 80,
                    "file_name": "images/train/a.png",
                }
            ],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [10, 10, 20, 20],
                    "keypoints": [10, 10, 2, 20, 20, 2],
                    "ignore": 0,
                }
            ],
            "categories": [
                {
                    "id": 1,
                    "name": "person",
                    "keypoints": ["nose", "left_eye"],
                }
            ],
        },
    )
    host = make_host(
        root,
        repository,
        current=str(root / "images/train/a.png"),
        rows=rows_for(root, "images/train/a.png"),
    )

    with file_dialog_upload([str(coco)]) as popup:
        upload_module.upload_coco_annotation(host, "pose")

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [(shape["label"], shape["shape_type"]) for shape in shapes] == [
        ("person", "rectangle"),
        ("nose", "point"),
        ("left_eye", "point"),
    ]
    assert_summary(
        popup,
        written=1,
        objects=3,
        unmatched=0,
        no_annotation=0,
        failed=0,
    )


def test_coco_preserve_existing_merges_and_replaces(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root, ("images/train/a.png",), name="coco-preserve"
    )
    coco = write_coco(
        root / "coco.json",
        {"images/train/a.png": [("person", (10, 10, 20, 20))]},
    )
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png"),
    )

    # Default: replace.  The real confirm dialog checkbox stays unchecked.
    with file_dialog_upload([str(coco)], preserve=False) as popup:
        upload_module.upload_coco_annotation(host, "rectangle")
    assert labels(repository, "images/train/a.png") == ["person"]
    assert "Uploaded: 1 images, 1 objects." in popup.call_args.args[0]

    # Checked: merge; the written count is the merged total on the image.
    with file_dialog_upload([str(coco)], preserve=True) as popup:
        upload_module.upload_coco_annotation(host, "rectangle")
    assert labels(repository, "images/train/a.png") == [
        "person",
        "person",
    ]
    assert "Uploaded: 1 images, 2 objects." in popup.call_args.args[0]

    # Unchecked again: replace back to one object.
    with file_dialog_upload([str(coco)], preserve=False) as popup:
        upload_module.upload_coco_annotation(host, "rectangle")
    assert labels(repository, "images/train/a.png") == ["person"]
    assert "Uploaded: 1 images, 1 objects." in popup.call_args.args[0]
    assert host.files.applied == [
        ("row:images/train/a.png", 1),
        ("row:images/train/a.png", 2),
        ("row:images/train/a.png", 1),
    ]
    assert host.files.invalidated == 3
    assert host.loaded == [current, current, current]


# ---------------------------------------------------------------------------
# VOC
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "expected_type"),
    [("rectangle", "rectangle"), ("polygon", "polygon")],
)
def test_voc_upload_imports_xml_and_reports_all_outcomes(
    tmp_path, make_dataset, make_host, mode, expected_type
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        (
            "images/train/a.png",
            "images/train/b.png",
            "images/train/c.png",
        ),
        name=f"voc-{mode}",
    )
    label_dir = root / "Annotations"
    write_text(
        label_dir / "a.xml",
        voc_xml(
            "a.png",
            [("person", (10, 10, 40, 40)), ("car", (50, 50, 80, 70))],
        ),
    )
    write_text(label_dir / "b.xml", "<annotation><broken>")
    write_text(
        label_dir / "ghost.xml",
        voc_xml("ghost.png", [("person", (1, 1, 5, 5))]),
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(
            root,
            "images/train/a.png",
            "images/train/b.png",
            "images/train/c.png",
        ),
    )

    with _drive_folder_upload(label_dir) as popup:
        upload_module.upload_voc_annotation(host, mode)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [(shape["label"], shape["shape_type"]) for shape in shapes] == [
        ("person", expected_type),
        ("car", expected_type),
    ]
    assert labels(repository, "images/train/b.png") == []
    assert labels(repository, "images/train/c.png") == []
    lines = assert_summary(
        popup,
        written=1,
        objects=2,
        unmatched=1,
        no_annotation=1,
        failed=1,
    )
    assert lines[4:6] == ["", "First errors:"]
    failed_key = osp.abspath(str(root / "images/train/b.png"))
    assert lines[6].startswith(f"{failed_key}: b.xml:")
    assert host.files.applied == [("row:images/train/a.png", 2)]
    assert host.files.invalidated == 1
    assert host.statistics_refreshed == 1
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == []


def test_voc_upload_preserve_existing_merges_and_replaces(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root, ("images/train/a.png",), name="voc-preserve"
    )
    label_dir = root / "Annotations"
    write_text(
        label_dir / "a.xml",
        voc_xml(
            "a.png",
            [("person", (10, 10, 30, 30)), ("car", (40, 40, 60, 60))],
        ),
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png"),
    )

    # Replace (folder dialog checkbox unchecked).
    with _drive_folder_upload(label_dir, preserve=False) as popup:
        upload_module.upload_voc_annotation(host, "rectangle")
    assert labels(repository, "images/train/a.png") == ["person", "car"]
    assert "Uploaded: 1 images, 2 objects." in popup.call_args.args[0]

    # Checked: merge; the count is the merged total on the image.
    with _drive_folder_upload(label_dir, preserve=True) as popup:
        upload_module.upload_voc_annotation(host, "rectangle")
    assert labels(repository, "images/train/a.png") == [
        "person",
        "car",
        "person",
        "car",
    ]
    assert "Uploaded: 1 images, 4 objects." in popup.call_args.args[0]

    # Unchecked again: replace.
    with _drive_folder_upload(label_dir, preserve=False) as popup:
        upload_module.upload_voc_annotation(host, "rectangle")
    assert labels(repository, "images/train/a.png") == ["person", "car"]
    assert "Uploaded: 1 images, 2 objects." in popup.call_args.args[0]
    assert host.files.applied == [
        ("row:images/train/a.png", 2),
        ("row:images/train/a.png", 4),
        ("row:images/train/a.png", 2),
    ]
    assert host.files.invalidated == 3
    assert host.loaded == [current, current, current]
    assert source_snapshot(root) == before
    assert json_files(root) == []


# ---------------------------------------------------------------------------
# DOTA
# ---------------------------------------------------------------------------
def test_dota_upload_writes_rotation_shapes(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name="dota",
    )
    label_dir = root / "labels"
    write_text(
        label_dir / "a.txt",
        "10 10 40 10 40 40 10 40 plane 0\n",
    )
    write_text(
        label_dir / "ghost.txt",
        "1 1 5 1 5 5 1 5 ship 0\n",
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with _drive_folder_upload(label_dir) as popup:
        upload_module.upload_dota_annotation(host)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [(shape["label"], shape["shape_type"]) for shape in shapes] == [
        ("plane", "rotation")
    ]
    assert len(shapes[0]["points"]) == 4
    assert labels(repository, "images/train/b.png") == []
    assert_summary(
        popup,
        written=1,
        objects=1,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert host.files.applied == [("row:images/train/a.png", 1)]
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == []


# ---------------------------------------------------------------------------
# MOT
# ---------------------------------------------------------------------------
def test_mot_upload_imports_tracks_and_reports_unmatched(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    rel_images = (
        "images/train/frame_1.jpg",
        "images/train/frame_2.jpg",
        "images/train/frame_3.jpg",
    )
    repository, _ = make_dataset(root, rel_images, name="mot")
    classes_file = write_text(root / "classes.txt", "person\ncar\n")
    gt_file = write_text(
        root / "gt.txt",
        "\n".join(
            [
                "1,1,10,10,20,20,1,0,1",
                "1,2,30,30,10,10,1,1,1",
                "2,1,12,12,20,20,1,0,1",
                "99,1,5,5,10,10,1,0,1",
            ]
        )
        + "\n",
    )
    before = source_snapshot(root)
    current = str(root / "images/train/frame_1.jpg")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, *rel_images),
    )

    with file_dialog_upload([str(classes_file), str(gt_file)]) as popup:
        upload_module.upload_mot_annotation(host, 128)

    first = load_annotation(repository, "images/train/frame_1.jpg").shapes
    assert [(shape["label"], shape["group_id"]) for shape in first] == [
        ("person", 1),
        ("car", 2),
    ]
    second = load_annotation(repository, "images/train/frame_2.jpg").shapes
    assert [(shape["label"], shape["group_id"]) for shape in second] == [
        ("person", 1)
    ]
    assert labels(repository, "images/train/frame_3.jpg") == []
    lines = assert_summary(
        popup,
        written=2,
        objects=3,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert len(lines) == 4
    assert host.files.applied == [
        ("row:images/train/frame_1.jpg", 2),
        ("row:images/train/frame_2.jpg", 1),
    ]
    assert host.files.invalidated == 1
    assert host.statistics_refreshed == 1
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == []


# ---------------------------------------------------------------------------
# Mask
# ---------------------------------------------------------------------------
def test_mask_upload_imports_grayscale_mask_polygons(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name="mask",
    )
    label_dir = root / "masks"
    label_dir.mkdir(parents=True)
    mask = Image.new("L", (100, 80), 0)
    draw = ImageDraw.Draw(mask)
    draw.rectangle([20, 20, 60, 60], fill=1)
    draw.rectangle([30, 30, 40, 40], fill=0)  # enclosed hole (T27)
    mask.save(label_dir / "a.png")
    ghost_mask = Image.new("L", (100, 80), 0)
    ImageDraw.Draw(ghost_mask).rectangle([5, 5, 15, 15], fill=1)
    ghost_mask.save(label_dir / "ghost.png")
    color_map = write_json(
        root / "color_map.json",
        {"type": "grayscale", "colors": {"person": 1}},
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with _drive_folder_upload(
        label_dir, picks=[str(color_map)]
    ) as popup:
        upload_module.upload_mask_annotation(host, 128)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [shape["label"] for shape in shapes] == ["person"]
    assert shapes[0]["shape_type"] == "polygon"
    assert len(shapes[0]["points"]) >= 3
    assert len(shapes[0]["holes"]) == 1
    hole_xs = [point[0] for point in shapes[0]["holes"][0]]
    hole_ys = [point[1] for point in shapes[0]["holes"][0]]
    assert (min(hole_xs), max(hole_xs)) == (30, 40)
    assert (min(hole_ys), max(hole_ys)) == (30, 40)
    assert labels(repository, "images/train/b.png") == []
    assert_summary(
        popup,
        written=1,
        objects=1,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert host.files.applied == [("row:images/train/a.png", 1)]
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == ["color_map.json"]


# ---------------------------------------------------------------------------
# MMGD
# ---------------------------------------------------------------------------
def test_mmgd_upload_applies_category_and_threshold_selection(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name="mmgd",
    )
    classes_file = write_text(root / "classes.txt", "person\ncar\n")
    label_dir = root / "mmgd_labels"
    # Labels index into the classes file; person 0.9/0.3, car 0.95/0.95.
    mmgd_data = {
        "labels": [0, 0, 1, 1],
        "scores": [0.9, 0.3, 0.95, 0.95],
        "bboxes": [
            [10, 10, 20, 20],
            [30, 30, 20, 20],
            [5, 5, 10, 10],
            [50, 50, 10, 10],
        ],
    }
    write_json(label_dir / "a.json", mmgd_data)
    write_json(label_dir / "ghost.json", mmgd_data)
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with _drive_folder_upload(
        label_dir,
        picks=[str(classes_file)],
        selected={"person"},
        thresholds={"person": 0.5},
    ) as popup:
        upload_module.upload_mmgd_annotation(host, 128)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    # car is not selected; person 0.3 is below the 0.5 threshold.
    assert [(shape["label"], shape["score"]) for shape in shapes] == [
        ("person", 0.9)
    ]
    assert labels(repository, "images/train/b.png") == []
    assert_summary(
        popup,
        written=1,
        objects=1,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert host.files.applied == [("row:images/train/a.png", 1)]
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == [
        "mmgd_labels/a.json",
        "mmgd_labels/ghost.json",
    ]


# ---------------------------------------------------------------------------
# ODVG
# ---------------------------------------------------------------------------
def test_odvg_upload_imports_detection_instances(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name="odvg",
    )
    input_file = root / "od.jsonl"
    records = [
        {
            "filename": "images/train/a.png",
            "height": 80,
            "width": 100,
            "detection": {
                "instances": [
                    {"bbox": [10, 10, 30, 30], "category": "person"},
                    {"bbox": [40, 40, 15, 15], "category": "car"},
                ]
            },
        },
        {
            "filename": "images/train/ghost.png",
            "height": 80,
            "width": 100,
            "detection": {
                "instances": [
                    {"bbox": [1, 1, 5, 5], "category": "person"}
                ]
            },
        },
    ]
    write_text(
        input_file,
        "\n".join(json.dumps(record) for record in records) + "\n",
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with file_dialog_upload([str(input_file)]) as popup:
        upload_module.upload_odvg_annotation(host)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [(shape["label"], shape["shape_type"]) for shape in shapes] == [
        ("person", "rectangle"),
        ("car", "rectangle"),
    ]
    assert labels(repository, "images/train/b.png") == []
    lines = assert_summary(
        popup,
        written=1,
        objects=2,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert len(lines) == 4
    assert host.files.applied == [("row:images/train/a.png", 2)]
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == []


# ---------------------------------------------------------------------------
# PPOCR
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "file_name"),
    [
        ("rec", "Label.txt"),
        ("kie", "ppocr_kie.json"),
    ],
)
def test_ppocr_upload_imports_label_txt_lines(
    tmp_path, make_dataset, make_host, mode, file_name
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name=f"ppocr-{mode}",
    )
    annotations = [
        {
            "transcription": "hello",
            "label": "word",
            "points": [[10, 10], [50, 10], [50, 30], [10, 30]],
            "difficult": False,
            "id": 7,
            "linking": [[1, 2]] if mode == "kie" else [],
        }
    ]
    input_file = write_text(
        root / file_name,
        "images/train/a.png\t"
        + json.dumps(annotations, ensure_ascii=False)
        + "\n"
        + "images/train/ghost.png\t"
        + json.dumps(annotations, ensure_ascii=False)
        + "\n",
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with file_dialog_upload([str(input_file)]) as popup:
        upload_module.upload_ppocr_annotation(host, mode)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert len(shapes) == 1
    shape = shapes[0]
    assert shape["label"] == "word"
    assert shape["description"] == "hello"
    assert shape["shape_type"] == "rectangle"
    assert shape["group_id"] == 7
    assert shape["kie_linking"] == ([[1, 2]] if mode == "kie" else [])
    assert labels(repository, "images/train/b.png") == []
    lines = assert_summary(
        popup,
        written=1,
        objects=1,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert len(lines) == 4
    assert host.files.applied == [("row:images/train/a.png", 1)]
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    expected_json = [file_name] if file_name.endswith(".json") else []
    assert json_files(root) == expected_json


# ---------------------------------------------------------------------------
# VLM-R1
# ---------------------------------------------------------------------------
def test_vlm_r1_upload_imports_boxes(tmp_path, make_dataset, make_host):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name="vlm-r1",
    )
    answer = (
        "<answer>["
        '{"label": "person", "bbox_2d": [10, 10, 40, 40]}, '
        '{"label": "car", "bbox_2d": [50, 20, 80, 60]}'
        "]</answer>"
    )
    rows = [
        {
            "image": "images/train/a.png",
            "conversations": [
                {"from": "human", "value": "detect objects"},
                {"from": "gpt", "value": answer},
            ],
        },
        {
            "image": "images/train/ghost.png",
            "conversations": [
                {"from": "human", "value": "detect objects"},
                {"from": "gpt", "value": answer},
            ],
        },
    ]
    input_file = write_text(
        root / "vlm.jsonl",
        "\n".join(json.dumps(row) for row in rows) + "\n",
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    host = make_host(
        root,
        repository,
        current=current,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with file_dialog_upload([str(input_file)]) as popup:
        upload_module.upload_vlm_r1_ovd_annotation(host)

    shapes = load_annotation(repository, "images/train/a.png").shapes
    assert [(shape["label"], shape["shape_type"]) for shape in shapes] == [
        ("person", "rectangle"),
        ("car", "rectangle"),
    ]
    assert shapes[0]["points"] == [
        [10.0, 10.0],
        [40.0, 10.0],
        [40.0, 40.0],
        [10.0, 40.0],
    ]
    assert labels(repository, "images/train/b.png") == []
    lines = assert_summary(
        popup,
        written=1,
        objects=2,
        unmatched=1,
        no_annotation=1,
        failed=0,
    )
    assert len(lines) == 4
    assert host.files.applied == [("row:images/train/a.png", 2)]
    assert host.loaded == [current]
    assert source_snapshot(root) == before
    assert json_files(root) == []


# ---------------------------------------------------------------------------
# Scope, refresh, cancellation
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current_rel", "image_list_rels", "expect_refresh_current"),
    [
        (None, (), False),
        (
            "images/train/a.png",
            ("images/train/a.png",),
            True,
        ),
    ],
)
def test_upload_targets_every_active_image_not_only_the_current_one(
    tmp_path,
    make_dataset,
    make_host,
    current_rel,
    image_list_rels,
    expect_refresh_current,
):
    """The scope is the dataset's active images, not the current image/list."""

    root = tmp_path / "dataset"
    rel_images = (
        "images/train/a.png",
        "images/train/b.png",
        "images/train/deleted.png",
    )
    repository, images = make_dataset(root, rel_images, name="scope")
    assert repository.delete_image(images["images/train/deleted.png"]) is True
    coco = write_coco(
        root / "coco.json",
        {
            "images/train/a.png": [("person", (10, 10, 20, 20))],
            "images/train/b.png": [("car", (30, 30, 20, 20))],
            "images/train/deleted.png": [("person", (1, 1, 5, 5))],
        },
    )
    before = source_snapshot(root)
    current = str(root / current_rel) if current_rel else None
    image_list = [str(root / rel) for rel in image_list_rels]
    host = make_host(
        root,
        repository,
        current=current,
        image_list=image_list,
        rows=rows_for(root, "images/train/a.png", "images/train/b.png"),
    )

    with file_dialog_upload([str(coco)]) as popup:
        upload_module.upload_coco_annotation(host, "rectangle")

    assert labels(repository, "images/train/a.png") == ["person"]
    assert labels(repository, "images/train/b.png") == ["car"]
    # The soft-deleted image is not an active target: its COCO entry is
    # reported as unmatched instead of being imported.
    assert repository.find_image("images/train/deleted.png") is None
    assert_summary(
        popup,
        written=2,
        objects=2,
        unmatched=1,
        no_annotation=0,
        failed=0,
    )
    assert host.files.applied == [
        ("row:images/train/a.png", 1),
        ("row:images/train/b.png", 1),
    ]
    assert host.files.invalidated == 1
    assert host.statistics_refreshed == 1
    assert host.loaded == ([current] if expect_refresh_current else [])
    assert source_snapshot(root) == before
    assert json_files(root) == ["coco.json"]


def test_cancelled_uploads_leave_database_and_view_untouched(
    tmp_path, make_dataset, make_host
):
    root = tmp_path / "dataset"
    repository, _ = make_dataset(
        root,
        ("images/train/a.png", "images/train/b.png"),
        name="cancel",
    )
    coco = write_coco(
        root / "coco.json",
        {"images/train/a.png": [("person", (10, 10, 20, 20))]},
    )
    label_dir = root / "Annotations"
    write_text(
        label_dir / "a.xml",
        voc_xml("a.png", [("person", (10, 10, 20, 20))]),
    )
    before = source_snapshot(root)
    current = str(root / "images/train/a.png")
    rows = rows_for(root, "images/train/a.png", "images/train/b.png")
    host = make_host(root, repository, current=current, rows=rows)

    # File upload cancelled in the confirmation dialog.
    with file_dialog_upload([str(coco)], accept=False) as popup:
        upload_module.upload_coco_annotation(host, "rectangle")
    popup.assert_not_called()
    assert labels(repository, "images/train/a.png") == []

    # Folder upload cancelled in the folder dialog.
    with _drive_folder_upload(label_dir, accept=False) as popup:
        upload_module.upload_voc_annotation(host, "rectangle")
    popup.assert_not_called()
    assert labels(repository, "images/train/a.png") == []

    assert labels(repository, "images/train/b.png") == []
    assert host.files.applied == []
    assert host.files.invalidated == 0
    assert host.statistics_refreshed == 0
    assert host.loaded == []
    assert source_snapshot(root) == before
    assert json_files(root) == ["coco.json"]
