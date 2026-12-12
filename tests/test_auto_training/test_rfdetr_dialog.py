"""RF-DETR config page / controller tests (T16/T17)."""

import pytest
from PyQt6.QtWidgets import QApplication, QWidget

from anylabeling.views.training import rfdetr_dialog as dialog_module
from anylabeling.views.training import training_window as shell_module
from anylabeling.views.training.rfdetr_dialog import (
    RFDETRConfigPage,
    RFDETRController,
)
from anylabeling.views.training.training_window import TrainingWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _dialog(tmp_path):
    host = QWidget()
    host.dataset_root = ""
    dialog = TrainingWindow(
        RFDETRController(),
        settings_path=str(tmp_path / "settings.json"),
        parent=host,
    )
    return host, dialog, dialog.config_page


def test_window_has_the_three_tabs_and_defaults_to_segmentation(app, tmp_path):
    host, dialog, page = _dialog(tmp_path)
    try:
        tabs = [
            dialog.tab_widget.tabText(index)
            for index in range(dialog.tab_widget.count())
        ]
        assert tabs == ["Data", "Config", "Train"]
        assert page.task_combo.currentIndex() == 0
        assert page.variant_combo.currentData() == "seg_small"
        assert "24" in page.resolution_hint.text()
    finally:
        dialog.close()
        host.close()


def test_switching_to_detect_offers_detection_variants_and_step_32(app, tmp_path):
    host, dialog, page = _dialog(tmp_path)
    try:
        page.task_combo.setCurrentIndex(1)
        assert page.variant_combo.currentData() == "det_small"
        assert "32" in page.resolution_hint.text()
        keys = [
            page.variant_combo.itemData(index)
            for index in range(page.variant_combo.count())
        ]
        assert all(key.startswith("det_") for key in keys)
    finally:
        dialog.close()
        host.close()


def test_collect_train_args_carries_the_variant_and_class(app, tmp_path):
    host, dialog, page = _dialog(tmp_path)
    try:
        args = page.collect_args()
        assert args["task"] == "Segment"
        assert args["variant"] == "seg_small"
        assert args["class_name"] == "RFDETRSegSmall"
        assert args["batch_size"] == "4"
        assert args["resolution"] == 0
    finally:
        dialog.close()
        host.close()


def test_start_is_blocked_without_a_dataset(app, monkeypatch, tmp_path):
    host, dialog, _page = _dialog(tmp_path)
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        dialog.on_start_clicked()
        assert warnings
        assert "dataset" in warnings[0].lower()
        assert dialog.training_manager.is_training is False
    finally:
        dialog.close()
        host.close()


def test_dataset_directory_is_the_folder_of_the_data_yaml(app, tmp_path):
    host, dialog, page = _dialog(tmp_path)
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("names: [bolt]\n", encoding="utf-8")
    try:
        dialog.config_widgets["data"].setText(str(data_yaml))
        assert page.dataset_directory() == str(tmp_path)
    finally:
        dialog.close()
        host.close()


def test_controller_registers_with_zero_based_classes(tmp_path, monkeypatch):
    controller = RFDETRController()
    captured = {}

    def fake_writer(output_dir, model_path, class_names, task, display_name=""):
        captured.update(
            output_dir=output_dir,
            model_path=model_path,
            class_names=list(class_names),
            task=task,
        )
        return str(tmp_path / "model.yaml")

    monkeypatch.setattr(
        dialog_module, "create_rfdetr_auto_labeling_config", fake_writer
    )

    class FakePanel:
        def class_mapping_plan(self):
            return {
                "bolt": {"target": "fastener", "enabled": True},
                "nut": {"target": "fastener", "enabled": True},
                "scratch": {"target": "scratch", "enabled": False},
            }

    class FakeWindow:
        data_panel = FakePanel()

    class FakePage:
        window = FakeWindow()

    controller.page = FakePage()
    config_path = controller.register_export(
        {"model_path": str(tmp_path / "best.onnx")},
        {"task": "Segment", "output_dir": str(tmp_path), "class_name": "RFDETRSegSmall"},
    )

    assert config_path == str(tmp_path / "model.yaml")
    assert captured["class_names"] == ["fastener"]
    assert captured["task"] == "Segment"
    assert captured["model_path"] == str(tmp_path / "best.onnx")


def test_page_is_a_plain_widget_for_the_shell(app):
    page = RFDETRConfigPage(RFDETRController())
    try:
        assert isinstance(page, QWidget)
    finally:
        page.close()


def test_advanced_section_is_collapsible_and_sets_early_stopping(
    app, tmp_path
):
    host, dialog, page = _dialog(tmp_path)
    try:
        assert page.patience_spin.value() == 100
        assert page.advanced_content_widget.isHidden()

        page.toggle_advanced_settings()
        assert not page.advanced_content_widget.isHidden()
        page.toggle_advanced_settings()
        assert page.advanced_content_widget.isHidden()

        # Patience is only editable while early stopping is enabled.
        assert not page.patience_spin.isEnabled()
        page.early_check.setChecked(True)
        assert page.patience_spin.isEnabled()
        page.patience_spin.setValue(1000)
        args = page.collect_args()
        assert args["early_stopping_patience"] == 1000
        assert args["early_stopping"] is True
        page.early_check.setChecked(False)
        assert not page.patience_spin.isEnabled()
    finally:
        dialog.close()
        host.close()
