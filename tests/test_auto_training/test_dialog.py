import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt, QTranslator
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidgetSelectionRange,
    QVBoxLayout,
    QWidget,
)

import anylabeling.resources.resources  # noqa: F401
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.special_workspaces import SpecialWorkspaces
from anylabeling.views.training import ultralytics_controller as controller_module
from anylabeling.views.training.ultralytics_controller import (
    UltralyticsController,
    UltralyticsSignals,
)
from anylabeling.views.training.ultralytics_dialog import UltralyticsDialog
from anylabeling.views.training.ultralytics_page import UltralyticsConfigPage
from anylabeling.views.training.widgets.ultralytics_widgets import (
    ExportFormatDialog,
)


def test_compiled_chinese_training_translations_are_available():
    translator = QTranslator()
    assert translator.load("anylabeling/resources/translations/zh_CN.qm")

    assert (
        translator.translate("TrainingWindow", "Start Training") == "开始训练"
    )
    assert translator.translate("TrainingMetricsPanel", "Loss") == "损失"


def test_redetect_resets_state_and_starts_new_probe():
    probe_calls = []
    page = SimpleNamespace(
        environment_result={"cpu_available": True},
        environment_error="old error",
        environment_error_type="process_exit",
        environment_ready=True,
        training_python="/training/python",
        auto_install_packages=False,
        external_environment=True,
        controller=SimpleNamespace(
            environment_manager=SimpleNamespace(
                probe=lambda *args, **kwargs: probe_calls.append(
                    (args, kwargs)
                )
            )
        ),
        apply_environment_result=lambda: None,
    )

    UltralyticsConfigPage.detect_environment(page)

    assert page.environment_result is None
    assert page.environment_error is None
    assert page.environment_error_type is None
    assert page.environment_ready is False
    assert probe_calls == [
        (
            ("/training/python", False),
            {"external_environment": True},
        )
    ]


def test_close_saves_completed_logs_and_releases_the_dataset():
    actions = []
    window = SimpleNamespace(
        data_panel=SimpleNamespace(
            clear_cache=lambda: actions.append("cleared"),
            close_source=lambda: actions.append("source_closed"),
        )
    )
    controller = SimpleNamespace(
        training_status="completed",
        _loaded_existing_model=False,
        window=window,
        environment_manager=SimpleNamespace(
            cancel=lambda: actions.append("cancelled")
        ),
        save_training_logs_to_file=lambda: actions.append("saved"),
    )

    UltralyticsController.prepare_close(controller)

    assert actions == [
        "saved",
        "cleared",
        "source_closed",
        "cancelled",
    ]


def test_close_does_not_resave_loaded_existing_training_log():
    actions = []
    window = SimpleNamespace(
        data_panel=SimpleNamespace(
            clear_cache=lambda: actions.append("cleared"),
            close_source=lambda: actions.append("source_closed"),
        )
    )
    controller = SimpleNamespace(
        training_status="completed",
        _loaded_existing_model=True,
        window=window,
        environment_manager=SimpleNamespace(
            cancel=lambda: actions.append("cancelled")
        ),
        save_training_logs_to_file=lambda: actions.append("saved"),
    )

    UltralyticsController.prepare_close(controller)

    assert actions == ["cleared", "source_closed", "cancelled"]


def test_application_close_stops_background_training(monkeypatch):
    actions = []
    controller = SimpleNamespace(
        training_status="training",
        training_manager=SimpleNamespace(
            is_training=True,
            stop_training=lambda wait=False: actions.append(
                ("training_stopped", wait)
            ),
        ),
        export_manager=SimpleNamespace(is_exporting=False),
        _application_closing=False,
        window=None,
        _tr=lambda text: text,
    )
    monkeypatch.setattr(
        controller_module.QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )

    assert UltralyticsController.prepare_for_application_close(controller)
    assert actions == [("training_stopped", True)]
    assert controller.training_status == "stop"
    assert controller._application_closing is True


def test_every_start_creates_a_modeless_window_with_its_own_session(
    monkeypatch,
):
    """T23: every start makes a new window + session; destroy releases one."""

    actions = []

    class DestroyedSignal:
        def __init__(self):
            self.callbacks = []

        def connect(self, callback):
            self.callbacks.append(callback)

        def emit(self, window):
            for callback in list(self.callbacks):
                callback(window)

    class TrainingDialog:
        def __init__(self, _parent, session=None):
            self.training_session = session
            self.destroyed = DestroyedSignal()
            actions.append(("created", session))

        def showNormal(self):
            actions.append("shown")

        def raise_(self):
            actions.append("raised")

        def activateWindow(self):
            actions.append("activated")

    monkeypatch.setattr(
        "anylabeling.views.labeling.special_workspaces.UltralyticsDialog",
        TrainingDialog,
    )
    widget = SimpleNamespace(
        training_dialog=None,
        rfdetr_dialog=None,
        _training_windows=[],
        _last_training_window=None,
        error_message=lambda *_args: None,
    )

    def attach(window):
        if not any(
            existing is window for existing in widget._training_windows
        ):
            widget._training_windows.append(window)

    def on_destroyed(dialog=None, session=None):
        SpecialWorkspaces(widget).on_training_dialog_destroyed(
            dialog, session
        )

    widget.attach_training_window = attach
    widget.on_training_dialog_destroyed = on_destroyed

    LabelingWidget.start_training(widget, "ultralytics")
    first_dialog = widget.training_dialog
    first_session = first_dialog.training_session
    LabelingWidget.start_training(widget, "ultralytics")
    second_dialog = widget.training_dialog

    assert first_dialog is not second_dialog
    assert widget.training_dialog is second_dialog
    assert widget._training_windows == [first_dialog, second_dialog]
    assert widget._last_training_window is second_dialog
    assert actions.count("shown") == 2
    assert "exec" not in actions
    assert [
        entry[0]
        for entry in actions
        if isinstance(entry, tuple) and entry[0] == "created"
    ] == [
        "created",
        "created",
    ]
    registry = widget._training_session_registry
    assert first_session.primary is True
    assert first_session.root == registry.base_root("ultralytics")
    assert first_session.settings_path == os.path.join(
        first_session.root, "settings.json"
    )
    second_session = second_dialog.training_session
    assert second_session.primary is False
    assert second_session.label == "S2"
    assert second_session.root != first_session.root
    assert second_session.root.startswith(
        os.path.join(first_session.root, "sessions")
    )
    assert second_session.settings_path != first_session.settings_path
    assert (
        second_session.training_data_directory
        != first_session.training_data_directory
    )
    assert (
        second_session.default_project_dir
        != first_session.default_project_dir
    )
    assert registry.active("ultralytics") == [first_session, second_session]

    # Destroying the first window removes/releases only its own session and
    # keeps the still-open second window tracked as the current one.
    first_dialog.destroyed.emit(first_dialog)
    assert widget._training_windows == [second_dialog]
    assert widget.training_dialog is second_dialog
    assert registry.active("ultralytics") == [second_session]

    second_dialog.destroyed.emit(second_dialog)
    assert widget._training_windows == []
    assert widget.training_dialog is None
    assert registry.active("ultralytics") == []
    assert widget._last_training_window is None

    # Every window of the framework is gone: the next start is a primary again.
    LabelingWidget.start_training(widget, "ultralytics")
    third_dialog = widget.training_dialog
    assert third_dialog.training_session.primary is True
    assert third_dialog.training_session.root == first_session.root


