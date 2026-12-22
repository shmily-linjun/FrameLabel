import numpy as np

from anylabeling.services.auto_labeling.__base__.yolo import YOLO


def test_channel_last_detection_output_is_transposed():
    standard = np.arange(1 * 23 * 8400, dtype=np.float32).reshape(
        1, 23, 8400
    )
    normalized = YOLO._normalize_output_layout(
        [np.transpose(standard, (0, 2, 1))],
        model_type="yolov8",
        task="det",
        nc=19,
    )
    assert normalized[0].shape == standard.shape
    np.testing.assert_array_equal(normalized[0], standard)


def test_channel_last_segmentation_output_uses_prototype_channels():
    proto = np.zeros((1, 32, 20, 20), dtype=np.float32)
    standard = np.zeros((1, 39, 8400), dtype=np.float32)
    normalized = YOLO._normalize_output_layout(
        [np.transpose(standard, (0, 2, 1)), proto],
        model_type="yolov8_seg",
        task="seg",
        nc=3,
    )
    assert normalized[0].shape == (1, 39, 8400)
    np.testing.assert_array_equal(normalized[0], standard)
    assert normalized[1] is proto


def test_standard_and_end_to_end_outputs_are_unchanged():
    standard = np.zeros((1, 23, 8400), dtype=np.float32)
    assert (
        YOLO._normalize_output_layout(
            [standard], model_type="yolo11", task="det", nc=19
        )[0]
        is standard
    )

    end_to_end = np.zeros((1, 300, 6), dtype=np.float32)
    assert (
        YOLO._normalize_output_layout(
            [end_to_end], model_type="yolo26", task="det", nc=19
        )[0]
        is end_to_end
    )
