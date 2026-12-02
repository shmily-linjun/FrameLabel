"""RF-DETR auto-labeling registration tests (T16)."""

import os

import pytest

from anylabeling.services.auto_training.rfdetr.export_auto_labeling import (
    create_rfdetr_auto_labeling_config,
    trained_class_names,
)
from anylabeling.services.formats.yaml_io import load_yaml_config


def _model(tmp_path):
    model = tmp_path / "run" / "checkpoint_best_total.onnx"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"onnx")
    return model


def test_trained_class_names_respects_merge_and_exclude():
    mapping = {
        "bolt": {"target": "fastener", "enabled": True},
        "nut": {"target": "fastener", "enabled": True},
        "scratch": {"target": "scratch", "enabled": False},
        "label": {"target": "label", "enabled": True},
    }

    assert trained_class_names(mapping) == ["fastener", "label"]


def test_trained_class_names_falls_back_to_dataset_names():
    assert trained_class_names({}, ["a", "b"]) == ["a", "b"]
    assert trained_class_names(None) == []


def test_segmentation_config_uses_zero_based_classes(tmp_path):
    model = _model(tmp_path)

    config_path = create_rfdetr_auto_labeling_config(
        str(model.parent),
        str(model),
        ["fastener", "label"],
        "Segment",
        display_name="产线 A",
    )

    assert os.path.isfile(config_path)
    config = load_yaml_config(config_path)
    assert config["type"] == "rfdetr_seg"
    assert config["classes"] == {0: "fastener", 1: "label"}
    assert config["model_path"] == "checkpoint_best_total.onnx"
    assert config["display_name"] == "产线 A"
    assert config["conf_threshold"] == 0.5
    # The adapter reads the ONNX shape; no explicit size unless the user set one.
    assert "input_width" not in config
    assert "input_height" not in config


def test_detection_config_uses_the_rfdetr_type(tmp_path):
    model = _model(tmp_path)

    config_path = create_rfdetr_auto_labeling_config(
        str(model.parent), str(model), ["bolt"], "Detect"
    )

    assert load_yaml_config(config_path)["type"] == "rfdetr"


def test_config_rejects_empty_classes(tmp_path):
    model = _model(tmp_path)

    with pytest.raises(ValueError, match="类别"):
        create_rfdetr_auto_labeling_config(
            str(model.parent), str(model), [], "Segment"
        )


def test_config_rejects_a_missing_model(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_rfdetr_auto_labeling_config(
            str(tmp_path), str(tmp_path / "missing.onnx"), ["a"], "Segment"
        )
