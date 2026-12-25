"""Boundary conversions between Qt views and the Qt-free backend."""

from __future__ import annotations

from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtCore import QPointF

from anylabeling.core.shapes import Shape as CoreShape
from anylabeling.core.geometry import Point
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.views.labeling.model_manager import ModelManager
from anylabeling.views.labeling.shape import Shape as ViewShape


def _core_shape():
    shape = CoreShape(
        label="cat",
        shape_type="polygon",
        description="desc",
        group_id=3,
    )
    for point in ((1, 1), (9, 1), (9, 8)):
        shape.add_point(Point(*point))
    shape.cache_label = "cached"
    shape.cache_description = "cached description"
    shape.selected = True
    return shape


def test_core_shape_conversion_preserves_transient_fields():
    source = _core_shape()
    converted = ModelManager._shape_for_view(source)

    assert isinstance(converted, ViewShape)
    assert converted.label == "cat"
    assert converted.description == "desc"
    assert converted.group_id == 3
    assert converted.cache_label == "cached"
    assert converted.cache_description == "cached description"
    assert converted.selected is True
    # A not-yet-closed polygon stays unclosed instead of being force-closed.
    assert converted._closed is False
    assert converted.to_dict()["label"] == "cat"


def test_view_shape_is_converted_before_entering_the_backend():
    view_shape = ViewShape(
        label="bolt", shape_type="rectangle", score=0.8
    )
    view_shape.points = [
        QPointF(1, 2),
        QPointF(5, 2),
        QPointF(5, 6),
        QPointF(1, 6),
    ]
    view_shape.selected = True

    core_shape = ModelManager._shape_for_backend(view_shape)

    assert isinstance(core_shape, CoreShape)
    assert core_shape.label == "bolt"
    assert core_shape.selected is True
    assert core_shape.points[1].x() == 5


def test_predict_shapes_converts_adapter_shapes_for_the_canvas():
    model = Mock()
    model.predict_shapes.return_value = AutoLabelingResult(
        [_core_shape()], replace=False
    )
    manager = SimpleNamespace(
        loaded_model_config={"model": model, "type": "fake"},
        loaded_model_config_lock=Lock(),
        new_model_status=Mock(),
        new_auto_labeling_result=Mock(),
        prediction_finished=Mock(),
        tr=lambda text: text,
        _image_for_backend=lambda image, filename=None: image,
        _shape_for_view=ModelManager._shape_for_view,
    )

    result = ModelManager.predict_shapes(
        manager, object(), "image.jpg", batch=True
    )

    assert isinstance(result.shapes[0], ViewShape)
    assert result.shapes[0].cache_label == "cached"
    assert result.shapes[0].cache_description == "cached description"


def test_qimage_boundary_converts_non_rgb32_without_a_file():
    image = QImage(2, 2, QImage.Format.Format_RGB888)
    image.fill(QColor(10, 20, 30))

    converted = ModelManager._image_for_backend(image, None)

    assert isinstance(converted, np.ndarray)
    assert converted.shape == (2, 2, 3)
    assert tuple(converted[0, 0]) == (10, 20, 30)


def test_qimage_with_existing_file_is_left_for_the_worker():
    image = QImage(2, 2, QImage.Format.Format_RGB888)
    image.fill(QColor(10, 20, 30))

    converted = ModelManager._image_for_backend(
        image, "anylabeling/app_info.py"
    )

    assert converted is image


def test_core_image_to_rgb_array_supports_existing_paths(tmp_path):
    from PIL import Image

    from anylabeling.core.image import to_rgb_array

    path = tmp_path / "sample.png"
    Image.new("RGB", (3, 2), (5, 6, 7)).save(path)

    arr = to_rgb_array(None, str(path))

    assert arr.shape == (2, 3, 3)
    assert tuple(arr[0, 0]) == (5, 6, 7)
