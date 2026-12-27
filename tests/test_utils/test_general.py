import json
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PyQt6 import QtWidgets

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.utils import crop as crop_module
from anylabeling.views.labeling.classifier.utils import (
    export_image_to_category,
)
from anylabeling.views.labeling.utils.crop import (
    crop_and_save,
    process_single_image,
)
from anylabeling.views.labeling.utils.general import is_possible_rectangle
from anylabeling.views.labeling.utils.general import (
    resolve_export_directory,
)


class TestIsRectangle(unittest.TestCase):

    def test_normal_rectangle(self):
        points = [[0, 0], [1000, 0], [1000, 1], [0, 1]]
        self.assertEqual(is_possible_rectangle(points), True)

    def test_irregular_shape(self):
        points = [[0, 0], [2, 3], [4, 5], [6, 7]]
        self.assertEqual(is_possible_rectangle(points), False)

    def test_rectangle_with_square_shape(self):
        points = [[0, 0], [0, 1], [1, 1], [1, 0]]
        self.assertEqual(is_possible_rectangle(points), True)

    def test_rectangle_with_diagonal_points(self):
        points = [[1, 1], [1, 2], [2, 1], [2, 2]]
        self.assertEqual(is_possible_rectangle(points), True)

    def test_lese_than_four_points(self):
        points = [[0, 0], [1, 1], [1, 0]]
        self.assertEqual(is_possible_rectangle(points), False)

    def test_more_than_four_points(self):
        points = [[0, 0], [1, 1], [1, 0], [2, 0], [1, 2]]
        self.assertEqual(is_possible_rectangle(points), False)


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", "../outside", "nested/path", r"nested\path"],
)
def test_resolve_export_directory_rejects_unsafe_names(tmp_path, name):
    with pytest.raises(ValueError):
        resolve_export_directory(tmp_path / "output", name)


def test_resolve_export_directory_preserves_safe_name(tmp_path):
    output_dir = tmp_path / "output"

    path = resolve_export_directory(output_dir, "cat 猫")

    assert path == output_dir / "cat 猫"


def test_crop_export_rejects_label_path_traversal(tmp_path):
    image_file = tmp_path / "image.jpg"
    image = np.zeros((10, 10, 3), dtype=np.uint8)
    image_file.write_bytes(cv2.imencode(".jpg", image)[1].tobytes())

    with pytest.raises(ValueError):
        crop_and_save(
            str(image_file),
            "../outside",
            np.array([[0, 0], [9, 0], [9, 9], [0, 9]]),
            str(tmp_path / "output"),
            {},
            "rectangle",
            0,
            0,
        )

    assert not (tmp_path / "outside").exists()


def test_batch_crop_rejects_label_path_traversal(tmp_path):
    image_file = tmp_path / "image.jpg"
    image = np.zeros((10, 10, 3), dtype=np.uint8)
    image_file.write_bytes(cv2.imencode(".jpg", image)[1].tobytes())

    result = process_single_image(
        (
            str(image_file),
            [
                {
                    "label": "../outside",
                    "points": [[0, 0], [9, 0], [9, 9], [0, 9]],
                    "shape_type": "rectangle",
                }
            ],
            str(tmp_path / "output"),
            0,
            0,
            {"../outside": 1},
        )
    )

    assert not result
    assert not (tmp_path / "outside").exists()


