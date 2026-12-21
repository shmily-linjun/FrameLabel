"""Non-modal model comparison window opened from the evaluation panel."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets


def _fmt(value, digits=3):
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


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
            tn = overall.get("image_tn")
            if tn is None:
                tn = overall.get("tn")
            values = [
                run.get("model_name") or run.get("model_key"),
                run.get("model_type"),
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
                self.tr("%.1f s") % (float(timing.get("total_ms") or 0.0) / 1000.0),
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
        self.detail_label.setText(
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
            + ("\n" + " ".join(notes) if notes else "")
        )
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
        combo = self.panel.model_combo
        index = combo.findData(run.get("model_key"))
        if index >= 0:
            combo.setCurrentIndex(index)
        self.hide()

    def delete_selected_run(self):
        run = self._selected_run()
        store = self.panel.store
        if run is None or store is None:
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
