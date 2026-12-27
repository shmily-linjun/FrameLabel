import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image
from PyQt6 import QtGui

from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
# T29 Batch 4: ``visualization`` imports ``LabelFile`` lazily inside
# ``_load_qimage``, so importing ``label_file`` first no longer triggers the
# old ``utils``/``visualization`` circular import.
from anylabeling.views.labeling.utils.batch import save_auto_labeling_result
from anylabeling.views.labeling.label_file import LabelFile
from anylabeling.views.labeling.auto_labeling_handoff import AutoLabelingHandoff
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.utils.image_tags import (
    normalize_image_tag,
    normalize_image_tags,
)


def make_batch_host(directory, *, tags=(), flags=None, description=""):
    """Create a dataset-backed host for ``save_auto_labeling_result``."""

    root = Path(directory) / "dataset"
    root.mkdir()
    image_path = root / "image.png"
    Image.new("RGB", (8, 6)).save(image_path)
    database = DatasetDatabase.create(
        root / "xanylabeling.db", name="image-tags-test"
    )
    repository = DatasetRepository(database)
    image_id = repository.add_image("image.png", width=8, height=6)
    repository.save_annotation(
        image_id,
        ImageAnnotation(
            tags=list(tags),
            flags=dict(flags or {}),
            description=description,
            split="val",
        ),
    )
    host = SimpleNamespace(
        dataset_repository=repository,
        dataset_root=str(root),
        output_dir=None,
        _config={"store_data": False},
        operator_service=SimpleNamespace(
            session=SimpleNamespace(operator_name="bob")
        ),
        auto_labeling_widget=SimpleNamespace(
            model_manager=SimpleNamespace(
                loaded_model_config={
                    "type": "classification",
                    "name": "cls-model",
                    "model": None,
                }
            ),
            initial_preserve_annotations_state=False,
        ),
    )
    return database, repository, image_id, image_path, host


