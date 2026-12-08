"""Offscreen tests for the object-edit dialog (LabelDialog, fork.33)."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets

from anylabeling.views.labeling.label_categories import apply_categories
from anylabeling.views.labeling.utils.label_status import (
    LABEL_ID_ROLE,
    LABEL_STATUS_ROLE,
)
from anylabeling.views.labeling.widgets.label_dialog import LabelDialog
from anylabeling.views.labeling.widgets.label_status_delegate import (
    LabelStatusDelegate,
)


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

    # -- database order (fork.87) --------------------------------------
    def test_dataset_order_ignores_the_sort_labels_setting(self):
        self.assertTrue(self.dialog._sort_labels)

        self.dialog.set_dataset_labels(["zzz", "aaa"])

        self.assertEqual(
            [
                self.dialog.label_list.item(row).text()
                for row in range(self.dialog.label_list.count())
            ],
            ["zzz", "aaa"],
        )
        self.assertTrue(self.dialog._dataset_order)

    def test_plain_labels_clear_the_dataset_order_and_ids(self):
        self.dialog.set_dataset_labels(["db_category"])

        self.dialog.set_dataset_labels(["cfg_b", "cfg_a"], dataset_order=False)

        self.assertEqual(
            [
                self.dialog.label_list.item(row).text()
                for row in range(self.dialog.label_list.count())
            ],
            ["cfg_a", "cfg_b"],
        )
        self.assertFalse(self.dialog._dataset_order)
        self.assertEqual(self.dialog._category_order, [])
        self.assertEqual(
            [
                self.dialog.label_list.item(row).data(LABEL_ID_ROLE)
                for row in range(self.dialog.label_list.count())
            ],
            [None, None],
        )

    def test_new_history_label_appends_instead_of_resorting(self):
        apply_categories(
            self.dialog,
            [
                {"name": "zzz", "status": "enabled"},
                {"name": "aaa", "status": "enabled"},
            ],
            sort=False,
        )

        self.dialog.add_label_history("mmm")

        self.assertEqual(
            [
                self.dialog.label_list.item(row).text()
                for row in range(self.dialog.label_list.count())
            ],
            ["zzz", "aaa", "mmm"],
        )

    # -- numeric category jump (fork.86) -------------------------------
    def test_numeric_jump_highlights_candidate_without_rewriting_text(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "dog", "status": "enabled"},
            ]
        )
        self.dialog.edit.setText("2")

        self.dialog._on_edit_text_edited("2")

        self.assertEqual(self.dialog.edit.text(), "2")
        self.assertTrue(self.dialog._numeric_mode)
        self.assertEqual(self.dialog._numeric_candidate, "dog")
        self.assertIn("press Enter", self.dialog.numeric_hint.text())
        self.assertEqual(
            self.dialog.label_list.currentItem().text(), "dog"
        )
        self.assertEqual(
            self.dialog.edit.completer().model().rowCount(), 0
        )

    def test_numeric_jump_enter_fills_the_category_name(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "dog", "status": "enabled"},
            ]
        )
        self.dialog.edit.setText("2")
        self.dialog._on_edit_text_edited("2")

        self.assertTrue(self.dialog._commit_numeric_candidate())

        self.assertEqual(self.dialog.edit.text(), "dog")
        self.assertFalse(self.dialog._numeric_mode)
        self.assertEqual(self.dialog.numeric_hint.text(), "")
        self.assertGreater(
            self.dialog.edit.completer().model().rowCount(), 0
        )

    def test_numeric_jump_unknown_number_is_not_accepted(self):
        self.apply_rows([{"name": "cat", "status": "enabled"}])
        self.dialog.edit.setText("99")

        self.dialog._on_edit_text_edited("99")

        self.assertIn("No category", self.dialog.numeric_hint.text())
        self.assertTrue(self.dialog._commit_numeric_candidate())
        self.assertEqual(self.dialog.edit.text(), "99")
        self.dialog.validate()
        self.assertNotEqual(
            self.dialog.result(),
            QtWidgets.QDialog.DialogCode.Accepted,
        )

    def test_numeric_jump_rejects_a_disabled_number(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "old", "status": "disabled"},
            ]
        )
        self.dialog.edit.setText("2")

        self.dialog._on_edit_text_edited("2")

        self.assertIn("not available", self.dialog.numeric_hint.text())
        self.assertIsNone(self.dialog._numeric_candidate)
        self.assertTrue(self.dialog._commit_numeric_candidate())
        self.assertEqual(self.dialog.edit.text(), "2")

    def test_numeric_jump_follows_the_current_category_order(self):
        self.apply_rows(
            [
                {"name": "cat", "status": "enabled"},
                {"name": "dog", "status": "enabled"},
            ]
        )
        self.dialog.set_category_order(["dog", "cat"])
        self.dialog.edit.setText("1")

        self.dialog._on_edit_text_edited("1")

        self.assertEqual(self.dialog._numeric_candidate, "dog")
        self.assertIn("dog", self.dialog.numeric_hint.text())

    # -- prefix candidates and painted ids (fork.91) -------------------
    def test_startswith_completion_uses_a_popup(self):
        completer = self.dialog.edit.completer()
        self.assertEqual(
            completer.completionMode(),
            QtWidgets.QCompleter.CompletionMode.PopupCompletion,
        )
        self.assertTrue(
            completer.filterMode()
            & QtCore.Qt.MatchFlag.MatchStartsWith
        )

    def test_tab_cycles_the_classes_sharing_the_prefix(self):
        apply_categories(
            self.dialog,
            [
                {"name": "blackline", "status": "enabled"},
                {"name": "blackdot", "status": "enabled"},
                {"name": "blackspot", "status": "enabled"},
                {"name": "white", "status": "enabled"},
            ],
            sort=False,
        )
        self.dialog.edit.setText("black")

        self.assertTrue(self.dialog._cycle_tab_candidate())
        self.assertEqual(self.dialog.edit.text(), "blackline")
        self.assertTrue(self.dialog._cycle_tab_candidate())
        self.assertEqual(self.dialog.edit.text(), "blackdot")
        self.assertTrue(self.dialog._cycle_tab_candidate())
        self.assertEqual(self.dialog.edit.text(), "blackspot")
        self.assertTrue(self.dialog._cycle_tab_candidate(True))
        self.assertEqual(self.dialog.edit.text(), "blackdot")
        self.assertIn("2/3", self.dialog.numeric_hint.text())

    def test_tab_skips_non_enabled_classes(self):
        apply_categories(
            self.dialog,
            [
                {"name": "blackline", "status": "enabled"},
                {"name": "blackdot", "status": "disabled"},
                {"name": "blackspot", "status": "reserved"},
            ],
            sort=False,
        )
        self.dialog.edit.setText("black")

        self.assertTrue(self.dialog._cycle_tab_candidate())
        self.assertEqual(self.dialog.edit.text(), "blackline")
        # The only other black* classes are disabled/reserved, so once the
        # exact single match is in the field Tab stops consuming the key.
        self.assertFalse(self.dialog._cycle_tab_candidate())
        self.assertEqual(self.dialog.edit.text(), "blackline")

    def test_painted_ids_follow_the_classes_tab_order(self):
        apply_categories(
            self.dialog,
            [
                {"name": "blackline", "status": "enabled"},
                {"name": "blackdot", "status": "enabled"},
                {"name": "blackspot", "status": "enabled"},
            ],
            sort=False,
        )
        self.assertEqual(
            [
                self.dialog.label_list.item(row).data(LABEL_ID_ROLE)
                for row in range(3)
            ],
            [1, 2, 3],
        )

        self.dialog.set_category_order(
            ["blackspot", "blackline", "blackdot"]
        )

        self.assertEqual(
            [
                self.dialog.label_list.item(row).data(LABEL_ID_ROLE)
                for row in range(3)
            ],
            [2, 3, 1],
        )

    def test_painted_ids_are_absent_without_a_dataset_order(self):
        dialog = LabelDialog(labels=["cat", "dog"])
        try:
            self.assertEqual(
                [
                    dialog.label_list.item(row).data(LABEL_ID_ROLE)
                    for row in range(2)
                ],
                [None, None],
            )
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_id_column_increases_the_delegate_width(self):
        items = QtWidgets.QListWidget()
        item = QtWidgets.QListWidgetItem("blackline")
        items.addItem(item)
        option = QtWidgets.QStyleOptionViewItem()
        option.font = self.app.font()
        option.widget = items
        delegate = LabelStatusDelegate()

        without_id = delegate.sizeHint(
            option, items.model().index(0, 0)
        )
        item.setData(LABEL_ID_ROLE, 12)
        with_id = delegate.sizeHint(option, items.model().index(0, 0))

        self.assertGreater(with_id.width(), without_id.width())
        items.close()
        items.deleteLater()


if __name__ == "__main__":
    unittest.main()
