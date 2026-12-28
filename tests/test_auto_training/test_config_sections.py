"""T20: both training config pages group their controls into four sections.

Sections: ``Data & Output`` -> ``Model`` -> ``Training`` -> ``Advanced``.
The change is pure layout: every widget key, default value and behaviour that
crosses the moved widgets (device/environment, pose visibility, project
picker, advanced collapse, load/save, argument collection) must stay the same.
"""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QWidget,
)

import anylabeling.resources.resources  # noqa: F401
from anylabeling.services.auto_training.rfdetr import config as rfdetr_config
from anylabeling.services.auto_training.ultralytics.config import (
    DEFAULT_TRAINING_CONFIG,
    get_default_project_dir,
)
from anylabeling.views.training import ultralytics_page as ultralytics_page_module
from anylabeling.views.training.rfdetr_dialog import RFDETRConfigPage
from anylabeling.views.training.ultralytics_page import UltralyticsConfigPage

SECTION_TITLES = ["Data & Output", "Model", "Training", "Advanced"]
LEGACY_TITLES = {
    "Basic Settings",
    "Train Settings",
    "Basic",
    "Dataset",
    "Advanced Settings",
}

#: ``config_widgets`` keys before T20 (50 keys).  The Data tab adds ``data``
#: and ``dataset_ratio`` to the shell map; the config page owns these.
ULTRALYTICS_CONFIG_KEYS = {
    "amp",
    "batch",
    "box",
    "cache",
    "close_mosaic",
    "cls",
    "cos_lr",
    "degrees",
    "device",
    "dfl",
    "dropout",
    "env",
    "epochs",
    "fraction",
    "hsv_h",
    "hsv_s",
    "hsv_v",
    "imgsz",
    "kobj",
    "lr0",
    "lrf",
    "mask_ratio",
    "model",
    "momentum",
    "mosaic",
    "multi_scale",
    "name",
    "optimizer",
    "overlap_mask",
    "patience",
    "perspective",
    "plots",
    "pose",
    "pose_config",
    "project",
    "rect",
    "resume",
    "save",
    "save_period",
    "scale",
    "shear",
    "single_cls",
    "time",
    "translate",
    "val",
    "warmup_bias_lr",
    "warmup_epochs",
    "warmup_momentum",
    "weight_decay",
    "workers",
}

ULTRALYTICS_TRAINING_KEYS = (
    "device",
    "epochs",
    "batch",
    "imgsz",
    "workers",
    "single_cls",
)

ULTRALYTICS_ADVANCED_KEYS = (
    # Training Strategy
    "time",
    "patience",
    "close_mosaic",
    "optimizer",
    "cos_lr",
    "amp",
    "multi_scale",
    # Learning Rate
    "lr0",
    "lrf",
    "momentum",
    "weight_decay",
    # Warmup Parameters
    "warmup_epochs",
    "warmup_momentum",
    "warmup_bias_lr",
    # Augmentation Settings
    "hsv_h",
    "hsv_s",
    "hsv_v",
    "degrees",
    "translate",
    "scale",
    "shear",
    "perspective",
    "mosaic",
    "overlap_mask",
    "mask_ratio",
    # Regularization
    "dropout",
    "fraction",
    "rect",
    # Loss Weights
    "box",
    "cls",
    "dfl",
    "pose",
    "kobj",
    # Checkpoint and Validation
    "save_period",
    "val",
    "plots",
    "save",
    "resume",
    "cache",
)

ULTRALYTICS_ADVANCED_GROUP_TITLES = {
    "Training Strategy",
    "Learning Rate",
    "Warmup Parameters",
    "Augmentation Settings",
    "Regularization",
    "Loss Weights",
    "Checkpoint and Validation",
}


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ultralytics_page(app, monkeypatch):
    """A standalone YOLO page with deterministic (empty) saved config."""

    monkeypatch.setattr(ultralytics_page_module, "load_config", lambda: {})
    host = QWidget()
    host.env_edit = QLineEdit("/training/python")
    page = UltralyticsConfigPage(
        SimpleNamespace(append_log=lambda _text: None), host
    )
    try:
        yield page
    finally:
        page.close()
        host.close()


