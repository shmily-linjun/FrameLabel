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


def _detection_records():
    return [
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


def test_confidence_unavailable_keeps_counts_and_nulls_ap_map():
    records = _detection_records()
    default = compute_metrics(records, "detect")
    explicit = compute_metrics(records, "detect", confidence_available=True)
    unavailable = compute_metrics(
        records, "detect", confidence_available=False
    )

    # Default behavior is byte-for-byte unchanged.
    assert explicit == default
    assert "confidence" not in " ".join(default["notes"])

    for key in (
        "precision",
        "recall",
        "f1",
        "tp",
        "fp",
        "fn",
        "image_tn",
        "image_fp",
        "image_fn",
        "image_tp",
        "num_images",
        "num_gt",
        "num_predictions",
        "match_iou",
    ):
        assert unavailable["overall"][key] == default["overall"][key]
    assert default["overall"]["mAP50"] == pytest.approx(0.50495, abs=1e-4)
    assert unavailable["overall"]["mAP50"] is None
    assert unavailable["overall"]["mAP50_95"] is None
    assert unavailable["task"] == default["task"] == "detect"
    assert unavailable["match_iou"] == default["match_iou"]
    assert unavailable["iou_thresholds"] == default["iou_thresholds"]
    assert unavailable["timing"] == default["timing"]
    assert unavailable["image_sizes"] == default["image_sizes"]
    assert unavailable["schema_version"] == default["schema_version"] == 2
    assert set(unavailable["per_class"]) == set(default["per_class"])
    for label, per_class in unavailable["per_class"].items():
        baseline = default["per_class"][label]
        for key in (
            "gt",
            "predictions",
            "tp",
            "fp",
            "fn",
            "precision",
            "recall",
            "f1",
        ):
            assert per_class[key] == baseline[key]
        assert per_class["ap"] is None
        assert per_class["ap50"] is None
        assert per_class["ap50_95"] is None
    assert unavailable["notes"][:-1] == default["notes"]
    assert "no confidence score" in unavailable["notes"][-1]


def test_confidence_unavailable_segmentation_keeps_mask_counts():
    gt = {
        "label": "part",
        "shape_type": "polygon",
        "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
    }
    pred = {**gt, "score": 0.9}
    records = [{"image_id": 1, "ground_truth": [gt], "predictions": [pred]}]
    scored = compute_metrics(records, "segment")
    unscored = compute_metrics(
        records, "segment", confidence_available=False
    )
    assert scored["overall"]["mAP50"] == 1.0
    assert unscored["overall"]["mAP50"] is None
    assert unscored["overall"]["mAP50_95"] is None
    assert unscored["overall"]["tp"] == scored["overall"]["tp"] == 1
    assert unscored["overall"]["fp"] == scored["overall"]["fp"] == 0
    assert unscored["overall"]["fn"] == scored["overall"]["fn"] == 0
    assert unscored["per_class"]["part"]["tp"] == 1
    assert unscored["per_class"]["part"]["ap"] is None
    assert "no confidence score" in unscored["notes"][-1]


def test_confidence_unavailable_with_no_predictions_reports_none_map():
    records = [
        {
            "image_id": 1,
            "ground_truth": [_rect("bolt", 0, 0, 10, 10)],
            "predictions": [],
        },
        {"image_id": 2, "ground_truth": [], "predictions": []},
    ]
    default = compute_metrics(records, "detect")
    unavailable = compute_metrics(
        records, "detect", confidence_available=False
    )
    # Existing convention for object tasks without any prediction.
    assert default["overall"]["mAP50"] == 0.0
    assert default["overall"]["mAP50_95"] == 0.0
    assert unavailable["overall"]["mAP50"] is None
    assert unavailable["overall"]["mAP50_95"] is None
    assert unavailable["overall"]["fn"] == default["overall"]["fn"] == 1
    assert (
        unavailable["overall"]["image_tn"]
        == default["overall"]["image_tn"]
        == 1
    )
    assert unavailable["per_class"]["bolt"]["ap"] is None
    assert default["per_class"]["bolt"]["ap"] == 0.0


def test_confidence_unavailable_skips_extra_threshold_ap_passes(
    monkeypatch,
):
    from anylabeling.services.evaluation import metrics as metrics_module

    calls = []
    original = metrics_module._matching_for_threshold

    def counting(records, task, threshold):
        calls.append(threshold)
        return original(records, task, threshold)

    monkeypatch.setattr(
        metrics_module, "_matching_for_threshold", counting
    )
    records = _detection_records()
    metrics = compute_metrics(records, "detect", confidence_available=False)
    assert calls == [0.5]
    assert metrics["overall"]["mAP50"] is None

    calls.clear()
    compute_metrics(records, "detect")
    # Default thresholds 0.50..0.95 (0.5 is already present, so no append).
    assert len(calls) == 10


def test_confidence_unavailable_keeps_classification_counts_and_null_map():
    records = [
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
    ]
    default = compute_metrics(records, "classify")
    flagged = compute_metrics(
        records, "classify", confidence_available=False
    )
    assert flagged["overall"]["tp"] == default["overall"]["tp"] == 2
    assert flagged["overall"]["tn"] == default["overall"]["tn"] == 2
    assert flagged["overall"]["mAP50"] is None
    assert flagged["overall"]["mAP50_95"] is None
    # Classification already reports mAP as unavailable (no probabilities);
    # the confidence flag must not add a misleading note or change counts.
    assert flagged["notes"] == default["notes"]
    for label, item in flagged["per_class"].items():
        baseline = default["per_class"][label]
        assert item["ap"] is None
        assert item["ap50"] is None
        assert item["ap50_95"] is None
        for key in (
            "gt",
            "predictions",
            "tp",
            "fp",
            "fn",
            "tn",
            "precision",
            "recall",
            "f1",
        ):
            assert item[key] == baseline[key]
