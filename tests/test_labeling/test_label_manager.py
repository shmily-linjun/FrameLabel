"""Tests for the label manager panel hosted by the "Classes" tab."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.widgets.label_manager import (
    REFRESH_DELAY_MS,
    LabelManagerPanel,
)
from anylabeling.views.labeling.widgets.unique_label_qlist_widget import (
    UniqueLabelQListWidget,
)
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    sha256_file,
    write_image,
    write_xlabel_json,
)


def _shape(label, offset=0):
    """Return a valid rectangle shape for one category."""

    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [
            [offset, 0],
            [offset + 4, 0],
            [offset + 4, 4],
            [offset, 4],
        ],
    }


def _make_dataset(root, labels_per_image, name="label-manager"):
    """Create a real temporary dataset plus legacy sidecars beside the images.

    T29 Batch 3a made the dataset database the only annotation store.  The
    legacy ``<image>.json`` files are still written next to the images so the
    tests can prove that category edits never rewrite the source JSON or add
    new sidecars.
    """

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
    repository = DatasetRepository(database)
    images = []
    try:
        for index, labels in enumerate(labels_per_image):
            image = write_image(root / f"{index}.png", (32, 32))
            write_xlabel_json(
                image.with_suffix(".json"),
                {
                    "shapes": [
                        {"label": label, "points": [[0, 0]]}
                        for label in labels
                    ]
                },
            )
            image_id = repository.add_image(
                image.name,
                width=32,
                height=32,
                content_sha256=sha256_file(image),
            )
            repository.save_annotation(
                image_id,
                ImageAnnotation(
                    shapes=[
                        _shape(label, position * 10)
                        for position, label in enumerate(labels)
                    ]
                ),
            )
            images.append(image)
    except Exception:
        database.close()
        raise
    return database, repository, images


class FakeCategoryRepository:
    """Minimal repository surface used by the "Classes" tab."""

    def __init__(self, names, statuses=None):
        self.names = list(names)
        self.statuses = dict(statuses or {})
        self.status_calls = []
        self.deleted = []

    def category_counts(self):
        return [
            {
                "name": name,
                "status": self.statuses.get(name, "enabled"),
                "updated_by": "",
                "updated_at": "",
                "image_count": 1,
                "object_count": 1,
            }
            for name in self.names
        ]

    def set_category_order(self, names):
        names = list(names)
        if not names or any(name not in self.names for name in names):
            return False
        self.names = names
        return True

    def category_usage(self, name):
        return {
            "active_objects": 0,
            "trashed_objects": 0,
            "active_images": 0,
            "trashed_images": 0,
        }

    def set_category_status(self, names, status, updated_by=""):
        names = [name for name in names if name in self.names]
        self.status_calls.append((list(names), status, updated_by))
        for name in names:
            self.statuses[name] = status
        return len(names)

    def delete_categories(self, names, *, delete_objects=False):
        names = [name for name in names if name in self.names]
        self.deleted.extend(names)
        self.delete_objects_calls = getattr(
            self, "delete_objects_calls", []
        ) + [(list(names), delete_objects)]
        self.names = [name for name in self.names if name not in names]
        return {
            "deleted": names,
            "blocked": [],
            "deleted_objects": 0,
        }


class PanelHost(QtWidgets.QWidget):
    """Minimal ``LabelingWidget`` surface used by the panel."""

    def __init__(self, files, repository=None, dataset_root=None):
        super().__init__()
        self.file_list_widget = QtWidgets.QListWidget()
        for path in files:
            self.file_list_widget.addItem(str(path))
        self.unique_label_list = UniqueLabelQListWidget()
        self.label_info = {}
        self.output_dir = None
        self.filename = str(files[0]) if files else None
        self.loaded_file = None
        self.dataset_repository = repository
        self.dataset_root = (
            str(dataset_root) if dataset_root is not None else None
        )
        self.visibility_calls = 0
        self.label_dialog = Mock()

    def _get_rgb_by_label(self, label, skip_label_info=False):
        return (0, 255, 0)

    def apply_label_visibility(self):
        self.visibility_calls += 1

    def _refresh_statistics_if_visible(self):
        pass

    def load_file(self, filename):
        self.loaded_file = filename

    def tr(self, text):
        return text

    def status(self, *_args, **_kwargs):
        pass


class TestLabelManagerPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
            []
        )

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.dataset_root = Path(self.temp.name) / "dataset"
        (
            self.database,
            self.repository,
            self.images,
        ) = _make_dataset(
            self.dataset_root, [["cat", "dog"], ["cat", "dog"]]
        )
        # Legacy sidecar paths, kept to prove the source JSON stays read-only.
        self.paths = [image.with_suffix(".json") for image in self.images]
        self.host = PanelHost(
            self.images,
            repository=self.repository,
            dataset_root=self.dataset_root,
        )
        self.panel = LabelManagerPanel(self.host)
        self.panel.set_editing_enabled(True)
        self.panel.ensure_built()

    def tearDown(self):
        self.panel.close()
        self.host.close()
        self.database.close()
        self.temp.cleanup()

    # -- helpers -------------------------------------------------------
    def row_of(self, label):
        for row in range(self.panel.table.rowCount()):
            if self.panel.table.item(row, 0).text() == label:
                return row
        raise AssertionError(f"{label} row not found")

    def db_labels(self, image):
        """Labels of one image as stored in the dataset database."""

        image = Path(image)
        if image.suffix != ".png":
            image = image.with_suffix(".png")
        row = self.repository.find_image(image.name)
        annotation = self.repository.load_annotation(row["id"])
        return [shape["label"] for shape in annotation.shapes]

    def labels_of(self, path):
        return self.db_labels(path)

    def sidecar_snapshot(self):
        """SHA-256 of every source JSON file below the dataset root."""

        return json_snapshot(self.dataset_root)

    def apply(self, start=1, end=None):
        self.panel.from_input.setValue(start)
        self.panel.to_input.setValue(
            self.panel.to_input.maximum() if end is None else end
        )
        with patch(
            "anylabeling.views.labeling.widgets.label_manager.Popup"
        ):
            self.panel.apply_changes()

    # -- tests ---------------------------------------------------------
    def test_rows_show_categories_of_all_files(self):
        labels = [
            self.panel.table.item(row, 0).text()
            for row in range(self.panel.table.rowCount())
        ]
        self.assertEqual(labels, ["cat", "dog"])
        self.assertEqual(self.panel.from_input.maximum(), 2)
        self.assertEqual(self.panel.to_input.value(), 2)
        # Rows mirror the database vocabulary in export order.
        self.assertEqual(
            [row["name"] for row in self.repository.category_counts()],
            labels,
        )
        # The legacy sidecars exist and were not touched by the table build.
        self.assertEqual(
            sorted(Path(path).name for path in self.sidecar_snapshot()),
            ["0.json", "1.json"],
        )

    def test_range_controls_match_reorder_button_height(self):
        self.assertEqual(self.panel.from_input.height(), 22)
        self.assertEqual(self.panel.to_input.height(), 22)
        self.assertEqual(self.panel.range_button.height(), 22)
        self.assertEqual(self.panel.move_up_button.height(), 22)
        self.assertLessEqual(self.panel.range_button.width(), 48)

    def test_lock_only_updates_session_policy(self):
        before = self.sidecar_snapshot()
        lock = self.panel._checkbox(self.row_of("cat"), self.panel.COL_LOCK)
        lock.setChecked(True)
        self.apply(start=1, end=1)
        self.assertEqual(self.sidecar_snapshot(), before)
        # Session-only policy: the database annotations are unchanged too.
        self.assertEqual(self.db_labels(self.images[0]), ["cat", "dog"])
        self.assertEqual(self.db_labels(self.images[1]), ["cat", "dog"])
        self.assertTrue(self.host.unique_label_list.lock_states["cat"])
        self.assertIsNone(self.host.loaded_file)
        self.assertEqual(self.host.visibility_calls, 1)

    def test_explicit_unlock_does_not_rewrite_json(self):
        before = self.sidecar_snapshot()
        lock = self.panel._checkbox(self.row_of("cat"), self.panel.COL_LOCK)
        lock.setChecked(True)
        lock.setChecked(False)
        self.apply(start=1, end=2)
        self.assertEqual(self.sidecar_snapshot(), before)
        self.assertEqual(self.db_labels(self.images[0]), ["cat", "dog"])
        self.assertEqual(self.db_labels(self.images[1]), ["cat", "dog"])
        self.assertFalse(self.host.unique_label_list.lock_states["cat"])

    def test_rename_applies_only_inside_the_range(self):
        before = self.sidecar_snapshot()
        item = self.panel.table.item(self.row_of("cat"), 0)
        item.setText("feline")
        self.apply(start=1, end=1)
        self.assertEqual(self.labels_of(self.paths[0]), ["feline", "dog"])
        self.assertEqual(self.labels_of(self.paths[1]), ["cat", "dog"])
        self.assertEqual(self.host.loaded_file, self.host.filename)
        self.assertEqual(self.row_labels(), ["cat", "dog", "feline"])
        # Renaming writes the database only; the source JSON stays read-only.
        self.assertEqual(self.sidecar_snapshot(), before)

    def test_rename_is_applied_to_every_row_in_the_range(self):
        before = self.sidecar_snapshot()
        item = self.panel.table.item(self.row_of("dog"), 0)
        item.setText("hound")
        self.apply(start=1, end=2)
        for path in self.paths:
            self.assertEqual(self.labels_of(path), ["cat", "hound"])
        # Every object was renamed, so the old category row is dropped.
        self.assertEqual(self.row_labels(), ["cat", "hound"])
        self.assertEqual(self.sidecar_snapshot(), before)

    def test_delete_applies_only_inside_the_range(self):
        before = self.sidecar_snapshot()
        delete = self.panel._checkbox(self.row_of("dog"), self.panel.COL_DELETE)
        delete.setChecked(True)
        self.apply(start=1, end=1)
        self.assertEqual(self.labels_of(self.paths[0]), ["cat"])
        self.assertEqual(self.labels_of(self.paths[1]), ["cat", "dog"])
        # One image still uses "dog", so the category stays in the vocabulary.
        self.assertEqual(self.row_labels(), ["cat", "dog"])
        self.assertEqual(self.sidecar_snapshot(), before)

    def test_duplicate_rename_is_rejected_without_writing(self):
        before = self.sidecar_snapshot()
        db_before = [self.db_labels(image) for image in self.images]
        item = self.panel.table.item(self.row_of("cat"), 0)
        item.setText("dog")
        self.apply(start=1, end=2)
        self.assertEqual(self.sidecar_snapshot(), before)
        self.assertEqual(
            [self.db_labels(image) for image in self.images], db_before
        )
        # The rejected edit only lived in the table cell; a rebuild restores
        # the database vocabulary.
        self.panel.invalidate()
        self.panel.ensure_built()
        self.assertEqual(self.row_labels(), ["cat", "dog"])

    def test_empty_rename_is_rejected(self):
        before = self.sidecar_snapshot()
        db_before = [self.db_labels(image) for image in self.images]
        item = self.panel.table.item(self.row_of("cat"), 0)
        item.setText("   ")
        self.apply(start=1, end=2)
        # Empty text is read back as "no rename", not as a DB/JSON write.
        self.assertEqual(self.sidecar_snapshot(), before)
        self.assertEqual(
            [self.db_labels(image) for image in self.images], db_before
        )

    def test_apply_requires_logged_in_operator(self):
        before = self.sidecar_snapshot()
        db_before = [self.db_labels(image) for image in self.images]
        self.panel.set_editing_enabled(False)
        item = self.panel.table.item(self.row_of("cat"), 0)
        item.setText("feline")
        self.apply(start=1, end=2)
        self.assertEqual(self.sidecar_snapshot(), before)
        self.assertEqual(
            [self.db_labels(image) for image in self.images], db_before
        )
        self.assertIsNone(self.host.loaded_file)

    def test_delete_disables_category_editing(self):
        self.panel.resize(600, 300)
        self.panel.show()
        self.app.processEvents()
        row = self.row_of("cat")
        checkbox = self.panel._checkbox(row, self.panel.COL_DELETE)
        container = self.panel.table.cellWidget(row, self.panel.COL_DELETE)
        self.assertTrue(checkbox.icon().isNull())
        self.assertLessEqual(
            abs(
                checkbox.geometry().center().x()
                - container.rect().center().x()
            ),
            1,
        )
        checkbox.setChecked(True)
        item = self.panel.table.item(row, 0)
        self.assertFalse(item.flags() & QtCore.Qt.ItemFlag.ItemIsEditable)

    def test_selected_label_returns_current_category(self):
        self.panel.table.setCurrentCell(self.row_of("dog"), 0)
        self.assertEqual(self.panel.selected_label(), "dog")
        self.panel._checkbox(self.row_of("dog"), self.panel.COL_DELETE).setChecked(True)
        self.assertIsNone(self.panel.selected_label())

    def test_invalidate_rebuilds_after_new_label(self):
        before = self.sidecar_snapshot()
        # A new object/category stored in the database must show up after the
        # panel is invalidated and rebuilt.
        image = self.repository.find_image("0.png")
        annotation = self.repository.load_annotation(image["id"])
        annotation.shapes.append(_shape("bird", 40))
        self.repository.save_annotation(image["id"], annotation)
        self.panel.invalidate()
        self.panel.ensure_built()
        self.assertEqual(self.panel.table.rowCount(), 3)
        self.assertEqual(self.row_labels(), ["cat", "dog", "bird"])
        self.assertEqual(self.sidecar_snapshot(), before)

    # -- database order ------------------------------------------------
    def row_labels(self):
        return [
            self.panel.table.item(row, 0).text()
            for row in range(self.panel.table.rowCount())
        ]

    def test_rows_follow_the_database_category_order(self):
        self.host.dataset_repository = FakeCategoryRepository(
            ["dog", "cat"]
        )
        self.panel.invalidate()
        self.panel.ensure_built()
        self.assertEqual(self.row_labels(), ["dog", "cat"])

    def test_switching_dataset_rebuilds_without_an_invalidate(self):
        self.host.dataset_repository = FakeCategoryRepository(["first"])
        self.panel.ensure_built()
        self.assertEqual(self.row_labels(), ["first"])

        # A different repository object represents another dataset; the
        # panel must not keep the previous rows just because the file list and
        # the dirty flag look unchanged (fork.92).
        self.host.dataset_repository = FakeCategoryRepository(["second"])
        self.panel.ensure_built()

        self.assertEqual(self.row_labels(), ["second"])

    def test_categories_without_objects_are_listed(self):
        repository = FakeCategoryRepository(["cat", "dog"])
        repository.category_counts = lambda: [
            {"name": "cat", "object_count": 2},
            {"name": "dog", "object_count": 0},
        ]
        self.host.dataset_repository = repository
        self.panel.invalidate()
        self.panel.ensure_built()
        self.assertEqual(self.row_labels(), ["cat", "dog"])

    def test_batch_import_appends_categories(self):
        class Repository:
            def __init__(self):
                self.names = ["cat"]

            def category_counts(self):
                return [
                    {"name": name, "object_count": 0}
                    for name in self.names
                ]

            def ensure_category(self, name):
                if name not in self.names:
                    self.names.append(name)

        repository = Repository()
        self.host.dataset_repository = repository
        self.panel.invalidate()
        self.panel.ensure_built()
        from unittest.mock import patch

        with patch.object(
            QtWidgets.QInputDialog,
            "getMultiLineText",
            return_value=("dog, 猫\ndog", True),
        ), patch(
            "anylabeling.views.labeling.widgets.label_manager.Popup"
        ):
            self.panel.import_categories()
        self.assertEqual(repository.names, ["cat", "dog", "猫"])
        self.assertEqual(self.row_labels(), ["cat", "dog", "猫"])

    def test_move_up_persists_the_new_order(self):
        repository = FakeCategoryRepository(["cat", "dog"])
        self.host.dataset_repository = repository
        self.panel.invalidate()
        self.panel.ensure_built()
        self.panel.table.setCurrentCell(self.row_of("dog"), 0)
        self.assertTrue(self.panel.move_up_button.isEnabled())
        self.panel.move_up_button.click()
        self.assertEqual(repository.names, ["dog", "cat"])
        self.assertEqual(self.row_labels(), ["dog", "cat"])
        self.assertEqual(self.panel._selected_category(), "dog")

    def test_move_down_persists_the_new_order(self):
        repository = FakeCategoryRepository(["cat", "dog"])
        self.host.dataset_repository = repository
        self.panel.invalidate()
        self.panel.ensure_built()
        self.panel.table.setCurrentCell(self.row_of("cat"), 0)
        self.panel.move_down_button.click()
        self.assertEqual(repository.names, ["dog", "cat"])
        self.assertEqual(self.row_labels(), ["dog", "cat"])

    def test_reorder_requires_a_dataset_database(self):
        # With the dataset database the selected row can be moved.
        self.panel.table.setCurrentCell(self.row_of("dog"), 0)
        self.assertTrue(self.panel.move_up_button.isEnabled())

        # Rows stay visible without a repository, but there is no authority
        # for the category order, so the buttons explain why they are off.
        self.host.dataset_repository = None
        self.panel.table.setCurrentCell(self.row_of("cat"), 0)
        self.assertEqual(self.row_labels(), ["cat", "dog"])
        self.assertFalse(self.panel.move_up_button.isEnabled())
        self.assertFalse(self.panel.move_down_button.isEnabled())
        self.assertIn(
            "dataset database",
            self.panel.move_up_button.toolTip(),
        )
        self.panel.move_up_button.click()
        self.assertEqual(self.row_labels(), ["cat", "dog"])

    # -- lifecycle status and batch actions (fork.85) ------------------
    def use_repository(self, names, statuses=None):
        repository = FakeCategoryRepository(names, statuses)
        self.host.dataset_repository = repository
        self.panel.invalidate()
        self.panel.ensure_built()
        return repository

    def status_cells(self):
        return [
            self.panel.table.item(row, self.panel.COL_STATUS).text()
            for row in range(self.panel.table.rowCount())
        ]

    def test_status_column_follows_the_repository_rows(self):
        self.use_repository(["cat", "dog"], {"dog": "disabled"})

        self.assertEqual(self.status_cells(), ["Enabled", "Disabled"])

    def test_status_cells_use_the_status_colour(self):
        self.use_repository(["cat", "dog"], {"dog": "disabled"})
        from anylabeling.views.labeling.utils.label_status import (
            status_color,
        )

        item = self.panel.table.item(self.row_of("dog"), self.panel.COL_STATUS)
        self.assertEqual(
            item.foreground().color().name().lower(),
            status_color("disabled").lower(),
        )

    def test_batch_disable_writes_the_status_and_the_operator(self):
        repository = self.use_repository(["cat", "dog"])
        with patch.object(QtWidgets.QMessageBox, "information"):
            self.panel._apply_status(["cat", "dog"], "disabled")

        self.assertEqual(
            repository.status_calls, [(["cat", "dog"], "disabled", "")]
        )
        self.assertEqual(repository.statuses, {"cat": "disabled", "dog": "disabled"})
        self.assertEqual(self.status_cells(), ["Disabled", "Disabled"])

    def test_reserved_status_is_rendered_and_not_annotatable(self):
        self.use_repository(["cat"], {"cat": "reserved"})
        self.panel.table.setCurrentCell(self.row_of("cat"), 0)

        self.assertEqual(self.status_cells(), ["Reserved"])
        self.assertIsNone(self.panel.selected_label())

    def test_disable_warns_when_objects_still_use_the_category(self):
        repository = self.use_repository(["cat"])
        repository.category_usage = lambda name: {
            "active_objects": 3,
            "trashed_objects": 0,
            "active_images": 2,
            "trashed_images": 0,
        }
        with patch.object(
            QtWidgets.QMessageBox, "information"
        ) as information:
            self.panel._apply_status(["cat"], "disabled")

        information.assert_called_once()
        message = information.call_args.args[2]
        self.assertIn("still have objects", message)
        self.assertIn("Disabling", message)

    def test_batch_delete_with_objects_deletes_after_confirmation(self):
        repository = self.use_repository(["cat", "dog"])
        repository.category_usage = lambda name: {
            "active_objects": 1,
            "trashed_objects": 0,
            "active_images": 1,
            "trashed_images": 0,
        }
        with patch.object(
            QtWidgets.QMessageBox, "question",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ) as question, patch(
            "anylabeling.views.labeling.widgets.label_manager.Popup"
        ):
            self.panel._delete_categories(["cat"])

        # fork.86: a confirmed delete removes the category and its objects.
        self.assertIn("active objects", question.call_args.args[2])
        self.assertEqual(repository.delete_objects_calls, [(["cat"], True)])
        self.assertEqual(repository.deleted, ["cat"])
        self.assertEqual(self.row_labels(), ["dog"])

    def test_batch_delete_with_objects_can_be_cancelled(self):
        repository = self.use_repository(["cat"])
        repository.category_usage = lambda name: {
            "active_objects": 2,
            "trashed_objects": 1,
            "active_images": 2,
            "trashed_images": 1,
        }
        with patch.object(
            QtWidgets.QMessageBox, "question",
            return_value=QtWidgets.QMessageBox.StandardButton.No,
        ) as question:
            self.panel._delete_categories(["cat"])

        self.assertIn("recycle bin", question.call_args.args[2])
        self.assertEqual(repository.deleted, [])
        self.assertEqual(self.row_labels(), ["cat"])

    def test_batch_delete_removes_empty_categories_after_confirmation(self):
        repository = self.use_repository(["cat", "dog"])
        with patch.object(
            QtWidgets.QMessageBox, "question",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ), patch(
            "anylabeling.views.labeling.widgets.label_manager.Popup"
        ):
            self.panel._delete_categories(["cat"])

        self.assertEqual(repository.deleted, ["cat"])
        self.assertEqual(repository.delete_objects_calls, [(["cat"], True)])
        self.assertEqual(self.row_labels(), ["dog"])

    def test_batch_delete_cancelled_keeps_the_categories(self):
        repository = self.use_repository(["cat"])
        with patch.object(
            QtWidgets.QMessageBox, "question",
            return_value=QtWidgets.QMessageBox.StandardButton.No,
        ):
            self.panel._delete_categories(["cat"])

        self.assertEqual(repository.deleted, [])
        self.assertEqual(self.row_labels(), ["cat"])


class TestLabelManagerLiveRefresh(unittest.TestCase):
    """The visible "Classes" tab follows category changes without a click."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
            []
        )

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.dataset_root = Path(self.temp.name) / "dataset"
        (
            self.database,
            self.repository,
            self.images,
        ) = _make_dataset(self.dataset_root, [["cat"], ["cat"]])
        self.image = self.images[0]
        self.host = PanelHost(
            self.images,
            repository=self.repository,
            dataset_root=self.dataset_root,
        )
        self.host.right_tabs = QtWidgets.QTabWidget()
        self.host.right_tabs.addTab(QtWidgets.QWidget(), "Objects")
        # Match the real workspace: the panel sits inside a rounded container
        # that is the tab page, so visibility must follow the ancestor chain.
        self.page = QtWidgets.QWidget()
        page_layout = QtWidgets.QVBoxLayout(self.page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        self.panel = LabelManagerPanel(self.host)
        page_layout.addWidget(self.panel)
        self.host.right_tabs.addTab(self.page, "Classes")
        self.host.right_tabs.setCurrentWidget(self.page)
        self.panel.set_editing_enabled(True)
        self.panel.ensure_built()

    def tearDown(self):
        self.panel.close()
        self.host.close()
        self.database.close()
        self.temp.cleanup()

    def write_labels(self, labels):
        """Store the labels of the first image in the dataset database."""

        image = self.repository.find_image(self.image.name)
        self.repository.save_annotation(
            image["id"],
            ImageAnnotation(
                shapes=[
                    _shape(label, position * 10)
                    for position, label in enumerate(labels)
                ]
            ),
        )

    def labels_of_table(self):
        return [
            self.panel.table.item(row, 0).text()
            for row in range(self.panel.table.rowCount())
        ]

    def test_visible_tab_refreshes_after_a_category_change(self):
        before = json_snapshot(self.dataset_root)
        self.write_labels(["cat", "dog"])
        self.panel.invalidate()
        QTest.qWait(REFRESH_DELAY_MS + 120)
        self.app.processEvents()
        self.assertEqual(self.labels_of_table(), ["cat", "dog"])
        self.assertEqual(json_snapshot(self.dataset_root), before)

    def test_hidden_tab_only_refreshes_when_activated(self):
        before = json_snapshot(self.dataset_root)
        self.write_labels(["cat", "dog"])
        self.host.right_tabs.setCurrentIndex(0)
        self.panel.invalidate()
        QTest.qWait(REFRESH_DELAY_MS + 120)
        self.app.processEvents()
        self.assertEqual(self.labels_of_table(), ["cat"])
        self.panel.ensure_built()
        self.assertEqual(self.labels_of_table(), ["cat", "dog"])
        self.assertEqual(json_snapshot(self.dataset_root), before)

    def test_live_refresh_keeps_the_selected_range(self):
        self.panel.from_input.setValue(1)
        self.panel.to_input.setValue(1)
        self.write_labels(["cat", "dog"])
        self.panel.invalidate()
        self.panel.flush_refresh()
        self.assertEqual(self.panel.from_input.value(), 1)
        self.assertEqual(self.panel.to_input.value(), 1)
        self.assertEqual(self.labels_of_table(), ["cat", "dog"])


if __name__ == "__main__":
    unittest.main()
