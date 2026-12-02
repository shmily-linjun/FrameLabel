"""RFDETRDialog construction tests (T16).

No training runs here: the dialog must be constructible without ``rfdetr``,
show the three tabs, default to segmentation, keep the resolution step in sync
with the variant, and refuse to start without a dataset.
"""

import pytest
from PyQt6.QtWidgets import QApplication, QWidget

from anylabeling.views.training import rfdetr_dialog as dialog_module
from anylabeling.views.training.rfdetr_dialog import RFDETRDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _dialog():
    host = QWidget()
    host.dataset_root = ""
    dialog = RFDETRDialog(host)
    return host, dialog


def test_dialog_has_the_three_tabs_and_defaults_to_segmentation(app):
    host, dialog = _dialog()
    try:
        tabs = [
            dialog.tab_widget.tabText(index)
            for index in range(dialog.tab_widget.count())
        ]
        assert tabs == ["Data", "Config", "Train"]
        assert dialog.task_combo.currentIndex() == 0
        assert dialog.variant_combo.currentData() == "seg_small"
        assert "24" in dialog.resolution_hint.text()
    finally:
        dialog.close()
        host.close()


def test_switching_to_detect_offers_detection_variants_and_step_32(app):
    host, dialog = _dialog()
    try:
        dialog.task_combo.setCurrentIndex(1)
        assert dialog.variant_combo.currentData() == "det_small"
        assert "32" in dialog.resolution_hint.text()
        keys = [
            dialog.variant_combo.itemData(index)
            for index in range(dialog.variant_combo.count())
        ]
        assert all(key.startswith("det_") for key in keys)
    finally:
        dialog.close()
        host.close()


def test_collect_train_args_carries_the_variant_and_class(app):
    host, dialog = _dialog()
    try:
        args = dialog.collect_train_args()
        assert args["task"] == "Segment"
        assert args["variant"] == "seg_small"
        assert args["class_name"] == "RFDETRSegSmall"
        assert args["batch_size"] == "4"
        assert args["resolution"] == 0
    finally:
        dialog.close()
        host.close()


def test_start_is_blocked_without_a_dataset(app, monkeypatch):
    host, dialog = _dialog()
    warnings = []
    monkeypatch.setattr(
        dialog_module.QMessageBox,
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


def test_export_registers_the_auto_labeling_config(app, monkeypatch, tmp_path):
    class FakeWidget:
        def __init__(self):
            self.loaded = []
            self.visible = True

        def load_custom_model_config(self, path):
            self.loaded.append(path)
            return True

        def isVisible(self):
            return True

    host = QWidget()
    host.dataset_root = ""
    host.auto_labeling_widget = FakeWidget()
    dialog = RFDETRDialog(host)
    model_path = tmp_path / "run" / "best.onnx"
    model_path.parent.mkdir()
    model_path.write_bytes(b"onnx")
    config_path = str(tmp_path / "run" / "model.yaml")
    monkeypatch.setattr(
        dialog_module,
        "create_rfdetr_auto_labeling_config",
        lambda *_args, **_kwargs: config_path,
    )
    try:
        dialog._register_auto_labeling(str(model_path))
        assert host.auto_labeling_widget.loaded == [config_path]
    finally:
        dialog.close()
        host.close()


def test_dataset_directory_is_the_folder_of_the_data_yaml(app, tmp_path):
    host, dialog = _dialog()
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("names: [bolt]\n", encoding="utf-8")
    try:
        dialog.config_widgets["data"].setText(str(data_yaml))
        assert dialog.dataset_directory() == str(tmp_path)
    finally:
        dialog.close()
        host.close()