@pytest.fixture
def rfdetr_page(app):
    host = QWidget()
    page = RFDETRConfigPage(SimpleNamespace(), host)
    try:
        yield page
    finally:
        page.close()
        host.close()


def _top_level_widgets(page):
    """Widgets of the scroll content layout, in visual order."""

    scroll = page.findChild(QScrollArea)
    assert scroll is not None
    layout = scroll.widget().layout()
    assert layout is not None
    widgets = []
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if widget is not None:
            widgets.append(widget)
    return widgets


def _section_titles(page):
    titles = []
    for widget in _top_level_widgets(page):
        if isinstance(widget, QGroupBox):
            titles.append(widget.title())
        elif widget is page.advanced_container:
            titles.append(page.advanced_header_label.text())
    return titles


def _widget_value(widget):
    if isinstance(widget, QCheckBox):
        return widget.isChecked()
    if isinstance(widget, QComboBox):
        return widget.currentText()
    if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
        return widget.value()
    if isinstance(widget, QLineEdit):
        return widget.text()
    raise AssertionError(f"unsupported widget: {type(widget)!r}")


# -- section titles/order -------------------------------------------------
def test_both_config_pages_use_the_same_four_sections_in_order(
    ultralytics_page, rfdetr_page
):
    assert _section_titles(ultralytics_page) == SECTION_TITLES
    assert _section_titles(rfdetr_page) == SECTION_TITLES

    # The YOLO task-type bar stays a separate strip before the four sections
    # (it is not a section and was not folded into Model).
    ul_top = _top_level_widgets(ultralytics_page)
    assert len(ul_top) == 5
    task_bar = ul_top[0]
    assert not isinstance(task_bar, QGroupBox)
    assert task_bar is not ultralytics_page.advanced_container
    assert all(
        task_bar.isAncestorOf(button)
        for button in ultralytics_page.task_type_buttons.values()
    )
    assert ul_top[1] is ultralytics_page.data_output_group
    assert ul_top[2] is ultralytics_page.model_group
    assert ul_top[3] is ultralytics_page.training_group
    assert ul_top[4] is ultralytics_page.advanced_container

    rf_top = _top_level_widgets(rfdetr_page)
    assert len(rf_top) == 4
    assert rf_top[0] is rfdetr_page.data_output_group
    assert rf_top[1] is rfdetr_page.model_group
    assert rf_top[2] is rfdetr_page.training_group
    assert rf_top[3] is rfdetr_page.advanced_container

    # Advanced is last on both pages.
    assert ul_top[-1] is ultralytics_page.advanced_container
    assert rf_top[-1] is rfdetr_page.advanced_container


def test_legacy_section_titles_are_gone_from_both_config_pages(
    ultralytics_page, rfdetr_page
):
    for page in (ultralytics_page, rfdetr_page):
        group_titles = {
            group.title() for group in page.findChildren(QGroupBox)
        }
        assert group_titles & LEGACY_TITLES == set(), group_titles
        labels = {label.text() for label in page.findChildren(QLabel)}
        assert "Advanced Settings" not in labels
        assert page.advanced_header_label.text() == "Advanced"
        assert page.advanced_container.isAncestorOf(
            page.advanced_header_label
        )

    # The RF-DETR advanced content keeps its own "Model" sub-group; the
    # top-level Model group is the task/variant/resolution section.
    rf_sub_titles = {
        group.title()
        for group in rfdetr_page.advanced_content_widget.findChildren(
            QGroupBox
        )
    }
    assert rf_sub_titles == {"Training Strategy", "Model"}
    assert rfdetr_page.model_group.isAncestorOf(rfdetr_page.task_combo)


