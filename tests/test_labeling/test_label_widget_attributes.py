import gc
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6 import QtCore, QtWidgets

    from anylabeling.services.auto_labeling.types import AutoLabelingMode
    from anylabeling.services.dataset.codec import ImageAnnotation
    from anylabeling.services.dataset.connection import DatasetDatabase
    from anylabeling.services.dataset.repository import DatasetRepository
    from anylabeling.views.labeling.label_widget import LabelingWidget
    from anylabeling.views.labeling.operator.gate import OperatorGate
    from anylabeling.views.labeling.relations import RelationController
    from anylabeling.views.labeling.shape import Shape
    from anylabeling.views.labeling.status import DocumentStatus

    PYQT_AVAILABLE = True
except Exception:
    PYQT_AVAILABLE = False


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for label widget attribute tests"
)
class TestLabelWidgetAttributes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance()
        if cls.app is None:
            cls.app = QtWidgets.QApplication([])

    def test_reset_attribute_uses_first_option(self):
        widget = SimpleNamespace(
            attributes={"car": {"visibility": ["low", "high"]}}
        )
        shape = SimpleNamespace(attributes={})

        text = LabelingWidget.reset_attribute(widget, "car", shape)

        self.assertEqual(text, "car")
        self.assertEqual(shape.attributes, {"visibility": "low"})

    def test_reset_attribute_preserves_scalar_value(self):
        widget = SimpleNamespace(
            attributes={"car": {"vehicle_id": "vehicle-001"}}
        )
        shape = SimpleNamespace(attributes={})

        LabelingWidget.reset_attribute(widget, "car", shape)

        self.assertEqual(shape.attributes, {"vehicle_id": "vehicle-001"})

    def test_reset_attribute_preserves_empty_values(self):
        widget = SimpleNamespace(
            attributes={"car": {"vehicle_id": "", "occluded_by": []}}
        )
        shape = SimpleNamespace(attributes={})

        LabelingWidget.reset_attribute(widget, "car", shape)

        self.assertEqual(
            shape.attributes, {"vehicle_id": "", "occluded_by": []}
        )

    @patch("anylabeling.views.labeling.widgets.attributes_panel.LabelFile")
    def test_save_attributes_uses_standard_shape_serialization(
        self, label_file_class
    ):
        shape = Shape(
            label="car",
            score=0.91,
            shape_type="rotation",
            direction=0.25,
            attributes={"color": "red"},
        )
        shape.points = [QtCore.QPointF(1, 2), QtCore.QPointF(3, 4)]
        shape.locked = True
        shape.other_data = {"custom": "value"}
        widget = SimpleNamespace(
            image_path="/tmp/image.jpg",
            output_dir=None,
            actions=SimpleNamespace(save=Mock(), undo=Mock()),
            tr=lambda text: text,
            canvas=SimpleNamespace(
                store_shapes=Mock(), is_shape_restorable=False
            ),
            _prepare_attribution=Mock(return_value=("signature", True)),
            operator_gate=SimpleNamespace(baseline=None),
            flag_widget=SimpleNamespace(count=Mock(return_value=0)),
            other_data={},
            _relation_data_for_shapes=Mock(return_value={}),
            _annotation_checked=Mock(return_value=False),
            _config={"store_data": False},
            image_data=None,
            image=SimpleNamespace(
                height=Mock(return_value=100),
                width=Mock(return_value=200),
            ),
            file_list_widget=SimpleNamespace(findItems=Mock(return_value=[])),
            _update_file_row_after_save=Mock(),
            error_message=Mock(),
        )

        result = LabelingWidget.save_attributes(widget, [shape])

        self.assertTrue(result)
        saved_shape = label_file_class.return_value.save.call_args.kwargs[
            "shapes"
        ][0]
        self.assertEqual(saved_shape["score"], 0.91)
        self.assertNotIn("locked", saved_shape)
        self.assertEqual(saved_shape["direction"], 0.25)
        self.assertEqual(saved_shape["custom"], "value")
        self.assertIs(widget.label_file, label_file_class.return_value)
        label_file_class.return_value.save.assert_called_once()

    def test_update_attributes_does_not_save_unchanged_shape(self):
        shape = SimpleNamespace(
            label="car", attributes={"color": "red"}
        )
        widget = SimpleNamespace(
            canvas=SimpleNamespace(shapes=[shape]),
            attributes={"car": {"color": ["red", "blue"]}},
            attribute_widget_types={},
            scroll_area=QtWidgets.QScrollArea(),
            save_attributes=Mock(),
            show_attributes_panel=Mock(),
            hide_attributes_panel=Mock(),
        )

        LabelingWidget.update_attributes(widget, 0)

        widget.save_attributes.assert_not_called()

    def test_edit_label_preserves_attributes_for_same_label(self):
        shape = SimpleNamespace(
            label="car",
            flags={},
            group_id=None,
            description="old",
            difficult=False,
            kie_linking=[],
            other_data={},
            attributes={"color": "blue"},
            fill_color=SimpleNamespace(
                getRgb=Mock(return_value=(255, 0, 0, 255))
            ),
        )
        item = SimpleNamespace(
            shape=Mock(return_value=shape),
            setText=Mock(),
            setBackground=Mock(),
        )
        widget = SimpleNamespace(
            tr=lambda text: text,
            canvas=SimpleNamespace(
                editing=Mock(return_value=True),
                selected_shapes=[shape],
                shapes=[shape],
                store_shapes=Mock(),
            ),
            current_item=Mock(return_value=item),
            label_dialog=SimpleNamespace(
                pop_up=Mock(
                    return_value=("car", {}, None, "new", False, [])
                ),
                add_label_history=Mock(),
                get_review_status=Mock(return_value="pending"),
            ),
            _config={"move_mode": "auto"},
            validate_label=Mock(return_value=True),
            attributes={"car": {"color": ["red", "blue"]}},
            reset_attribute=Mock(),
            unique_label_list=SimpleNamespace(
                find_items_by_label=Mock(return_value=[object()])
            ),
            _get_rgb_by_label=Mock(return_value=(0, 255, 0)),
            _update_shape_color=Mock(),
            set_dirty=Mock(),
            _refresh_shape_filters=Mock(),
            update_attributes=Mock(),
        )

        LabelingWidget.edit_label(widget)

        self.assertEqual(shape.attributes, {"color": "blue"})
        widget.reset_attribute.assert_not_called()
        self.assertEqual(
            item.setBackground.call_args.args[0].getRgb(), (0, 255, 0, 128)
        )

    def test_batch_edit_resets_only_shapes_with_changed_labels(self):
        unchanged_shape = SimpleNamespace(
            label="car",
            flags={},
            group_id=None,
            description="",
            difficult=False,
            kie_linking=[],
            other_data={},
            attributes={"color": "blue"},
        )
        changed_shape = SimpleNamespace(
            label="person",
            flags={},
            group_id=None,
            description="",
            difficult=False,
            kie_linking=[],
            other_data={},
            attributes={"age": "adult"},
        )

        def reset_attribute(text, shape):
            shape.attributes = {"color": "red"}
            return text

        widget = SimpleNamespace(
            tr=lambda text: text,
            canvas=SimpleNamespace(store_shapes=Mock()),
            _batch_edit_warning_shown=True,
            label_dialog=SimpleNamespace(
                pop_up=Mock(
                    return_value=("car", {}, None, "new", False, [])
                ),
                add_label_history=Mock(),
                get_review_status=Mock(return_value="pending"),
            ),
            validate_label=Mock(return_value=True),
            attributes={"car": {"color": ["red", "blue"]}},
            reset_attribute=Mock(side_effect=reset_attribute),
            _update_shape_color=Mock(),
            label_list=SimpleNamespace(
                find_item_by_shape=Mock(return_value=None)
            ),
            unique_label_list=SimpleNamespace(
                find_items_by_label=Mock(return_value=[object()])
            ),
            set_dirty=Mock(),
            _refresh_shape_filters=Mock(),
        )

        LabelingWidget.batch_edit_labels(
            widget, [unchanged_shape, changed_shape]
        )

        self.assertEqual(unchanged_shape.attributes, {"color": "blue"})
        self.assertEqual(changed_shape.attributes, {"color": "red"})
        widget.reset_attribute.assert_called_once_with("car", changed_shape)

    def test_radio_buttons_remain_exclusive_across_rows(self):
        options = [f"long-option-{index}" for index in range(6)]
        shape = SimpleNamespace(
            label="car", attributes={"visibility": options[0]}
        )
        scroll_area = QtWidgets.QScrollArea()
        scroll_area.resize(130, 200)
        widget = SimpleNamespace(
            canvas=SimpleNamespace(shapes=[shape]),
            attributes={"car": {"visibility": options}},
            attribute_widget_types={
                "car": {"visibility": "radiobutton"}
            },
            scroll_area=scroll_area,
            attribute_radio_changed=Mock(),
            save_attributes=Mock(),
            show_attributes_panel=Mock(),
            hide_attributes_panel=Mock(),
        )

        LabelingWidget.update_attributes(widget, 0)
        gc.collect()

        buttons = widget.grid_layout_container.findChildren(
            QtWidgets.QRadioButton
        )
        self.assertEqual(len(buttons), len(options))
        self.assertIsNot(buttons[0].parentWidget(), buttons[-1].parentWidget())
        self.assertIsNotNone(buttons[0].group())
        self.assertTrue(
            all(button.group() == buttons[0].group() for button in buttons)
        )

        buttons[0].setChecked(True)
        buttons[-1].setChecked(True)

        self.assertFalse(buttons[0].isChecked())
        self.assertTrue(buttons[-1].isChecked())
        widget.save_attributes.assert_not_called()

    def test_attribute_widget_changes_refresh_canvas_once(self):
        cases = [
            (
                "combobox",
                "color",
                "blue",
                lambda widget: LabelingWidget.attribute_selection_changed(
                    widget,
                    0,
                    "color",
                    SimpleNamespace(
                        currentText=Mock(return_value="blue"),
                        currentData=Mock(return_value=None),
                        setToolTip=Mock(),
                    ),
                ),
            ),
            (
                "group_id",
                "occluded_by",
                "7",
                lambda widget: LabelingWidget.attribute_selection_changed(
                    widget,
                    0,
                    "occluded_by",
                    SimpleNamespace(
                        currentText=Mock(return_value="7"),
                        currentData=Mock(return_value=None),
                        setToolTip=Mock(),
                    ),
                ),
            ),
            (
                "lineedit",
                "vehicle_id",
                "vehicle-001",
                lambda widget: LabelingWidget.attribute_line_changed(
                    widget,
                    0,
                    "vehicle_id",
                    SimpleNamespace(
                        text=Mock(return_value="vehicle-001")
                    ),
                ),
            ),
            (
                "radiobutton",
                "visibility",
                "high",
                lambda widget: LabelingWidget.attribute_radio_changed(
                    widget, 0, "visibility", "high", True
                ),
            ),
        ]

        for widget_type, property_name, expected, change in cases:
            with self.subTest(widget_type=widget_type):
                shape = SimpleNamespace(attributes={})
                canvas = SimpleNamespace(shapes=[shape], update=Mock())
                widget = SimpleNamespace(
                    canvas=canvas, save_attributes=Mock()
                )

                change(widget)

                self.assertEqual(shape.attributes[property_name], expected)
                widget.save_attributes.assert_called_once_with([shape])
                canvas.update.assert_called_once_with()

    def test_unchecked_radio_button_does_not_refresh_canvas(self):
        shape = SimpleNamespace(attributes={"visibility": "low"})
        canvas = SimpleNamespace(shapes=[shape], update=Mock())
        widget = SimpleNamespace(canvas=canvas, save_attributes=Mock())

        LabelingWidget.attribute_radio_changed(
            widget, 0, "visibility", "high", False
        )

        self.assertEqual(shape.attributes["visibility"], "low")
        widget.save_attributes.assert_not_called()
        canvas.update.assert_not_called()

    def test_unknown_values_are_shown_without_mutating_shape_or_config(self):
        cases = [
            ("combobox", ["red", "blue"], "green"),
            ("combobox", ["red", "blue"], ""),
            ("group_id", [], "99"),
            ("radiobutton", ["red", "blue"], "green"),
        ]

        for widget_type, configured_options, stored_value in cases:
            with self.subTest(
                widget_type=widget_type, stored_value=stored_value
            ):
                original_options = list(configured_options)
                shape = SimpleNamespace(
                    label="car",
                    group_id=None,
                    attributes={"value": stored_value},
                )
                canvas = SimpleNamespace(shapes=[shape], update=Mock())
                scroll_area = QtWidgets.QScrollArea()
                scroll_area.resize(500, 200)
                widget = SimpleNamespace(
                    tr=lambda text: text,
                    canvas=canvas,
                    attributes={"car": {"value": configured_options}},
                    attribute_widget_types={
                        "car": {"value": widget_type}
                    },
                    scroll_area=scroll_area,
                    attribute_selection_changed=Mock(),
                    attribute_radio_changed=Mock(),
                    attribute_line_changed=Mock(),
                    save_attributes=Mock(),
                    show_attributes_panel=Mock(),
                    hide_attributes_panel=Mock(),
                )

                LabelingWidget.update_attributes(widget, 0)

                if widget_type == "radiobutton":
                    checked_buttons = [
                        button
                        for button in widget.grid_layout_container.findChildren(
                            QtWidgets.QRadioButton
                        )
                        if button.isChecked()
                    ]
                    self.assertEqual(len(checked_buttons), 1)
                    self.assertEqual(
                        checked_buttons[0].text(), stored_value
                    )
                    self.assertTrue(checked_buttons[0].toolTip())
                else:
                    combo = widget.grid_layout_container.findChild(
                        QtWidgets.QComboBox
                    )
                    self.assertEqual(combo.currentText(), stored_value)
                    self.assertTrue(combo.toolTip())
                    if widget_type == "combobox":
                        self.assertEqual(combo.count(), 3)

                self.assertEqual(shape.attributes["value"], stored_value)
                self.assertEqual(configured_options, original_options)
                widget.save_attributes.assert_not_called()
                canvas.update.assert_not_called()

    def test_selecting_known_value_clears_compatibility_warning(self):
        shape = SimpleNamespace(
            label="car",
            group_id=None,
            attributes={"color": "green"},
        )
        canvas = SimpleNamespace(shapes=[shape], update=Mock())
        widget = SimpleNamespace(
            tr=lambda text: text,
            canvas=canvas,
            attributes={"car": {"color": ["red", "blue"]}},
            attribute_widget_types={},
            scroll_area=QtWidgets.QScrollArea(),
            attribute_selection_changed=Mock(),
            save_attributes=Mock(),
            show_attributes_panel=Mock(),
            hide_attributes_panel=Mock(),
        )
        LabelingWidget.update_attributes(widget, 0)
        combo = widget.grid_layout_container.findChild(QtWidgets.QComboBox)
        self.assertTrue(combo.toolTip())

        combo.setCurrentIndex(0)
        LabelingWidget.attribute_selection_changed(
            widget, 0, "color", combo
        )

        self.assertEqual(shape.attributes["color"], "red")
        self.assertEqual(combo.toolTip(), "")
        widget.save_attributes.assert_called_once_with([shape])
        canvas.update.assert_called_once_with()


