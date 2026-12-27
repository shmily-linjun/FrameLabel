"""Import dialog for external prediction CSV files (T30).

The dialog only selects a task/encoding, asks the Qt-free service to validate
the CSV against the current dataset scope, and previews the resulting plan.
It never writes to the database: the evaluation panel starts the background
import after the dialog is accepted.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.evaluation.external_predictions import (
    ExternalPredictionError,
    prepare_external_csv,
    suggest_task,
)

from ..utils.style import (
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
)

#: How many row issues are listed in the preview (full counts are shown too).
MAX_PREVIEW_ISSUES = 20


class ExternalPredictionImportDialog(QtWidgets.QDialog):
    """Task/encoding picker and validation preview for an external CSV."""

    def __init__(
        self,
        csv_path,
        *,
        dataset_root,
        active_images,
        target_image_ids,
        category_names,
        parent=None,
    ):
        super().__init__(parent)
        self.csv_path = str(csv_path or "")
        self.dataset_root = str(dataset_root or "")
        self.active_images = list(active_images or [])
        self.target_image_ids = [
            int(item) for item in (target_image_ids or [])
        ]
        self.category_names = list(category_names or [])
        self.plan = None

        self.setWindowTitle(self.tr("Import Prediction CSV"))
        self.setMinimumWidth(500)
        self.resize(680, 620)
        self.setStyleSheet(get_export_option_style())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        self.file_label = QtWidgets.QLabel(
            self.tr("CSV: %s") % Path(self.csv_path).name
        )
        self.file_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.file_label.setWordWrap(True)
        self.file_label.setToolTip(self.csv_path)
        layout.addWidget(self.file_label)

        self.hint_label = QtWidgets.QLabel(
            self.tr(
                "Validate predictions against the current image scope. "
                "Nothing is written until you confirm."
            )
        )
        self.hint_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        form = QtWidgets.QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        form.addWidget(QtWidgets.QLabel(self.tr("Task")), 0, 0)
        self.task_combo = QtWidgets.QComboBox()
        self.task_combo.addItem(self.tr("Detect"), "detect")
        self.task_combo.addItem(self.tr("Segment"), "segment")
        form.addWidget(self.task_combo, 0, 1)
        form.addWidget(QtWidgets.QLabel(self.tr("Encoding")), 1, 0)
        self.encoding_combo = QtWidgets.QComboBox()
        self.encoding_combo.addItem(self.tr("Auto"), "auto")
        self.encoding_combo.addItem(self.tr("UTF-8"), "utf-8-sig")
        self.encoding_combo.addItem(self.tr("GB18030"), "gb18030")
        form.addWidget(self.encoding_combo, 1, 1)
        form.setColumnStretch(1, 1)
        layout.addLayout(form)

        self.scope_label = QtWidgets.QLabel(
            self.tr("Target images in scope: %d") % len(self.target_image_ids)
        )
        self.scope_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.scope_label.setWordWrap(True)
        layout.addWidget(self.scope_label)

        self.error_label = QtWidgets.QLabel("")
        self.error_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.error_label.setStyleSheet("color: #c0392b;")
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        self.summary_view = QtWidgets.QPlainTextEdit()
        self.summary_view.setReadOnly(True)
        self.summary_view.setLineWrapMode(
            QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth
        )
        self.summary_view.setMinimumHeight(200)
        self.summary_view.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )
        layout.addWidget(self.summary_view, 1)

        button_row = QtWidgets.QHBoxLayout()
        button_row.setContentsMargins(0, 6, 0, 0)
        button_row.setSpacing(8)
        button_row.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.setStyleSheet(get_cancel_btn_style())
        self.cancel_button.clicked.connect(self.reject)
        button_row.addWidget(self.cancel_button)
        self.confirm_button = QtWidgets.QPushButton(
            self.tr("Import and Evaluate")
        )
        self.confirm_button.setDefault(True)
        self.confirm_button.setStyleSheet(get_ok_btn_style())
        self.confirm_button.setEnabled(False)
        self.confirm_button.clicked.connect(self.accept)
        button_row.addWidget(self.confirm_button)
        layout.addLayout(button_row)

        self._select_initial_task()
        self.task_combo.currentIndexChanged.connect(self._refresh_preview)
        self.encoding_combo.currentIndexChanged.connect(self._refresh_preview)
        self._refresh_preview()

    # -- initial state -----------------------------------------------------
    def _select_initial_task(self):
        encoding = self.encoding_combo.currentData() or "auto"
        suggested = None
        try:
            suggested = suggest_task(self.csv_path, encoding=encoding)
        except ExternalPredictionError:
            # prepare_external_csv() reports the same error in the preview.
            suggested = None
        except Exception:  # noqa: BLE001 - prepare will report the real error
            suggested = None
        if suggested:
            index = self.task_combo.findData(suggested)
            if index >= 0:
                self.task_combo.setCurrentIndex(index)

    # -- validation preview ------------------------------------------------
    def _refresh_preview(self, *_args):
        self.plan = None
        self._set_error("")
        self.confirm_button.setEnabled(False)
        self.confirm_button.setText(self.tr("Import and Evaluate"))
        self.summary_view.setPlainText("")

        if not self.target_image_ids:
            self._set_error(
                self.tr(
                    "The current image scope has no target images. "
                    "Select images or change the scope, then try again."
                )
            )
            return
        task = self.task_combo.currentData()
        encoding = self.encoding_combo.currentData() or "auto"
        if task not in ("detect", "segment"):
            self._set_error(self.tr("Choose a task."))
            return
        try:
            plan = prepare_external_csv(
                self.csv_path,
                task=task,
                encoding=encoding,
                dataset_root=self.dataset_root,
                active_images=self.active_images,
                target_image_ids=self.target_image_ids,
                category_names=self.category_names,
            )
        except ExternalPredictionError as exc:
            self._set_error(
                str(exc) or self.tr("The CSV file could not be imported.")
            )
            return
        except Exception as exc:  # noqa: BLE001 - dialog must stay usable
            self._set_error(
                self.tr("Could not read the CSV file: %s") % exc
            )
            return
        if not getattr(plan, "target_images", None):
            self._set_error(
                self.tr(
                    "The current image scope has no target images. "
                    "Select images or change the scope, then try again."
                )
            )
            return
        self.plan = plan
        self.summary_view.setPlainText(self._summary_text(plan))
        self.confirm_button.setEnabled(True)
        if self._prediction_count(plan) == 0:
            self.confirm_button.setText(
                self.tr("Evaluate with 0 predictions")
            )
        else:
            self.confirm_button.setText(self.tr("Import and Evaluate"))

    def _set_error(self, message):
        self.error_label.setText(str(message or ""))
        self.error_label.setVisible(bool(message))
        if message:
            self.summary_view.setPlainText("")

    # -- summary formatting ------------------------------------------------
    def _summary_text(self, plan):
        counts = getattr(plan, "counts", None) or {}
        csv_name = getattr(plan, "csv_name", "") or Path(
            getattr(plan, "csv_path", "") or self.csv_path
        ).name
        header = getattr(plan, "header", None) or ()
        header_text = (
            ", ".join(str(item) for item in header) if header else "—"
        )
        lines = [
            self.tr("File: %s") % csv_name,
            self.tr("Encoding: %s | Task: %s")
            % (
                self._encoding_display(getattr(plan, "encoding", "")),
                self._task_display(getattr(plan, "task", "")),
            ),
            self.tr("Columns: %s") % header_text,
            self.tr("Rows: %d total, %d valid, %d skipped")
            % (
                self._count(counts, "rows_total"),
                self._count(counts, "rows_valid"),
                self._count(counts, "rows_skipped"),
            ),
            self.tr(
                "Empty markers: %d | Duplicates: %d | "
                "Missing confidence: %d"
            )
            % (
                self._count(counts, "empty_marker_rows", "empty_marker"),
                self._count(counts, "duplicate_rows", "duplicate"),
                self._count(
                    counts, "missing_confidence", "missing_confidence_rows"
                ),
            ),
            self.tr(
                "Target images: %d | With predictions: %d | "
                "Without predictions: %d"
            )
            % (
                self._count(counts, "target_images"),
                self._count(
                    counts,
                    "images_with_rows",
                    "target_images_with_predictions",
                ),
                self._count(
                    counts,
                    "images_without_rows",
                    "target_images_without_rows",
                ),
            ),
            self.tr(
                "Outside scope rows: %d | Unknown images: %d | "
                "Ambiguous images: %d"
            )
            % (
                self._count(counts, "rows_outside_scope"),
                self._count(counts, "unknown_image_rows", "unknown_image"),
                self._count(
                    counts, "ambiguous_image_rows", "ambiguous_image"
                ),
            ),
            self.tr(
                "Unknown labels: %d | Out of bounds: %d | "
                "Confidence out of range: %d"
            )
            % (
                self._count(
                    counts,
                    "unmapped_label_rows",
                    "unknown_label_rows",
                    "unknown_labels",
                ),
                self._count(counts, "out_of_bounds", "out_of_bounds_rows"),
                self._count(
                    counts,
                    "confidence_out_of_range",
                    "confidence_out_of_range_rows",
                ),
            ),
            self.tr("Predictions: %d") % self._prediction_count(plan),
        ]
        extra_text = self._extra_columns_text(
            getattr(plan, "extra_columns", None)
        )
        if extra_text:
            lines.append(
                self.tr("Ignored extra columns: %s") % extra_text
            )
        else:
            extra_count = self._count(counts, "extra_columns")
            if extra_count:
                lines.append(
                    self.tr("Ignored extra columns: %d") % extra_count
                )
        if getattr(plan, "confidence_available", False):
            lines.append(
                self.tr("mAP: available (every prediction has confidence).")
            )
        else:
            lines.append(
                self.tr(
                    "mAP: unavailable — at least one prediction has no "
                    "confidence; AP/mAP will show —."
                )
            )
        issues = list(getattr(plan, "issues", None) or [])
        if issues:
            lines.append(
                self.tr("Issues (first %d of %d shown):")
                % (min(len(issues), MAX_PREVIEW_ISSUES), len(issues))
            )
            for issue in issues[:MAX_PREVIEW_ISSUES]:
                lines.append(self._issue_text(issue))
        return "\n".join(lines)

    def _issue_text(self, issue):
        line = self._field(issue, "line", 0)
        code = self._field(issue, "code", "")
        message = self._field(issue, "message", "")
        return self.tr("Line %s [%s]: %s") % (
            line if line else "—",
            code or "—",
            message,
        )

    def _task_display(self, task):
        if task == "detect":
            return self.tr("Detect")
        if task == "segment":
            return self.tr("Segment")
        return str(task or "—")

    def _encoding_display(self, encoding):
        value = str(encoding or "").lower()
        if value in ("utf-8-sig", "utf-8", "utf8"):
            return self.tr("UTF-8")
        if value in ("gb18030", "gbk"):
            return self.tr("GB18030")
        if value == "auto":
            return self.tr("Auto")
        return str(encoding or "—")

    @staticmethod
    def _extra_columns_text(extra):
        if isinstance(extra, (list, tuple, set)):
            return ", ".join(str(item) for item in extra)
        if extra:
            return str(extra)
        return ""

    @staticmethod
    def _field(obj, name, default=""):
        if isinstance(obj, dict):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @staticmethod
    def _count(counts, *keys):
        for key in keys:
            value = counts.get(key)
            if value is None:
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
        return 0

    @staticmethod
    def _prediction_count(plan):
        counts = getattr(plan, "counts", None) or {}
        value = counts.get("predictions")
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                pass
        predictions = getattr(plan, "predictions_by_image", None) or {}
        try:
            return sum(len(items or []) for items in predictions.values())
        except (AttributeError, TypeError):
            return 0

    # -- dialog result -----------------------------------------------------
    def accept(self):  # noqa: N802 - Qt naming
        if self.plan is None:
            return
        if self._prediction_count(self.plan) == 0:
            answer = QtWidgets.QMessageBox.question(
                self,
                self.tr("Evaluate with no predictions"),
                self.tr(
                    "No valid predictions were found. Evaluate every target "
                    "image with 0 predictions?"
                ),
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        super().accept()
