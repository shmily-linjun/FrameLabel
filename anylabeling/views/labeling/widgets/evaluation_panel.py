"""Right-sidebar panel and controller for model evaluation.

The panel is the short-lived entry point: choose a model and image scope, run
inference, inspect the selected model's latest result, and open the full
comparison window.  Evaluation results live in the dataset database and are
never written into annotation tables.
"""

from __future__ import annotations

import os.path as osp
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.auto_labeling.onnx_import import TYPE_TASKS
from anylabeling.services.evaluation.preparation import (
    NoMatchingEvaluationImagesError,
    build_latest_model_summary,
    prepare_model_run,
)
from anylabeling.services.evaluation.external_predictions import (
    external_csv_key,
    is_external_run,
)
from anylabeling.services.evaluation.model_library import (
    list_dataset_model_entries,
    migrate_legacy_xalp_to_db,
    resolve_model_configs,
    save_dataset_model,
)
from anylabeling.services.evaluation.snapshot import snapshot_hash
from anylabeling.services.evaluation.store import EvaluationStore
from anylabeling.views.file_dialogs import choose_open_file
from anylabeling.views.labeling.evaluation_controller import (
    EvaluationController,
)
from anylabeling.views.labeling.external_prediction_controller import (
    ExternalPredictionController,
)
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils.qt import new_icon

from .evaluation_window import EvaluationWindow
from .external_prediction_import_dialog import (
    ExternalPredictionImportDialog,
)

# ``host.tr(...)`` in the read-only guards resolves to the labeling context.
TR_CONTEXT = "LabelingWidget"


def _snapshot_hash(rows, annotations):
    """Snapshot hash shared with the external CSV evaluator.

    Kept as a module-level function so existing callers/tests keep working;
    the algorithm lives in ``services.evaluation.snapshot`` so model and
    external runs hash the same ground truth identically.
    """

    return snapshot_hash(rows, annotations)


