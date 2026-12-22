import pytest

from anylabeling.services.evaluation.metrics import compute_metrics


def _rect(label, x1, y1, x2, y2, score=None, difficult=False):
    return {
        "label": label,
        "score": score,
        "shape_type": "rectangle",
        "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
        "difficult": difficult,
    }


def test_detection_counts_and_map():
    records = [
        {
            "image_id": 1,
            "ground_truth": [_rect("bolt", 0, 0, 10, 10)],
            "predictions": [_rect("bolt", 0, 0, 10, 10, 0.9)],
            "duration_ms": 4,
        },
        {
            "image_id": 2,
            "ground_truth": [_rect("bolt", 0, 0, 10, 10)],
            "predictions": [],
            "duration_ms": 6,
        },
        {
            "image_id": 3,
            "ground_truth": [],
            "predictions": [_rect("bolt", 0, 0, 10, 10, 0.8)],
            "duration_ms": 5,
        },
        {
            "image_id": 4,
            "ground_truth": [],
            "predictions": [],
            "duration_ms": 1,
        },
    ]

    metrics = compute_metrics(records, "detect")

    overall = metrics["overall"]
    assert overall["tp"] == 1
    assert overall["fp"] == 1
    assert overall["fn"] == 1
    assert overall["image_tn"] == 1
    assert overall["image_fp"] == 1
    assert overall["image_fn"] == 1
    # One TP, one FP, one FN out of two GT objects: recall is 0.5 and the
    # 101-point interpolated AP is ~0.505.
    assert overall["mAP50"] == pytest.approx(0.50495, abs=1e-4)
    assert overall["mAP50_95"] == pytest.approx(0.50495, abs=1e-4)
    assert metrics["timing"]["total_ms"] == 16
    assert metrics["timing"]["mean_ms"] == 4.0


def test_metrics_record_input_and_image_sizes():
    records = [
        {
            "image_id": 1,
            "ground_truth": [],
            "predictions": [],
            "duration_ms": 4,
            "image_width": 640,
            "image_height": 480,
        },
        {
            "image_id": 2,
            "ground_truth": [],
            "predictions": [],
            "duration_ms": 6,
            "image_width": 1280,
            "image_height": 720,
        },
        {
            "image_id": 3,
            "ground_truth": [],
            "predictions": [],
            "duration_ms": 2,
        },
    ]
    metrics = compute_metrics(
        records,
        "detect",
        input_width=800,
        input_height=800,
    )
    assert metrics["schema_version"] == 2
    assert metrics["input_width"] == 800
    assert metrics["input_height"] == 800
    assert metrics["image_sizes"] == [[640, 480], [1280, 720]]


def test_difficult_ground_truth_is_excluded():
    metrics = compute_metrics(
        [
            {
                "image_id": 1,
                "ground_truth": [
                    _rect("bolt", 0, 0, 10, 10, difficult=True)
                ],
                "predictions": [],
            }
        ],
        "detect",
    )
    assert metrics["overall"]["tp"] == 0
    assert metrics["overall"]["fn"] == 0
    assert metrics["overall"]["image_tn"] == 1


def test_segmentation_uses_mask_iou():
    gt = {
        "label": "part",
        "shape_type": "polygon",
        "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
    }
    pred = {
        "label": "part",
        "shape_type": "polygon",
        "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
        "score": 0.9,
    }
    metrics = compute_metrics(
        [
            {
                "image_id": 1,
                "ground_truth": [gt],
                "predictions": [pred],
            }
        ],
        "segment",
    )
    assert metrics["overall"]["tp"] == 1
    assert metrics["overall"]["mAP50"] == 1.0


def test_classification_uses_flags_and_tn():
    metrics = compute_metrics(
        [
            {
                "image_id": 1,
                "result": {"flags": {"a": True, "b": False}},
                "ground_truth_flags": {"a": True, "b": False},
            },
            {
                "image_id": 2,
                "result": {"flags": {"a": False, "b": True}},
                "ground_truth_flags": {"a": False, "b": True},
            },
        ],
        "classify",
    )
    assert metrics["overall"]["tp"] == 2
    assert metrics["overall"]["tn"] == 2
    assert metrics["overall"]["mAP50"] is None
    assert metrics["task"] == "classify"


def test_pose_preview_counts_objects_not_keypoints():
    records = [
        {
            "image_id": 1,
            "ground_truth": [_rect("person", 0, 0, 20, 20)],
            "predictions": [
                _rect("person", 0, 0, 20, 20, 0.9),
                {"label": "nose", "shape_type": "point", "points": [[5, 5]], "score": 0.9},
            ],
        }
    ]
    metrics = compute_metrics(records, "pose")
    assert metrics["overall"]["tp"] == 1
    assert metrics["overall"]["fp"] == 0
    assert any("box" in note for note in metrics["notes"])