class ImageTagsTest(unittest.TestCase):
    def test_normalize_tag_text(self):
        self.assertEqual(normalize_image_tag("  street  "), "street")
        self.assertEqual(normalize_image_tag("标签"), "标签")
        self.assertIsNone(normalize_image_tag(""))
        self.assertIsNone(normalize_image_tag("a\nb"))
        self.assertIsNone(normalize_image_tag(1))

    def test_normalize_tag_list(self):
        value = [" car ", "car", "Car", "", "a\nb", 1, "street"]
        self.assertEqual(normalize_image_tags(value), ["car", "Car", "street"])

    def test_auto_labeling_result_tags_are_optional(self):
        self.assertIsNone(AutoLabelingResult([]).tags)
        self.assertEqual(AutoLabelingResult([], tags=[]).tags, [])

    def test_label_file_normalizes_tags_and_preserves_other_data(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = os.path.join(directory, "image.png")
            label_path = os.path.join(directory, "image.json")
            Image.new("RGB", (8, 6)).save(image_path)
            data = {
                "version": "4.0.0",
                "flags": {"reviewed": True},
                "shapes": [],
                "imagePath": "image.png",
                "imageData": None,
                "imageHeight": 6,
                "imageWidth": 8,
                "description": "unchanged",
                "tags": [" car ", "car", "Car", None],
                "custom": {"value": 1},
            }
            with open(label_path, "w", encoding="utf-8") as stream:
                json.dump(data, stream)

            with mock.patch(
                "anylabeling.views.labeling.utils.image_tags.logger.warning"
            ) as warning:
                label_file = LabelFile(label_path)

            self.assertEqual(label_file.other_data["tags"], ["car", "Car"])
            self.assertEqual(label_file.other_data["description"], "unchanged")
            self.assertEqual(label_file.other_data["custom"], {"value": 1})
            self.assertEqual(label_file.flags, {"reviewed": True})
            warning.assert_called_once()

    def test_label_file_accepts_invalid_tags_field(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = os.path.join(directory, "image.png")
            label_path = os.path.join(directory, "image.json")
            Image.new("RGB", (8, 6)).save(image_path)
            data = {
                "version": "4.0.0",
                "flags": {},
                "shapes": [],
                "imagePath": "image.png",
                "imageData": None,
                "imageHeight": 6,
                "imageWidth": 8,
                "tags": "car",
            }
            with open(label_path, "w", encoding="utf-8") as stream:
                json.dump(data, stream)

            label_file = LabelFile(label_path)

            self.assertIn("tags", label_file.other_data)
            self.assertEqual(label_file.other_data["tags"], [])

    def test_tag_only_empty_list_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = os.path.join(directory, "image.png")
            label_path = os.path.join(directory, "image.json")
            Image.new("RGB", (8, 6)).save(image_path)

            # T29 Batch 4 removed LabelFile.save: build the legacy XLABEL
            # input directly and only exercise the read-only load path.
            data = {
                "version": "4.0.0",
                "flags": {"reviewed": False},
                "shapes": [],
                "imagePath": "image.png",
                "imageData": None,
                "imageHeight": 6,
                "imageWidth": 8,
                "tags": [],
                "custom": "keep",
            }
            with open(label_path, "w", encoding="utf-8") as stream:
                json.dump(data, stream)

            loaded = LabelFile(label_path)

            self.assertEqual(loaded.shapes, [])
            self.assertEqual(loaded.other_data["tags"], [])
            self.assertEqual(loaded.other_data["custom"], "keep")
            self.assertEqual(loaded.flags, {"reviewed": False})


class ImageTagsLabelingWidgetTest(unittest.TestCase):
    def make_widget(self, tags_marker=True):
        other_data = {"description": "keep"}
        if tags_marker:
            other_data["tags"] = ["person"]
        return SimpleNamespace(
            image=True,
            image_path="/tmp/image.png",
            filename="/tmp/image.png",
            canvas=SimpleNamespace(shapes=[], relations=[]),
            label_list=mock.Mock(),
            load_shapes=mock.Mock(),
            other_data=other_data,
            image_tags_widget=mock.Mock(),
            files=mock.Mock(),
            set_dirty=mock.Mock(),
            shape_text_edit=mock.Mock(),
            shape_text_label=mock.Mock(),
            tr=lambda text: text,
        )

    def test_equal_auto_tags_do_not_mark_dirty(self):
        widget = self.make_widget()
        result = AutoLabelingResult([], replace=False, tags=[" person "])

        AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(result)

        self.assertEqual(widget.other_data["tags"], ["person"])
        widget.image_tags_widget.set_tags.assert_called_once_with(["person"])
        # Tags are no longer mirrored into the file table; the attributes tab
        # is the only place they are shown.
        widget.files.set_row_tags.assert_not_called()
        widget.set_dirty.assert_not_called()

    def test_auto_shapes_mark_dirty_before_saving(self):
        for replace in (False, True):
            with self.subTest(replace=replace):
                widget = self.make_widget()
                result = AutoLabelingResult([object()], replace=replace)

                AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(result)

                widget.set_dirty.assert_called_once_with()

    def test_auto_replacement_removing_shapes_marks_dirty(self):
        widget = self.make_widget()
        widget.canvas.shapes = [SimpleNamespace(locked=False, other_data={})]

        AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(
            AutoLabelingResult([], replace=True)
        )

        widget.set_dirty.assert_called_once_with()

    def test_show_image_tags_editor_opens_the_attributes_tab(self):
        widget = SimpleNamespace(
            show_right_tab=mock.Mock(),
            image_tags_widget=mock.Mock(),
        )

        LabelingWidget.show_image_tags_editor(widget)

        widget.show_right_tab.assert_called_once_with("flags")
        widget.image_tags_widget.setFocus.assert_called_once_with()
    def test_batch_result_replaces_tags_without_changing_other_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            database, repository, image_id, image_path, host = (
                make_batch_host(
                    directory,
                    tags=["old"],
                    flags={"reviewed": True},
                    description="keep",
                )
            )
            try:
                sidecar = image_path.with_suffix(".json")
                sidecar.write_text(
                    json.dumps(
                        {
                            "description": "sidecar",
                            "tags": ["sidecar"],
                        }
                    ),
                    encoding="utf-8",
                )
                before = sidecar.read_text(encoding="utf-8")

                save_auto_labeling_result(
                    host,
                    str(image_path),
                    AutoLabelingResult(
                        [],
                        replace=False,
                        tags=[" street ", "street", "Car"],
                    ),
                )

                loaded = repository.load_annotation(image_id)
                self.assertEqual(loaded.tags, ["street", "Car"])
                self.assertEqual(loaded.flags, {"reviewed": True})
                self.assertEqual(loaded.description, "keep")
                self.assertEqual(loaded.split, "val")
                self.assertEqual(loaded.editor, "bob")
                # The batch path writes the database and never the sidecar.
                self.assertEqual(
                    sidecar.read_text(encoding="utf-8"), before
                )
            finally:
                database.close()

    def test_batch_result_with_none_tags_preserves_tags(self):
        with tempfile.TemporaryDirectory() as directory:
            database, repository, image_id, image_path, host = (
                make_batch_host(
                    directory,
                    tags=["keep"],
                    flags={},
                    description="",
                )
            )
            try:
                save_auto_labeling_result(
                    host,
                    str(image_path),
                    AutoLabelingResult([], replace=False),
                )

                loaded = repository.load_annotation(image_id)
                self.assertEqual(loaded.tags, ["keep"])
                self.assertEqual(loaded.flags, {})
                self.assertEqual(loaded.description, "")
                self.assertFalse(image_path.with_suffix(".json").exists())
            finally:
                database.close()

    def test_empty_auto_tags_create_field_and_mark_dirty(self):
        widget = self.make_widget(tags_marker=False)
        result = AutoLabelingResult([], replace=False, tags=[])

        AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(result)

        self.assertEqual(widget.other_data["tags"], [])
        self.assertEqual(widget.other_data["description"], "keep")
        widget.set_dirty.assert_called_once_with()

    def test_none_auto_tags_preserve_existing_field(self):
        widget = self.make_widget()
        result = AutoLabelingResult([], replace=False)

        AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(result)

        self.assertEqual(widget.other_data["tags"], ["person"])
        widget.image_tags_widget.set_tags.assert_not_called()
        widget.set_dirty.assert_called_once_with()

    def test_stale_auto_tags_are_ignored(self):
        widget = self.make_widget()
        result = AutoLabelingResult(
            [],
            replace=False,
            image_path="/tmp/another.png",
            tags=["street"],
        )

        AutoLabelingHandoff(widget).new_shapes_from_auto_labeling(result)

        self.assertEqual(widget.other_data["tags"], ["person"])
        widget.image_tags_widget.set_tags.assert_not_called()
        widget.set_dirty.assert_not_called()

    def test_image_tag_colors_use_shape_manual_and_stable_priorities(self):
        shape = SimpleNamespace(
            label="shape", line_color=QtGui.QColor(1, 2, 3)
        )
        widget = SimpleNamespace(
            canvas=SimpleNamespace(shapes=[shape]),
            _config={"label_colors": {"manual": [4, 5, 6]}},
        )

        shape_color = LabelingWidget._get_rgb_by_image_tag(widget, "shape")
        manual_color = LabelingWidget._get_rgb_by_image_tag(widget, "manual")
        stable_color = LabelingWidget._get_rgb_by_image_tag(widget, "stable")

        self.assertEqual(shape_color, (1, 2, 3))
        self.assertEqual(manual_color, (4, 5, 6))
        self.assertEqual(
            stable_color,
            LabelingWidget._get_rgb_by_image_tag(widget, "stable"),
        )

        formerly_colliding_tags = [
            "almond",
            "container",
            "lunch",
            "plastic",
            "food",
            "fruit",
            "tray",
            "vegetable",
        ]
        fallback_colors = {
            LabelingWidget._get_rgb_by_image_tag(widget, tag)
            for tag in formerly_colliding_tags
        }
        self.assertEqual(len(fallback_colors), len(formerly_colliding_tags))


if __name__ == "__main__":
    unittest.main()
