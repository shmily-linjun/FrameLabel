"""Single-select tag groups ("Image Attributes") panel (schema v7 / T-groups).

Rendered above "Image Tags" inside the "Attributes & Tags" right tab.  Each
group is one row: group name, a Qt ``QComboBox`` (editable, case-insensitive
``MatchContains`` completer) and a row menu button for missing/conflict filters.

Membership is strictly ``tag in group.options``; values live in ``image_tag``
and are written by ``LabelingWidget`` when ``value_requested`` fires.
"""

from PyQt6 import QtCore, QtWidgets

from ..utils.style import (
    get_compact_button_style,
    get_lineedit_style,
)
from ..utils.theme import get_theme

TR_CONTEXT = "LabelingWidget"


class TagGroupRow(QtWidgets.QWidget):
    """One single-select attribute row."""

    value_committed = QtCore.pyqtSignal(int, str)
    filter_requested = QtCore.pyqtSignal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.group_id = 0
        self.options = []
        self.state = "empty"  # empty | single | conflict | unmanaged
        self.current_tags = []
        self._last_text = ""
        self._editing_enabled = True

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(4)

        self.name_label = QtWidgets.QLabel(self)
        self.name_label.setMinimumWidth(64)
        self.name_label.setMaximumWidth(140)
        self.name_label.setWordWrap(False)

        self.combo = QtWidgets.QComboBox(self)
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.combo.setMaxVisibleItems(12)
        self.combo.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        completer = self.combo.completer()
        if completer is not None:
            completer.setCompletionMode(
                QtWidgets.QCompleter.CompletionMode.PopupCompletion
            )
            completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(
                QtCore.Qt.CaseSensitivity.CaseInsensitive
            )
        line_edit = self.combo.lineEdit()
        if line_edit is not None:
            line_edit.setClearButtonEnabled(True)
            line_edit.setMaxLength(256)
            line_edit.editingFinished.connect(self._on_editing_finished)
        self.combo.activated.connect(self._on_activated)

        self.menu_button = QtWidgets.QToolButton(self)
        self.menu_button.setAutoRaise(True)
        self.menu_button.setText("…")
        self.menu_button.setFixedWidth(22)
        self.menu_button.setPopupMode(
            QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.menu_button.setMenu(self._build_menu())

        layout.addWidget(self.name_label, 0)
        layout.addWidget(self.combo, 1)
        layout.addWidget(self.menu_button, 0)

    def _build_menu(self):
        menu = QtWidgets.QMenu(self)
        self.missing_action = menu.addAction(
            self.tr("Only show images missing this attribute")
        )
        self.missing_action.triggered.connect(
            lambda: self.filter_requested.emit(self.group_id, "missing")
        )
        self.conflict_action = menu.addAction(
            self.tr("Only show images with conflicting values")
        )
        self.conflict_action.triggered.connect(
            lambda: self.filter_requested.emit(self.group_id, "conflict")
        )
        menu.addSeparator()
        self.clear_value_action = menu.addAction(
            self.tr("Clear this attribute value")
        )
        self.clear_value_action.triggered.connect(
            lambda: self._clear_value()
        )
        return menu

    def set_editing_enabled(self, enabled):
        self._editing_enabled = bool(enabled)
        self.combo.setEnabled(self._editing_enabled)

    def set_row(self, group, status, editing_enabled=True):
        """Bind ``group`` (TagGroup-like with .id/.name/.options) and status."""

        theme = get_theme()
        self.group_id = int(group.id)
        self.options = list(group.options)
        self.state = str(status.get("state") or "empty")
        self.current_tags = list(status.get("tags") or [])

        combo = self.combo
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItems(self.options)
            if self.state == "conflict":
                self._show_text(self._conflict_text())
            else:
                value = status.get("value")
                self._show_text(value if value is not None else "")
            self._last_text = "" if self.state == "conflict" else (status.get("value") or "")
            if line_edit := combo.lineEdit():
                line_edit.setPlaceholderText(self.tr("Unset"))
        finally:
            combo.blockSignals(False)

        self.name_label.setText(str(group.name))
        self.name_label.setToolTip(str(group.name))

        error_color = theme.get("error", "#dc2626")
        text_secondary = theme.get("text_secondary", "#6b7280")
        if self.state == "conflict":
            self.name_label.setStyleSheet(f"color: {error_color}; font-weight: 600;")
            self.combo.setToolTip(
                self.tr("Multiple values belong to this attribute: %s")
                % ", ".join(self.current_tags)
            )
            if combo.lineEdit() is not None:
                combo.lineEdit().setStyleSheet(
                    f"color: {error_color}; font-weight: 600;"
                    f" border: 1px solid {error_color};"
                )
        else:
            self.name_label.setStyleSheet(
                f"color: {theme.get('text', '#222222')};"
            )
            self.combo.setToolTip(str(group.name))
            if combo.lineEdit() is not None:
                combo.lineEdit().setStyleSheet(get_lineedit_style())

        self.set_editing_enabled(editing_enabled)

    def _conflict_text(self):
        return (
            self.tr("Conflict (%d): ") % len(self.current_tags)
            + " / ".join(self.current_tags)
        )

    def _line_text(self):
        line_edit = self.combo.lineEdit()
        return line_edit.text().strip() if line_edit is not None else ""

    def _show_text(self, text):
        line_edit = self.combo.lineEdit()
        if line_edit is not None:
            line_edit.setText(text)
        else:
            self.combo.setCurrentText(text)

    def _commit_text(self):
        if not self._editing_enabled:
            return
        raw = self._line_text()
        if self.state == "conflict" and raw == self._conflict_text():
            # User left focus without touching the conflict display.
            return
        current_value = self.current_tags[0] if self.state == "single" and len(self.current_tags) == 1 else ""
        if raw == current_value:
            return
        self.value_committed.emit(self.group_id, raw)

    def _clear_value(self):
        if self._editing_enabled:
            self.value_committed.emit(self.group_id, "")

    def _on_activated(self, _index):
        self._commit_text()

    def _on_editing_finished(self):
        self._commit_text()

    def contextMenuEvent(self, event):  # noqa: N802 - Qt naming
        self.menu_button.showMenu()
        self.menu_button.menu().exec(event.globalPos())
        event.accept()


class TagGroupsPanel(QtWidgets.QWidget):
    """Container holding the single-select tag-group rows."""

    value_committed = QtCore.pyqtSignal(int, str)
    filter_requested = QtCore.pyqtSignal(int, str)
    manage_requested = QtCore.pyqtSignal()
    clear_filter_requested = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        theme = get_theme()
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Maximum,
        )
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(6, 4, 6, 2)
        header.setSpacing(4)
        self.title_label = QtWidgets.QLabel(self.tr("Image Attributes"))
        self.title_label.setToolTip(self.tr("Image Attributes"))
        self.title_label.setStyleSheet(
            f"QLabel {{ color: {theme['text_secondary']};"
            " font-size: 11px; font-weight: 600; }"
        )
        self.count_label = QtWidgets.QLabel("")
        self.count_label.setStyleSheet(
            f"color: {theme['text_secondary']}; font-size: 11px;"
        )
        self.clear_filter_button = QtWidgets.QToolButton(self)
        self.clear_filter_button.setAutoRaise(True)
        self.clear_filter_button.setVisible(False)
        self.clear_filter_button.clicked.connect(
            self.clear_filter_requested
        )
        self.manage_button = QtWidgets.QPushButton(self.tr("Manage…"))
        self.manage_button.setStyleSheet(get_compact_button_style())
        self.manage_button.setToolTip(
            self.tr("Manage image attribute groups")
        )
        self.manage_button.clicked.connect(self.manage_requested)
        header.addWidget(self.title_label)
        header.addWidget(self.count_label)
        header.addStretch(1)
        header.addWidget(self.clear_filter_button)
        header.addWidget(self.manage_button)
        layout.addLayout(header)

        self._body = QtWidgets.QWidget(self)
        self._rows_layout = QtWidgets.QVBoxLayout(self._body)
        self._rows_layout.setContentsMargins(0, 0, 0, 2)
        self._rows_layout.setSpacing(0)
        self._rows_layout.addStretch(1)

        self.scroll_area = QtWidgets.QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.setWidget(self._body)
        self.scroll_area.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scroll_area.setMaximumHeight(168)
        layout.addWidget(self.scroll_area)

        self.empty_label = QtWidgets.QLabel(
            self.tr("No image attributes yet. Click Manage… to add one.")
        )
        self.empty_label.setWordWrap(True)
        self.empty_label.setContentsMargins(8, 0, 8, 4)
        self.empty_label.setStyleSheet(
            f"color: {theme['text_secondary']}; font-size: 11px;"
        )
        layout.addWidget(self.empty_label)

        self._rows = {}
        self._editing_enabled = False
        self.set_editing_enabled(False)

    def set_editing_enabled(self, enabled):
        self._editing_enabled = bool(enabled)
        self.manage_button.setEnabled(self._editing_enabled)
        for row in self._rows.values():
            row.set_editing_enabled(self._editing_enabled)

    def set_filter_status(self, text="", active=False):
        self.clear_filter_button.setText(text)
        self.clear_filter_button.setToolTip(text)
        self.clear_filter_button.setVisible(bool(active))

    def set_groups(self, groups, statuses, *, editing_enabled=None):
        """Refresh rows from ``groups`` and ``statuses[group_id]``."""

        theme = get_theme()
        if editing_enabled is not None:
            self._editing_enabled = bool(editing_enabled)
        keep_ids = {int(g.id) for g in groups}
        for group_id in list(self._rows.keys()):
            if group_id not in keep_ids:
                row = self._rows.pop(group_id)
                self._rows_layout.removeWidget(row)
                row.setParent(None)
                row.deleteLater()

        self.count_label.setText(
            self.tr("(%d)") % len(groups) if groups else ""
        )
        self.empty_label.setVisible(not groups)
        self.scroll_area.setVisible(bool(groups))
        self.scroll_area.setStyleSheet(
            f"QScrollArea {{ border: none; background: transparent;"
            " border-top: 1px solid " + theme.get("border", "#e5e7eb") + "; }"
        )
        for group in groups:
            row = self._rows.get(int(group.id))
            if row is None:
                row = TagGroupRow(self._body)
                row.value_committed.connect(self.value_committed)
                row.filter_requested.connect(self.filter_requested)
                self._rows[int(group.id)] = row
        # Lay out the visible rows in group order above the trailing stretch.
        for group_id, row in self._rows.items():
            self._rows_layout.removeWidget(row)
            row.setVisible(group_id in keep_ids)
        for index, group in enumerate(groups):
            row = self._rows[int(group.id)]
            self._rows_layout.insertWidget(index, row)
            row.set_row(
                group,
                statuses.get(group.id)
                or {"state": "empty", "tags": [], "value": None},
                self._editing_enabled,
            )

    def combo_for_group(self, group_id):
        row = self._rows.get(int(group_id))
        return row.combo if row is not None else None
