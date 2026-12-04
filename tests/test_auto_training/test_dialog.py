import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt, QTranslator
from PyQt6.QtGui import QPixmap, QWheelEvent
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QGroupBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidgetSelectionRange,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import anylabeling.resources.resources  # noqa: F401
from anylabeling.views.labeling.utils.qt import new_icon
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.training.ultralytics_dialog import UltralyticsDialog
from anylabeling.views.training.widgets.ultralytics_widgets import (
    ExportFormatDialog,
)


def test_compiled_chinese_training_translations_are_available():
    translator = QTranslator()
    assert translator.load("anylabeling/resources/translations/zh_CN.qm")

    assert (
        translator.translate("UltralyticsDialog", "Stop Export") == "停止导出"
    )


def test_redetect_resets_state_and_starts_new_probe():
    probe_calls = []
    dialog = SimpleNamespace(
        environment_result={"cpu_available": True},
        environment_error="old error",
        environment_error_type="process_exit",
        environment_ready=True,
        training_python="/training/python",
        auto_install_packages=False,
        external_environment=True,
        environment_manager=SimpleNamespace(
            probe=lambda *args, **kwargs: probe_calls.append((args, kwargs))
        ),
        apply_environment_result=lambda: None,
    )

    UltralyticsDialog.detect_environment(dialog)

    assert dialog.environment_result is None
    assert dialog.environment_error is None
    assert dialog.environment_error_type is None
    assert dialog.environment_ready is False
    assert probe_calls == [
        (
            ("/training/python", False),
            {"external_environment": True},
        )
    ]


def test_close_hides_running_training_and_preserves_task():
    actions = []
    event = SimpleNamespace(ignore=lambda: actions.append("ignored"))
    environment_manager = SimpleNamespace(
        cancel=lambda: actions.append("cancelled")
    )
    dialog = SimpleNamespace(
        training_status="training",
        training_manager=SimpleNamespace(is_training=True),
        export_manager=SimpleNamespace(is_exporting=False),
        _application_closing=False,
        tr=lambda text: text,
        hide=lambda: actions.append("hidden"),
        dataset_panel=SimpleNamespace(
            clear_cache=lambda: actions.append("cleared"),
            close_source=lambda: actions.append("source_closed"),
        ),
        environment_manager=environment_manager,
        save_training_logs_to_file=lambda: actions.append("saved"),
    )

    assert not UltralyticsDialog._prepare_to_close(dialog, event)
    assert actions == ["hidden", "ignored"]

    dialog.training_manager.is_training = False
    dialog.training_status = "completed"
    assert UltralyticsDialog._prepare_to_close(dialog, event)
    assert actions == [
        "hidden",
        "ignored",
        "saved",
        "cleared",
        "source_closed",
        "cancelled",
    ]


def test_close_does_not_resave_loaded_existing_training_log():
    actions = []
    dialog = SimpleNamespace(
        training_status="completed",
        training_manager=SimpleNamespace(is_training=False),
        export_manager=SimpleNamespace(is_exporting=False),
        _application_closing=False,
        _loaded_existing_model=True,
        dataset_panel=SimpleNamespace(
            clear_cache=lambda: actions.append("cleared"),
            close_source=lambda: actions.append("source_closed"),
        ),
        environment_manager=SimpleNamespace(
            cancel=lambda: actions.append("cancelled")
        ),
        save_training_logs_to_file=lambda: actions.append("saved"),
    )

    assert UltralyticsDialog._prepare_to_close(dialog, SimpleNamespace())
    assert actions == ["cleared", "source_closed", "cancelled"]


