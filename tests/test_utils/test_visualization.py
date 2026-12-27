"""Visualization export tests (T29 Batch 4: database-only shapes).

The current image renders the canvas shapes (including unsaved edits); every
other image reads its shapes from the dataset database.  Legacy
``<image>.json`` sidecars are never read, missing/unregistered images render
without shapes, and the export still writes the user-selected PNG/MP4/ZIP
deliverables.
"""

import io
import json
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtGui import QColor, QImage

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils import visualization
from anylabeling.views.labeling.utils.visualization import (
    _qimage_to_bgr_array,
)
from anylabeling.views.labeling.widgets.canvas import Canvas

#: A conflicting legacy sidecar: if any export path read it, the injected
#: labels would show up in the recorded render shapes or the pixels.
_LEGACY_SIDECAR = {
    "version": "4.0.0",
    "flags": {},
    "checked": "failed",
    "shapes": [
        {
            "label": "legacy_sidecar",
            "shape_type": "rectangle",
            "points": [[0, 0], [12, 0], [12, 12], [0, 12]],
        }
    ],
    "imagePath": "a.png",
    "imageData": None,
    "imageHeight": 40,
    "imageWidth": 60,
}


def _db_rect(label, x1, y1, x2, y2, group_id=None):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
        "group_id": group_id,
    }


def _canvas_shape(label, x1, y1, x2, y2, shape_type="rectangle", group_id=None):
    shape = Shape(label=label, shape_type=shape_type, group_id=group_id)
    shape.points = [
        QtCore.QPointF(x1, y1),
        QtCore.QPointF(x2, y1),
        QtCore.QPointF(x2, y2),
        QtCore.QPointF(x1, y2),
    ]
    shape.close()
    return shape


def _canvas_polygon(label):
    shape = Shape(label=label, shape_type="polygon")
    shape.points = [
        QtCore.QPointF(5, 5),
        QtCore.QPointF(20, 5),
        QtCore.QPointF(20, 20),
    ]
    shape.close()
    return shape


def _options(image_range="all", shape_types=("rectangle", "polygon"), **extra):
    options = {
        "shape_types": set(shape_types),
        "show_labels": False,
        "show_scores": False,
        "show_groups": False,
        "show_texts": False,
        "show_masks": False,
        "skip_empty": False,
        "image_range": image_range,
    }
    options.update(extra)
    return options


class _Progress:
    def __init__(self):
        self.values = []
        self.closed = False

    def setValue(self, value):
        self.values.append(value)

    def wasCanceled(self):
        return False

    def close(self):
        self.closed = True


class _LegacyRepo:
    """Fake repository returning a legacy two-point rectangle."""

    def __init__(self):
        self.shape = {
            "label": "legacy_two_point",
            "shape_type": "rectangle",
            "points": [[10, 20], [30, 5]],
        }

    def find_image(self, rel_path):
        return {"id": 1, "rel_path": rel_path}

    def load_annotation(self, image_id):
        return ImageAnnotation(shapes=[self.shape])


@pytest.fixture()
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


@pytest.fixture()
def dataset(tmp_path):
    root = tmp_path / "dataset"
    images = root / "images"
    images.mkdir(parents=True)
    for name in ("a.png", "b.png", "c.png"):
        Image.new("RGB", (60, 40), "white").save(images / name)

    database = DatasetDatabase.create(
        str(root / "xanylabeling.db"), name="visualization-test"
    )
    repository = DatasetRepository(database)
    first_id = repository.add_image(
        "images/a.png", width=60, height=40, split="train"
    )
    second_id = repository.add_image(
        "images/b.png", width=60, height=40, split="train"
    )
    third_id = repository.add_image(
        "images/c.png", width=60, height=40, split="train"
    )
    repository.save_annotation(
        first_id,
        ImageAnnotation(shapes=[_db_rect("db_a", 5, 5, 25, 20)]),
    )
    repository.save_annotation(
        second_id,
        ImageAnnotation(
            shapes=[
                _db_rect("db_b", 20, 10, 50, 30, group_id=7),
                {
                    "label": "db_poly",
                    "shape_type": "polygon",
                    "points": [[2, 2], [18, 2], [18, 18]],
                },
            ]
        ),
    )
    repository.save_annotation(third_id, ImageAnnotation(shapes=[]))
    data = SimpleNamespace(
        root=root,
        images=images,
        database=database,
        repository=repository,
        first=str(images / "a.png"),
        second=str(images / "b.png"),
        third=str(images / "c.png"),
    )
    try:
        yield data
    finally:
        database.close()


