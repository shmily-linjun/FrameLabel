"""Right-sidebar panel and controller for model evaluation.

The panel is the short-lived entry point: choose a model and image scope, run
inference, inspect the selected model's latest result, and open the full
comparison window.  Evaluation results live in the dataset database and are
never written into annotation tables.
"""

from __future__ import annotations

import hashlib
import json
import os.path as osp
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.auto_labeling.onnx_import import (
    TYPE_TASKS,
    task_for_type,
)
from anylabeling.services.evaluation.runner import EvaluationWorker
from anylabeling.services.evaluation.store import EvaluationStore
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils.qt import new_icon

from .evaluation_window import EvaluationWindow


def _snapshot_hash(rows, annotations):
    digest = hashlib.sha256()
    for row in sorted(rows, key=lambda item: int(item["id"])):
        digest.update(str(row["id"]).encode("utf-8"))
        digest.update(str(row.get("updated_at") or "").encode("utf-8"))
        digest.update(str(row.get("object_count") or 0).encode("utf-8"))
        annotation = annotations.get(int(row["id"]), {})
        digest.update(
            json.dumps(
                {
                    "shapes": annotation.get("shapes", []),
                    "flags": annotation.get("flags", {}),
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        )
    return digest.hexdigest()


class EvaluationPanel(QtWidgets.QWidget):
    """Compact evaluation controls for the right sidebar."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.store = None
        self._model_configs = {}
        self._active_run = None
        self._worker = None
        self._pending_run_id = None
        self._path_to_id_cache = {}
        self._id_to_path = {}
        self._window = None
        self._model_manager = None
        self._model_refresh_pending = False
        self._build_ui()
        self.sync_overlay_visibility(self._initial_overlay_visibility())
        self._connect_model_library()
        signal = getattr(host, "dataset_changed", None)
        if signal is not None:
            signal.connect(self.on_dataset_changed)
        self._refresh_dataset()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self):
        outer_layout = QtWidgets.QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.scroll_area = QtWidgets.QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.scroll_area.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        outer_layout.addWidget(self.scroll_area)

        self.scroll_content = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(self.scroll_content)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        self.scroll_area.setWidget(self.scroll_content)

        model_row = QtWidgets.QHBoxLayout()
        model_row.addWidget(QtWidgets.QLabel(self.tr("Custom model")))
        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model_combo.setMinimumContentsLength(4)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        model_row.addWidget(self.model_combo, 1)
        combo_height = self.model_combo.sizeHint().height() or 24
        self.import_button = QtWidgets.QToolButton()
        self.import_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.import_button.setIcon(new_icon("circle-plus", "svg"))
        self.import_button.setIconSize(QtCore.QSize(16, 16))
        self.import_button.setFixedSize(combo_height, combo_height)
        self.import_button.setToolTip(self.tr("Import model file"))
        self.import_button.clicked.connect(self._import_model)
        model_row.addWidget(self.import_button)
        layout.addLayout(model_row)

        scope_row = QtWidgets.QHBoxLayout()
        scope_row.addWidget(QtWidgets.QLabel(self.tr("Images")))
        self.scope_combo = QtWidgets.QComboBox()
        self.scope_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.scope_combo.setMinimumContentsLength(4)
        self.scope_combo.addItem(self.tr("Current image"), "current")
        self.scope_combo.addItem(self.tr("Selected images"), "selected")
        self.scope_combo.addItem(self.tr("All listed images"), "all")
        scope_row.addWidget(self.scope_combo, 1)
        layout.addLayout(scope_row)

        conf_row = QtWidgets.QHBoxLayout()
        self.conf_label = QtWidgets.QLabel(self.tr("Confidence"))
        conf_row.addWidget(self.conf_label)
        self.conf_spin = QtWidgets.QDoubleSpinBox()
        self.conf_spin.setRange(0.01, 1.0)
        self.conf_spin.setDecimals(2)
        self.conf_spin.setSingleStep(0.05)
        self.conf_spin.setValue(0.25)
        conf_row.addWidget(self.conf_spin, 1)
        self.run_button = QtWidgets.QPushButton(self.tr("Run"))
        self.run_button.clicked.connect(self.run_evaluation)
        self.cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_evaluation)
        conf_row.addWidget(self.run_button)
        conf_row.addWidget(self.cancel_button)
        layout.addLayout(conf_row)

        action_row = QtWidgets.QHBoxLayout()
        self.compare_button = QtWidgets.QPushButton(self.tr("Compare…"))
        self.compare_button.clicked.connect(self.open_comparison_window)
        action_row.addWidget(self.compare_button)
        self.use_button = QtWidgets.QPushButton(self.tr("Use for Auto"))
        self.use_button.setEnabled(False)
        self.use_button.setToolTip(
            self.tr(
                "Select this model for auto labeling "
                "(does not run inference)."
            )
        )
        self.use_button.clicked.connect(self.use_for_auto_labeling)
        action_row.addWidget(self.use_button)
        self.copy_button = QtWidgets.QToolButton()
        self.copy_button.setText(self.tr("Copy"))
        self.copy_button.setToolTip(self.tr("Copy all metrics as TSV"))
        self.copy_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonStyle.ToolButtonTextOnly
        )
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self.copy_metrics)
        action_row.addWidget(self.copy_button)
        self.overlay_button = QtWidgets.QToolButton()
        self.overlay_button.setCheckable(True)
        self.overlay_button.setText(self.tr("Predictions"))
        self.overlay_button.setIcon(new_icon("eye", "svg"))
        self.overlay_button.setIconSize(QtCore.QSize(16, 16))
        self.overlay_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.overlay_button.setFixedSize(combo_height, combo_height)
        self.overlay_button.setToolTip(
            self.tr(
                "Show or hide evaluation predictions on the canvas (dashed)."
            )
        )
        self.overlay_button.toggled.connect(
            self._on_overlay_button_toggled
        )
        action_row.addWidget(self.overlay_button)
        layout.addLayout(action_row)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.status_label = QtWidgets.QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.metrics_grid = QtWidgets.QGridLayout()
        self.metrics_grid.setContentsMargins(0, 4, 0, 0)
        self.metrics_grid.setHorizontalSpacing(8)
        self.metrics_grid.setVerticalSpacing(2)
        self.metrics_labels = {}
        self._metric_label_widgets = {}
        self._metric_key_order = []
        metric_specs = (
            ("images", self.tr("Images")),
            ("map50", self.tr("mAP@0.5")),
            ("map5095", self.tr("mAP@0.5:0.95")),
            ("prf", self.tr("P / R / F1")),
            ("counts", self.tr("TP / FP / FN / TN")),
            ("time_mean", self.tr("Average per image")),
            ("time_total", self.tr("Total time")),
            ("classes", self.tr("Class count")),
        )
        grid_row = 0
        for index, (key, label) in enumerate(metric_specs):
            name_label = QtWidgets.QLabel(label)
            name_label.setWordWrap(False)
            value = QtWidgets.QLabel("—")
            value.setWordWrap(True)
            value.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            value.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
            self._metric_label_widgets[key] = name_label
            self.metrics_labels[key] = value
            self._metric_key_order.append(key)
            self.metrics_grid.addWidget(name_label, grid_row, 0)
            self.metrics_grid.addWidget(
                self._make_vertical_separator(), grid_row, 1
            )
            self.metrics_grid.addWidget(value, grid_row, 2)
            grid_row += 1
            if index < len(metric_specs) - 1:
                self.metrics_grid.addWidget(
                    self._make_horizontal_separator(),
                    grid_row,
                    0,
                    1,
                    3,
                )
                grid_row += 1
        self.metrics_grid.setColumnStretch(2, 1)
        self.metrics_grid.setColumnMinimumWidth(1, 1)
        layout.addLayout(self.metrics_grid)
        time_hint = self.tr(
            "Parentheses: model input size, source image size."
        )
        for widget in (
            self._metric_label_widgets["time_mean"],
            self.metrics_labels["time_mean"],
        ):
            widget.setToolTip(time_hint)
        layout.addStretch(1)
        self._update_counts_tooltip(None)

    @staticmethod
    def _make_vertical_separator():
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        line.setFrameShadow(QtWidgets.QFrame.Shadow.Plain)
        line.setStyleSheet("color: palette(mid);")
        return line

    @staticmethod
    def _make_horizontal_separator():
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        line.setFrameShadow(QtWidgets.QFrame.Shadow.Plain)
        line.setStyleSheet("color: palette(mid);")
        return line

    def sizeHint(self):
        # Keep the right sidebar draggable to its previous minimum width: the
        # panel is a compact entry point, not a wide report dashboard.
        hint = super().sizeHint()
        if hint.width() > 300:
            hint.setWidth(300)
        return hint

    # -- dataset/model state ----------------------------------------------
    def _initial_overlay_visibility(self):
        action = getattr(
            getattr(self.host, "actions", None),
            "show_evaluation_predictions",
            None,
        )
        if action is not None:
            return bool(action.isChecked())
        canvas = getattr(self.host, "canvas", None)
        return bool(getattr(canvas, "show_evaluation_predictions", True))

    def sync_overlay_visibility(self, visible):
        """Reflect the current prediction-layer visibility in the panel."""

        visible = bool(visible)
        if self.overlay_button.isChecked() != visible:
            with QtCore.QSignalBlocker(self.overlay_button):
                self.overlay_button.setChecked(visible)
        self.overlay_button.setIcon(
            new_icon("eye" if visible else "eye-off", "svg")
        )

    def _on_overlay_button_toggled(self, checked):
        setter = getattr(
            self.host, "set_evaluation_overlay_visible", None
        )
        if callable(setter):
            setter(bool(checked))
            return
        self.host.set_canvas_params(
            "show_evaluation_predictions", bool(checked)
        )
        self.sync_overlay_visibility(bool(checked))

    def on_dataset_changed(self):
        self._refresh_dataset()

    def on_dataset_ready(self):
        self._refresh_dataset()

    def _connect_model_library(self):
        provider = getattr(self.host, "auto_labeling_widget", None)
        manager = getattr(provider, "model_manager", None)
        if manager is self._model_manager:
            return
        if self._model_manager is not None:
            try:
                self._model_manager.model_configs_changed.disconnect(
                    self._on_model_library_changed
                )
            except (TypeError, RuntimeError):
                pass
        self._model_manager = manager
        if manager is not None:
            manager.model_configs_changed.connect(
                self._on_model_library_changed
            )

    def _on_model_library_changed(self, _configs=None):
        if self._worker is not None:
            self._model_refresh_pending = True
            return
        self._refresh_models()

    def _refresh_dataset(self):
        self._connect_model_library()
        repository = getattr(self.host, "dataset_repository", None)
        database = getattr(self.host, "dataset_database", None)
        self.store = (
            EvaluationStore(database)
            if repository is not None and database is not None
            else None
        )
        if self.store is None:
            self._active_run = None
            self._path_to_id_cache = {}
            self._id_to_path = {}
            self._refresh_models()
            self._update_overlay()
            self._update_counts()
            self.status_label.setText(
                self.tr("Open a dataset database to run evaluation.")
            )
            self.run_button.setEnabled(False)
            self.compare_button.setEnabled(False)
            self.use_button.setEnabled(False)
            return
        self.run_button.setEnabled(True)
        self.compare_button.setEnabled(True)
        self.use_button.setEnabled(True)
        self._path_to_id_cache = self._path_to_id()
        self._id_to_path = {
            image_id: path for path, image_id in self._path_to_id_cache.items()
        }
        self._refresh_models()
        self._load_latest_run()

    def _refresh_models(self):
        provider = getattr(self.host, "auto_labeling_widget", None)
        manager = getattr(provider, "model_manager", None)
        configs = manager.get_model_configs() if manager is not None else []
        current = self.model_combo.currentData()
        self._model_configs = {
            config["name"]: config
            for config in configs
            if config.get("is_custom_model", False)
            and config.get("type") in TYPE_TASKS
        }
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for name, config in sorted(
            self._model_configs.items(),
            key=lambda item: str(item[1].get("display_name") or item[0]).lower(),
        ):
            self.model_combo.addItem(
                str(config.get("display_name") or name), name
            )
        if current not in self._model_configs and self.store is not None:
            latest = self.store.latest_completed_run_any()
            if latest and latest.get("model_key") in self._model_configs:
                current = latest.get("model_key")
        if current in self._model_configs:
            self.model_combo.setCurrentIndex(
                self.model_combo.findData(current)
            )
        self.model_combo.blockSignals(False)
        self._on_model_changed(self.model_combo.currentIndex())

    def _on_model_changed(self, index):
        self._current_model_key = self.model_combo.itemData(index)
        config = self._model_configs.get(self._current_model_key or "", {})
        conf = config.get("conf_threshold") or config.get("box_threshold")
        if conf is None:
            conf = config.get("confidence_threshold")
        if conf is not None:
            self.conf_spin.setValue(float(conf))
        self._load_latest_run()

    def _load_latest_run(self):
        model_key = self.model_combo.currentData()
        if self.store is None or not model_key:
            self._active_run = None
        else:
            self._active_run = self.store.latest_completed_run(model_key)
        self._update_summary()
        self._update_overlay()
        self._update_counts()

    def _update_summary(self):
        run = self._active_run
        if not run:
            for label in self.metrics_labels.values():
                label.setText("—")
            self.copy_button.setEnabled(False)
            self._update_counts_tooltip(None)
            return
        self.copy_button.setEnabled(True)
        metrics = run.get("metrics") or {}
        overall = metrics.get("overall") or {}
        timing = metrics.get("timing") or {}
        self.metrics_labels["images"].setText(str(run.get("image_count", 0)))
        self.metrics_labels["map50"].setText(
            self._fmt(overall.get("mAP50"))
        )
        self.metrics_labels["map5095"].setText(
            self._fmt(overall.get("mAP50_95"))
        )
        self.metrics_labels["prf"].setText(
            "%s / %s / %s"
            % (
                self._fmt(overall.get("precision")),
                self._fmt(overall.get("recall")),
                self._fmt(overall.get("f1")),
            )
        )
        tn = overall.get("image_tn")
        if tn is None:
            tn = overall.get("tn")
        self.metrics_labels["counts"].setText(
            "%s / %s / %s / %s"
            % (
                overall.get("tp", "—"),
                overall.get("fp", "—"),
                overall.get("fn", "—"),
                "—" if tn is None else tn,
            )
        )
        self._update_counts_tooltip(metrics)
        mean_ms = timing.get("mean_ms")
        mean_text = "—"
        if mean_ms is not None:
            mean_text = self.tr("%.1f ms") % float(mean_ms)
            sizes = [
                size
                for size in (
                    self._format_input_size(metrics),
                    self._format_source_sizes(metrics),
                )
                if size != "—"
            ]
            if sizes:
                mean_text = f"{mean_text} ({', '.join(sizes)})"
        self.metrics_labels["time_mean"].setText(mean_text)
        self.metrics_labels["time_total"].setText(
            self.tr("%.1f s (load %.1f s)")
            % (
                float(timing.get("total_ms") or 0.0) / 1000.0,
                float(timing.get("model_load_ms") or 0.0) / 1000.0,
            )
        )
        per_class = metrics.get("per_class") or {}
        self.metrics_labels["classes"].setText(str(len(per_class)))

    def copy_metrics(self):
        """Copy the metrics grid as TSV while value labels stay selectable."""

        rows = [f"{self.tr('Metric')}\t{self.tr('Value')}"]
        for key in self._metric_key_order:
            label = self._metric_label_widgets[key].text()
            value = self.metrics_labels[key].text()
            rows.append(
                f"{self._tsv_cell(label)}\t{self._tsv_cell(value)}"
            )
        QtWidgets.QApplication.clipboard().setText("\n".join(rows))

    @staticmethod
    def _tsv_cell(value):
        return (
            str(value)
            .replace("\t", " ")
            .replace("\r", " ")
            .replace("\n", " ")
        )

    @staticmethod
    def _format_input_size(metrics):
        width = metrics.get("input_width")
        height = metrics.get("input_height")
        try:
            width = int(width)
            height = int(height)
        except (TypeError, ValueError):
            return "—"
        if width <= 0 or height <= 0:
            return "—"
        return f"{width}×{height}"

    @staticmethod
    def _format_source_sizes(metrics):
        pairs = []
        for item in metrics.get("image_sizes") or []:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            try:
                width = int(item[0])
                height = int(item[1])
            except (TypeError, ValueError):
                continue
            if width > 0 and height > 0:
                pairs.append((width, height))
        if not pairs:
            return "—"
        if len(pairs) == 1:
            return f"{pairs[0][0]}×{pairs[0][1]}"
        widths = [item[0] for item in pairs]
        heights = [item[1] for item in pairs]
        return (
            f"{min(widths)}×{min(heights)}–"
            f"{max(widths)}×{max(heights)}"
        )

    def _update_counts_tooltip(self, metrics):
        task = (metrics or {}).get("task")
        if task == "classify":
            text = self.tr(
                "TN is class-flag-level for classification."
            )
        else:
            text = self.tr(
                "TP/FP/FN are object-level; TN is image-level "
                "(no GT and no prediction)."
            )
        for widget in (
            self._metric_label_widgets["counts"],
            self.metrics_labels["counts"],
        ):
            widget.setToolTip(text)

    @staticmethod
    def _fmt(value):
        if value is None:
            return "—"
        try:
            return f"{float(value):.3f}"
        except (TypeError, ValueError):
            return "—"

    # -- path/image helpers ----------------------------------------------
    def _path_to_id(self):
        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            return {}
        root_path = Path(root).resolve()
        result = {}
        for row in repository.image_summaries():
            result[osp.normcase(osp.abspath(str(root_path / row["rel_path"])))] = int(
                row["id"]
            )
        return result

    def _selected_paths(self):
        table = getattr(self.host, "file_list_widget", None)
        files = getattr(self.host, "files", None)
        if table is None or files is None:
            return []
        rows = sorted(
            {index.row() for index in table.selectionModel().selectedRows()}
        )
        return [files.path_at(row) for row in rows if files.path_at(row)]

    def _listed_paths(self):
        files = getattr(self.host, "files", None)
        if files is None:
            return []
        return [
            files.path_at(row)
            for row in range(files.table.rowCount())
            if files.path_at(row)
        ]

    def _scope_paths(self):
        scope = self.scope_combo.currentData()
        if scope == "current":
            filename = getattr(self.host, "filename", None)
            return [str(filename)] if filename else []
        if scope == "selected":
            return self._selected_paths()
        return self._listed_paths()

    # -- overlay / counts --------------------------------------------------
    def on_image_loaded(self):
        self._update_overlay()

    def _update_overlay(self):
        canvas = getattr(self.host, "canvas", None)
        if canvas is None:
            return
        run = self._active_run
        image_id = getattr(self.host, "dataset_image_id", None)
        if self.store is None or not run or image_id is None:
            canvas.clear_evaluation_shapes()
            return
        payloads = self.store.predictions_for_image(
            int(run["id"]), int(image_id)
        )
        shapes = []
        for payload in payloads:
            try:
                shape = Shape().load_from_dict(payload)
            except Exception:  # noqa: BLE001 - skip malformed stored payload
                continue
            shape.visible = True
            shape.selected = False
            shapes.append(shape)
        canvas.set_evaluation_shapes(shapes)

    def _update_counts(self):
        files = getattr(self.host, "files", None)
        if files is None:
            return
        run = self._active_run
        if self.store is None or not run:
            files.clear_inference_counts()
            return
        id_to_path = self._id_to_path
        counts = self.store.counts_for_run(int(run["id"]))
        files.apply_inference_counts(
            {
                id_to_path[image_id]: count
                for image_id, count in counts.items()
                if image_id in id_to_path
            }
        )

    # -- actions -----------------------------------------------------------
    def _import_model(self):
        provider = getattr(self.host, "auto_labeling_widget", None)
        if provider is None or not hasattr(
            provider, "import_custom_model_file"
        ):
            return
        result = provider.import_custom_model_file(load=False)
        if not result:
            return
        self._refresh_models()
        config_file = result.get("config_file")
        for name, config in self._model_configs.items():
            if config.get("config_file") == config_file:
                index = self.model_combo.findData(name)
                if index >= 0:
                    self.model_combo.setCurrentIndex(index)
                break
        self.status_label.setText(self.tr("Model imported."))

    def focus_model(self, model_name):
        """Select a library model and reveal the evaluation tab."""

        show_tab = getattr(self.host, "show_right_tab", None)
        if show_tab is not None:
            show_tab("evaluation")
        if self.store is None:
            self.status_label.setText(
                self.tr("Open a dataset database to run evaluation.")
            )
            return False
        if model_name not in self._model_configs:
            self._refresh_models()
        if model_name not in self._model_configs:
            return False
        index = self.model_combo.findData(model_name)
        if index < 0:
            return False
        if self.model_combo.currentIndex() == index:
            self._load_latest_run()
        else:
            self.model_combo.setCurrentIndex(index)
        return True

    @staticmethod
    def _model_class_names(config):
        classes = config.get("classes")
        if isinstance(classes, dict):
            if classes and all(isinstance(key, int) for key in classes):
                return [str(value) for value in classes.values()]
            return [str(key) for key in classes]
        if isinstance(classes, (list, tuple)):
            return [str(item) for item in classes]
        return []

    def _confirm_auto_labeling_compatibility(self, config):
        repository = getattr(self.host, "dataset_repository", None)
        if repository is None:
            return True
        try:
            dataset_names = {
                str(row.get("name"))
                for row in repository.list_categories()
                if row.get("name")
            }
        except Exception:  # noqa: BLE001 - compatibility is advisory
            return True
        model_names = set(self._model_class_names(config))
        if not dataset_names or not model_names:
            return True
        if not dataset_names.isdisjoint(model_names):
            return True
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Use for Auto Labeling"),
            self.tr(
                "The selected model's classes do not match this dataset's "
                "categories. Auto-labeling may create new categories. Continue?"
            ),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        return answer == QtWidgets.QMessageBox.StandardButton.Yes

    def use_for_auto_labeling(self):
        model_key = self.model_combo.currentData()
        config = self._model_configs.get(model_key or "")
        if config is None:
            self.status_label.setText(self.tr("Choose a model first."))
            return
        if not self._confirm_auto_labeling_compatibility(config):
            return
        provider = getattr(self.host, "auto_labeling_widget", None)
        selector = getattr(provider, "select_model_by_name", None)
        if selector is None or not selector(model_key):
            self.status_label.setText(
                self.tr("Could not select this model for auto labeling.")
            )
            return
        self.status_label.setText(self.tr("Selected in auto labeling."))

    def run_evaluation(self):
        if self.store is None:
            return
        repository = getattr(self.host, "dataset_repository", None)
        if repository is None:
            return
        model_key = self.model_combo.currentData()
        config = self._model_configs.get(model_key or "")
        if config is None:
            self.status_label.setText(self.tr("Choose a model first."))
            return
        paths = self._scope_paths()
        if not paths:
            self.status_label.setText(
                self.tr("No images selected for evaluation.")
            )
            return
        path_to_id = self._path_to_id()
        self._path_to_id_cache = path_to_id
        self._id_to_path = {
            image_id: path for path, image_id in path_to_id.items()
        }
        tasks = []
        annotations = {}
        rows = []
        for path in paths:
            image_id = path_to_id.get(osp.normcase(osp.abspath(str(path))))
            if image_id is None:
                continue
            try:
                annotation = repository.load_annotation(image_id)
            except Exception as exc:  # noqa: BLE001
                self.status_label.setText(
                    self.tr("Could not load annotation: %s") % exc
                )
                continue
            annotations[image_id] = {
                "shapes": annotation.shapes,
                "flags": annotation.flags,
            }
            tasks.append(
                {
                    "image_id": image_id,
                    "path": str(path),
                    "ground_truth": annotation.shapes,
                    "ground_truth_flags": annotation.flags,
                }
            )
            rows.append({"id": image_id, "updated_at": "", "object_count": len(annotation.shapes)})
        if not tasks:
            self.status_label.setText(
                self.tr("No matching dataset images were found.")
            )
            return
        conf = float(self.conf_spin.value())
        params = {
            "conf": conf,
            "iou": config.get("iou_threshold")
            or config.get("nms_threshold")
            or config.get("iou"),
        }
        task_name = task_for_type(config.get("type", ""))
        try:
            run = self.store.create_run(
                model_key=model_key,
                model_name=str(config.get("display_name") or model_key),
                model_type=str(config.get("type") or ""),
                model_path=str(config.get("model_path") or ""),
                classes=config.get("classes"),
                params=params,
                match_params={"match_iou": 0.5, "tn_scope": "image"},
                snapshot_hash=_snapshot_hash(rows, annotations),
                image_count=len(tasks),
                app_version=self._app_version(),
            )
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(
                self.tr("Could not start evaluation: %s") % exc
            )
            return
        self._pending_run_id = int(run["id"])
        self.progress.setRange(0, len(tasks))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.model_combo.setEnabled(False)
        self.use_button.setEnabled(False)
        self.status_label.setText(self.tr("Evaluating…"))
        worker = EvaluationWorker(
            config,
            tasks,
            params,
            match_iou=0.5,
            parent=self,
        )
        self._worker = worker
        worker.status_message.connect(self.status_label.setText)
        worker.progress.connect(self._on_progress)
        worker.image_result.connect(self._on_image_result)
        worker.run_completed.connect(self._on_run_completed)
        worker.run_failed.connect(self._on_run_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    @staticmethod
    def _app_version():
        try:
            from anylabeling.app_info import __version__

            return str(__version__)
        except Exception:  # noqa: BLE001
            return ""

    def _on_progress(self, done, total):
        self.progress.setMaximum(max(1, int(total)))
        self.progress.setValue(int(done))
        self.status_label.setText(
            self.tr("Evaluating… %d/%d") % (int(done), int(total))
        )

    def _on_image_result(self, result):
        run_id = self._pending_run_id
        if self.store is None or run_id is None:
            return
        try:
            self.store.add_image_result(
                run_id,
                image_id=int(result["image_id"]),
                status=result.get("status", "completed"),
                error=result.get("error", ""),
                object_count=int(result.get("object_count", 0)),
                duration_ms=float(result.get("duration_ms", 0.0)),
                result=result.get("result") or {},
                predictions=result.get("predictions") or [],
            )
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(
                self.tr("Could not save evaluation result: %s") % exc
            )
        counts = self.store.counts_for_run(run_id)
        id_to_path = self._id_to_path
        files = getattr(self.host, "files", None)
        if files is not None:
            files.apply_inference_counts(
                {
                    id_to_path[image_id]: count
                    for image_id, count in counts.items()
                    if image_id in id_to_path
                }
            )

    def _on_run_completed(self, payload):
        run_id = self._pending_run_id
        if self.store is None or run_id is None:
            return
        status = payload.get("status", "completed")
        self.store.finish_run(
            run_id,
            status=status,
            metrics=payload.get("metrics") or {},
            duration_ms=float(payload.get("duration_ms", 0.0)),
            model_load_ms=float(payload.get("model_load_ms", 0.0)),
        )
        self._pending_run_id = None
        if status == "completed":
            self.status_label.setText(self.tr("Evaluation completed."))
        else:
            self.status_label.setText(self.tr("Evaluation cancelled."))
        self._load_latest_run()

    def _on_run_failed(self, message):
        run_id = self._pending_run_id
        if self.store is not None and run_id is not None:
            self.store.finish_run(
                run_id, status="failed", error=str(message)
            )
        self._pending_run_id = None
        self.status_label.setText(
            self.tr("Evaluation failed: %s") % message
        )
        self._load_latest_run()

    def _on_worker_finished(self):
        self.progress.setVisible(False)
        self.run_button.setEnabled(self.store is not None)
        self.cancel_button.setEnabled(False)
        self.model_combo.setEnabled(True)
        self.use_button.setEnabled(self.store is not None)
        if self._model_refresh_pending:
            self._model_refresh_pending = False
            if self.store is not None:
                self._refresh_models()
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None

    def cancel_evaluation(self):
        if self._worker is not None:
            self._worker.requestInterruption()
            self.status_label.setText(self.tr("Cancelling…"))

    def open_comparison_window(self):
        if self._window is None:
            self._window = EvaluationWindow(self.host, self)
        self._window.refresh()
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()

    def shutdown(self):
        if self._worker is not None:
            self._worker.requestInterruption()
            self._worker.wait(3000)
        if self._window is not None:
            self._window.close()