# -- dataset database write-through --------------------------------------


@pytest.fixture
def dataset_tmp():
    root = (
        Path(__file__).resolve().parents[2]
        / "temporary"
        / "p0"
        / f"attributes-db-{uuid.uuid4().hex[:10]}"
    )
    root.mkdir(parents=True)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def qt_app():
    if not PYQT_AVAILABLE:
        pytest.skip("PyQt6 is required for label widget attribute tests")
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _flag_widget(flags):
    widget = QtWidgets.QListWidget()
    for key, checked in flags.items():
        item = QtWidgets.QListWidgetItem(key)
        item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(
            QtCore.Qt.CheckState.Checked
            if checked
            else QtCore.Qt.CheckState.Unchecked
        )
        widget.addItem(item)
    return widget


class _FakeOperatorService:
    def __init__(self, name="tester"):
        self.session = SimpleNamespace(
            operator_name=name, is_logged_in=True
        )


class _AttributesHost:
    """Real repository/attribution with the UI callbacks mocked."""

    def __init__(
        self,
        repository,
        image_id,
        image_path,
        canvas,
        flag_widget,
        other_data,
        label_file,
        *,
        label_list=None,
    ):
        self.dataset_repository = repository
        self.dataset_image_id = image_id
        self.dataset_root = str(Path(image_path).parent.parent)
        self.image_path = str(image_path)
        self.output_dir = None
        self.canvas = canvas
        self.flag_widget = flag_widget
        self.other_data = other_data
        self.label_file = label_file
        # Deliberately stale: the attribute panel must save its own shapes.
        self.label_list = label_list or []
        self.actions = SimpleNamespace(save=Mock(), undo=Mock())
        self.operator_gate = OperatorGate(self, _FakeOperatorService())
        self.label_manager_widget = SimpleNamespace(invalidate=Mock())
        self._update_file_row_after_save = Mock()
        self._refresh_statistics_if_visible = Mock()
        self._on_tags_persisted = Mock()
        self.error_message = Mock()
        self.image = SimpleNamespace(
            height=Mock(return_value=48), width=Mock(return_value=64)
        )
        self.image_data = None
        self._config = {"store_data": False}

    def tr(self, text):
        return text

    def _prepare_attribution(self, shapes, flags):
        return self.operator_gate.prepare_attribution(shapes, flags)

    def _relation_data_for_shapes(self, shapes):
        return RelationController(self)._relation_data_for_shapes(shapes)

    def _annotation_checked(self):
        return DocumentStatus(self)._annotation_checked()