def test_advanced_sections_start_collapsed_and_toggle_on_both_pages(
    ultralytics_page, rfdetr_page
):
    for page in (ultralytics_page, rfdetr_page):
        assert page.advanced_content_widget.isHidden()
        assert page.advanced_toggle_btn.icon().isNull() is False
        assert page.advanced_toggle_btn.text() == ""
        assert page.advanced_container.isAncestorOf(
            page.advanced_content_widget
        )

        page.advanced_toggle_btn.click()
        assert not page.advanced_content_widget.isHidden()
        page.advanced_toggle_btn.click()
        assert page.advanced_content_widget.isHidden()


# -- widget attribution ---------------------------------------------------
def test_ultralytics_widgets_live_in_the_expected_sections(ultralytics_page):
    page = ultralytics_page
    widgets = page.config_widgets

    for key in ("project", "name"):
        assert page.data_output_group.isAncestorOf(widgets[key]), key
    for key in ("model", "pose_config"):
        assert page.model_group.isAncestorOf(widgets[key]), key
    for key in ULTRALYTICS_TRAINING_KEYS:
        assert page.training_group.isAncestorOf(widgets[key]), key
    for key in ULTRALYTICS_ADVANCED_KEYS:
        assert page.advanced_content_widget.isAncestorOf(widgets[key]), key

    # Advanced is a sibling of Training, not nested in it; the old "Basic"
    # sub-group inside Training is gone.
    assert not page.training_group.isAncestorOf(
        page.advanced_content_widget
    )
    assert page.training_group.findChildren(QGroupBox) == []
    assert not page.model_group.isAncestorOf(widgets["device"])
    assert {
        group.title()
        for group in page.advanced_content_widget.findChildren(QGroupBox)
    } == ULTRALYTICS_ADVANCED_GROUP_TITLES

    # The project / model / pose browse buttons stayed with their rows.
    browse_text = page._tr("Browse")
    project_browse = [
        button
        for button in page.data_output_group.findChildren(QPushButton)
        if button.text() == browse_text
    ]
    assert len(project_browse) == 1
    assert project_browse[0].toolTip() == page._tr(
        "Select the output directory of the training runs"
    )
    assert len(
        [
            button
            for button in page.model_group.findChildren(QPushButton)
            if button.text() == browse_text
        ]
    ) == 2


def test_rfdetr_widgets_live_in_the_expected_sections(rfdetr_page):
    page = rfdetr_page

    for widget in (
        page.dataset_dir_label,
        page.output_edit,
        page.output_btn,
    ):
        assert page.data_output_group.isAncestorOf(widget)
    for widget in (
        page.task_combo,
        page.variant_combo,
        page.resolution_combo,
        page.resolution_hint,
    ):
        assert page.model_group.isAncestorOf(widget)
    for widget in (
        page.device_combo,
        page.epochs_spin,
        page.batch_combo,
        page.accum_spin,
        page.lr_spin,
        page.lr_encoder_spin,
        page.early_check,
        page.patience_label,
        page.patience_spin,
    ):
        assert page.training_group.isAncestorOf(widget)

    for widget in (
        page.ema_check,
        page.tensorboard_check,
        page.backbone_label,
        page.resume_edit,
    ):
        assert page.advanced_content_widget.isAncestorOf(widget)
        assert not page.training_group.isAncestorOf(widget)

    assert page.training_group.findChildren(QGroupBox) == []
    assert {
        group.title()
        for group in page.advanced_content_widget.findChildren(QGroupBox)
    } == {"Training Strategy", "Model"}
    # The advanced "Model" sub-group is not the top-level Model section.
    assert not page.model_group.isAncestorOf(page.resume_edit)
    assert not page.model_group.isAncestorOf(page.ema_check)


