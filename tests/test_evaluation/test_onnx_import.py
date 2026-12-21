from pathlib import Path

import pytest

from anylabeling.services.auto_labeling.onnx_import import (
    build_model_config,
    inspect_onnx,
    write_generated_config,
)


def _make_onnx(path, *, inputs, outputs, metadata):
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper

    input_vi = helper.make_tensor_value_info(
        "images", TensorProto.FLOAT, inputs
    )
    output_vis = [
        helper.make_tensor_value_info(name, TensorProto.FLOAT, shape)
        for name, shape in outputs
    ]
    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], [outputs[0][0]])],
        "test",
        [input_vi],
        output_vis,
    )
    model = helper.make_model(graph)
    model.opset_import[0].version = 13
    for key, value in metadata.items():
        item = model.metadata_props.add()
        item.key = key
        item.value = value
    onnx.save(model, str(path))
    return path


def test_ultralytics_detection_onnx_infers_type_classes_and_size(tmp_path):
    path = _make_onnx(
        tmp_path / "yolo11n.onnx",
        inputs=[1, 3, 640, 640],
        outputs=[("output0", [1, 84, 8400])],
        metadata={
            "task": "detect",
            "description": "Ultralytics YOLO11n",
            "names": "{0: 'bolt', 1: 'nut'}",
        },
    )
    inspection = inspect_onnx(path)
    assert inspection.suggested_type == "yolo11"
    assert inspection.class_count == 2
    assert inspection.input_width == 640
    config = build_model_config(path, inspection=inspection)
    assert config["type"] == "yolo11"
    assert config["classes"] == ["bolt", "nut"]
    assert config["model_path"].endswith("yolo11n.onnx")


def test_missing_names_uses_placeholder_classes(tmp_path):
    path = _make_onnx(
        tmp_path / "yolo11s.onnx",
        inputs=[1, 3, 640, 640],
        outputs=[("output0", [1, 84, 8400])],
        metadata={"task": "detect", "description": "Ultralytics YOLO11s"},
    )
    inspection = inspect_onnx(path)
    assert inspection.class_count == 80
    config = build_model_config(path, inspection=inspection)
    assert config["classes"][0] == "class_0"
    assert len(config["classes"]) == 80


def test_task_suffix_is_inferred_from_the_file_name(tmp_path):
    path = _make_onnx(
        tmp_path / "yolo11n-seg.onnx",
        inputs=[1, 3, 640, 640],
        outputs=[("output0", [1, 116, 8400])],
        metadata={"description": "Ultralytics YOLO11n-seg"},
    )
    inspection = inspect_onnx(path)
    assert inspection.task == "segment"
    assert inspection.suggested_type == "yolo11_seg"
    assert inspection.class_count == 80


def test_rfdetr_signature_is_recognized(tmp_path):
    path = _make_onnx(
        tmp_path / "rfdetr.onnx",
        inputs=[1, 3, 560, 560],
        outputs=[("boxes", [1, 300, 4]), ("logits", [1, 300, 5])],
        metadata={},
    )
    inspection = inspect_onnx(path)
    assert inspection.suggested_type == "rfdetr"
    assert inspection.class_count == 5
    config = build_model_config(path, inspection=inspection)
    assert config["type"] == "rfdetr"
    assert config["classes"] == {0: "class_0", 1: "class_1", 2: "class_2", 3: "class_3", 4: "class_4"}


def test_generated_config_is_a_usable_yaml(tmp_path):
    config = {
        "type": "yolo11",
        "name": "onnx_demo",
        "display_name": "demo",
        "model_path": str(tmp_path / "demo.onnx"),
        "classes": ["a"],
    }
    path = write_generated_config(config, tmp_path)
    assert Path(path).is_file()
    assert "type: yolo11" in Path(path).read_text(encoding="utf-8")