def _make_attribute_save_state(root):
    database = DatasetDatabase.create(
        root / "xanylabeling.db", name="attributes"
    )
    repository = DatasetRepository(database)
    image_path = root / "images" / "image.png"
    image_path.parent.mkdir(parents=True)
    Image.new("RGB", (64, 48), (10, 20, 30)).save(image_path)
    image_id = repository.add_image(
        "images/image.png", width=64, height=48, split="train"
    )
    repository.save_annotation(
        image_id,
        ImageAnnotation(
            shapes=[
                {
                    "label": "car",
                    "shape_type": "rectangle",
                    "points": [[10, 10], [50, 10], [50, 50], [10, 50]],
                    "group_id": 1,
                    "difficult": False,
                    "flags": {"occluded": False},
                    "description": "old",
                    "attributes": {"color": "red"},
                    "review_status": "pending",
                    "shape_id": "car-shape",
                }
            ],
            flags={"blurry": False},
            tags=["old"],
            description="old description",
            split="train",
        ),
    )

    car = Shape(
        label="car",
        shape_type="rectangle",
        flags={"occluded": True},
        group_id=7,
        description="vehicle",
        difficult=True,
        attributes={"color": "blue"},
        kie_linking=[[1, 2]],
    )
    car.points = [
        QtCore.QPointF(10, 10),
        QtCore.QPointF(50, 10),
        QtCore.QPointF(50, 50),
        QtCore.QPointF(10, 50),
    ]
    car.other_data = {
        "review_status": "missed",
        "shape_id": "car-shape",
        "source": "model",
        "source_model": "yolo",
        "custom_field": "kept",
    }
    car.close()

    person = Shape(
        label="person",
        shape_type="polygon",
        flags={"blurry": False},
        description="",
        difficult=False,
        attributes={"age": "adult"},
    )
    person.points = [
        QtCore.QPointF(100, 10),
        QtCore.QPointF(150, 10),
        QtCore.QPointF(125, 60),
    ]
    person.other_data = {
        "review_status": "false_positive",
        "shape_id": "person-shape",
    }
    person.close()

    helper = Shape(label=AutoLabelingMode.ADD, shape_type="point")
    helper.points = [QtCore.QPointF(1, 1)]

    relations = [
        {
            "subject_id": "car-shape",
            "object_id": "person-shape",
            "label": "near",
            "score": None,
        },
        {
            "subject_id": "car-shape",
            "object_id": "missing-shape",
            "label": "dangling",
            "score": None,
        },
    ]
    flags = {"blurry": True, "reviewed": False}
    other_data = {
        "tags": ["defect", "blur"],
        "description": "image description",
        "split": "val",
        "relations": relations,
        "vqaData": {"question": "q"},
        "checked": True,
    }
    canvas = SimpleNamespace(
        shapes=[car, person, helper],
        relations=relations,
        store_shapes=Mock(),
        is_shape_restorable=True,
    )
    stale = Shape(label="stale", shape_type="rectangle")
    stale.points = [
        QtCore.QPointF(0, 0),
        QtCore.QPointF(1, 0),
        QtCore.QPointF(1, 1),
        QtCore.QPointF(0, 1),
    ]
    label_file = object()
    host = _AttributesHost(
        repository=repository,
        image_id=image_id,
        image_path=image_path,
        canvas=canvas,
        flag_widget=_flag_widget(flags),
        other_data=other_data,
        label_file=label_file,
        label_list=[SimpleNamespace(shape=lambda: stale)],
    )
    return SimpleNamespace(
        database=database,
        repository=repository,
        image_id=image_id,
        image_path=image_path,
        host=host,
        shapes=[car, person, helper],
        flags=flags,
        relations=relations,
        label_file=label_file,
    )