@pytest.fixture()
def canvas(qt_app):
    widget = Canvas(parent=None)
    for attribute in (
        "show_labels",
        "show_scores",
        "show_groups",
        "show_texts",
        "show_masks",
    ):
        setattr(widget, attribute, False)
    yield widget
    widget.close()
    qt_app.processEvents()


@pytest.fixture()
def host(qt_app, canvas, dataset):
    widget = QtWidgets.QWidget()
    widget.canvas = canvas
    widget.filename = dataset.first
    widget.image_list = [dataset.first, dataset.second, dataset.third]
    widget.dataset_repository = dataset.repository
    widget.dataset_root = str(dataset.root)
    widget.image_dir = None
    widget.label_info = {}
    widget._config = {}
    widget.output_dir = None
    widget.tr = lambda text: text
    widget.may_continue = lambda: True
    try:
        yield widget
    finally:
        widget.close()


def _write_sidecar(image_path, payload):
    path = Path(image_path).with_suffix(".json")
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _record_render_shapes(canvas, monkeypatch):
    seen = []
    original = canvas.render_visualization

    def recording(pixmap, shapes, **kwargs):
        seen.append([shape.label for shape in shapes])
        return original(pixmap, shapes, **kwargs)

    monkeypatch.setattr(canvas, "render_visualization", recording)
    return seen


def _has_ink(image):
    return image.convert("L").getextrema() != (255, 255)


def test_qimage_to_bgr_array_drops_alpha_and_preserves_channels():
    image = QImage(3, 1, QImage.Format.Format_ARGB32)
    image.setPixelColor(0, 0, QColor(255, 0, 0, 64))
    image.setPixelColor(1, 0, QColor(0, 255, 0, 128))
    image.setPixelColor(2, 0, QColor(0, 0, 255, 255))

    array = _qimage_to_bgr_array(image)

    assert array.shape == (1, 3, 3)
    assert array[0, 0].tolist() == [0, 0, 255]
    assert array[0, 1].tolist() == [0, 255, 0]
    assert array[0, 2].tolist() == [255, 0, 0]


def test_load_shapes_for_image_reads_database_and_ignores_sidecar(
    host, dataset
):
    sidecar = _write_sidecar(dataset.second, _LEGACY_SIDECAR)
    before = sidecar.read_bytes()

    # The database is authoritative and no opener may be called at all.
    with mock.patch(
        "builtins.open", side_effect=AssertionError("sidecar was opened")
    ):
        shapes = visualization._load_shapes_for_image(
            host, dataset.second, _options()
        )

    assert [shape.label for shape in shapes] == ["db_b", "db_poly"]
    rectangle, polygon = shapes
    assert rectangle.shape_type == "rectangle"
    assert len(rectangle.points) == 4
    assert rectangle.line_color == QtGui.QColor(0, 255, 0)
    assert rectangle.selected is False
    assert rectangle.fill is False
    assert rectangle.visible is True
    # show_groups defaults to False, so the group is cleared for rendering.
    assert rectangle.group_id is None
    assert polygon.shape_type == "polygon"
    assert sidecar.read_bytes() == before

    filtered = visualization._load_shapes_for_image(
        host, dataset.second, _options(shape_types=("rectangle",))
    )
    assert [shape.label for shape in filtered] == ["db_b"]

    grouped = visualization._load_shapes_for_image(
        host, dataset.second, _options(show_groups=True)
    )
    assert grouped[0].group_id == 7


def test_load_shapes_for_image_uses_canvas_for_current_image(
    host, dataset, canvas
):
    canvas.shapes = [
        _canvas_shape("unsaved", 10, 10, 40, 30, group_id=5),
        _canvas_polygon("unsaved_poly"),
        _canvas_shape("hidden", 0, 0, 10, 10),
    ]
    canvas.visible[canvas.shapes[2]] = False
    sidecar = _write_sidecar(dataset.first, _LEGACY_SIDECAR)

    shapes = visualization._load_shapes_for_image(
        host, dataset.first, _options()
    )

    assert [shape.label for shape in shapes] == ["unsaved", "unsaved_poly"]
    assert shapes[0] is not canvas.shapes[0]
    assert shapes[0].group_id is None
    assert sidecar.read_text(encoding="utf-8")

    grouped = visualization._load_shapes_for_image(
        host, dataset.first, _options(show_groups=True)
    )
    assert grouped[0].group_id == 5

    rectangles_only = visualization._load_shapes_for_image(
        host, dataset.first, _options(shape_types=("rectangle",))
    )
    assert [shape.label for shape in rectangles_only] == ["unsaved"]