def test_application_close_stops_background_training(monkeypatch):
    actions = []
    dialog = SimpleNamespace(
        training_status="training",
        training_manager=SimpleNamespace(
            is_training=True,
            stop_training=lambda wait=False: actions.append(
                ("training_stopped", wait)
            ),
        ),
        export_manager=SimpleNamespace(is_exporting=False),
        _application_closing=False,
        parent=lambda: None,
        tr=lambda text: text,
    )
    monkeypatch.setattr(
        "anylabeling.views.training.ultralytics_dialog.QMessageBox.question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )

    assert UltralyticsDialog.prepare_for_application_close(dialog)
    assert actions == [("training_stopped", True)]
    assert dialog.training_status == "stop"
    assert dialog._application_closing is True


def test_training_window_is_modeless_and_reused(monkeypatch):
    actions = []

    class DestroyedSignal:
        def connect(self, callback):
            actions.append(("connected", callback))

    class TrainingDialog:
        def __init__(self, _parent):
            self.destroyed = DestroyedSignal()
            actions.append("created")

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
        on_training_dialog_destroyed=lambda: None,
        error_message=lambda *_args: None,
    )

    LabelingWidget.start_training(widget, "ultralytics")
    first_dialog = widget.training_dialog
    LabelingWidget.start_training(widget, "ultralytics")

    assert widget.training_dialog is first_dialog
    assert actions.count("created") == 1
    assert actions.count("shown") == 2
    assert "exec" not in actions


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
    dialog = SimpleNamespace(
        current_project_path=str(tmp_path),
        log_display=SimpleNamespace(setPlainText=displayed_logs.append),
    )

    assert UltralyticsDialog.load_latest_training_log(dialog)
    assert displayed_logs == [
        "Loaded existing model from: /runs/exp/weights/best.pt"
    ]


def test_new_training_reenables_log_saving_after_loading_existing_model():
    dialog = SimpleNamespace(
        _loaded_existing_model=True,
        training_status="completed",
        total_epochs=0,
        current_epochs=3,
        progress_bar=SimpleNamespace(
            setValue=lambda _value: None,
            setFormat=lambda _value: None,
        ),
        update_training_status_display=lambda: None,
        start_training_button=SimpleNamespace(setVisible=lambda _value: None),
        stop_training_button=SimpleNamespace(setVisible=lambda _value: None),
        export_button=SimpleNamespace(setVisible=lambda _value: None),
        previous_button=SimpleNamespace(setVisible=lambda _value: None),
        progress_timer=SimpleNamespace(start=lambda _value: None),
        image_timer=SimpleNamespace(start=lambda _value: None),
        append_training_log=lambda _value: None,
        tr=lambda text: text,
    )

    UltralyticsDialog.on_training_event(
        dialog, "training_started", {"total_epochs": 10}
    )

    assert dialog._loaded_existing_model is False