@pytest.mark.skipif(
    not PYQT_AVAILABLE,
    reason="PyQt6 is required for label widget attribute tests",
)
def test_save_attributes_writes_through_dataset_database(
    dataset_tmp, qt_app
):
    state = _make_attribute_save_state(dataset_tmp)
    try:
        assert LabelingWidget.save_attributes(state.host, state.shapes)

        # Database mode must never write the legacy JSON sidecar.
        assert not state.image_path.with_suffix(".json").exists()
        assert not list(state.image_path.parent.glob("*.json"))
        assert state.host.label_file is state.label_file

        loaded = state.repository.load_annotation(state.image_id)
        shapes_by_label = {shape["label"]: shape for shape in loaded.shapes}
        # The auto-labeling helper shape is excluded.
        assert set(shapes_by_label) == {"car", "person"}

        car = shapes_by_label["car"]
        assert car["shape_id"] == "car-shape"
        assert car["attributes"] == {"color": "blue"}
        assert car["flags"] == {"occluded": True}
        assert car["difficult"] is True
        assert car["group_id"] == 7
        assert car["description"] == "vehicle"
        assert car["review_status"] == "missed"
        assert car["kie_linking"] == [[1, 2]]
        assert car["source"] == "model"
        assert car["source_model"] == "yolo"
        assert car["custom_field"] == "kept"

        person = shapes_by_label["person"]
        assert person["shape_id"] == "person-shape"
        assert person["attributes"] == {"age": "adult"}
        assert person["flags"] == {"blurry": False}
        assert person["difficult"] is False
        assert person["group_id"] is None
        assert person["review_status"] == "false_positive"

        assert loaded.flags == state.flags
        assert loaded.tags == ["defect", "blur"]
        assert loaded.description == "image description"
        assert loaded.split == "val"
        assert loaded.relations == [
            {
                "subject_id": "car-shape",
                "object_id": "person-shape",
                "label": "near",
                "score": None,
            }
        ]
        assert loaded.extra == {"vqaData": {"question": "q"}}
        assert loaded.editor == "tester"
        assert loaded.modified_at

        host = state.host
        assert host.other_data["author"] == "tester"
        assert host.other_data["checked"] is True
        assert host.operator_gate.baseline is not None
        host.actions.save.setIcon.assert_called_once()
        host._update_file_row_after_save.assert_called_once_with(2)
        host._refresh_statistics_if_visible.assert_called_once_with()
        host.label_manager_widget.invalidate.assert_called_once_with()
        host._on_tags_persisted.assert_called_once_with()
        host.canvas.store_shapes.assert_called_once_with(
            label="Edit object attributes"
        )
        host.actions.undo.setEnabled.assert_called_once_with(True)
        host.error_message.assert_not_called()
    finally:
        state.database.close()


