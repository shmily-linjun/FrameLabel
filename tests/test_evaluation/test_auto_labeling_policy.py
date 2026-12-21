from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6 import QtCore

from anylabeling.services.auto_labeling.model_manager import ModelManager
from anylabeling.services.auto_labeling.provenance import tag_auto_shapes
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.views.labeling.auto_labeling_handoff import AutoLabelingHandoff
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.widgets.auto_labeling.auto_labeling import (
    AutoLabelingWidget,
)


def test_tag_auto_shapes_sets_source_and_model():
    shape = Shape(label="bolt", shape_type="rectangle")
    tag_auto_shapes([shape], {"name": "_custom_demo"})
    assert shape.other_data["source"] == "auto"
    assert shape.other_data["source_model"] == "_custom_demo"
    payload = shape.to_dict()
    assert payload["source"] == "auto"
    assert payload["source_model"] == "_custom_demo"


def test_preserve_setter_falls_back_to_replace_attribute():
    manager = SimpleNamespace(
        loaded_model_config={
            "type": "unknown_custom_type",
            "model": SimpleNamespace(replace=True),
        }
    )
    ModelManager.set_auto_labeling_preserve_existing_annotations_state(
        manager, True
    )
    assert manager.loaded_model_config["model"].replace is False
    ModelManager.set_auto_labeling_preserve_existing_annotations_state(
        manager, False
    )
    assert manager.loaded_model_config["model"].replace is True


def _rect(x):
    shape = Shape(label="manual", shape_type="rectangle")
    shape.points = [
        QtCore.QPointF(x, 0),
        QtCore.QPointF(x + 10, 0),
        QtCore.QPointF(x + 10, 10),
        QtCore.QPointF(x, 10),
    ]
    shape.close()
    return shape


def test_handoff_appends_model_shapes_with_provenance_by_default():
    manual = _rect(0)
    existing = [manual]
    loaded = []
    canvas = SimpleNamespace(
        shapes=existing,
        relations=[],
        refresh_last_undo_relations=Mock(),
        update=Mock(),
    )
    host = SimpleNamespace(
        image=True,
        image_path="/tmp/a.png",
        filename="/tmp/a.png",
        canvas=canvas,
        label_list=Mock(),
        other_data={},
        auto_labeling_widget=SimpleNamespace(
            model_manager=SimpleNamespace(
                loaded_model_config={"name": "_custom_demo"}
            )
        ),
        load_shapes=Mock(side_effect=lambda shapes, replace=False: loaded.extend(shapes)),
        set_dirty=Mock(),
        _sync_annotation_checked_state=Mock(),
    )
    model_shape = _rect(20)
    AutoLabelingHandoff(host).new_shapes_from_auto_labeling(
        AutoLabelingResult([model_shape], replace=False)
    )
    assert loaded == [model_shape]
    assert canvas.shapes == [manual]
    assert model_shape.other_data["source"] == "auto"
    assert model_shape.other_data["source_model"] == "_custom_demo"
    host.set_dirty.assert_called_once_with()


def test_replace_confirmation_is_only_asked_for_unlocked_existing_shapes():
    locked = _rect(0)
    locked.locked = True
    unlocked = _rect(20)
    confirm = Mock(return_value=False)
    widget = SimpleNamespace(
        parent=SimpleNamespace(
            canvas=SimpleNamespace(shapes=[locked]),
            confirm_replace_existing_annotations=confirm,
        ),
        model_manager=SimpleNamespace(
            loaded_model_config={"model": SimpleNamespace(replace=True)}
        ),
    )
    assert AutoLabelingWidget._confirm_replace_if_needed(widget) is True
    confirm.assert_not_called()

    widget.parent.canvas.shapes = [locked, unlocked]
    assert AutoLabelingWidget._confirm_replace_if_needed(widget) is False
    confirm.assert_called_once_with(1)