class EvaluationPanel(QtWidgets.QWidget):
    """Compact evaluation controls for the right sidebar."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.store = None
        self._model_configs = {}
        # Session-only imports in a read-only viewer (never written to DB).
        self._session_only_models = {}
        self._external_sources = {}
        self._active_run = None
        self._latest_summary = None
        self._last_counts_by_image = {}
        self._controller = EvaluationController(self)
        self._external_controller = ExternalPredictionController(self)
        self._external_plan = None
        self._last_csv_dir = ""
        self._path_to_id_cache = {}
        self._id_to_path = {}
        self._window = None
        self._model_manager = None
        self._model_refresh_pending = False
        self._dataset_refresh_pending = False
        self._build_ui()
        self._controller.progress_changed.connect(self._on_progress)
        self._controller.status_message.connect(self.status_label.setText)
        self._controller.save_failed.connect(self._on_save_failed)
        self._controller.image_result_saved.connect(
            self._on_image_result_saved
        )
        self._controller.run_completed.connect(self._on_run_completed)
        self._controller.run_failed.connect(self._on_run_failed)
        self._controller.worker_finished.connect(self._on_worker_finished)
        self._external_controller.progress_changed.connect(
            self._on_external_progress
        )
        self._external_controller.succeeded.connect(
            self._on_external_succeeded
        )
        self._external_controller.failed.connect(self._on_external_failed)
        self._external_controller.cancelled.connect(
            self._on_external_cancelled
        )
        self.sync_overlay_visibility(self._initial_overlay_visibility())
        self._connect_model_library()
        signal = getattr(host, "dataset_changed", None)
        if signal is not None:
            signal.connect(self.on_dataset_changed)
        self._refresh_dataset()

    @property
    def _worker(self):
        return self._controller.worker

    @property
    def _pending_run_id(self):
        return self._controller.pending_run_id

    @property
    def _external_running(self):
        return self._external_controller.is_running()

    def _is_busy(self):
        return (
            self._worker is not None
            or self._external_controller.is_running()
        )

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
        model_row.addWidget(QtWidgets.QLabel(self.tr("Source")))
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
        self.csv_import_button = QtWidgets.QToolButton()
        self.csv_import_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.csv_import_button.setIcon(new_icon("upload", "svg"))
        self.csv_import_button.setIconSize(QtCore.QSize(16, 16))
        self.csv_import_button.setFixedSize(combo_height, combo_height)
        self.csv_import_button.setToolTip(
            self.tr("Import prediction CSV…")
        )
        self.csv_import_button.clicked.connect(
            self._import_external_predictions
        )
        model_row.addWidget(self.csv_import_button)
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
        self._use_tooltip = self.tr(
            "Select this model for auto labeling "
            "(does not run inference)."
        )
        self._use_tooltip_external = self.tr(
            "External CSV predictions cannot be used for auto labeling."
        )
        self._run_tooltip_external = self.tr(
            "External CSV sources are read-only views; import a prediction "
            "CSV to evaluate again."
        )
        self.use_button.setToolTip(self._use_tooltip)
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
        self._set_time_tooltips(False)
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
        self._on_dataset_event()

    def on_dataset_ready(self):
        self._on_dataset_event()

    def _on_dataset_event(self):
        if self._is_busy():
            # Do not swap the store under a running worker/import; refresh
            # once it releases.  An external import targets the old database,
            # so cancel it and apply the pending refresh when it stops.
            self._dataset_refresh_pending = True
            if self._external_controller.is_running():
                self._external_controller.cancel()
            return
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
        if self._is_busy():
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
        self._session_only_models = {}
        if self.store is not None and not self.store.db.read_only:
            root = getattr(self.host, "dataset_root", None)
            if root:
                try:
                    migrate_legacy_xalp_to_db(self.store.db, root)
                except Exception as exc:  # noqa: BLE001 - never block dataset
                    logger.warning(
                        "Could not migrate legacy .xalp evaluation models: %s",
                        exc,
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
            self._sync_controls()
            return
        self._path_to_id_cache = self._path_to_id()
        self._id_to_path = {
            image_id: path for path, image_id in self._path_to_id_cache.items()
        }
        self._refresh_models()
        self._load_latest_run()
        self._sync_controls()

    def _refresh_models(self):
        """Refresh dataset-bound models and external CSV sources.

        With an open dataset database, the model list comes only from that
        dataset's ``evaluation_model`` table in ``xanylabeling.db`` (plus
        session-only entries in a read-only window).
        Without a dataset, the global custom model library is shown as a
        browsing preview; importing then does not attach models to a dataset.
        """

        provider = getattr(self.host, "auto_labeling_widget", None)
        manager = getattr(provider, "model_manager", None)
        configs = manager.get_model_configs() if manager is not None else []
        current = self.model_combo.currentData()
        if self.store is None:
            self._model_configs = {
                config["name"]: config
                for config in configs
                if config.get("is_custom_model", False)
                and config.get("type") in TYPE_TASKS
            }
        else:
            entries = list_dataset_model_entries(self.store.db)
            self._model_configs = resolve_model_configs(
                entries,
                configs,
                TYPE_TASKS,
                session_models=self._session_only_models,
            )
        self._external_sources = self._load_external_sources()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for name, config in sorted(
            self._model_configs.items(),
            key=lambda item: str(item[1].get("display_name") or item[0]).lower(),
        ):
            self.model_combo.addItem(
                str(config.get("display_name") or name), name
            )
        if self._model_configs and self._external_sources:
            self.model_combo.insertSeparator(self.model_combo.count())
        for key, run in sorted(
            self._external_sources.items(),
            key=lambda item: self._external_source_label(item[1]).lower(),
        ):
            self.model_combo.addItem(self._external_source_label(run), key)
        known_keys = set(self._model_configs) | set(self._external_sources)
        if current not in known_keys and self.store is not None:
            latest = self.store.latest_completed_run_any()
            if latest and latest.get("model_key") in known_keys:
                current = latest.get("model_key")
        if current in known_keys:
            index = self.model_combo.findData(current)
            if index >= 0:
                self.model_combo.setCurrentIndex(index)
        self.model_combo.blockSignals(False)
        self._on_model_changed(self.model_combo.currentIndex())

    def _load_external_sources(self):
        """Latest completed external CSV run per source key, newest first."""

        if self.store is None:
            return {}
        try:
            lister = getattr(
                self.store, "latest_completed_runs_by_model", None
            )
            if callable(lister):
                runs = lister()
            else:
                runs = self.store.list_runs(status="completed")
        except Exception:  # noqa: BLE001 - a broken store must not break UI
            return {}
        sources = {}
        for run in runs or []:
            if not is_external_run(run):
                continue
            key = run.get("model_key")
            if key and key not in sources:
                sources[key] = run
        return sources

    def _external_source_label(self, run):
        name, sha, _task = self._external_run_info(run)
        hash8 = str(sha or "")[:8]
        if hash8:
            return self.tr("CSV · %s [%s]") % (name, hash8)
        return self.tr("CSV · %s") % name

    @staticmethod
    def _external_run_info(run):
        params = run.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        csv_info = params.get("csv") or {}
        if not isinstance(csv_info, dict):
            csv_info = {}
        name = (
            csv_info.get("name")
            or run.get("model_name")
            or run.get("model_key")
            or "—"
        )
        sha = csv_info.get("sha256") or ""
        if not sha:
            key = str(run.get("model_key") or "")
            sha = key.rsplit(":", 1)[-1] if ":" in key else ""
        task = (
            params.get("task")
            or ((run.get("metrics") or {}).get("task"))
            or ""
        )
        return str(name), str(sha), str(task)

    def _on_model_changed(self, index):
        self._current_model_key = self.model_combo.itemData(index)
        config = self._model_configs.get(self._current_model_key or "", {})
        conf = config.get("conf_threshold") or config.get("box_threshold")
        if conf is None:
            conf = config.get("confidence_threshold")
        if conf is not None:
            self.conf_spin.setValue(float(conf))
        self._sync_controls()
        self._load_latest_run()

    def _load_latest_run(self):
        model_key = self.model_combo.currentData()
        self._latest_summary = None
        if self.store is None or not model_key:
            self._active_run = None
            self._last_counts_by_image = {}
        elif self._is_external_selected():
            # External CSV imports keep their per-run scope semantics.
            self._active_run = self.store.latest_completed_run(model_key)
        else:
            repository = getattr(self.host, "dataset_repository", None)
            summary = (
                build_latest_model_summary(repository, self.store, model_key)
                if repository is not None
                else None
            )
            if summary is not None:
                self._latest_summary = summary
                self._active_run = summary.run
            else:
                self._active_run = self.store.latest_completed_run(model_key)
        self._update_summary()
        self._update_overlay()
        self._update_counts()

    def _is_external_selected(self):
        key = self.model_combo.currentData()
        return bool(key) and key in self._external_sources

    def _sync_controls(self):
        """Apply the idle/running control matrix for model and CSV sources."""

        store_ready = self.store is not None
        busy = self._is_busy()
        external = self._is_external_selected()
        read_only = bool(getattr(self.host, "dataset_read_only", False))
        editable = store_ready and not busy and not external and not read_only
        self.model_combo.setEnabled(not busy)
        self.import_button.setEnabled(not busy)
        self.csv_import_button.setEnabled(
            store_ready and not busy and not read_only
        )
        self.compare_button.setEnabled(store_ready and not busy)
        self.run_button.setEnabled(editable)
        self.conf_spin.setEnabled(editable)
        self.conf_label.setEnabled(editable)
        self.use_button.setEnabled(editable)
        self.cancel_button.setEnabled(
            self._worker is not None
            or self._external_controller.is_running()
        )
        self.use_button.setToolTip(
            self._use_tooltip_external if external else self._use_tooltip
        )
        self.run_button.setToolTip(
            self._run_tooltip_external if external else ""
        )

    def _set_time_tooltips(self, external):
        if external:
            text = self.tr(
                "Not applicable to external CSV predictions."
            )
        else:
            text = self.tr(
                "Parentheses: model input size, source image size."
            )
        for key in ("time_mean", "time_total"):
            for widget in (
                self._metric_label_widgets[key],
                self.metrics_labels[key],
            ):
                widget.setToolTip(text)

    def _update_summary(self):
        run = self._active_run
        if not run:
            for label in self.metrics_labels.values():
                label.setText("—")
            self.copy_button.setEnabled(False)
            self._update_counts_tooltip(None)
            self._set_time_tooltips(False)
            return
        self.copy_button.setEnabled(True)
        external = is_external_run(run)
        self._set_time_tooltips(external)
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
        if not external and mean_ms is not None:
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
        if external:
            total_text = "—"
        else:
            total_text = self.tr("%.1f s (load %.1f s)") % (
                float(timing.get("total_ms") or 0.0) / 1000.0,
                float(timing.get("model_load_ms") or 0.0) / 1000.0,
            )
        self.metrics_labels["time_total"].setText(total_text)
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
        if self._latest_summary is not None:
            payloads = self._latest_summary.predictions_by_image.get(
                int(image_id), []
            )
        else:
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
            self._last_counts_by_image = {}
            return
        id_to_path = self._id_to_path
        if self._latest_summary is not None:
            counts = self._latest_summary.counts_by_image
        else:
            counts = self.store.counts_for_run(int(run["id"]))
        self._last_counts_by_image = {
            int(image_id): int(value) for image_id, value in counts.items()
        }
        files.apply_inference_counts(
            {
                id_to_path[image_id]: count
                for image_id, count in counts.items()
                if image_id in id_to_path
            }
        )

    # -- actions -----------------------------------------------------------
    def _add_model_to_dataset_list(self, config):
        """Attach a model config to the current dataset's model list.

        Persists into the dataset's ``evaluation_model`` table unless the
        dataset window is read-only (session memory only there, never DB).
        """

        if self.store is None:
            return
        database = self.store.db
        model_key = str(config.get("name") or "").strip()
        cfg_file = config.get("config_file")
        if cfg_file:
            # Use ModelManager's actual loaded name (e.g. _custom_ prefix for
            # freshly imported YAMLs) so focus/auto-labeling lookup matches.
            provider = getattr(self.host, "auto_labeling_widget", None)
            manager = getattr(provider, "model_manager", None)
            avail = manager.get_model_configs() if manager is not None else []
            target_norm = osp.normcase(osp.abspath(str(cfg_file)))
            for item in avail:
                item_file = item.get("config_file")
                if (
                    item_file
                    and osp.normcase(osp.abspath(str(item_file))) == target_norm
                    and item.get("name")
                ):
                    model_key = str(item["name"])
                    break
        if not model_key:
            return
        if (
            database.read_only
            or getattr(self.host, "dataset_read_only", False)
        ):
            # Read-only viewer: session-only visibility, never writes to DB.
            cfg = dict(config)
            cfg["name"] = model_key
            self._session_only_models[model_key] = cfg
            return
        try:
            saved = save_dataset_model(
                database, config, model_key=model_key
            )
            # Ensure subsequent refresh resolves via the saved model_key.
            self._session_only_models.pop(saved["model_key"], None)
        except Exception as exc:  # noqa: BLE001 - keep model usable
            logger.warning(
                "Could not persist evaluation model to dataset database: %s",
                exc,
            )
            cfg = dict(config)
            cfg["name"] = model_key
            self._session_only_models[model_key] = cfg

    def _import_model(self):
        provider = getattr(self.host, "auto_labeling_widget", None)
        if provider is None or not hasattr(
            provider, "import_custom_model_file"
        ):
            return
        result = provider.import_custom_model_file(load=False)
        if not result:
            return
        self._add_model_to_dataset_list(result)
        self._refresh_models()
        config_file = result.get("config_file")
        target_cfg_key = (
            osp.normcase(osp.abspath(str(config_file)))
            if config_file
            else None
        )
        for name, config in self._model_configs.items():
            cfg_path = config.get("config_file")
            if (
                cfg_path
                and target_cfg_key
                and osp.normcase(osp.abspath(str(cfg_path)))
                == target_cfg_key
            ):
                index = self.model_combo.findData(name)
                if index >= 0:
                    self.model_combo.setCurrentIndex(index)
                break
        self.status_label.setText(self.tr("Model imported."))

    def focus_model(self, model_name):
        """Select a model and reveal the evaluation tab.

        Clicking a model's "evaluate" button in auto labeling on an open
        dataset explicitly adds that custom compatible model to this
        dataset's evaluation list (persisted unless the window is read-only).
        """

        show_tab = getattr(self.host, "show_right_tab", None)
        if show_tab is not None:
            show_tab("evaluation")
        if self.store is None:
            self.status_label.setText(
                self.tr("Open a dataset database to run evaluation.")
            )
            return False
        if model_name not in self._model_configs:
            provider = getattr(self.host, "auto_labeling_widget", None)
            manager = getattr(provider, "model_manager", None)
            configs = (
                manager.get_model_configs() if manager is not None else []
            )
            candidate = next(
                (
                    config
                    for config in configs
                    if config.get("name") == model_name
                    and config.get("is_custom_model", False)
                    and config.get("type") in TYPE_TASKS
                    and config.get("config_file")
                ),
                None,
            )
            root = getattr(self.host, "dataset_root", None)
            if candidate is not None and root:
                self._add_model_to_dataset_list(candidate)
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
        if getattr(self.host, "dataset_read_only", False):
            self.status_label.setText(
                self.host.tr("Read-only window: take over editing first.")
            )
            return
        if self._is_external_selected():
            self.status_label.setText(
                self.tr(
                    "External CSV predictions cannot be used for auto "
                    "labeling."
                )
            )
            return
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
        if getattr(self.host, "dataset_read_only", False):
            self.status_label.setText(
                self.host.tr("Read-only window: take over editing first.")
            )
            return
        if self.store is None:
            return
        if self._is_external_selected():
            self.status_label.setText(
                self.tr(
                    "Import a prediction CSV to evaluate an external source."
                )
            )
            return
        if self._external_controller.is_running():
            self.status_label.setText(self.tr("Importing predictions…"))
            return
        if self._worker is not None:
            self.status_label.setText(self.tr("Evaluating…"))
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
        try:
            prepared = prepare_model_run(
                repository,
                self.store,
                paths=paths,
                path_to_id=path_to_id,
                model_key=model_key,
                config=config,
                conf=float(self.conf_spin.value()),
                app_version=self._app_version(),
            )
        except NoMatchingEvaluationImagesError:
            self.status_label.setText(
                self.tr("No matching dataset images were found.")
            )
            return
        except Exception as exc:  # noqa: BLE001 - surface create_run failure
            self.status_label.setText(
                self.tr("Could not start evaluation: %s") % exc
            )
            return
        run_id = int(prepared.run["id"])
        self.progress.setRange(0, len(prepared.tasks))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.status_label.setText(self.tr("Evaluating…"))
        self._controller.start(
            store=self.store,
            run_id=run_id,
            config=config,
            tasks=prepared.tasks,
            params=prepared.params,
            id_to_path=path_to_id,
            match_iou=0.5,
        )
        self._sync_controls()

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

    def _on_image_result_saved(self, run_id):
        if self.store is None or run_id is None:
            return
        try:
            counts = self.store.counts_for_run(run_id)
        except Exception:  # noqa: BLE001 - slot must not abort Qt
            return
        # Keep already-evaluated images' counts visible while a later
        # current-image run writes its own partial results.
        merged = dict(self._last_counts_by_image)
        merged.update(counts)
        id_to_path = self._id_to_path
        files = getattr(self.host, "files", None)
        if files is not None:
            files.apply_inference_counts(
                {
                    id_to_path[image_id]: count
                    for image_id, count in merged.items()
                    if image_id in id_to_path
                }
            )

    def _on_save_failed(self, exc):
        self.status_label.setText(
            self.tr("Could not save evaluation result: %s") % exc
        )

    def _on_run_completed(self, payload):
        status = payload.get("status", "completed")
        if status == "completed":
            self.status_label.setText(self.tr("Evaluation completed."))
        else:
            self.status_label.setText(self.tr("Evaluation cancelled."))
        self._load_latest_run()

    def _on_run_failed(self, message):
        self.status_label.setText(
            self.tr("Evaluation failed: %s") % message
        )
        self._load_latest_run()

    def _on_worker_finished(self):
        self.progress.setVisible(False)
        self._sync_controls()
        if self._dataset_refresh_pending:
            self._dataset_refresh_pending = False
            self._refresh_dataset()
        if self._model_refresh_pending:
            self._model_refresh_pending = False
            if self.store is not None:
                self._refresh_models()
        self._sync_controls()

    # -- external prediction CSV import -----------------------------------
    def _import_external_predictions(self):
        if getattr(self.host, "dataset_read_only", False):
            self.status_label.setText(
                self.host.tr("Read-only window: take over editing first.")
            )
            return
        if self.store is None:
            self.status_label.setText(
                self.tr("Open a dataset database to run evaluation.")
            )
            return
        if self._is_busy():
            return
        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            self.status_label.setText(
                self.tr("Open a dataset database to run evaluation.")
            )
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
        target_ids = []
        seen = set()
        for path in paths:
            image_id = path_to_id.get(osp.normcase(osp.abspath(str(path))))
            if image_id is None or image_id in seen:
                continue
            seen.add(image_id)
            target_ids.append(int(image_id))
        target_ids.sort()
        if not target_ids:
            self.status_label.setText(
                self.tr("No matching dataset images were found.")
            )
            return
        csv_path = choose_open_file(
            self,
            self.tr("Import Prediction CSV"),
            self._last_csv_dir or str(root),
            self.tr("CSV files (*.csv);;All files (*)"),
        )
        if not csv_path:
            return
        self._last_csv_dir = osp.dirname(str(csv_path))
        try:
            active_images = repository.image_summaries()
            category_names = [
                str(row.get("name"))
                for row in repository.list_categories()
                if row.get("name")
            ]
        except Exception as exc:  # noqa: BLE001 - keep the panel usable
            self.status_label.setText(
                self.tr("Could not load dataset metadata: %s") % exc
            )
            return
        dialog = ExternalPredictionImportDialog(
            csv_path,
            dataset_root=str(root),
            active_images=active_images,
            target_image_ids=target_ids,
            category_names=category_names,
            parent=self,
        )
        try:
            accepted = (
                dialog.exec()
                == QtWidgets.QDialog.DialogCode.Accepted
            )
            plan = dialog.plan
        finally:
            dialog.deleteLater()
        if not accepted or plan is None:
            return
        self._start_external_run(plan)

    @staticmethod
    def _plan_external_key(plan):
        model_key = getattr(plan, "model_key", None)
        if model_key:
            return str(model_key)
        task = getattr(plan, "task", "") or ""
        sha = getattr(plan, "csv_sha256", "") or ""
        try:
            return external_csv_key(task, sha)
        except Exception:  # noqa: BLE001 - key is best effort for selection
            return ""

    @staticmethod
    def _plan_target_count(plan):
        counts = getattr(plan, "counts", None) or {}
        try:
            count = int(counts.get("target_images", 0))
        except (TypeError, ValueError):
            count = 0
        if count:
            return count
        return len(getattr(plan, "target_images", None) or ())

    def _start_external_run(self, plan):
        if self.store is None or self._is_busy():
            return
        database = getattr(self.host, "dataset_database", None)
        db_path = getattr(database, "path", None)
        if db_path is None:
            self.status_label.setText(
                self.tr("Open a dataset database to run evaluation.")
            )
            return
        self._external_plan = plan
        total = self._plan_target_count(plan)
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.status_label.setText(self.tr("Importing predictions…"))
        try:
            started = self._external_controller.start(plan, str(db_path))
        except Exception as exc:  # noqa: BLE001 - surface startup failure
            self._on_external_failed(str(exc))
            return
        if not started:
            self._on_external_failed(
                self.tr("Could not start prediction import.")
            )
            return
        self._sync_controls()

    def _on_external_progress(self, done, total):
        self.progress.setMaximum(max(1, int(total)))
        self.progress.setValue(int(done))
        self.status_label.setText(
            self.tr("Importing predictions… %d/%d")
            % (int(done), int(total))
        )

    def _on_external_succeeded(self, result):
        key = ""
        if isinstance(result, dict):
            key = str(result.get("model_key") or "")
        if not key and self._external_plan is not None:
            key = self._plan_external_key(self._external_plan)
        self.progress.setVisible(False)
        self.status_label.setText(
            self.tr("External predictions imported.")
        )
        self._complete_external_task(select_key=key)

    def _on_external_failed(self, message):
        self.progress.setVisible(False)
        self.status_label.setText(
            self.tr("Could not import predictions: %s") % message
        )
        self._complete_external_task()

    def _on_external_cancelled(self):
        self.progress.setVisible(False)
        self.status_label.setText(
            self.tr("Prediction import cancelled.")
        )
        self._complete_external_task()

    def _complete_external_task(self, select_key=None):
        """Restore controls and refresh sources after an external import."""

        self._external_plan = None
        if self._dataset_refresh_pending:
            self._dataset_refresh_pending = False
            self._model_refresh_pending = False
            self._refresh_dataset()
            self._update_overlay()
            self._update_counts()
            self._sync_controls()
            return
        model_refresh_pending = self._model_refresh_pending
        self._model_refresh_pending = False
        if select_key or model_refresh_pending:
            self._refresh_models()
        if select_key:
            index = self.model_combo.findData(select_key)
            if index >= 0:
                if self.model_combo.currentIndex() != index:
                    self.model_combo.setCurrentIndex(index)
                else:
                    self._load_latest_run()
        self._update_overlay()
        self._update_counts()
        self._sync_controls()

    def cancel_evaluation(self):
        if self._external_controller.is_running():
            self._external_controller.cancel()
            self.status_label.setText(self.tr("Cancelling…"))
            return
        if self._worker is not None:
            self._controller.cancel()
            self.status_label.setText(self.tr("Cancelling…"))

    def open_comparison_window(self):
        if self._window is None:
            self._window = EvaluationWindow(self.host, self)
        self._window.refresh()
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()

    def shutdown(self):
        self._external_controller.shutdown()
        self._controller.shutdown()
        if self._window is not None:
            self._window.close()