@pytest.mark.skipif(
    not PYQT_AVAILABLE,
    reason="PyQt6 is required for label widget attribute tests",
)
def test_save_attributes_database_failure_reports_error(
    dataset_tmp, qt_app, monkeypatch
):
    state = _make_attribute_save_state(dataset_tmp)
    try:
        def fail_save(*args, **kwargs):
            raise RuntimeError("database is locked")

        monkeypatch.setattr(state.repository, "save_annotation", fail_save)

        assert not LabelingWidget.save_attributes(
            state.host, state.shapes
        )
        state.host.error_message.assert_called_once_with(
            "Error saving label data", "<b>database is locked</b>"
        )
        assert not state.image_path.with_suffix(".json").exists()
        assert state.host.label_file is state.label_file
        state.host.canvas.store_shapes.assert_not_called()
        state.host.actions.undo.setEnabled.assert_not_called()
        state.host._update_file_row_after_save.assert_not_called()
        assert state.host.operator_gate.baseline is None
        assert state.repository.load_annotation(
            state.image_id
        ).tags == ["old"]
    finally:
        state.database.close()


@pytest.mark.skipif(
    not PYQT_AVAILABLE,
    reason="PyQt6 is required for label widget attribute tests",
)
def test_save_attributes_database_requires_registered_image(
    dataset_tmp, qt_app
):
    state = _make_attribute_save_state(dataset_tmp)
    try:
        state.host.dataset_image_id = None

        assert not LabelingWidget.save_attributes(
            state.host, state.shapes
        )
        state.host.error_message.assert_called_once_with(
            "Error saving label data",
            "Current image is not registered in the dataset.",
        )
        assert not state.image_path.with_suffix(".json").exists()
        state.host.canvas.store_shapes.assert_not_called()
        state.host.actions.undo.setEnabled.assert_not_called()
    finally:
        state.database.close()
