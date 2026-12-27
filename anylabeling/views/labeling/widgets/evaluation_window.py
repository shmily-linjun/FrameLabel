"""Non-modal model comparison window opened from the evaluation panel."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.evaluation.external_predictions import (
    is_external_run,
)


def _fmt(value, digits=3):
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _count_value(counts, *keys):
    for key in keys:
        value = counts.get(key)
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return 0


class EvaluationWindow(QtWidgets.QWidget):
    """Compare the latest completed evaluation run of each model."""

    def __init__(self, host, panel, parent=None):
        super().__init__(parent)
        self.host = host
        self.panel = panel
        self.setWindowFlag(QtCore.Qt.WindowType.Window, True)
        self.setWindowTitle(self.tr("Evaluation Comparison"))
        self.resize(1120, 680)
        self._runs = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        self.title_label = QtWidgets.QLabel(
            self.tr("Latest completed evaluation per model")
        )
        self.title_label.setStyleSheet("font-weight: 600;")
        header.addWidget(self.title_label, 1)
        self.refresh_button = QtWidgets.QPushButton(self.tr("Refresh"))
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        self.delete_button = QtWidgets.QPushButton(self.tr("Delete run"))
        self.delete_button.clicked.connect(self.delete_selected_run)
        header.addWidget(self.delete_button)
        layout.addLayout(header)

        self.runs_table = QtWidgets.QTableWidget()
        self.runs_table.setColumnCount(15)
        self.runs_table.setHorizontalHeaderLabels(
            [
                self.tr("Model"),
                self.tr("Type"),
                self.tr("Images"),
                self.tr("mAP@0.5"),
                self.tr("mAP@0.5:0.95"),
                self.tr("Precision"),
                self.tr("Recall"),
                self.tr("F1"),
                self.tr("TP"),
                self.tr("FP"),
                self.tr("FN"),
                self.tr("TN"),
                self.tr("Time"),
                self.tr("Run"),
                self.tr("Finished"),
            ]
        )
        self.runs_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.runs_table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.runs_table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.runs_table.itemSelectionChanged.connect(
            self._on_run_selection_changed
        )
        self.runs_table.cellDoubleClicked.connect(self._activate_run)
        layout.addWidget(self.runs_table, 2)

        self.detail_label = QtWidgets.QLabel("")
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.detail_label)

        self.class_table = QtWidgets.QTableWidget()
        self.class_table.setColumnCount(10)
        self.class_table.setHorizontalHeaderLabels(
            [
                self.tr("Class"),
                self.tr("GT"),
                self.tr("Predictions"),
                self.tr("TP"),
                self.tr("FP"),
                self.tr("FN"),
                self.tr("Precision"),
                self.tr("Recall"),
                self.tr("F1"),
                self.tr("AP@0.5"),
            ]
        )
        self.class_table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        layout.addWidget(self.class_table, 2)

        self.status_label = QtWidgets.QLabel("")
        layout.addWidget(self.status_label)

    def refresh(self):
        store = self.panel.store
        if store is None:
            self._runs = []
        else:
            try:
                self._runs = store.latest_completed_runs_by_model()
            except Exception as exc:  # noqa: BLE001
                self._runs = []
                self.status_label.setText(
                    self.tr("Could not load evaluation runs: %s") % exc
                )
        self.runs_table.setRowCount(len(self._runs))
        for row, run in enumerate(self._runs):
            metrics = run.get("metrics") or {}
            overall = metrics.get("overall") or {}
            timing = metrics.get("timing") or {}
            external = is_external_run(run)
            tn = overall.get("image_tn")
            if tn is None:
                tn = overall.get("tn")
            values = [
                self._model_cell(run, external),
                self._type_cell(run, external, metrics),
                run.get("image_count"),
                _fmt(overall.get("mAP50")),
                _fmt(overall.get("mAP50_95")),
                _fmt(overall.get("precision")),
                _fmt(overall.get("recall")),
                _fmt(overall.get("f1")),
                overall.get("tp", "—"),
                overall.get("fp", "—"),
                overall.get("fn", "—"),
                "—" if tn is None else tn,
                self._time_cell(run, external, timing),
                run.get("id"),
                str(run.get("finished_at") or ""),
            ]
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(str(value))
                item.setData(QtCore.Qt.ItemDataRole.UserRole, int(run["id"]))
                self.runs_table.setItem(row, column, item)
        if self._runs:
            self.runs_table.selectRow(0)
        else:
            self.class_table.setRowCount(0)
            self.detail_label.setText(self.tr("No completed evaluation runs yet."))
        self.runs_table.resizeColumnsToContents()
        if hasattr(self, "delete_button"):
            self.delete_button.setEnabled(bool(self._runs))

    # -- per-source display helpers ----------------------------------------
    @staticmethod
    def _run_csv_details(run):
        params = run.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        csv_info = params.get("csv") or {}
        if not isinstance(csv_info, dict):
            csv_info = {}
        counts = params.get("counts") or {}
        if not isinstance(counts, dict):
            counts = {}
        return params, csv_info, counts

    def _model_cell(self, run, external):
        if not external:
            return run.get("model_name") or run.get("model_key")
        _params, csv_info, _counts = self._run_csv_details(run)
        name = (
            csv_info.get("name")
            or run.get("model_name")
            or run.get("model_key")
            or "—"
        )
        return self.tr("CSV: %s") % name

    def _type_cell(self, run, external, metrics):
        if not external:
            return run.get("model_type")
        params, _csv_info, _counts = self._run_csv_details(run)
        task = params.get("task") or metrics.get("task")
        if task:
            return self.tr("External CSV (%s)") % task
        return self.tr("External CSV")

    def _time_cell(self, run, external, timing):
        if external:
            # CSV imports have no model inference/loading time; 0.0 s would
            # misrepresent them as instant model runs.
            return "—"
        return self.tr("%.1f s") % (
            float(timing.get("total_ms") or 0.0) / 1000.0
        )

    def _external_detail_lines(self, run):
        params, csv_info, counts = self._run_csv_details(run)
        name = csv_info.get("name") or run.get("model_name") or "—"
        path = csv_info.get("path") or run.get("model_path") or "—"
        sha = str(csv_info.get("sha256") or "")
        task = params.get("task") or "—"
        return [
            self.tr("Source: External CSV | File: %s | Task: %s")
            % (name, task),
            self.tr("CSV path: %s | SHA-256: %s") % (path, sha or "—"),
            self.tr(
                "CSV rows: %s valid / %s total, %s skipped | "
                "Target images: %s | With predictions: %s | "
                "Missing confidence: %s"
            )
            % (
                _count_value(counts, "rows_valid"),
                _count_value(counts, "rows_total"),
                _count_value(counts, "rows_skipped"),
                _count_value(counts, "target_images"),
                _count_value(
                    counts,
                    "images_with_rows",
                    "target_images_with_predictions",
                ),
                _count_value(
                    counts,
                    "missing_confidence",
                    "missing_confidence_rows",
                ),
            ),
            self.tr(
                "Unknown images: %s | Outside scope: %s | "
                "Unknown labels: %s | Out of bounds: %s | Duplicates: %s"
            )
            % (
                _count_value(counts, "unknown_image_rows", "unknown_image"),
                _count_value(counts, "rows_outside_scope"),
                _count_value(
                    counts,
                    "unmapped_label_rows",
                    "unknown_label_rows",
                    "unknown_labels",
                ),
                _count_value(counts, "out_of_bounds", "out_of_bounds_rows"),
                _count_value(counts, "duplicate_rows", "duplicate"),
            ),
        ]

    def _selected_run(self):
        row = self.runs_table.currentRow()
        if row < 0 or row >= len(self._runs):
            return None
        return self._runs[row]

    def _on_run_selection_changed(self):
        run = self._selected_run()
        if run is None:
            return
        metrics = run.get("metrics") or {}
        overall = metrics.get("overall") or {}
        notes = metrics.get("notes") or []
        image_tn = overall.get("image_tn")
        if image_tn is None:
            image_tn = overall.get("tn")
        lines = []
        if is_external_run(run):
            lines.extend(self._external_detail_lines(run))
        lines.append(
            self.tr(
                "Task: %s | Images: %d | Match IoU: %s | "
                "Object TP/FP/FN: %s/%s/%s | TN: %s"
            )
            % (
                metrics.get("task") or "—",
                int(run.get("image_count") or 0),
                overall.get("match_iou", "—"),
                overall.get("tp", "—"),
                overall.get("fp", "—"),
                overall.get("fn", "—"),
                "—" if image_tn is None else image_tn,
            )
        )
        snapshot = str(run.get("snapshot_hash") or "")
        lines.append(
            self.tr("Snapshot: %s")
            % (snapshot[:12] if snapshot else "—")
        )
        if notes:
            lines.append(" ".join(str(note) for note in notes))
        self.detail_label.setText("\n".join(lines))
        per_class = metrics.get("per_class") or {}
        self.class_table.setRowCount(len(per_class))
        for row, (label, item) in enumerate(sorted(per_class.items())):
            values = [
                label,
                item.get("gt", "—"),
                item.get("predictions", "—"),
                item.get("tp", "—"),
                item.get("fp", "—"),
                item.get("fn", "—"),
                _fmt(item.get("precision")),
                _fmt(item.get("recall")),
                _fmt(item.get("f1")),
                _fmt(item.get("ap50")),
            ]
            for column, value in enumerate(values):
                self.class_table.setItem(
                    row, column, QtWidgets.QTableWidgetItem(str(value))
                )
        self.class_table.resizeColumnsToContents()

    def _activate_run(self, row, _column):
        if row < 0 or row >= len(self._runs):
            return
        run = self._runs[row]
        busy = getattr(self.panel, "_is_busy", None)
        if callable(busy) and busy():
            self.status_label.setText(
                self.tr(
                    "An evaluation is running; try again when it finishes."
                )
            )
            return
        combo = self.panel.model_combo
        key = run.get("model_key")
        index = combo.findData(key)
        if index < 0:
            refresh = getattr(self.panel, "_refresh_models", None)
            if callable(refresh):
                refresh()
                index = combo.findData(key)
        if index < 0:
            self.status_label.setText(
                self.tr(
                    "This source is no longer available in the evaluation "
                    "panel."
                )
            )
            return
        if combo.currentIndex() != index:
            combo.setCurrentIndex(index)
        else:
            loader = getattr(self.panel, "_load_latest_run", None)
            if callable(loader):
                loader()
        self.hide()

    def delete_selected_run(self):
        run = self._selected_run()
        store = self.panel.store
        if run is None or store is None:
            return
        busy = getattr(self.panel, "_is_busy", None)
        if callable(busy) and busy():
            self.status_label.setText(
                self.tr(
                    "An evaluation is running; try again when it finishes."
                )
            )
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Delete evaluation run"),
            self.tr("Delete the selected evaluation run and its results?"),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        try:
            store.delete_run(int(run["id"]))
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(
                self.tr("Could not delete evaluation run: %s") % exc
            )
            return
        self.refresh()
        self.panel._refresh_dataset()

    def closeEvent(self, event):
        # The panel owns this window and reuses it; hide instead of destroying.
        self.panel._window = None
        self.deleteLater()
        super().closeEvent(event)
