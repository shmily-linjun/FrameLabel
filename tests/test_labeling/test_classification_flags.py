"""Image-classification flags: DB-only storage (T29 Batch 3b).

The dataset database is the only annotation store.  Flags live in
``image_file.flags_json``; a legacy ``<image>.json`` sidecar next to the image
is input-only and must never be read or rewritten by the classifier.
"""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtGui import QImage

from anylabeling.services.auto_labeling.internimage_cls import InternImage_CLS
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.auto_labeling.yolo11_cls import YOLO11_CLS
from anylabeling.services.auto_labeling.yolov5_cls import YOLOv5_CLS
from anylabeling.services.auto_labeling.yolov8_cls import YOLOv8_CLS
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.auto_labeling_handoff import AutoLabelingHandoff
from anylabeling.views.labeling.classifier.utils import (
    get_first_true_flag,
)
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.utils.batch import save_auto_labeling_result
from anylabeling.views.labeling.widgets.classifier_dialog import (
    ClassifierDialog,
)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _shape(label="existing", shape_id="s1"):
    return {
        "label": label,
        "score": None,
        "points": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _make_repository(root, name="classifier-flags"):
    database = DatasetDatabase.create(
        Path(root) / "xanylabeling.db", name=name
    )
    return database, DatasetRepository(database)


def _seed_annotation(repository, image_id, flags=None):
    annotation = ImageAnnotation(
        shapes=[_shape()],
        flags=dict(flags or {}),
        tags=["keep"],
        description="keep",
        extra={"custom": 1},
    )
    repository.save_annotation(
        image_id,
        annotation,
        editor="alice",
        modified_at="2026-01-01T00:00:00+08:00",
    )


def _operator_service(name="tester"):
    session = SimpleNamespace(
        operator_name=name, is_logged_in=bool(name)
    )
    return SimpleNamespace(session=session)


def _write_legacy_sidecar(image_path, flags):
    sidecar = Path(image_path).with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "version": "0.0.0",
                "flags": flags,
                "shapes": [{"label": "sidecar"}],
                "tags": ["legacy"],
                "description": "legacy",
                "author": "legacy",
                "modified_at": "2020-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    return sidecar


def _fill_flag_widget(widget, labels):
    for label in labels:
        item = QtWidgets.QListWidgetItem(label)
        item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
        # Deliberately stale widget state: the dialog must read the database.
        item.setCheckState(QtCore.Qt.CheckState.Unchecked)
        widget.addItem(item)


class ClassificationFlagsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
            []
        )

    def test_classification_models_return_complete_flags_without_description(
        self,
    ):
        for model_class in (
            YOLOv5_CLS,
            YOLOv8_CLS,
            YOLO11_CLS,
            InternImage_CLS,
        ):
            with self.subTest(model=model_class.__name__):
                model = model_class.__new__(model_class)
                model.classes = ["cat", "dog", "bird"]
                if model_class is InternImage_CLS:
                    model.classes = dict(enumerate(model.classes))
                model.preprocess = mock.Mock(
                    return_value=np.zeros((1, 3, 8, 8))
                )
                model.net = mock.Mock()
                model.net.get_ort_inference.return_value = np.array(
                    [[0.1, 0.8, 0.1]]
                )
                module = (
                    "internimage_cls"
                    if model_class is InternImage_CLS
                    else "yolov5_cls"
                )
                with mock.patch(
                    f"anylabeling.services.auto_labeling.{module}.to_rgb_array"
                ):
                    result = model.predict_shapes(object())

                self.assertEqual(
                    result.flags, {"cat": False, "dog": True, "bird": False}
                )
                self.assertEqual(result.description, "")
                self.assertEqual(result.shapes, [])
                self.assertFalse(result.replace)

    def test_live_prediction_is_available_to_classifier_before_saving(self):
        flag_widget = QtWidgets.QListWidget()
        widget = SimpleNamespace(
            image=True,
            image_path="/tmp/classification.png",
            filename="/tmp/classification.png",
            image_list=["/tmp/classification.png"],
            flag_widget=flag_widget,
            canvas=SimpleNamespace(shapes=[]),
            load_shapes=mock.Mock(),
            other_data={"description": "keep"},
            set_dirty=mock.Mock(),
            _sync_annotation_checked_state=mock.Mock(),
        )
        widget.load_flags = lambda flags: LabelingWidget.load_flags(
            widget, flags
        )
        widget.load_flags({"cat": True, "dog": False, "unrelated": True})

        AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(
            AutoLabelingResult(
                [], replace=False, flags={"cat": False, "dog": True}
            ),
        )

        self.assertEqual(widget.other_data["description"], "keep")
        widget.set_dirty.assert_called_once_with()
        self.assertEqual(
            [flag_widget.item(i).checkState() for i in range(3)],
            [
                QtCore.Qt.CheckState.Unchecked,
                QtCore.Qt.CheckState.Checked,
                QtCore.Qt.CheckState.Checked,
            ],
        )
        dialog = SimpleNamespace(
            label_widget=widget,
            update_image_display=mock.Mock(),
            update_navigation_state=mock.Mock(),
            page_input=mock.Mock(),
            create_checkbox_group=mock.Mock(),
            load_current_flags=mock.Mock(),
        )
        ClassifierDialog.load_initial_data(dialog)
        self.assertEqual(dialog.labels, ["cat", "dog", "unrelated"])
        self.assertEqual(widget.image_flags, dialog.labels)
        dialog.create_checkbox_group.assert_called_once_with()
        dialog.load_current_flags.assert_called_once_with()

    def test_save_auto_labeling_result_round_trip_uses_database_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "image.png"
            Image.new("RGB", (8, 6)).save(image_path)
            sidecar = _write_legacy_sidecar(
                image_path,
                {"cat": False, "dog": True, "legacy": True},
            )
            sidecar_before = _sha256(sidecar)
            database, repository = _make_repository(root)
            try:
                image_id = repository.add_image(
                    "image.png", width=8, height=6
                )
                _seed_annotation(
                    repository, image_id, flags={"unrelated": False}
                )
                host = SimpleNamespace(
                    dataset_repository=repository,
                    dataset_root=str(root),
                    operator_service=_operator_service(),
                    _config={"store_data": False},
                    tr=lambda text: text,
                )

                save_auto_labeling_result(
                    host,
                    str(image_path),
                    AutoLabelingResult(
                        [],
                        replace=False,
                        flags={"cat": True, "dog": False},
                    ),
                )
                annotation = repository.load_annotation(image_id)
                self.assertEqual(
                    annotation.flags,
                    {"unrelated": False, "cat": True, "dog": False},
                )
                self.assertEqual(
                    [shape["label"] for shape in annotation.shapes],
                    ["existing"],
                )
                self.assertEqual(annotation.tags, ["keep"])
                self.assertEqual(annotation.description, "keep")
                self.assertEqual(annotation.extra, {"custom": 1})
                self.assertEqual(annotation.editor, "tester")
                self.assertTrue(annotation.modified_at)

                save_auto_labeling_result(
                    host,
                    str(image_path),
                    AutoLabelingResult(
                        [],
                        replace=False,
                        flags={"cat": False, "dog": True},
                    ),
                )
                annotation = repository.load_annotation(image_id)
                self.assertEqual(
                    annotation.flags,
                    {"unrelated": False, "cat": False, "dog": True},
                )
                self.assertEqual(
                    get_first_true_flag(annotation.flags), "dog"
                )
                for key in ("tags", "description", "extra", "editor"):
                    self.assertEqual(
                        getattr(annotation, key),
                        {
                            "tags": ["keep"],
                            "description": "keep",
                            "extra": {"custom": 1},
                            "editor": "tester",
                        }[key],
                    )

                # A flags-less result (e.g. shape-only) keeps the flags.
                save_auto_labeling_result(
                    host,
                    str(image_path),
                    AutoLabelingResult([], replace=False),
                )
                self.assertEqual(
                    repository.load_annotation(image_id).flags,
                    annotation.flags,
                )
            finally:
                database.close()

            # The legacy sidecar stayed input-only and no new JSON was made.
            self.assertEqual(_sha256(sidecar), sidecar_before)
            self.assertEqual(sorted(root.rglob("*.json")), [sidecar])

    def test_save_auto_labeling_result_without_dataset_refuses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "image.png"
            Image.new("RGB", (8, 6)).save(image_path)
            sidecar = _write_legacy_sidecar(image_path, {"cat": True})
            sidecar_before = _sha256(sidecar)
            host = SimpleNamespace(
                _config={"store_data": False},
                output_dir=str(root),
                tr=lambda text: text,
            )

            with self.assertRaises(RuntimeError):
                save_auto_labeling_result(
                    host,
                    str(image_path),
                    AutoLabelingResult(
                        [], replace=False, flags={"cat": True}
                    ),
                )

            self.assertEqual(_sha256(sidecar), sidecar_before)
            self.assertEqual(sorted(root.rglob("*.json")), [sidecar])

    def test_classifier_dialog_reads_from_database_not_legacy_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "image.png"
            Image.new("RGB", (8, 6)).save(image_path)
            sidecar = _write_legacy_sidecar(
                image_path,
                {"cat": False, "dog": True, "unrelated": True},
            )
            sidecar_before = _sha256(sidecar)
            database, repository = _make_repository(root)
            parent = None
            dialog = None
            try:
                image_id = repository.add_image(
                    "image.png", width=8, height=6
                )
                _seed_annotation(
                    repository,
                    image_id,
                    flags={"cat": True, "dog": False, "unrelated": True},
                )
                parent = QtWidgets.QWidget()
                parent.image_list = [str(image_path)]
                parent.filename = str(image_path)
                parent.image_path = str(image_path)
                parent.image = QImage(str(image_path))
                parent.flag_widget = QtWidgets.QListWidget()
                _fill_flag_widget(
                    parent.flag_widget, ["cat", "dog", "unrelated"]
                )
                parent.canvas = QtWidgets.QWidget()
                parent.canvas.shapes = []
                parent.attributes = {}
                parent.attribute_widget_types = {}
                parent.dataset_repository = repository
                parent.dataset_root = str(root)
                parent.dataset_image_id = image_id
                parent.operator_service = _operator_service()
                parent.output_dir = None
                parent._config = {
                    "auto_save": False,
                    "shortcuts": {},
                    "label_flags": {},
                }
                parent.set_dirty = mock.Mock()

                dialog = ClassifierDialog(parent)
                # Labels come from the flag widget, states from the database;
                # the legacy sidecar's different flags are ignored.
                self.assertEqual(
                    dialog.labels, ["cat", "dog", "unrelated"]
                )
                self.assertEqual(
                    dialog.checkbox_group.get_selected_flags(),
                    {"cat": True, "dog": False, "unrelated": True},
                )

                dialog.switch_to_multilabel()
                dialog.checkbox_group.checkboxes["dog"].setChecked(True)

                annotation = repository.load_annotation(image_id)
                self.assertEqual(
                    annotation.flags,
                    {"cat": True, "dog": True, "unrelated": True},
                )
                self.assertEqual(annotation.editor, "tester")
                self.assertTrue(annotation.modified_at)
                self.assertEqual(
                    [shape["label"] for shape in annotation.shapes],
                    ["existing"],
                )
                self.assertEqual(annotation.tags, ["keep"])
                self.assertEqual(annotation.description, "keep")
                self.assertEqual(annotation.extra, {"custom": 1})
                parent.set_dirty.assert_called()
                # The saved DB flags are now visible to navigation/statistics.
                self.assertTrue(dialog.is_image_labeled(str(image_path)))
            finally:
                if dialog is not None:
                    dialog.close()
                if parent is not None:
                    parent.close()
                    parent.deleteLater()
                database.close()

            self.assertEqual(_sha256(sidecar), sidecar_before)
            self.assertEqual(sorted(root.rglob("*.json")), [sidecar])

    def test_classifier_dialog_without_dataset_refuses_and_writes_no_json(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "image.png"
            Image.new("RGB", (8, 6)).save(image_path)
            sidecar = _write_legacy_sidecar(image_path, {"cat": True})
            sidecar_before = _sha256(sidecar)
            parent = QtWidgets.QWidget()
            parent.image_list = [str(image_path)]
            parent.filename = str(image_path)
            parent.image_path = str(image_path)
            parent.image = QImage(str(image_path))
            parent.flag_widget = QtWidgets.QListWidget()
            _fill_flag_widget(parent.flag_widget, ["cat"])
            parent.canvas = QtWidgets.QWidget()
            parent.canvas.shapes = []
            parent.attributes = {}
            parent.attribute_widget_types = {}
            parent.dataset_repository = None
            parent.dataset_root = None
            parent.dataset_image_id = None
            parent.output_dir = None
            parent._config = {
                "auto_save": False,
                "shortcuts": {},
                "label_flags": {},
            }
            parent.set_dirty = mock.Mock()
            dialog = None
            try:
                dialog = ClassifierDialog(parent)
                # No dataset: the sidecar is not read and nothing is checked.
                self.assertEqual(
                    dialog.checkbox_group.get_selected_flags(), {"cat": False}
                )
                with mock.patch.object(
                    QtWidgets.QMessageBox, "warning"
                ) as warning:
                    dialog.checkbox_group.checkboxes[
                        "cat"
                    ].setChecked(True)
                warning.assert_called_once()
                self.assertIn(
                    "Open a dataset before saving annotations.",
                    warning.call_args.args[2],
                )
                parent.set_dirty.assert_called()
            finally:
                if dialog is not None:
                    dialog.close()
                parent.close()
                parent.deleteLater()

            self.assertEqual(_sha256(sidecar), sidecar_before)
            self.assertEqual(sorted(root.rglob("*.json")), [sidecar])


if __name__ == "__main__":
    unittest.main()