def test_load_shapes_for_image_expands_legacy_two_point_rectangle(
    host, dataset
):
    host.dataset_repository = _LegacyRepo()

    shapes = visualization._load_shapes_for_image(
        host, dataset.second, _options(shape_types=("rectangle",))
    )

    assert [shape.label for shape in shapes] == ["legacy_two_point"]
    assert [
        (point.x(), point.y()) for point in shapes[0].points
    ] == [(10, 20), (30, 20), (30, 5), (10, 5)]


def test_load_shapes_for_image_without_repository_or_registration_returns_empty(
    host, dataset, tmp_path
):
    sidecar = _write_sidecar(dataset.second, _LEGACY_SIDECAR)
    before = sidecar.read_bytes()
    unregistered = dataset.images / "unregistered.png"
    Image.new("RGB", (60, 40), "white").save(unregistered)
    unregistered_sidecar = _write_sidecar(
        str(unregistered), _LEGACY_SIDECAR
    )
    unregistered_before = unregistered_sidecar.read_bytes()
    outside = tmp_path / "outside.png"
    Image.new("RGB", (60, 40), "white").save(outside)
    outside_sidecar = _write_sidecar(str(outside), _LEGACY_SIDECAR)
    outside_before = outside_sidecar.read_bytes()

    original_repository = host.dataset_repository
    host.dataset_repository = None
    with mock.patch(
        "builtins.open", side_effect=AssertionError("sidecar was opened")
    ):
        assert (
            visualization._load_shapes_for_image(
                host, dataset.second, _options()
            )
            == []
        )

    host.dataset_repository = original_repository
    with mock.patch(
        "builtins.open", side_effect=AssertionError("sidecar was opened")
    ):
        assert (
            visualization._load_shapes_for_image(
                host, str(unregistered), _options()
            )
            == []
        )
        assert (
            visualization._load_shapes_for_image(
                host, str(outside), _options()
            )
            == []
        )

    assert sidecar.read_bytes() == before
    assert unregistered_sidecar.read_bytes() == unregistered_before
    assert outside_sidecar.read_bytes() == outside_before


def test_save_visualization_without_dataset_warns_and_stops(
    host, dataset, monkeypatch
):
    sidecar = _write_sidecar(dataset.first, _LEGACY_SIDECAR)
    before = sidecar.read_bytes()
    host.dataset_repository = None
    host.dataset_root = None
    messages = []
    monkeypatch.setattr(
        visualization, "_show_popup", lambda *args, **kwargs: messages.append(args[1])
    )

    def fail_dialog(*args, **kwargs):
        raise AssertionError("the options dialog must not open without a dataset")

    monkeypatch.setattr(visualization, "_show_visualization_dialog", fail_dialog)

    with mock.patch(
        "builtins.open", side_effect=AssertionError("sidecar was opened")
    ):
        visualization.save_visualization(host, "image")
        visualization.save_visualization(host, "video")

    assert messages == [
        "No dataset image is open.",
        "No dataset image is open.",
    ]
    assert sidecar.read_bytes() == before

    # The existing "no image loaded" warning still wins when no image is open.
    host.filename = None
    visualization.save_visualization(host, "image")
    assert messages[-1] == "Please load an image folder before proceeding!"

    with pytest.raises(ValueError):
        visualization.save_visualization(host, "gif")


def test_export_current_image_writes_png_with_unsaved_canvas_shapes(
    host, dataset, canvas, monkeypatch, tmp_path
):
    sidecar = _write_sidecar(dataset.first, _LEGACY_SIDECAR)
    before = sidecar.read_bytes()
    canvas.pixmap = QtGui.QPixmap(dataset.first)
    canvas.shapes = [_canvas_shape("unsaved", 10, 10, 40, 30)]
    seen = _record_render_shapes(canvas, monkeypatch)
    output = tmp_path / "current.png"
    messages = []
    monkeypatch.setattr(
        visualization, "_show_popup", lambda *args, **kwargs: messages.append(args[1])
    )
    monkeypatch.setattr(
        visualization, "choose_save_file", lambda *args, **kwargs: str(output)
    )
    monkeypatch.setattr(
        visualization, "_confirm_overwrite", lambda *args, **kwargs: True
    )

    visualization._save_visualization_image(
        host, _options(image_range="current")
    )

    assert seen == [["unsaved"]]
    assert output.is_file()
    image = Image.open(output).convert("RGB")
    assert (image.width, image.height) == (60, 40)
    assert _has_ink(image)
    assert messages and "Visualization image saved to" in messages[0]
    assert sidecar.read_bytes() == before


