"""Offscreen tests for the object-edit dialog (LabelDialog, fork.33)."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets

from anylabeling.views.labeling.label_categories import apply_categories
from anylabeling.views.labeling.utils.label_status import LABEL_STATUS_ROLE
from anylabeling.views.labeling.widgets.label_dialog import LabelDialog


class LabelDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
            []
        )

    def setUp(self):
        self.dialog = LabelDialog(labels=["cat"])

    def tearDown(self):
        self.dialog.close()
        self.dialog.deleteLater()
        self.app.processEvents()

    def test_dialog_has_a_window_title(self):
        self.assertEqual(self.dialog.windowTitle(), "Object Edit")

    def test_clicking_the_only_class_fills_the_class_field(self):
        # The single item is already current; currentItemChanged does not
        # fire for a click on the current item, so the click signal must fill
        # the field on its own.
        self.dialog.label_list.setCurrentRow(0)
        self.dialog.edit.clear()

        self.dialog.label_list.itemClicked.emit(
            self.dialog.label_list.item(0)
        )

        self.assertEqual(self.dialog.edit.text(), "cat")

    # -- lifecycle status (fork.85) ------------------------------------
    def apply_rows(self, rows):
        return apply_categories(self.dialog, rows)

    def item(self, name):
        items = self.dialog.label_list.findItems(
            name, QtCore.Qt.MatchFlag.MatchExactly
        )
        self.assertTrue(items, name)
        return items[0]

    def test_disabled_category_is_greyed_out_and_not_selectable(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "old", "status": "disabled"},
            ]
        )

        item = self.item("old")
        self.assertFalse(item.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled)
        self.assertEqual(item.data(LABEL_STATUS_ROLE), "disabled")
        self.assertIn("not available", item.toolTip())

    def test_reserved_category_is_disabled_with_its_own_hint(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "later", "status": "reserved"},
            ]
        )

        item = self.item("later")
        self.assertFalse(item.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled)
        self.assertEqual(item.data(LABEL_STATUS_ROLE), "reserved")
        self.assertIn("Reserved", item.toolTip())

    def test_sorting_keeps_the_status_data(self):
        self.apply_rows(
            [
                {"name": "zzz", "status": "disabled"},
                {"name": "aaa", "status": "enabled"},
            ]
        )

        self.dialog.sort_labels()

        self.assertEqual(
            self.dialog.label_list.item(0).text(), "aaa"
        )
        self.assertEqual(
            self.item("zzz").data(LABEL_STATUS_ROLE), "disabled"
        )
        self.assertFalse(
            self.item("zzz").flags()
            & QtCore.Qt.ItemFlag.ItemIsEnabled
        )

    def test_completion_model_skips_disabled_categories(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "old", "status": "disabled"},
            ]
        )
        model = self.dialog._completion_model

        names = [
            model.index(row, 0).data() for row in range(model.rowCount())
        ]
        self.assertIn("cat", names)
        self.assertNotIn("old", names)

    def test_validate_blocks_a_disabled_category_typed_for_a_new_object(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "old", "status": "disabled"},
            ]
        )
        self.dialog._initial_label = ""
        self.dialog.edit.setText("old")

        with patch.object(
            QtWidgets.QMessageBox, "warning"
        ) as warning:
            self.dialog.validate()

        warning.assert_called_once()
        self.assertFalse(self.dialog.isVisible())
        self.assertNotEqual(
            self.dialog.result(),
            QtWidgets.QDialog.DialogCode.Accepted,
        )

    def test_validate_keeps_an_existing_disabled_category(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "old", "status": "disabled"},
            ]
        )
        self.dialog._initial_label = "old"
        self.dialog.edit.setText("old")

        with patch.object(QtWidgets.QMessageBox, "warning") as warning:
            self.dialog.validate()

        warning.assert_not_called()
        self.assertEqual(
            self.dialog.result(),
            QtWidgets.QDialog.DialogCode.Accepted,
        )


if __name__ == "__main__":
    unittest.main()
