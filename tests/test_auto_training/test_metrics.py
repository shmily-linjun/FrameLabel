"""Training metrics aggregation tests (T19)."""

from anylabeling.services.training.runtime.metrics import (
    MetricsAggregator,
    normalise_metrics,
)


def test_normalise_maps_framework_columns_and_keeps_unknown():
    metrics = normalise_metrics(
        {
            "train/box_loss": "1.25",
            "metrics/mAP50-95(B)": 0.41,
            "metrics/mAP50(B)": "0.62",
            "lr/pg0": 1e-4,
            "custom_metric": 7,
            "ignored": "not-a-number",
        }
    )

    assert metrics["loss"] == 1.25
    assert metrics["map"] == 0.41
    assert metrics["map50"] == 0.62
    assert metrics["lr"] == 1e-4
    assert metrics["custom_metric"] == 7.0
    assert "ignored" not in metrics


def test_ingest_series_best_and_progress():
    aggregator = MetricsAggregator()
    assert aggregator.ingest(
        {"event": "training_metrics", "epoch": 1, "metrics": {"loss": 2.0, "map": 0.2}}
    )
    assert aggregator.ingest(
        {"event": "training_metrics", "epoch": 2, "metrics": {"loss": 1.5, "map": 0.35}}
    )
    assert aggregator.ingest(
        {"event": "training_metrics", "epoch": 3, "metrics": {"loss": 1.2, "map": 0.31}}
    )

    assert aggregator.series("loss") == [(1, 2.0), (2, 1.5), (3, 1.2)]
    assert aggregator.best("loss", higher_is_better=False) == (3, 1.2)
    assert aggregator.best("map") == (2, 0.35)
    assert aggregator.series("map50") == []
    assert aggregator.progress() == (3, 0)
    aggregator.total_epochs = 10
    assert aggregator.progress() == (3, 10)


def test_ingest_rejects_bad_payloads():
    aggregator = MetricsAggregator()

    assert not aggregator.ingest(None)
    assert not aggregator.ingest({"event": "training_metrics"})
    assert not aggregator.ingest(
        {"event": "training_metrics", "epoch": "x", "metrics": {"loss": 1}}
    )
    assert not aggregator.ingest(
        {"event": "training_metrics", "epoch": 1, "metrics": {}}
    )
    assert aggregator.points == []


def test_decimation_keeps_the_point_budget():
    aggregator = MetricsAggregator(max_points=32)
    for epoch in range(1, 201):
        aggregator.ingest(
            {"event": "training_metrics", "epoch": epoch, "metrics": {"loss": 1.0}}
        )

    assert len(aggregator.points) == 32
    assert aggregator.points[0].epoch == 1
    assert aggregator.points[-1].epoch >= 190


def test_errors_are_bounded_and_cleared():
    aggregator = MetricsAggregator()
    for index in range(60):
        aggregator.add_error(f"error {index}")

    assert len(aggregator.errors) == 50
    assert aggregator.errors[-1] == "error 59"
    aggregator.clear()
    assert aggregator.errors == []
    assert aggregator.points == []


def test_same_epoch_merges_and_latest_value_is_per_metric():
    aggregator = MetricsAggregator()
    aggregator.ingest(
        {"event": "training_metrics", "epoch": 10, "metrics": {"loss": 2.0}}
    )
    aggregator.ingest(
        {"event": "training_metrics", "epoch": 10, "metrics": {"map": 0.3}}
    )
    aggregator.ingest(
        {"event": "training_metrics", "epoch": 11, "metrics": {"map": 0.4}}
    )

    # Two epochs -> two points; the two epoch-10 scalars were merged.
    assert len(aggregator.points) == 2
    assert aggregator.points[0].metrics == {"loss": 2.0, "map": 0.3}
    # The newest point only has map, but loss keeps its latest value.
    assert aggregator.latest_value("loss") == 2.0
    assert aggregator.latest_value("map") == 0.4
    assert aggregator.latest_value("lr") is None