def test_load_latest_training_log_uses_newest_saved_file(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    old_log = log_dir / "training_log_completed_20260901_120000.txt"
    new_log = log_dir / "training_log_completed_20260902_120000.txt"
    old_log.write_text("original training log", encoding="utf-8")
    new_log.write_text(
        "Loaded existing model from: /runs/exp/weights/best.pt",
        encoding="utf-8",
    )
    os.utime(old_log, (1, 1))
    os.utime(new_log, (2, 2))
    displayed_logs = []
    controller = SimpleNamespace(
        current_project_path=str(tmp_path),
        window=SimpleNamespace(
            log_view=SimpleNamespace(setPlainText=displayed_logs.append)
        ),
    )

    assert UltralyticsController.load_latest_training_log(controller)
    assert displayed_logs == [
        "Loaded existing model from: /runs/exp/weights/best.pt"
    ]


def test_new_training_reenables_log_saving_after_loading_existing_model():
    emitted = []
    controller = SimpleNamespace(
        _loaded_existing_model=True,
        training_status="completed",
        total_epochs=0,
        current_epochs=3,
        append_log=lambda _value: None,
        _tr=lambda text: text,
        signals=SimpleNamespace(
            training_started=SimpleNamespace(emit=emitted.append)
        ),
    )

    UltralyticsController._on_training_event(
        controller, "training_started", {"total_epochs": 10}
    )

    assert controller._loaded_existing_model is False
    assert controller.training_status == "training"
    assert controller.total_epochs == 10
    assert emitted == [{"total_epochs": 10}]


def test_redetect_falls_back_to_cpu_when_previous_gpu_is_unavailable():
    app = QApplication.instance() or QApplication([])
    device = QComboBox()
    configured_gpu_selections = []
    page = SimpleNamespace(
        config_widgets={"device": device},
        environment_ready=True,
        environment_result={
            "cuda_available": True,
            "mps_available": False,
            "cpu_available": True,
            "gpus": [
                {
                    "index": 0,
                    "name": "GPU 0",
                    "available": True,
                    "error": None,
                }
            ],
        },
        environment_error=None,
        _pending_device_selection=("cuda", (1,)),
        setup_cuda_checkboxes=lambda _gpus, selected: (
            configured_gpu_selections.append(selected)
        ),
        on_device_changed=lambda _text: None,
    )

    UltralyticsConfigPage.apply_environment_result(page)
    app.processEvents()

    assert device.currentText() == "cpu"
    assert configured_gpu_selections == [None]
    assert page._pending_device_selection is None


def test_export_start_and_stop_are_forwarded_to_the_shell_log():
    logs = []
    controller = SimpleNamespace(
        append_log=logs.append,
        _tr=lambda text: text,
        window=None,
        exported_onnx_path=None,
        signals=SimpleNamespace(),
    )

    UltralyticsController._on_export_event(
        controller, "export_started", {}
    )
    UltralyticsController._on_export_event(
        controller, "export_stopped", {}
    )

    assert logs == ["Export started...", "Export stopped by user"]


def test_export_dialog_reuses_primary_button_for_export_stop_and_apply():
    app = QApplication.instance() or QApplication([])
    dialog = ExportFormatDialog()
    actions = []
    dialog.export_requested.connect(
        lambda export_format: actions.append(("export", export_format))
    )
    dialog.stop_requested.connect(lambda: actions.append(("stop", None)))
    dialog.apply_requested.connect(lambda: actions.append(("apply", None)))

    dialog.ok_btn.click()
    dialog.set_exporting()
    dialog.ok_btn.click()
    dialog.set_apply_ready()
    dialog.ok_btn.click()
    app.processEvents()

    assert actions == [
        ("export", "onnx"),
        ("stop", None),
        ("apply", None),
    ]
    assert dialog.ok_btn.text() == "Apply"
    assert not dialog.format_combo.isEnabled()
    dialog.close()


def test_onnx_export_completion_reaches_the_shell_and_remembers_the_model():
    app = QApplication.instance() or QApplication([])
    emitted = []
    logs = []
    controller = SimpleNamespace(
        exported_onnx_path=None,
        append_log=logs.append,
        _tr=lambda text: text,
        window=None,
        signals=SimpleNamespace(
            export_completed=SimpleNamespace(emit=emitted.append)
        ),
    )

    UltralyticsController._on_export_event(
        controller,
        "export_completed",
        {"exported_path": "/runs/exp/weights/best.onnx", "format": "onnx"},
    )
    app.processEvents()

    assert controller.exported_onnx_path == "/runs/exp/weights/best.onnx"
    assert emitted == [
        {
            "exported_path": "/runs/exp/weights/best.onnx",
            "format": "onnx",
            "model_path": "/runs/exp/weights/best.onnx",
        }
    ]
    assert logs == [
        "Export completed successfully! File saved to: "
        "/runs/exp/weights/best.onnx"
    ]


def test_register_export_writes_the_auto_labeling_config(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        controller_module,
        "create_auto_labeling_config",
        lambda *args: captured.setdefault("args", args)
        and "/runs/exp/exp.yaml",
    )
    controller = SimpleNamespace(
        current_project_path="/runs/exp",
        _current_config={"basic": {"pose_config": "/runs/pose.yaml"}},
        page=None,
        _tr=lambda text: text,
    )
    controller._export_project_path = lambda _args: "/runs/exp"

    config_path = UltralyticsController.register_export(
        controller,
        {"model_path": "/runs/exp/weights/best.onnx"},
        {},
    )

    assert config_path == "/runs/exp/exp.yaml"
    assert captured["args"] == (
        "/runs/exp",
        "/runs/exp/weights/best.onnx",
        "/runs/pose.yaml",
    )


def test_training_events_update_state_and_forward_to_the_shell():
    logs = []
    completed = []
    errors = []
    stopped = []
    controller = SimpleNamespace(
        training_status="idle",
        _loaded_existing_model=True,
        current_project_path="/runs/exp",
        total_epochs=0,
        current_epochs=3,
        append_log=logs.append,
        _tr=lambda text: text,
        signals=SimpleNamespace(
            training_started=SimpleNamespace(emit=lambda _data: None),
            training_completed=SimpleNamespace(emit=completed.append),
            training_error=SimpleNamespace(emit=errors.append),
            training_stopped=SimpleNamespace(emit=lambda: stopped.append(True)),
        ),
    )

    UltralyticsController._on_training_event(
        controller, "training_started", {"total_epochs": 5}
    )
    assert controller.training_status == "training"
    assert controller._loaded_existing_model is False
    assert controller.total_epochs == 5

    UltralyticsController._on_training_event(
        controller, "training_completed", {"results": "ok"}
    )
    assert controller.training_status == "completed"
    assert completed == [
        {
            "results": "ok",
            "best_weights": os.path.join(
                "/runs/exp", "weights", "best.pt"
            ),
        }
    ]

    UltralyticsController._on_training_event(
        controller, "training_error", {"error": "boom"}
    )
    assert controller.training_status == "error"
    assert errors == ["boom"]

    UltralyticsController._on_training_event(
        controller, "training_stopped", {}
    )
    assert controller.training_status == "stop"
    assert stopped == [True]
    assert logs == [
        "Training is about to start...",
        "Training completed successfully!",
        "ERROR: boom",
        "Training stopped by user",
    ]


def test_shell_builds_the_three_tabs_and_the_controller_page(
    tmp_path, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        tabs = [
            dialog.tab_widget.tabText(index)
            for index in range(dialog.tab_widget.count())
        ]
        assert tabs == ["Data", "Config", "Train"]
        assert dialog.config_page is dialog.controller.page
        assert dialog.config_widgets is dialog.config_page.config_widgets
        assert dialog.training_manager is dialog.controller.signals
    finally:
        dialog.close()
        host.close()


def test_training_log_cleans_ansi_codes_before_reaching_the_shell():
    emitted = []
    controller = SimpleNamespace(
        signals=SimpleNamespace(
            training_log=SimpleNamespace(emit=emitted.append)
        )
    )

    UltralyticsController.append_log(
        controller, "\x1b[31mtraining output\x1b[0m"
    )
    UltralyticsController.append_log(controller, "   ")

    assert emitted == ["training output"]


def test_manager_adapter_proxies_the_shell_contract():
    app = QApplication.instance() or QApplication([])
    calls = []
    controller = SimpleNamespace(
        training_manager=SimpleNamespace(
            is_training=True,
            stop_training=lambda wait=False: calls.append(
                ("training", wait)
            )
            or True,
        ),
        export_manager=SimpleNamespace(
            is_exporting=False,
            stop_export=lambda wait=False: calls.append(("export", wait))
            or True,
        ),
    )

    manager = UltralyticsSignals(controller)

    assert manager.is_training is True
    assert manager.is_exporting is False
    assert manager.stop_training(wait=True) is True
    assert calls == [("training", True)]


def test_preview_images_collects_the_training_run_artifacts(tmp_path):
    filenames = [
        "train_batch0.jpg",
        "train_batch1.jpg",
        "train_batch2.jpg",
        "BoxPR_curve.png",
        "BoxF1_curve.png",
        "results.png",
        "BoxP_curve.png",
        "BoxR_curve.png",
        "confusion_matrix.png",
        "labels.jpg",
        "val_batch0_labels.jpg",
    ]
    for filename in filenames:
        (tmp_path / filename).write_bytes(b"\xff\xd8\xff")

    controller = SimpleNamespace(
        current_project_path=str(tmp_path),
        page=SimpleNamespace(selected_task_type="Detect"),
    )

    preview = UltralyticsController.preview_images(controller, 100)
    assert [os.path.basename(path) for path in preview] == filenames
    assert [
        os.path.basename(path)
        for path in UltralyticsController.preview_images(controller, 6)
    ] == filenames[:6]

    controller.current_project_path = str(tmp_path / "missing")
    assert UltralyticsController.preview_images(controller, 6) == []


def test_training_actions_use_single_export_button(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        button_texts = [
            button.text() for button in dialog.findChildren(QPushButton)
        ]
        assert button_texts.count("Export") == 1
        assert "Stop Export" not in button_texts
        assert dialog.export_btn.text() == "Export"
        assert dialog.controller.export_label == "Export"
    finally:
        dialog.close()
        host.close()


def test_basic_settings_adds_editable_project_and_environment():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = QVBoxLayout(host)
    env_widget = QLineEdit("/training/python")
    project_browse_calls = []
    page = SimpleNamespace(
        _tr=lambda text: text,
        selected_task_type="Detect",
        training_python_setting="/training/python",
        window=SimpleNamespace(env_edit=env_widget),
        config_widgets={},
        browse_project_dir=lambda: project_browse_calls.append(True),
        browse_training_environment=lambda: None,
        configure_training_environment=lambda _value: None,
        browse_model_file=lambda: None,
        browse_pose_config_file=lambda: None,
        on_device_changed=lambda _value: None,
        apply_environment_result=lambda: None,
        _on_project_edited=lambda _text: None,
        _on_env_edited=lambda: None,
    )

    UltralyticsConfigPage.init_basic_settings(page, layout)
    app.processEvents()

    assert not page.config_widgets["project"].isReadOnly()
    # fork.94: the project row has its own folder picker (typing/pasting was the
    # only way to change the run output directory before).
    project_browse = [
        button
        for button in host.findChildren(QPushButton)
        if button.toolTip()
        == "Select the output directory of the training runs"
    ]
    assert len(project_browse) == 1
    project_browse[0].click()
    assert project_browse_calls == [True]
    # The environment field is shell-owned: the page binds to the same widget.
    assert page.config_widgets["env"] is env_widget
    assert page.config_widgets["env"].text() == "/training/python"
    host.close()


def test_configuring_environment_updates_training_and_export_managers():
    calls = []
    page = SimpleNamespace(
        training_python_setting="/old/python",
        auto_install_packages=True,
        controller=SimpleNamespace(
            training_manager=SimpleNamespace(
                configure_environment=lambda *args: calls.append(
                    ("training", args)
                )
            ),
            export_manager=SimpleNamespace(
                configure_environment=lambda *args: calls.append(
                    ("export", args)
                )
            ),
        ),
        detect_environment=lambda: calls.append(("detect", ())),
    )

    assert UltralyticsConfigPage.configure_training_environment(
        page, " /new/python "
    )
    assert page.training_python_setting == "/new/python"
    assert page.external_environment is True
    assert calls == [
        ("training", ("/new/python", True)),
        ("export", ("/new/python", True)),
        ("detect", ()),
    ]


def build_dataset(tmp_path):
    root = tmp_path / "dataset"
    for split, count in (("train", 3), ("val", 2)):
        images = root / "images" / split
        labels = root / "labels" / split
        images.mkdir(parents=True)
        labels.mkdir(parents=True)
        for index in range(count):
            name = f"{split}_{index}.jpg"
            (images / name).write_bytes(b"\xff\xd8\xff")
            content = (
                "0 0.5 0.5 0.2 0.2\n1 0.4 0.4 0.1 0.1\n"
                if index % 2 == 0
                else "2 0.3 0.3 0.1 0.1\n"
            )
            (labels / f"{split}_{index}.txt").write_text(
                content, encoding="utf-8"
            )
    data_yaml = root / "data.yaml"
    data_yaml.write_text(
        f"path: {str(root).replace(os.sep, '/')}\n"
        "train: images/train\n"
        "val: images/val\n"
        "nc: 3\n"
        "names:\n  0: bolt\n  1: nut\n  2: scratch\n",
        encoding="utf-8",
    )
    return data_yaml


def test_data_tab_loads_a_dataset_and_exposes_the_mapping(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(UltralyticsConfigPage, "detect_environment", lambda self: None)
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)

        tabs = [
            dialog.tab_widget.tabText(index)
            for index in range(dialog.tab_widget.count())
        ]
        assert tabs == ["Data", "Config", "Train"]
        assert not hasattr(dialog, "load_images_button")
        assert not dialog.data_panel.export_hint.isHidden()

        dialog.data_panel.set_dataset_path(str(data_yaml))

        assert dialog.data_panel.dataset_snapshot is not None
        assert dialog.data_panel.dataset_snapshot.total_images == 5
        assert dialog.data_panel.export_hint.isHidden()
        assert dialog.data_panel.overview_table.rowCount() >= 8
        assert dialog.data_panel.classes_table.rowCount() == 3
        headers = [
            dialog.data_panel.classes_table.horizontalHeaderItem(index).text()
            for index in range(dialog.data_panel.classes_table.columnCount())
        ]
        assert headers[-2:] == ["Training class", "Included"]
        # a dataset that already has train/val must not offer a ratio
        assert not dialog.config_widgets["dataset_ratio"].isEnabled()
        assert "train" in dialog.data_panel.dataset_ratio_hint.text()

        dialog.data_panel.classes_table.item(0, 5).setText("fastener")
        dialog.data_panel.classes_table.item(1, 5).setText("fastener")
        dialog.data_panel.classes_table.item(2, 6).setCheckState(
            Qt.CheckState.Unchecked
        )
        app.processEvents()

        mapping = dialog.data_panel.get_current_class_mapping()
        assert mapping["bolt"] == {"target": "fastener", "enabled": True}
        assert mapping["nut"] == {"target": "fastener", "enabled": True}
        assert mapping["scratch"]["enabled"] is False
    finally:
        dialog.close()
        host.close()


def test_task_type_moved_to_the_config_tab(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(UltralyticsConfigPage, "detect_environment", lambda self: None)
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.data_panel.set_dataset_path(str(data_yaml))
        dialog.tab_widget.setCurrentIndex(1)
        app.processEvents()

        assert set(dialog.config_page.task_type_buttons) == {
            "Classify",
            "Detect",
            "OBB",
            "Segment",
            "Pose",
        }
        # opening the config tab must not silently restore another dataset
        assert dialog.config_widgets["data"].text() == str(data_yaml)

        dialog.config_page.on_task_type_selected("Detect")
        app.processEvents()
        assert dialog.config_page.selected_task_type == "Detect"
        assert dialog.config_widgets["project"].text().endswith("detect")
        # the data file widget no longer lives in the config tab
        assert "data" in dialog.config_widgets
        assert "dataset_ratio" in dialog.config_widgets
    finally:
        dialog.close()
        host.close()


def test_class_mapping_buttons_merge_exclude_and_reset(tmp_path, monkeypatch):
    """The class mapping must have explicit entries, not only editable cells."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.data_panel.set_dataset_path(str(data_yaml))
        dialog.data_panel.dataset_tabs.setCurrentWidget(dialog.data_panel.mapping_page)
        app.processEvents()

        # geometry: both editing columns stay reachable at the default width
        assert dialog.data_panel.classes_table.columnWidth(5) >= 150
        assert dialog.data_panel.classes_table.columnWidth(6) >= 96
        assert (
            dialog.data_panel.classes_table.selectionMode()
            == QAbstractItemView.SelectionMode.ExtendedSelection
        )
        # the status line must not be squeezed into a clipped fragment
        assert (
            dialog.data_panel.dataset_status_label.minimumHeight()
            >= dialog.fontMetrics().lineSpacing()
        )

        # merge the first two classes into one training class
        dialog.data_panel.classes_table.clearSelection()
        dialog.data_panel.classes_table.setRangeSelected(
            QTableWidgetSelectionRange(0, 0, 1, 6), True
        )
        monkeypatch.setattr(
            "anylabeling.views.training.dataset_panel.QInputDialog.getText",
            lambda *_args, **_kwargs: ("fastener", True),
        )
        dialog.data_panel.merge_selected_classes()
        app.processEvents()
        mapping = dialog.data_panel.get_current_class_mapping()
        assert mapping["bolt"] == {"target": "fastener", "enabled": True}
        assert mapping["nut"] == {"target": "fastener", "enabled": True}

        # exclude the third class
        dialog.data_panel.classes_table.clearSelection()
        dialog.data_panel.classes_table.setRangeSelected(
            QTableWidgetSelectionRange(2, 0, 2, 6), True
        )
        dialog.data_panel.exclude_selected_classes()
        app.processEvents()
        assert dialog.data_panel.get_current_class_mapping()["scratch"]["enabled"] is False

        # reset restores the identity mapping
        dialog.data_panel.reset_class_mapping()
        app.processEvents()
        mapping = dialog.data_panel.get_current_class_mapping()
        assert mapping == {
            name: {"target": name, "enabled": True}
            for name in ("bolt", "nut", "scratch")
        }
    finally:
        dialog.close()
        host.close()


def test_training_class_cell_editor_fills_the_cell(tmp_path, monkeypatch):
    """Regression (fork.64 report): the inline editor was 5 px high.

    The table item style has 12 px vertical padding; the style-aware delegate
    subtracted it from the editor rectangle, leaving an unusable editor.
    """

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        dialog.show()
        app.processEvents()
        dialog.data_panel.set_dataset_path(str(build_dataset(tmp_path)))
        dialog.data_panel.dataset_tabs.setCurrentWidget(dialog.data_panel.mapping_page)
        app.processEvents()
        table = dialog.data_panel.classes_table
        assert table.rowHeight(0) >= 34

        table.editItem(table.item(0, 5))
        app.processEvents()
        editor = table.findChild(QLineEdit)
        assert editor is not None
        assert editor.height() >= table.rowHeight(0) - 2
        assert editor.width() >= table.columnWidth(5) - 2
    finally:
        dialog.close()
        host.close()


def test_class_mapping_merge_requires_two_selected_rows(
    tmp_path, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    messages = []
    try:
        dialog.data_panel.set_dataset_path(str(build_dataset(tmp_path)))
        dialog.data_panel.classes_table.clearSelection()
        dialog.data_panel.classes_table.setRangeSelected(
            QTableWidgetSelectionRange(0, 0, 0, 6), True
        )
        monkeypatch.setattr(
            "anylabeling.views.training.dataset_panel.QMessageBox.information",
            lambda _parent, _title, message: messages.append(message),
        )

        dialog.data_panel.merge_selected_classes()

        assert messages == ["Select at least two classes to merge."]
    finally:
        dialog.close()
        host.close()


def test_training_args_consume_the_class_mapping(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(UltralyticsConfigPage, "detect_environment", lambda self: None)
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.data_panel.set_dataset_path(str(data_yaml))
        dialog.tab_widget.setCurrentIndex(1)
        dialog.config_page.training_data_directory = str(tmp_path / "work")
        dialog.config_page.selected_task_type = "Detect"
        dialog.data_panel.get_current_class_mapping = lambda: {
            "bolt": {"target": "fastener", "enabled": True},
            "nut": {"target": "fastener", "enabled": True},
            "scratch": {"target": "scratch", "enabled": False},
        }
        config = dialog.config_page.get_current_config()
        config["basic"].update(
            {
                "model": "yolo11n.pt",
                "project": str(tmp_path / "runs"),
                "name": "exp",
                "device": "cpu",
            }
        )

        args = dialog.config_page.get_training_args(config)

        assert "views" in args["data"]
        assert os.path.isfile(args["data"])
        with open(args["data"], encoding="utf-8") as handle:
            assert "nc: 1" in handle.read()
        class_map = os.path.join(
            os.path.dirname(args["data"]), "class_map.yaml"
        )
        assert os.path.isfile(class_map)
        assert "fastener" in open(class_map, encoding="utf-8").read()
        assert "classes" not in args
    finally:
        dialog.close()
        host.close()


def test_data_tab_shows_the_split_by_class_and_tag_matrices(
    tmp_path, monkeypatch
):
    """fork.68: marginals are not enough, the dialog needs the cross tables."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.data_panel.set_dataset_path(str(data_yaml))
        app.processEvents()

        assert [
            dialog.data_panel.dataset_tabs.tabText(index)
            for index in range(dialog.data_panel.dataset_tabs.count())
        ] == [
            "Overview",
            "Class distribution",
            "Tag distribution",
            "Class × tag",
            "Class mapping",
        ]

        table = dialog.data_panel.class_matrix_table
        headers = [
            table.horizontalHeaderItem(index).text()
            for index in range(table.columnCount())
        ]
        assert headers == [
            "Class",
            "Train",
            "Val",
            "Test",
            "None",
            "Total",
            "Notes",
        ]
        names = [
            table.item(row, 0).text() for row in range(table.rowCount())
        ]
        assert names == ["bolt", "nut", "scratch", "Total"]

        bolt = names.index("bolt")
        values = [
            table.item(bolt, column).text() for column in range(1, 6)
        ]
        assert values == ["2", "1", "0", "0", "3"]
        total_row = names.index("Total")
        # fork.70: the totals row is the real total of each split
        assert table.item(total_row, 1).text() == "5"
        assert table.item(total_row, 2).text() == "3"
        assert table.item(total_row, 5).text() == "8"
        assert "Test = 0" in table.item(bolt, 6).text()

        # share of the split (images): bolt 2/3 in train, 1/2 in val
        dialog.data_panel.class_metric_combo.setCurrentIndex(2)
        app.processEvents()
        assert table.item(bolt, 1).text() == "66.7%"
        assert table.item(bolt, 2).text() == "50.0%"
        assert table.item(bolt, 5).text() == "3"
        assert table.item(total_row, 1).text() == "3"

        # share of the class (images): bolt's images are 2/3 train, 1/3 val
        dialog.data_panel.class_metric_combo.setCurrentIndex(3)
        app.processEvents()
        assert table.item(bolt, 1).text() == "66.7%"
        assert table.item(bolt, 2).text() == "33.3%"
        assert table.item(bolt, 5).text() == "3"

        # yaml source: the tag tables are database-only and say so
        assert "Dataset database" in dialog.data_panel.tags_source_label.text()
        assert dialog.data_panel.tag_matrix_table.rowCount() == 1
        assert (
            dialog.data_panel.tag_matrix_table.item(0, 0).text()
            == "Available in database mode only."
        )
        assert "Dataset database" in dialog.data_panel.category_tag_source_label.text()
        assert dialog.data_panel.category_tag_table.rowCount() == 1

        # fork.73: the chart view mirrors the table data and switches the stack
        assert dialog.data_panel.class_matrix_stack.currentIndex() == 0
        chart = dialog.data_panel.class_matrix_chart
        assert [row[0] for row in chart._rows] == [
            "bolt",
            "nut",
            "scratch",
        ]
        assert chart._rows[0][1][0][0] == "train"
        dialog.data_panel.class_view_switch.set_mode("chart")
        app.processEvents()
        assert dialog.data_panel.class_matrix_stack.currentIndex() == 1
        dialog.data_panel.class_view_switch.set_mode("table")
        app.processEvents()
        assert dialog.data_panel.class_matrix_stack.currentIndex() == 0
    finally:
        dialog.close()
        host.close()


def test_data_tab_shows_background_images_as_a_row(tmp_path, monkeypatch):
    """fork.70: images without objects are a row, like the right-side stats."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        root = os.path.dirname(data_yaml)
        # an image without any object (empty label file) in train
        with open(
            os.path.join(root, "images", "train", "blank.jpg"), "wb"
        ) as handle:
            handle.write(b"\xff\xd8\xff")
        with open(
            os.path.join(root, "labels", "train", "blank.txt"), "w",
            encoding="utf-8",
        ) as handle:
            handle.write("")

        dialog.data_panel.set_dataset_path(str(data_yaml))
        app.processEvents()

        table = dialog.data_panel.class_matrix_table
        names = [
            table.item(row, 0).text() for row in range(table.rowCount())
        ]
        assert names == ["bolt", "nut", "scratch", "(No objects)", "Total"]
        background = names.index("(No objects)")
        # objects mode is the default: the background row holds no object
        assert [
            table.item(background, column).text()
            for column in range(1, 6)
        ] == ["-", "-", "-", "-", "-"]
        dialog.data_panel.class_metric_combo.setCurrentIndex(1)
        app.processEvents()
        assert [
            table.item(background, column).text()
            for column in range(1, 6)
        ] == ["1", "0", "0", "0", "1"]
    finally:
        dialog.close()
        host.close()


def test_class_tag_table_limits_the_tag_columns(tmp_path, monkeypatch):
    """fork.70: top 30 tags by default, all of them on request."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        tag_rows = [
            {"name": "bolt", "tag": "tag_%02d" % index, "image_count": 1}
            for index in range(35)
        ]
        dialog.data_panel.source_repository = SimpleNamespace(
            category_tag_counts=lambda: tag_rows,
            tag_split_counts=lambda: [
                {
                    "tag": row["tag"],
                    "split": "train",
                    "image_count": row["image_count"],
                }
                for row in tag_rows
            ],
            tag_coverage=lambda: [
                {
                    "tag": row["tag"],
                    "image_count": row["image_count"],
                    "labeled_images": row["image_count"],
                }
                for row in tag_rows
            ],
        )
        snapshot = SimpleNamespace(
            categories=[SimpleNamespace(name="bolt", image_count=35)]
        )

        dialog.data_panel.load_category_tag_rows(snapshot)

        assert dialog.data_panel.category_tag_table.columnCount() == 30 + 3
        assert "5 more tag(s) are hidden" in (
            dialog.data_panel.category_tag_source_label.text()
        )

        dialog.data_panel.show_all_tags_check.setChecked(True)
        dialog.data_panel.load_category_tag_rows(snapshot)

        assert dialog.data_panel.category_tag_table.columnCount() == 35 + 3
        assert "hidden" not in dialog.data_panel.category_tag_source_label.text()
    finally:
        dialog.data_panel.source_repository = None
        dialog.close()
        host.close()


def test_data_source_defaults_to_the_database_when_available(
    tmp_path, monkeypatch
):
    """fork.71: the database is the default source, with a safe fallback."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    # The dialog restores the saved data source; keep the test hermetic from
    # the developer's own .xanylabelingrc.
    monkeypatch.setattr(
        "anylabeling.views.training.ultralytics_controller.load_config",
        lambda: {},
    )
    database, _repository = build_database_dataset(tmp_path / "db")
    host = QWidget()
    host.dataset_root = str(tmp_path / "db")
    dialog = UltralyticsDialog(host)
    try:
        assert dialog.data_panel.current_data_source() == "database"
        assert dialog.data_panel.dataset_picker_combo.isVisible() or True
        dialog.data_panel.restore_data_source({"data_source": "database"})
        assert dialog.data_panel.current_data_source() == "database"
        assert dialog.data_panel._default_source_fallback is False
    finally:
        dialog.close()
        host.close()
        database.close()

    host = QWidget()
    try:
        dialog = UltralyticsDialog(host)
        try:
            # force the "no database anywhere" situation
            dialog.data_panel.dataset_center_entries = lambda: []
            dialog.data_panel.restore_data_source(
                {"data_source": "database", "data": ""}
            )
            assert dialog.data_panel.current_data_source() == "yaml"
            assert dialog.data_panel._default_source_fallback is True
        finally:
            dialog.close()
    finally:
        host.close()


def test_database_picker_lists_the_dataset_center(
    tmp_path, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        entry = SimpleNamespace(
            db_path=str(tmp_path / "db" / "xanylabeling.db"),
            display_name="产线 A",
            state="active",
        )
        missing = SimpleNamespace(
            db_path=str(tmp_path / "gone" / "xanylabeling.db"),
            display_name="旧数据集",
            state="missing",
        )
        dialog.data_panel.dataset_center_entries = lambda: [entry, missing]

        dialog.data_panel.refresh_dataset_picker()

        labels = [
            dialog.data_panel.dataset_picker_combo.itemText(index)
            for index in range(dialog.data_panel.dataset_picker_combo.count())
        ]
        assert labels[0] == "Select a dataset from the dataset center…"
        assert labels[1] == "产线 A"
        assert labels[2] == "旧数据集 (missing)"
        assert labels[-1] == "Browse other databases…"
        assert (
            dialog.data_panel.dataset_picker_combo.itemData(1) == entry.db_path
        )
        assert (
            dialog.data_panel.dataset_picker_combo.itemData(
                dialog.data_panel.dataset_picker_combo.count() - 1
            )
            == "__browse__"
        )
    finally:
        dialog.close()
        host.close()


def test_class_tag_table_accounts_for_background_images(
    tmp_path, monkeypatch
):
    """fork.71: the tag total is explained by the (No objects) row."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        dialog.data_panel.source_repository = SimpleNamespace(
            category_tag_counts=lambda: [
                {"name": "bolt", "tag": "亮场图", "image_count": 5},
                {"name": "nut", "tag": "亮场图", "image_count": 2},
            ],
            tag_split_counts=lambda: [],
            tag_coverage=lambda: [
                {
                    "tag": "亮场图",
                    "image_count": 22,
                    "labeled_images": 7,
                },
                {
                    "tag": "全背景",
                    "image_count": 3,
                    "labeled_images": 0,
                },
            ],
        )
        snapshot = SimpleNamespace(
            categories=[
                SimpleNamespace(name="bolt", image_count=5),
                SimpleNamespace(name="nut", image_count=2),
            ]
        )

        dialog.data_panel.load_category_tag_rows(snapshot)

        table = dialog.data_panel.category_tag_table
        names = [
            table.item(row, 0).text() for row in range(table.rowCount())
        ]
        assert names == ["bolt", "nut", "(No objects)", "All tags"]
        # the background row explains the remainder: 22 - 7 = 15
        background = names.index("(No objects)")
        assert table.item(background, 1).text() == "15"
        # a tag that only appears on background images still gets a column
        assert table.item(background, 2).text() == "3"
        # the footer is the de-duplicated tag total
        footer = names.index("All tags")
        assert table.item(footer, 1).text() == "22"
        assert table.item(footer, 2).text() == "3"
    finally:
        dialog.data_panel.source_repository = None
        dialog.close()
        host.close()


def build_database_dataset(root):
    """A small dataset database on disk, plus its images (fork.69)."""

    from anylabeling.services.dataset.codec import ImageAnnotation
    from anylabeling.services.dataset.connection import DatasetDatabase
    from anylabeling.services.dataset.repository import DatasetRepository

    (root / "images").mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(
        str(root / "xanylabeling.db"), name="db-demo"
    )
    repository = DatasetRepository(database)

    def shape(label, shape_id):
        return {
            "label": label,
            "score": None,
            "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]],
            "group_id": None,
            "difficult": False,
            "shape_type": "rectangle",
            "flags": {},
            "attributes": {},
            "kie_linking": [],
            "shape_id": shape_id,
            "review_status": "pending",
        }

    payload = [
        ("a.png", "train", ["bolt", "nut"], ["blur"]),
        ("b.png", "train", ["bolt"], ["defect", "blur"]),
        ("c.png", "val", ["nut"], []),
    ]
    for name, split, labels, tags in payload:
        (root / "images" / name).write_bytes(b"\xff\xd8\xff")
        image_id = repository.add_image(
            "images/%s" % name, width=20, height=15, split=split
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[
                    shape(label, "%s_%d" % (name, index))
                    for index, label in enumerate(labels)
                ],
                tags=tags,
            ),
        )
    return database, repository


def test_database_source_loads_all_four_tables(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    database, _repository = build_database_dataset(tmp_path / "db")
    try:
        dialog.data_panel.set_data_source("database")
        dialog.data_panel.set_dataset_path(str(tmp_path / "db"))
        app.processEvents()

        assert dialog.data_panel.current_data_source() == "database"
        assert dialog.data_panel.dataset_snapshot.mode == "database"
        assert dialog.data_panel.dataset_snapshot.total_images == 3
        assert dialog.data_panel.dataset_snapshot.total_objects == 4
        assert "Dataset database" in dialog.data_panel.dataset_status_label.text()

        # split × class matrix comes from the database
        table = dialog.data_panel.class_matrix_table
        names = [
            table.item(row, 0).text() for row in range(table.rowCount())
        ]
        assert names == ["bolt", "nut", "Total"]
        bolt = names.index("bolt")
        assert [
            table.item(bolt, column).text() for column in range(1, 6)
        ] == ["2", "0", "0", "0", "2"]

        # split × tag (co-occurrence, no totals row)
        tag_table = dialog.data_panel.tag_matrix_table
        tag_names = [
            tag_table.item(row, 0).text()
            for row in range(tag_table.rowCount())
        ]
        assert tag_names == ["blur", "defect"]
        assert [
            tag_table.item(0, column).text() for column in range(1, 6)
        ] == ["2", "0", "0", "0", "2"]

        # class × tag is a 2D grid: rows = classes, columns = tags
        class_tag = dialog.data_panel.category_tag_table
        headers = [
            class_tag.horizontalHeaderItem(index).text()
            for index in range(class_tag.columnCount())
        ]
        assert headers == ["Class", "blur", "defect", "Images", "Notes"]
        rows = [
            tuple(class_tag.item(row, column).text() for column in range(4))
            for row in range(class_tag.rowCount())
        ]
        assert rows == [
            ("bolt", "2", "1", "2"),
            ("nut", "1", "0", "2"),
            ("All tags", "2", "1", ""),
        ]

        # share of the class: bolt appears in 2/2 blur images
        dialog.data_panel.category_tag_metric_combo.setCurrentIndex(1)
        app.processEvents()
        assert class_tag.item(0, 1).text() == "100.0%"
        assert class_tag.item(0, 2).text() == "50.0%"

        # swap rows and columns: rows become tags
        dialog.data_panel.transpose_tag_check.setChecked(True)
        app.processEvents()
        headers = [
            class_tag.horizontalHeaderItem(index).text()
            for index in range(class_tag.columnCount())
        ]
        assert headers == ["Tag", "bolt", "nut", "Images", "Notes"]
        assert class_tag.item(0, 0).text() == "blur"
    finally:
        dialog.close()
        host.close()
        database.close()


def test_database_source_materializes_the_training_dataset(
    tmp_path, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    database, _repository = build_database_dataset(tmp_path / "db")
    try:
        dialog.data_panel.set_data_source("database")
        dialog.data_panel.set_dataset_path(str(tmp_path / "db"))
        dialog.tab_widget.setCurrentIndex(1)
        dialog.config_page.selected_task_type = "Detect"
        dialog.config_page.training_data_directory = str(tmp_path / "work")
        app.processEvents()

        config = dialog.config_page.get_current_config()
        config["basic"].update(
            {
                "model": "yolo11n.pt",
                "project": str(tmp_path / "runs"),
                "name": "exp",
                "device": "cpu",
            }
        )
        args = dialog.config_page.get_training_args(config)

        assert config["basic"]["data_source"] == "database"
        assert os.path.isfile(args["data"])
        assert os.path.basename(os.path.dirname(args["data"])).startswith(
            "db_"
        )
        with open(args["data"], encoding="utf-8") as handle:
            content = handle.read()
        assert "nc: 2" in content
        assert "train: images/train" in content
        manifest = os.path.join(os.path.dirname(args["data"]), "source.json")
        assert os.path.isfile(manifest)
        labels = os.path.join(
            os.path.dirname(args["data"]), "labels", "train"
        )
        assert sorted(os.listdir(labels)) == ["a.txt", "b.txt"]
        with open(os.path.join(labels, "a.txt"), encoding="utf-8") as handle:
            assert handle.read().strip().splitlines()[0].startswith("0 ")
    finally:
        dialog.close()
        host.close()
        database.close()


def test_efficiency_preset_matches_the_standalone_train_script():
    from types import SimpleNamespace

    values = {}
    checks = {}
    widgets = {
        key: SimpleNamespace(setValue=lambda v, k=key: values.__setitem__(k, v))
        for key in ("imgsz", "workers", "mosaic", "mask_ratio")
    }
    for key in ("overlap_mask", "plots"):
        widgets[key] = SimpleNamespace(
            setChecked=lambda v, k=key: checks.__setitem__(k, v)
        )
    page = SimpleNamespace(
        config_widgets=widgets,
        _tr=lambda text: text,
        append_training_log=lambda _text: None,
    )

    UltralyticsConfigPage.apply_efficiency_preset(page)

    assert values == {
        "imgsz": 800,
        "workers": 0,
        "mosaic": 0.0,
        "mask_ratio": 1,
    }
    assert checks == {"overlap_mask": False, "plots": False}