def test_export_image_zip_uses_canvas_and_database_shapes(
    host, dataset, canvas, monkeypatch, tmp_path
):
    sidecars = [
        _write_sidecar(dataset.first, _LEGACY_SIDECAR),
        _write_sidecar(dataset.second, _LEGACY_SIDECAR),
        _write_sidecar(dataset.third, _LEGACY_SIDECAR),
    ]
    before = {path: path.read_bytes() for path in sidecars}
    canvas.pixmap = QtGui.QPixmap(dataset.first)
    canvas.shapes = [_canvas_shape("unsaved", 10, 10, 40, 30)]
    seen = _record_render_shapes(canvas, monkeypatch)
    zip_path = tmp_path / "visualizations.zip"
    messages = []
    monkeypatch.setattr(
        visualization, "_show_popup", lambda *args, **kwargs: messages.append(args[1])
    )
    monkeypatch.setattr(
        visualization, "_create_progress_dialog", lambda *args, **kwargs: _Progress()
    )

    visualization._export_image_zip(
        host,
        str(zip_path),
        [dataset.first, dataset.second, dataset.third],
        _options(),
    )

    # The current image uses canvas shapes; other images use the database and
    # the empty third image renders without shapes (the legacy sidecar is
    # ignored even when it carries shapes).
    assert seen == [["unsaved"], ["db_b", "db_poly"], []]
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        assert names == [
            "a_visualization.png",
            "b_visualization.png",
            "c_visualization.png",
        ]
        for name, expected_ink in zip(names, (True, True, False)):
            image = Image.open(io.BytesIO(archive.read(name))).convert("RGB")
            assert image.size == (60, 40)
            assert _has_ink(image) is expected_ink
    assert messages and "Visualization images saved to" in messages[0]
    for path, digest in before.items():
        assert path.read_bytes() == digest
    assert sorted(dataset.root.rglob("*.json")) == sidecars


def test_export_video_uses_canvas_and_database_shapes(
    host, dataset, canvas, monkeypatch, tmp_path
):
    sidecars = [
        _write_sidecar(dataset.first, _LEGACY_SIDECAR),
        _write_sidecar(dataset.second, _LEGACY_SIDECAR),
        _write_sidecar(dataset.third, _LEGACY_SIDECAR),
    ]
    before = {path: path.read_bytes() for path in sidecars}
    canvas.pixmap = QtGui.QPixmap(dataset.first)
    canvas.shapes = [_canvas_shape("unsaved", 10, 10, 40, 30)]
    seen = _record_render_shapes(canvas, monkeypatch)
    output = tmp_path / "visualization.mp4"
    messages = []
    monkeypatch.setattr(
        visualization, "_show_popup", lambda *args, **kwargs: messages.append(args[1])
    )
    monkeypatch.setattr(
        visualization, "_create_progress_dialog", lambda *args, **kwargs: _Progress()
    )
    monkeypatch.setattr(
        visualization, "_confirm_overwrite", lambda *args, **kwargs: True
    )

    visualization._save_visualization_video(
        host,
        _options(
            image_range="all",
            save_path=str(output),
            fps=5,
        ),
    )

    # The empty dataset image is still a video frame (skip_empty is off); its
    # sidecar carries shapes but they are ignored.
    assert seen == [["unsaved"], ["db_b", "db_poly"], []]
    assert output.is_file() and output.stat().st_size > 0
    assert messages and "Visualization video saved to" in messages[0]
    for path, digest in before.items():
        assert path.read_bytes() == digest


def test_filter_non_empty_files_uses_canvas_and_database(
    host, dataset, canvas, monkeypatch
):
    # A shape-rich sidecar next to the empty third image must be ignored.
    _write_sidecar(dataset.third, _LEGACY_SIDECAR)
    canvas.shapes = [_canvas_shape("unsaved", 10, 10, 40, 30)]
    monkeypatch.setattr(
        visualization, "_create_progress_dialog", lambda *args, **kwargs: _Progress()
    )

    filtered = visualization._filter_non_empty_files(
        host,
        [dataset.first, dataset.second, dataset.third],
        _options(),
    )

    assert filtered == [dataset.first, dataset.second]
