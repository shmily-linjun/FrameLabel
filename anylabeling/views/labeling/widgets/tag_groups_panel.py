"""Single-select tag groups ("Image Attributes") panel (schema v7 / T-groups).

Rendered above "Image Tags" inside the "Attributes & Tags" right tab.  Each
group is one row: group name, a Qt ``QComboBox`` (editable, case-insensitive
``MatchContains`` completer) and a row menu button for missing/conflict filters.

Membership is strictly ``tag in group.options``; values live in ``image_tag``
and are written by ``LabelingWidget`` when ``value_requested`` fires.
"""

from PyQt6 import QtCore, QtGui, QtWidgets

from ..utils.style import (
    FONT_BODY,
    FONT_SMALL,
    get_compact_button_style,
    new_icon_path,
    qss_font,
    scaled_px,
)
from ..utils.theme import get_theme

TR_CONTEXT = "LabelingWidget"


def _row_height_for_font(font: QtGui.QFont) -> int:
    """Compute a row height that fits the current (possibly scaled) font."""

    metrics = QtGui.QFontMetrics(font)
    return max(scaled_px(30), metrics.height() + scaled_px(12))


def _combo_style(*, conflict=False, border_color=None) -> str:
    """Single-frame combo style: border on QComboBox only, borderless line edit."""

    down_arrow = new_icon_path("caret-down", "svg")
    t = get_theme()
    border = border_color or t.get("border_light", t.get("border", "#d2d2d7"))
    bg = t.get("surface", "#2c2c2e")
    bg_hover = t.get("surface_hover", "#3a3a3c")
    text = t.get("error", "#dc2626") if conflict else t.get("text", "#f5f5f7")
    highlight = t.get("highlight", "#409CFF")
    selection = t.get("selection", highlight)
    sel_text = t.get("selection_text", "#ffffff")
    disabled_text = t.get("text_secondary", "#888888")
    return f"""
        QComboBox {{
            background-color: {bg};
            color: {text};
            border: 1px solid {border};
            border-radius: {scaled_px(6)}px;
            padding: 0 {scaled_px(8)}px;
            font-size: {scaled_px(FONT_BODY)}px;
        }}
        QComboBox:hover {{
            background-color: {bg_hover};
        }}
        QComboBox:focus {{
            border: 1px solid {highlight};
        }}
        QComboBox:disabled {{
            color: {disabled_text};
        }}
        QComboBox::drop-down {{
            border: none;
            width: {scaled_px(22)}px;
            subcontrol-origin: padding;
            subcontrol-position: center right;
        }}
        QComboBox::down-arrow {{
            image: url({down_arrow});
            width: {scaled_px(12)}px;
            height: {scaled_px(12)}px;
            margin-right: {scaled_px(5)}px;
        }}
        QComboBox QLineEdit {{
            border: none;
            background: transparent;
            color: {text};
            padding: 0px;
            margin: 0px;
            font-size: {scaled_px(FONT_BODY)}px;
            selection-background-color: {selection};
            selection-color: {sel_text};
        }}
        QComboBox QAbstractItemView {{
            background-color: {bg};
            color: {t.get("text", "#f5f5f7")};
            border: 1px solid {border};
            selection-background-color: {selection};
            selection-color: {sel_text};
            outline: none;
        }}
        QComboBox QAbstractItemView::item {{
            min-height: {_row_height_for_font(QtWidgets.QApplication.font())}px;
            padding: 0 {scaled_px(8)}px;
        }}
    """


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
        layout.setContentsMargins(
            scaled_px(6), scaled_px(3), scaled_px(6), scaled_px(3)
        )
        layout.setSpacing(scaled_px(4))

        self.name_label = QtWidgets.QLabel(self)
        self.name_label.setMinimumWidth(scaled_px(56))
        self.name_label.setMaximumWidth(scaled_px(140))
        self.name_label.setWordWrap(False)
        self.name_label.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter
        )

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
            line_edit.setAlignment(
                QtCore.Qt.AlignmentFlag.AlignLeft
                | QtCore.Qt.AlignmentFlag.AlignVCenter
            )
            line_edit.editingFinished.connect(self._on_editing_finished)
        self.combo.activated.connect(self._on_activated)

        self.menu_button = QtWidgets.QToolButton(self)
        self.menu_button.setAutoRaise(True)
        self.menu_button.setText("…")
        self.menu_button.setFixedWidth(scaled_px(22))
        self.menu_button.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.menu_button.setPopupMode(
            QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.menu_button.setMenu(self._build_menu())

        layout.addWidget(self.name_label, 0)
        layout.addWidget(self.combo, 1)
        layout.addWidget(self.menu_button, 0)
        self.apply_ui_scale()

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

    def apply_ui_scale(self):
        """Recompute row height and font-aware QSS (called on UI scale changes)."""

        row_h = _row_height_for_font(self.font())
        combo_h = max(scaled_px(28), row_h - scaled_px(8))
        self.setMinimumHeight(row_h)
        self.setMaximumHeight(row_h)
        self.combo.setMinimumHeight(combo_h)
        self.combo.setMaximumHeight(combo_h)
        self.menu_button.setFixedSize(
            max(scaled_px(22), self.menu_button.fontMetrics().height() + 4),
            combo_h,
        )
        self.name_label.setMinimumWidth(scaled_px(56))
        self.name_label.setMaximumWidth(scaled_px(140))
        self._apply_style()

    def _apply_style(self):
        t = get_theme()
        font_frag = qss_font(FONT_BODY)
        label_style = (
            f"QLabel {{ color: {t.get('text', '#f5f5f7')}; {font_frag} }}"
            if self.state != "conflict"
            else f"QLabel {{ color: {t.get('error', '#dc2626')}; {font_frag} font-weight: 600; }}"
        )
        self.name_label.setStyleSheet(label_style)
        self.menu_button.setStyleSheet(
            f"QToolButton {{ color: {t.get('text_secondary', '#a0a0a5')};"
            f" {qss_font(FONT_BODY)} border: none;"
            f" background: transparent; padding: 0; }}"
            f"QToolButton:hover {{ color: {t.get('text', '#ffffff')};"
            f" background-color: {t.get('surface_hover', '#3a3a3c')};"
            f" border-radius: {scaled_px(4)}px; }}"
        )
        border_color = t.get("error", "#dc2626") if self.state == "conflict" else None
        self.combo.setStyleSheet(
            _combo_style(conflict=self.state == "conflict", border_color=border_color)
        )
        if self.state != "conflict":
            self.combo.setToolTip(self.name_label.text())
        else:
            self.combo.setToolTip(
                self.tr("Multiple values belong to this attribute: %s")
                % ", ".join(self.current_tags)
            )

    def set_editing_enabled(self, enabled):
        self._editing_enabled = bool(enabled)
        self.combo.setEnabled(self._editing_enabled)
        self.menu_button.setEnabled(True)

    def set_row(self, group, status, editing_enabled=True):
        """Bind ``group`` (TagGroup-like with .id/.name/.options) and status."""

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
                line_edit.setToolTip("")
        finally:
            combo.blockSignals(False)

        self.name_label.setText(str(group.name))
        self.name_label.setToolTip(str(group.name))
        self.apply_ui_scale()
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
        header.setContentsMargins(
            scaled_px(6), scaled_px(4), scaled_px(6), scaled_px(2)
        )
        header.setSpacing(scaled_px(4))
        self.title_label = QtWidgets.QLabel(self.tr("Attributes"))
        self.title_label.setToolTip(
            self.tr("Manage image attribute groups")
        )
        self.title_label.setStyleSheet(
            f"QLabel {{ color: {theme['text_secondary']};"
            f" {qss_font(FONT_SMALL, 600)} }}"
        )
        self.count_label = QtWidgets.QLabel("")
        self.count_label.setStyleSheet(
            f"color: {theme['text_secondary']}; {qss_font(FONT_SMALL)}"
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
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(scaled_px(2))

        self.scroll_area = QtWidgets.QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.setWidget(self._body)
        self.scroll_area.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scroll_area.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.scroll_area.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.scroll_area.setMaximumHeight(scaled_px(168))
        layout.addWidget(self.scroll_area)

        self.empty_label = QtWidgets.QLabel(
            self.tr("No image attributes yet. Click Manage… to add one.")
        )
        self.empty_label.setWordWrap(True)
        self.empty_label.setContentsMargins(
            scaled_px(8), 0, scaled_px(8), scaled_px(4)
        )
        self.empty_label.setStyleSheet(
            f"color: {theme['text_secondary']}; {qss_font(FONT_SMALL)}"
        )
        layout.addWidget(self.empty_label)

        self._rows = {}
        self._editing_enabled = False
        self.set_editing_enabled(False)

    def apply_ui_scale(self):
        """Refresh row heights and scroll viewport to fit exact row count."""

        row_height = _row_height_for_font(self.font())
        visible_rows = sum(
            1 for row in self._rows.values() if not row.isHidden()
        )
        if visible_rows:
            max_rows = 4
            shown = min(visible_rows, max_rows)
            viewport_h = shown * row_height + scaled_px(6)
            self.scroll_area.setMinimumHeight(viewport_h)
            self.scroll_area.setMaximumHeight(
                max(viewport_h, scaled_px(40))
            )
        else:
            self.scroll_area.setMinimumHeight(0)
            self.scroll_area.setMaximumHeight(scaled_px(168))
        for row in self._rows.values():
            row.apply_ui_scale()
        self.title_label.setStyleSheet(
            f"QLabel {{ color: {get_theme()['text_secondary']};"
            f" {qss_font(FONT_SMALL, 600)} }}"
        )
        self.count_label.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; {qss_font(FONT_SMALL)}"
        )
        self.empty_label.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; {qss_font(FONT_SMALL)}"
        )
        self.manage_button.setStyleSheet(get_compact_button_style())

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
        # Lay out the visible rows in group order (no trailing stretch so
        # Fixed-height rows are never squeezed or stretched inside scroll_area).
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
        self.apply_ui_scale()

    def combo_for_group(self, group_id):
        row = self._rows.get(int(group_id))
        return row.combo if row is not None else None