def test_batch_crop_uses_in_memory_shapes_without_reading_sidecar(tmp_path):
    image_file = tmp_path / "image.jpg"
    image = np.zeros((12, 12, 3), dtype=np.uint8)
    image_file.write_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    sidecar = image_file.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "shapes": [
                    {
                        "label": "from-sidecar",
                        "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
                        "shape_type": "rectangle",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    before = sidecar.read_text(encoding="utf-8")

    result = process_single_image(
        (
            str(image_file),
            [
                {
                    "label": "cat",
                    "points": [[0, 0], [9, 0], [9, 9], [0, 9]],
                    "shape_type": "rectangle",
                }
            ],
            str(tmp_path / "output"),
            0,
            0,
            {"cat": 1},
        )
    )

    assert result
    assert (tmp_path / "output" / "cat" / "image_1-rectangle.jpg").is_file()
    assert not (tmp_path / "output" / "from-sidecar").exists()
    assert sidecar.read_text(encoding="utf-8") == before


def test_batch_crop_numbers_repeated_labels_in_order(tmp_path):
    image_file = tmp_path / "image.jpg"
    image = np.zeros((12, 12, 3), dtype=np.uint8)
    image_file.write_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    shapes = [
        {
            "label": "cat",
            "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
            "shape_type": "rectangle",
        },
        {
            "label": "cat",
            "points": [[5, 5], [10, 5], [10, 10], [5, 10]],
            "shape_type": "rectangle",
        },
    ]
    label_start_indices = {"cat": 1}

    result = process_single_image(
        (
            str(image_file),
            shapes,
            str(tmp_path / "output"),
            0,
            0,
            label_start_indices,
        )
    )

    assert result
    assert (tmp_path / "output" / "cat" / "image_1-rectangle.jpg").is_file()
    assert (tmp_path / "output" / "cat" / "image_2-rectangle.jpg").is_file()
    assert label_start_indices["cat"] == 3


def _write_crop_image(path, size=12):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.zeros((size, size, 3), dtype=np.uint8)
    image[:, :, 1] = 128
    path.write_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    return path


def _make_crop_dataset(tmp_path, shapes):
    root = tmp_path / "dataset"
    image_file = _write_crop_image(root / "images" / "photo.jpg")
    database = DatasetDatabase.create(
        root / "xanylabeling.db", name="crop-test"
    )
    repository = DatasetRepository(database)
    image_id = repository.add_image(
        "images/photo.jpg", width=12, height=12
    )
    repository.save_annotation(image_id, ImageAnnotation(shapes=shapes))
    return root, image_file, database, repository, image_id


@pytest.fixture
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


class FakePopup:
    calls = []

    def __init__(self, text, parent=None, msec=3000, icon=None):
        self.text = text
        self.calls.append(text)

    def show_popup(self, *args, **kwargs):
        return None


def test_save_crop_reads_shapes_from_database(
    tmp_path, qt_app, monkeypatch
):
    root, image_file, database, repository, image_id = _make_crop_dataset(
        tmp_path,
        [
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[0, 0], [9, 0], [9, 9], [0, 9]],
                "shape_id": "cat-1",
            },
            {
                "label": "dog",
                "shape_type": "polygon",
                "points": [[1, 1], [10, 1], [10, 10], [1, 10]],
                "shape_id": "dog-1",
            },
        ],
    )
    sidecar = image_file.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "shapes": [
                    {
                        "label": "from-sidecar",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    sidecar_before = sidecar.read_text(encoding="utf-8")
    FakePopup.calls = []
    monkeypatch.setattr(crop_module, "Popup", FakePopup)
    monkeypatch.setattr(
        crop_module.QDialog,
        "exec",
        lambda self: QtWidgets.QDialog.DialogCode.Accepted,
    )
    monkeypatch.setattr(crop_module.sys, "frozen", True, raising=False)
    host = QtWidgets.QWidget()
    try:
        host.filename = str(image_file)
        host.image_list = [str(image_file)]
        host.dataset_repository = repository
        host.dataset_root = str(root)
        host.output_dir = None
        host.tr = lambda text: text

        crop_module.save_crop(host)
        # Cropping does not modify the stored annotation.
        loaded = repository.load_annotation(image_id)

    finally:
        host.close()
        database.close()

    crops = root / "crops"
    assert (crops / "cat" / "photo_1-rectangle.jpg").is_file()
    assert (crops / "dog" / "photo_1-polygon.jpg").is_file()
    assert not (crops / "from-sidecar").exists()
    assert sidecar.read_text(encoding="utf-8") == sidecar_before
    assert any(
        "Cropped images successfully" in text for text in FakePopup.calls
    )
    assert [shape["label"] for shape in loaded.shapes] == ["cat", "dog"]


def test_save_crop_without_dataset_fails_without_reading_json(
    tmp_path, monkeypatch
):
    image_file = _write_crop_image(tmp_path / "image.jpg")
    sidecar = image_file.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "shapes": [
                    {
                        "label": "from-sidecar",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [9, 0], [9, 9], [0, 9]],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    before = sidecar.read_text(encoding="utf-8")
    FakePopup.calls = []
    monkeypatch.setattr(crop_module, "Popup", FakePopup)
    host = SimpleNamespace(
        filename=str(image_file),
        image_list=[str(image_file)],
        dataset_repository=None,
        dataset_root=None,
        output_dir=str(tmp_path),
        tr=lambda text: text,
    )

    crop_module.save_crop(host)

    assert any(
        "Open a dataset before saving cropped images." in text
        for text in FakePopup.calls
    )
    assert not (tmp_path / "crops" / "from-sidecar").exists()
    assert sidecar.read_text(encoding="utf-8") == before


def test_classification_export_rejects_category_path_traversal(tmp_path):
    image_file = tmp_path / "image.jpg"
    image_file.write_bytes(b"image")

    with pytest.raises(ValueError):
        export_image_to_category(
            str(image_file), "../outside", str(tmp_path / "output")
        )

    assert not (tmp_path / "outside").exists()