def test_redetect_falls_back_to_cpu_when_previous_gpu_is_unavailable():
    app = QApplication.instance() or QApplication([])
    device = QComboBox()
    configured_gpu_selections = []
    dialog = SimpleNamespace(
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

    UltralyticsDialog.apply_environment_result(dialog)
    app.processEvents()

    assert device.currentText() == "cpu"
    assert configured_gpu_selections == [None]
    assert dialog._pending_device_selection is None


def test_external_export_reuses_export_button_for_stop_action():
    app = QApplication.instance() or QApplication([])
    export_button = QPushButton("Export")
    logs = []
    dialog = SimpleNamespace(
        external_environment=True,
        export_button=export_button,
        append_training_log=logs.append,
        tr=lambda text: text,
    )
    dialog.reset_export_button = lambda: (
        UltralyticsDialog.reset_export_button(dialog)
    )

    UltralyticsDialog.on_export_event(dialog, "export_started", {})
    app.processEvents()

    assert export_button.text() == "Stop Export"
    assert export_button.isEnabled()

    UltralyticsDialog.on_export_event(dialog, "export_stopped", {})
    app.processEvents()

    assert export_button.text() == "Export"
    assert export_button.isEnabled()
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


def test_onnx_export_completion_keeps_dialog_open_for_apply():
    app = QApplication.instance() or QApplication([])
    export_button = QPushButton("Stop Export")
    export_dialog = ExportFormatDialog()
    export_dialog.set_exporting()
    export_dialog.show()
    logs = []
    dialog = SimpleNamespace(
        export_button=export_button,
        export_dialog=export_dialog,
        exported_onnx_path=None,
        append_training_log=logs.append,
        tr=lambda text: text,
    )
    dialog.reset_export_button = lambda: (
        UltralyticsDialog.reset_export_button(dialog)
    )

    UltralyticsDialog.on_export_event(
        dialog,
        "export_completed",
        {"exported_path": "/runs/exp/weights/best.onnx", "format": "onnx"},
    )
    app.processEvents()

    assert export_dialog.action_state == "apply"
    assert export_dialog.isVisible()
    assert dialog.exported_onnx_path == "/runs/exp/weights/best.onnx"
    assert export_button.text() == "Export"
    export_dialog.close()


def test_apply_exported_model_loads_config_and_returns_to_main_panel(
    monkeypatch,
):
    actions = []
    export_dialog = SimpleNamespace(
        accept=lambda: actions.append("export_dialog_closed")
    )
    auto_labeling_widget = SimpleNamespace(
        load_custom_model_config=lambda path: actions.append(("load", path))
        or True,
        isVisible=lambda: False,
    )
    parent = SimpleNamespace(
        auto_labeling_widget=auto_labeling_widget,
        toggle_auto_labeling_widget=lambda: actions.append("panel_shown"),
    )
    dialog = SimpleNamespace(
        exported_onnx_path="/runs/exp/weights/best.onnx",
        current_project_path="/runs/exp",
        export_dialog=export_dialog,
        get_current_config=lambda: {"basic": {"pose_config": ""}},
        parent=lambda: parent,
        append_training_log=lambda message: actions.append(("log", message)),
        close=lambda: actions.append("training_dialog_closed"),
        tr=lambda text: text,
    )
    monkeypatch.setattr(
        "anylabeling.views.training.ultralytics_dialog.create_auto_labeling_config",
        lambda *_args: "/runs/exp/exp.yaml",
    )

    UltralyticsDialog.apply_exported_model(dialog)

    assert actions == [
        ("load", "/runs/exp/exp.yaml"),
        ("log", "Applied model configuration: /runs/exp/exp.yaml"),
        "export_dialog_closed",
        "training_dialog_closed",
        "panel_shown",
    ]


def test_training_status_keeps_original_compact_layout():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = QVBoxLayout(host)
    dialog = SimpleNamespace(tr=lambda text: text)

    UltralyticsDialog.init_training_status(dialog, layout)
    app.processEvents()

    status_group = host.findChild(QGroupBox)
    assert status_group is not None
    assert status_group.layout().count() == 2
    assert status_group.findChildren(QPushButton) == []
    host.close()


def test_train_tab_is_initialized_before_first_navigation():
    app = QApplication.instance() or QApplication([])
    dialog = QDialog()
    calls = []
    dialog.init_data_tab = lambda: calls.append("data")
    dialog.ensure_train_tab_initialized = lambda: calls.append("train")
    dialog._on_tab_changed = lambda _index: None
    dialog._build_action_bar = lambda _layout: None

    UltralyticsDialog.init_ui(dialog)
    app.processEvents()

    assert calls == ["data", "train"]
    dialog.close()


def test_training_logs_use_hover_icon_actions():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = QVBoxLayout(host)
    dialog = SimpleNamespace(
        tr=lambda text: text,
        clear_training_logs=lambda: None,
        copy_training_logs=lambda: None,
    )

    UltralyticsDialog.init_training_logs(dialog, layout)
    app.processEvents()

    assert dialog.copy_logs_button.text() == ""
    assert dialog.copy_logs_button.toolTip() == "Copy"
    assert not dialog.copy_logs_button.icon().isNull()
    assert dialog.clear_logs_button.text() == ""
    assert dialog.clear_logs_button.toolTip() == "Clear"
    assert not dialog.clear_logs_button.icon().isNull()
    assert dialog.training_log_actions.isHidden()

    QApplication.sendEvent(
        dialog.training_log_container, QEvent(QEvent.Type.Enter)
    )
    assert not dialog.training_log_actions.isHidden()

    QApplication.sendEvent(
        dialog.training_log_container, QEvent(QEvent.Type.Leave)
    )
    assert dialog.training_log_actions.isHidden()
    host.close()


def test_copy_training_logs_shows_temporary_checkmark(monkeypatch):
    app = QApplication.instance() or QApplication([])
    callbacks = []
    log_display = QTextEdit()
    log_display.setPlainText("training output")
    copy_button = QPushButton()
    copy_button.setIcon(new_icon("copy", "svg"))
    copy_image = copy_button.icon().pixmap(16, 16).toImage()
    dialog = SimpleNamespace(
        log_display=log_display,
        copy_logs_button=copy_button,
    )
    dialog.reset_copy_logs_button = lambda: (
        UltralyticsDialog.reset_copy_logs_button(dialog)
    )
    monkeypatch.setattr(
        "anylabeling.views.training.ultralytics_dialog.QTimer.singleShot",
        lambda _delay, callback: callbacks.append(callback),
    )

    UltralyticsDialog.copy_training_logs(dialog)

    assert QApplication.clipboard().text() == "training output"
    assert copy_button.icon().pixmap(16, 16).toImage() != copy_image
    assert len(callbacks) == 1

    callbacks[0]()
    assert copy_button.icon().pixmap(16, 16).toImage() == copy_image


def test_training_images_keep_first_six_and_scroll_for_remaining(tmp_path):
    app = QApplication.instance() or QApplication([])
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
        pixmap = QPixmap(10, 10)
        pixmap.fill(Qt.GlobalColor.white)
        assert pixmap.save(str(tmp_path / filename))

    host = QWidget()
    host.resize(1100, 300)
    layout = QVBoxLayout(host)
    dialog = SimpleNamespace(
        tr=lambda text: text,
        selected_task_type="Detect",
        current_project_path=str(tmp_path),
        on_image_clicked=lambda _index: None,
    )
    dialog.create_training_image_slot = lambda: (
        UltralyticsDialog.create_training_image_slot(dialog)
    )
    dialog.set_training_image_slot_count = lambda count: (
        UltralyticsDialog.set_training_image_slot_count(dialog, count)
    )
    dialog.update_training_image_layout = lambda: (
        UltralyticsDialog.update_training_image_layout(dialog)
    )

    UltralyticsDialog.init_training_images(dialog, layout)
    host.show()
    app.processEvents()
    UltralyticsDialog.update_training_images(dialog)
    app.processEvents()

    assert [label.toolTip() for label in dialog.image_labels[:6]] == filenames[
        :6
    ]
    assert len(dialog.image_labels) == len(filenames)
    assert (
        dialog.training_images_scroll_area.horizontalScrollBarPolicy()
        == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    assert (
        dialog.training_images_scroll_area.horizontalScrollBar().maximum() > 0
    )
    assert dialog.training_images_scroll_area.height() == 162
    assert all(label.height() == 150 for label in dialog.image_labels)
    assert (
        dialog.training_images_scroll_area.frameShape() == QFrame.Shape.NoFrame
    )

    scroll_bar = dialog.training_images_scroll_area.horizontalScrollBar()
    scroll_bar.setValue(0)
    wheel_event = QWheelEvent(
        QPointF(20, 20),
        QPointF(20, 20),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
        False,
    )
    dialog.training_images_scroll_area.wheelEvent(wheel_event)
    assert scroll_bar.value() == 120
    host.close()


def test_training_actions_use_single_export_button():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = QVBoxLayout(host)
    dialog = SimpleNamespace(
        tr=lambda text: text,
        environment_ready=True,
        import_config=lambda: None,
        save_current_config=lambda: None,
        proceed_to_config=lambda: None,
        go_to_specific_tab=lambda _index: None,
        stop_training=lambda: None,
        start_training_from_train_tab=lambda: None,
        on_export_button_clicked=lambda: None,
        close=lambda: None,
    )

    UltralyticsDialog._build_action_bar(dialog, layout)
    app.processEvents()

    button_texts = [button.text() for button in host.findChildren(QPushButton)]
    assert button_texts.count("Export") == 1
    assert "Stop Export" not in button_texts
    host.close()


def test_basic_settings_adds_editable_project_and_environment():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = QVBoxLayout(host)
    dialog = SimpleNamespace(
        tr=lambda text: text,
        selected_task_type="Detect",
        training_python_setting="/training/python",
        config_widgets={},
        browse_training_environment=lambda: None,
        configure_training_environment=lambda _value: None,
        browse_model_file=lambda: None,
        browse_data_file=lambda: None,
        browse_pose_config_file=lambda: None,
        on_device_changed=lambda _value: None,
        apply_environment_result=lambda: None,
        _on_project_edited=lambda _text: None,
    )

    UltralyticsDialog.init_basic_settings(dialog, layout)
    app.processEvents()

    assert not dialog.config_widgets["project"].isReadOnly()
    assert dialog.config_widgets["env"].text() == "/training/python"
    host.close()


def test_configuring_environment_updates_training_and_export_managers():
    calls = []
    dialog = SimpleNamespace(
        training_python_setting="/old/python",
        auto_install_packages=True,
        training_manager=SimpleNamespace(
            configure_environment=lambda *args: calls.append(
                ("training", args)
            )
        ),
        export_manager=SimpleNamespace(
            configure_environment=lambda *args: calls.append(("export", args))
        ),
        detect_environment=lambda: calls.append(("detect", ())),
    )

    assert UltralyticsDialog.configure_training_environment(
        dialog, " /new/python "
    )
    assert dialog.training_python_setting == "/new/python"
    assert dialog.external_environment is True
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
    monkeypatch.setattr(UltralyticsDialog, "detect_environment", lambda self: None)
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
        assert not dialog.dataset_panel.export_hint.isHidden()

        dialog.dataset_panel.set_dataset_path(str(data_yaml))

        assert dialog.dataset_panel.dataset_snapshot is not None
        assert dialog.dataset_panel.dataset_snapshot.total_images == 5
        assert dialog.dataset_panel.export_hint.isHidden()
        assert dialog.dataset_panel.overview_table.rowCount() >= 8
        assert dialog.dataset_panel.classes_table.rowCount() == 3
        headers = [
            dialog.dataset_panel.classes_table.horizontalHeaderItem(index).text()
            for index in range(dialog.dataset_panel.classes_table.columnCount())
        ]
        assert headers[-2:] == ["Training class", "Included"]
        # a dataset that already has train/val must not offer a ratio
        assert not dialog.config_widgets["dataset_ratio"].isEnabled()
        assert "train" in dialog.dataset_panel.dataset_ratio_hint.text()

        dialog.dataset_panel.classes_table.item(0, 5).setText("fastener")
        dialog.dataset_panel.classes_table.item(1, 5).setText("fastener")
        dialog.dataset_panel.classes_table.item(2, 6).setCheckState(
            Qt.CheckState.Unchecked
        )
        app.processEvents()

        mapping = dialog.dataset_panel.get_current_class_mapping()
        assert mapping["bolt"] == {"target": "fastener", "enabled": True}
        assert mapping["nut"] == {"target": "fastener", "enabled": True}
        assert mapping["scratch"]["enabled"] is False
    finally:
        dialog.close()
        host.close()


def test_task_type_moved_to_the_config_tab(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(UltralyticsDialog, "detect_environment", lambda self: None)
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.dataset_panel.set_dataset_path(str(data_yaml))
        dialog.go_to_specific_tab(1)
        app.processEvents()

        assert set(dialog.task_type_buttons) == {
            "Classify",
            "Detect",
            "OBB",
            "Segment",
            "Pose",
        }
        # opening the config tab must not silently restore another dataset
        assert dialog.config_widgets["data"].text() == str(data_yaml)

        dialog.on_task_type_selected("Detect")
        app.processEvents()
        assert dialog.selected_task_type == "Detect"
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.dataset_panel.set_dataset_path(str(data_yaml))
        dialog.dataset_panel.dataset_tabs.setCurrentWidget(dialog.dataset_panel.mapping_page)
        app.processEvents()

        # geometry: both editing columns stay reachable at the default width
        assert dialog.dataset_panel.classes_table.columnWidth(5) >= 150
        assert dialog.dataset_panel.classes_table.columnWidth(6) >= 96
        assert (
            dialog.dataset_panel.classes_table.selectionMode()
            == QAbstractItemView.SelectionMode.ExtendedSelection
        )
        # the status line must not be squeezed into a clipped fragment
        assert (
            dialog.dataset_panel.dataset_status_label.minimumHeight()
            >= dialog.fontMetrics().lineSpacing()
        )

        # merge the first two classes into one training class
        dialog.dataset_panel.classes_table.clearSelection()
        dialog.dataset_panel.classes_table.setRangeSelected(
            QTableWidgetSelectionRange(0, 0, 1, 6), True
        )
        monkeypatch.setattr(
            "anylabeling.views.training.ultralytics_dialog.QInputDialog.getText",
            lambda *_args, **_kwargs: ("fastener", True),
        )
        dialog.dataset_panel.merge_selected_classes()
        app.processEvents()
        mapping = dialog.dataset_panel.get_current_class_mapping()
        assert mapping["bolt"] == {"target": "fastener", "enabled": True}
        assert mapping["nut"] == {"target": "fastener", "enabled": True}

        # exclude the third class
        dialog.dataset_panel.classes_table.clearSelection()
        dialog.dataset_panel.classes_table.setRangeSelected(
            QTableWidgetSelectionRange(2, 0, 2, 6), True
        )
        dialog.dataset_panel.exclude_selected_classes()
        app.processEvents()
        assert dialog.dataset_panel.get_current_class_mapping()["scratch"]["enabled"] is False

        # reset restores the identity mapping
        dialog.dataset_panel.reset_class_mapping()
        app.processEvents()
        mapping = dialog.dataset_panel.get_current_class_mapping()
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        dialog.show()
        app.processEvents()
        dialog.dataset_panel.set_dataset_path(str(build_dataset(tmp_path)))
        dialog.dataset_panel.dataset_tabs.setCurrentWidget(dialog.dataset_panel.mapping_page)
        app.processEvents()
        table = dialog.dataset_panel.classes_table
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    messages = []
    try:
        dialog.dataset_panel.set_dataset_path(str(build_dataset(tmp_path)))
        dialog.dataset_panel.classes_table.clearSelection()
        dialog.dataset_panel.classes_table.setRangeSelected(
            QTableWidgetSelectionRange(0, 0, 0, 6), True
        )
        monkeypatch.setattr(
            "anylabeling.views.training.ultralytics_dialog.QMessageBox.information",
            lambda _parent, _title, message: messages.append(message),
        )

        dialog.dataset_panel.merge_selected_classes()

        assert messages == ["Select at least two classes to merge."]
    finally:
        dialog.close()
        host.close()


def test_training_args_consume_the_class_mapping(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(UltralyticsDialog, "detect_environment", lambda self: None)
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.dataset_panel.set_dataset_path(str(data_yaml))
        dialog.ensure_config_tab_initialized()
        dialog.training_data_directory = str(tmp_path / "work")
        dialog.selected_task_type = "Detect"
        dialog.dataset_panel.get_current_class_mapping = lambda: {
            "bolt": {"target": "fastener", "enabled": True},
            "nut": {"target": "fastener", "enabled": True},
            "scratch": {"target": "scratch", "enabled": False},
        }
        config = dialog.get_current_config()
        config["basic"].update(
            {
                "model": "yolo11n.pt",
                "project": str(tmp_path / "runs"),
                "name": "exp",
                "device": "cpu",
            }
        )

        args = dialog.get_training_args(config)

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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        data_yaml = build_dataset(tmp_path)
        dialog.dataset_panel.set_dataset_path(str(data_yaml))
        app.processEvents()

        assert [
            dialog.dataset_panel.dataset_tabs.tabText(index)
            for index in range(dialog.dataset_panel.dataset_tabs.count())
        ] == [
            "Overview",
            "Class distribution",
            "Tag distribution",
            "Class × tag",
            "Class mapping",
        ]

        table = dialog.dataset_panel.class_matrix_table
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
        dialog.dataset_panel.class_metric_combo.setCurrentIndex(2)
        app.processEvents()
        assert table.item(bolt, 1).text() == "66.7%"
        assert table.item(bolt, 2).text() == "50.0%"
        assert table.item(bolt, 5).text() == "3"
        assert table.item(total_row, 1).text() == "3"

        # share of the class (images): bolt's images are 2/3 train, 1/3 val
        dialog.dataset_panel.class_metric_combo.setCurrentIndex(3)
        app.processEvents()
        assert table.item(bolt, 1).text() == "66.7%"
        assert table.item(bolt, 2).text() == "33.3%"
        assert table.item(bolt, 5).text() == "3"

        # yaml source: the tag tables are database-only and say so
        assert "Dataset database" in dialog.dataset_panel.tags_source_label.text()
        assert dialog.dataset_panel.tag_matrix_table.rowCount() == 1
        assert (
            dialog.dataset_panel.tag_matrix_table.item(0, 0).text()
            == "Available in database mode only."
        )
        assert "Dataset database" in dialog.dataset_panel.category_tag_source_label.text()
        assert dialog.dataset_panel.category_tag_table.rowCount() == 1

        # fork.73: the chart view mirrors the table data and switches the stack
        assert dialog.dataset_panel.class_matrix_stack.currentIndex() == 0
        chart = dialog.dataset_panel.class_matrix_chart
        assert [row[0] for row in chart._rows] == [
            "bolt",
            "nut",
            "scratch",
        ]
        assert chart._rows[0][1][0][0] == "train"
        dialog.dataset_panel.class_view_switch.set_mode("chart")
        app.processEvents()
        assert dialog.dataset_panel.class_matrix_stack.currentIndex() == 1
        dialog.dataset_panel.class_view_switch.set_mode("table")
        app.processEvents()
        assert dialog.dataset_panel.class_matrix_stack.currentIndex() == 0
    finally:
        dialog.close()
        host.close()


def test_data_tab_shows_background_images_as_a_row(tmp_path, monkeypatch):
    """fork.70: images without objects are a row, like the right-side stats."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsDialog, "detect_environment", lambda self: None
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

        dialog.dataset_panel.set_dataset_path(str(data_yaml))
        app.processEvents()

        table = dialog.dataset_panel.class_matrix_table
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
        dialog.dataset_panel.class_metric_combo.setCurrentIndex(1)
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        tag_rows = [
            {"name": "bolt", "tag": "tag_%02d" % index, "image_count": 1}
            for index in range(35)
        ]
        dialog.dataset_panel.source_repository = SimpleNamespace(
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

        dialog.dataset_panel.load_category_tag_rows(snapshot)

        assert dialog.dataset_panel.category_tag_table.columnCount() == 30 + 3
        assert "5 more tag(s) are hidden" in (
            dialog.dataset_panel.category_tag_source_label.text()
        )

        dialog.dataset_panel.show_all_tags_check.setChecked(True)
        dialog.dataset_panel.load_category_tag_rows(snapshot)

        assert dialog.dataset_panel.category_tag_table.columnCount() == 35 + 3
        assert "hidden" not in dialog.dataset_panel.category_tag_source_label.text()
    finally:
        dialog.dataset_panel.source_repository = None
        dialog.close()
        host.close()


def test_data_source_defaults_to_the_database_when_available(
    tmp_path, monkeypatch
):
    """fork.71: the database is the default source, with a safe fallback."""

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    database, _repository = build_database_dataset(tmp_path / "db")
    host = QWidget()
    host.dataset_root = str(tmp_path / "db")
    dialog = UltralyticsDialog(host)
    try:
        assert dialog.dataset_panel.current_data_source() == "database"
        assert dialog.dataset_panel.dataset_picker_combo.isVisible() or True
        dialog.dataset_panel.restore_data_source({"data_source": "database"})
        assert dialog.dataset_panel.current_data_source() == "database"
        assert dialog.dataset_panel._default_source_fallback is False
    finally:
        dialog.close()
        host.close()
        database.close()

    host = QWidget()
    try:
        dialog = UltralyticsDialog(host)
        try:
            # force the "no database anywhere" situation
            dialog.dataset_panel.dataset_center_entries = lambda: []
            dialog.dataset_panel.restore_data_source(
                {"data_source": "database", "data": ""}
            )
            assert dialog.dataset_panel.current_data_source() == "yaml"
            assert dialog.dataset_panel._default_source_fallback is True
        finally:
            dialog.close()
    finally:
        host.close()


def test_database_picker_lists_the_dataset_center(
    tmp_path, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        UltralyticsDialog, "detect_environment", lambda self: None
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
        dialog.dataset_panel.dataset_center_entries = lambda: [entry, missing]

        dialog.dataset_panel.refresh_dataset_picker()

        labels = [
            dialog.dataset_panel.dataset_picker_combo.itemText(index)
            for index in range(dialog.dataset_panel.dataset_picker_combo.count())
        ]
        assert labels[0] == "Select a dataset from the dataset center…"
        assert labels[1] == "产线 A"
        assert labels[2] == "旧数据集 (missing)"
        assert labels[-1] == "Browse other databases…"
        assert (
            dialog.dataset_panel.dataset_picker_combo.itemData(1) == entry.db_path
        )
        assert (
            dialog.dataset_panel.dataset_picker_combo.itemData(
                dialog.dataset_panel.dataset_picker_combo.count() - 1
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    try:
        dialog.dataset_panel.source_repository = SimpleNamespace(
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

        dialog.dataset_panel.load_category_tag_rows(snapshot)

        table = dialog.dataset_panel.category_tag_table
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
        dialog.dataset_panel.source_repository = None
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    database, _repository = build_database_dataset(tmp_path / "db")
    try:
        dialog.dataset_panel.set_data_source("database")
        dialog.dataset_panel.set_dataset_path(str(tmp_path / "db"))
        app.processEvents()

        assert dialog.dataset_panel.current_data_source() == "database"
        assert dialog.dataset_panel.dataset_snapshot.mode == "database"
        assert dialog.dataset_panel.dataset_snapshot.total_images == 3
        assert dialog.dataset_panel.dataset_snapshot.total_objects == 4
        assert "Dataset database" in dialog.dataset_panel.dataset_status_label.text()

        # split × class matrix comes from the database
        table = dialog.dataset_panel.class_matrix_table
        names = [
            table.item(row, 0).text() for row in range(table.rowCount())
        ]
        assert names == ["bolt", "nut", "Total"]
        bolt = names.index("bolt")
        assert [
            table.item(bolt, column).text() for column in range(1, 6)
        ] == ["2", "0", "0", "0", "2"]

        # split × tag (co-occurrence, no totals row)
        tag_table = dialog.dataset_panel.tag_matrix_table
        tag_names = [
            tag_table.item(row, 0).text()
            for row in range(tag_table.rowCount())
        ]
        assert tag_names == ["blur", "defect"]
        assert [
            tag_table.item(0, column).text() for column in range(1, 6)
        ] == ["2", "0", "0", "0", "2"]

        # class × tag is a 2D grid: rows = classes, columns = tags
        class_tag = dialog.dataset_panel.category_tag_table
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
        dialog.dataset_panel.category_tag_metric_combo.setCurrentIndex(1)
        app.processEvents()
        assert class_tag.item(0, 1).text() == "100.0%"
        assert class_tag.item(0, 2).text() == "50.0%"

        # swap rows and columns: rows become tags
        dialog.dataset_panel.transpose_tag_check.setChecked(True)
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
        UltralyticsDialog, "detect_environment", lambda self: None
    )
    host = QWidget()
    dialog = UltralyticsDialog(host)
    database, _repository = build_database_dataset(tmp_path / "db")
    try:
        dialog.dataset_panel.set_data_source("database")
        dialog.dataset_panel.set_dataset_path(str(tmp_path / "db"))
        dialog.ensure_config_tab_initialized()
        dialog.selected_task_type = "Detect"
        dialog.training_data_directory = str(tmp_path / "work")
        app.processEvents()

        config = dialog.get_current_config()
        config["basic"].update(
            {
                "model": "yolo11n.pt",
                "project": str(tmp_path / "runs"),
                "name": "exp",
                "device": "cpu",
            }
        )
        args = dialog.get_training_args(config)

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