# -- regressions tied to the moved widgets --------------------------------
def test_ultralytics_config_widgets_keys_and_defaults_unchanged(
    ultralytics_page,
):
    page = ultralytics_page
    widgets = page.config_widgets

    assert set(widgets) == ULTRALYTICS_CONFIG_KEYS
    for key, expected in DEFAULT_TRAINING_CONFIG.items():
        if key == "classes":
            continue  # not a config-page widget (Data tab owns it)
        assert _widget_value(widgets[key]) == expected, key

    assert widgets["name"].text() == "exp"
    assert widgets["project"].text() == os.path.join(
        get_default_project_dir(), "detect"
    )
    assert widgets["model"].text() == ""
    assert widgets["pose_config"].text() == ""
    # The environment field is still the shell's widget.
    assert widgets["env"] is page.window.env_edit
    assert widgets["env"].text() == "/training/python"


def test_ultralytics_environment_probe_still_drives_the_training_device(
    ultralytics_page,
):
    page = ultralytics_page
    device = page.config_widgets["device"]

    # init_train_settings applies the initial (not yet probed) state after
    # creating the device widget.
    assert [device.itemText(index) for index in range(device.count())] == [
        page._tr("Detecting...")
    ]
    assert not device.isEnabled()
    assert page.device_checkboxes.isHidden()

    page.on_environment_event(
        "environment_detected",
        {
            "cpu_available": True,
            "cuda_available": True,
            "mps_available": False,
            "torch_version": "2.0",
            "ultralytics_version": "8.0",
            "gpus": [
                {
                    "index": 0,
                    "name": "GPU A",
                    "available": True,
                    "error": None,
                },
                {
                    "index": 1,
                    "name": "GPU B",
                    "available": False,
                    "error": "busy",
                },
            ],
        },
    )

    assert device.isEnabled()
    assert [device.itemText(index) for index in range(device.count())] == [
        "cuda",
        "cpu",
    ]
    assert device.currentText() == "cuda"
    assert not page.device_checkboxes.isHidden()
    layout = page.device_checkboxes.layout()
    checkboxes = [
        layout.itemAt(index).widget() for index in range(layout.count())
    ]
    assert [box.property("gpu_index") for box in checkboxes] == [0, 1]
    assert [box.isEnabled() for box in checkboxes] == [True, False]

    page.on_device_changed("cpu")
    assert page.device_checkboxes.isHidden()


def test_ultralytics_task_switch_still_controls_pose_and_project(
    ultralytics_page, monkeypatch, tmp_path
):
    page = ultralytics_page
    assert page.pose_config_label.isHidden()
    assert page.config_widgets["pose_config"].isHidden()

    page.on_task_type_selected("Pose")
    assert not page.pose_config_label.isHidden()
    assert not page.config_widgets["pose_config"].isHidden()
    for index in range(page.pose_config_layout.count()):
        widget = page.pose_config_layout.itemAt(index).widget()
        assert widget is not None and not widget.isHidden()
    assert page.config_widgets["project"].text() == os.path.join(
        get_default_project_dir(), "pose"
    )

    page.on_task_type_selected("Detect")
    assert page.pose_config_label.isHidden()
    assert page.config_widgets["pose_config"].isHidden()
    assert page.config_widgets["project"].text() == os.path.join(
        get_default_project_dir(), "detect"
    )

    custom = tmp_path / "custom-runs"
    monkeypatch.setattr(
        ultralytics_page_module,
        "choose_directory",
        lambda *args, **kwargs: str(custom),
    )
    page.browse_project_dir()
    assert page.config_widgets["project"].text() == str(custom)
    assert page._auto_project is False
    # An explicitly picked folder stops following the per-task default.
    page.on_task_type_selected("Pose")
    assert page.config_widgets["project"].text() == str(custom)


def test_ultralytics_load_and_save_config_still_targets_moved_widgets(
    ultralytics_page,
):
    page = ultralytics_page
    page.on_environment_event(
        "environment_detected",
        {
            "cpu_available": True,
            "cuda_available": True,
            "mps_available": False,
            "torch_version": "2.0",
            "ultralytics_version": "8.0",
            "gpus": [{"index": 0, "name": "GPU", "available": True}],
        },
    )

    page.load_config_to_ui(
        {
            "basic": {
                "project": "/runs/custom",
                "name": "trial",
                "model": "/models/custom.pt",
                "pose_config": "/configs/pose.yaml",
                "device": "cpu",
            },
            "train": {
                "epochs": 12,
                "batch": 2,
                "imgsz": 320,
                "workers": 1,
                "single_cls": True,
            },
            "learning_rate": {"lr0": 0.02},
            "checkpoint": {"save": False, "cache": True},
        }
    )

    widgets = page.config_widgets
    assert widgets["project"].text() == "/runs/custom"
    assert widgets["name"].text() == "trial"
    assert widgets["model"].text() == "/models/custom.pt"
    assert widgets["pose_config"].text() == "/configs/pose.yaml"
    assert widgets["device"].currentText() == "cpu"
    assert widgets["epochs"].value() == 12
    assert widgets["batch"].value() == 2
    assert widgets["imgsz"].value() == 320
    assert widgets["workers"].value() == 1
    assert widgets["single_cls"].isChecked() is True
    assert widgets["lr0"].value() == 0.02
    assert widgets["save"].isChecked() is False
    assert widgets["cache"].isChecked() is True

    config = page.get_current_config()
    assert config["basic"]["project"] == "/runs/custom"
    assert config["basic"]["name"] == "trial"
    assert config["basic"]["model"] == "/models/custom.pt"
    assert config["basic"]["pose_config"] == "/configs/pose.yaml"
    assert config["basic"]["device"] == "cpu"
    assert config["train"] == {
        "epochs": 12,
        "batch": 2,
        "imgsz": 320,
        "workers": 1,
        "single_cls": True,
    }
    assert config["learning_rate"]["lr0"] == 0.02
    assert config["checkpoint"]["save"] is False
    assert config["checkpoint"]["cache"] is True


def test_ultralytics_efficiency_preset_stays_in_the_advanced_header(
    ultralytics_page,
):
    page = ultralytics_page
    assert page.efficiency_btn.text() == page._tr("Efficiency preset")
    assert page.advanced_container.isAncestorOf(page.efficiency_btn)
    assert not page.advanced_content_widget.isVisible()

    page.efficiency_btn.click()
    assert page.config_widgets["imgsz"].value() == 800
    assert page.config_widgets["workers"].value() == 0
    assert page.config_widgets["mosaic"].value() == 0.0
    assert page.config_widgets["overlap_mask"].isChecked() is False
    assert page.config_widgets["mask_ratio"].value() == 1
    assert page.config_widgets["plots"].isChecked() is False


def test_rfdetr_collect_args_and_settings_keep_their_contract(rfdetr_page):
    page = rfdetr_page
    output_dir = rfdetr_config.get_default_project_dir()
    args = page.collect_args()
    assert args == {
        "task": "Segment",
        "variant": "seg_small",
        "class_name": "RFDETRSegSmall",
        "dataset_dir": "",
        "output_dir": output_dir,
        "epochs": 100,
        "batch_size": "4",
        "grad_accum_steps": 1,
        "resolution": 0,
        "device": "",
        "lr": 1e-4,
        "lr_encoder": 1.5e-4,
        "use_ema": True,
        "early_stopping": False,
        "early_stopping_patience": 100,
        "tensorboard": True,
        "resume": "",
    }
    settings = page.collect_settings()
    assert settings == {
        "task": 0,
        "variant": "seg_small",
        "resolution": "",
        "output_dir": output_dir,
        "device": "",
        "epochs": 100,
        "batch_size": "4",
        "grad_accum_steps": 1,
        "lr": 1e-4,
        "lr_encoder": 1.5e-4,
        "use_ema": True,
        "early_stopping": False,
        "early_stopping_patience": 100,
        "tensorboard": True,
    }
    page.apply_settings(settings)
    assert page.collect_settings() == settings

    # Resume is only sent while the Advanced block is expanded (unchanged).
    page.advanced_toggle_btn.click()
    page.resume_edit.setText("/runs/resume.pth")
    assert page.collect_args()["resume"] == "/runs/resume.pth"
    page.advanced_toggle_btn.click()
    assert page.collect_args()["resume"] == ""
