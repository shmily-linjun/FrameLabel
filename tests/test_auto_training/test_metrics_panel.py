"""Training metrics panel and worker metrics-stream tests (T19)."""

import json

import pytest
from PyQt6.QtWidgets import QApplication

from anylabeling.services.auto_training.ultralytics import worker as yolo_worker
from anylabeling.views.training.metrics_panel import TrainingMetricsPanel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _panel():
    return TrainingMetricsPanel()


def test_ingest_updates_kpis_and_charts(app):
    panel = _panel()
    try:
        panel.set_total_epochs(100)
        for epoch, loss, ap in ((1, 2.0, 0.2), (2, 1.5, 0.35), (3, 1.2, 0.31)):
            panel.ingest(
                {
                    "event": "training_metrics",
                    "epoch": epoch,
                    "metrics": {"loss": loss, "map": ap, "lr": 1e-4},
                }
            )
        panel._refresh()

        assert panel._kpi_values["epoch"].text() == "3/100"
        assert panel._kpi_values["loss"].text() == "1.2"
        assert "0.3500" in panel._kpi_values["map"].text()
        assert panel._kpi_values["lr"].text() != "-"
        assert panel.loss_chart._series
        assert panel.map_chart._series
    finally:
        panel.close()


def test_log_filter_and_error_banner(app):
    panel = _panel()
    try:
        panel.append_log("epoch 1 done")
        panel.append_log("WARNING: low memory")
        panel.append_log("Traceback (most recent call last): boom")
        assert "Latest error" in panel.error_label.text()

        panel.log_filter.setCurrentIndex(1)
        text = panel.log_view.toPlainText()
        assert "epoch 1 done" not in text
        assert "low memory" in text

        panel.log_filter.setCurrentIndex(2)
        text = panel.log_view.toPlainText()
        assert "low memory" not in text
        assert "boom" in text

        panel.log_filter.setCurrentIndex(0)
        assert "epoch 1 done" in panel.log_view.toPlainText()
    finally:
        panel.close()


def test_clear_resets_the_monitor(app):
    panel = _panel()
    try:
        panel.ingest(
            {"event": "training_metrics", "epoch": 1, "metrics": {"loss": 1.0}}
        )
        panel.append_log("Traceback: nope")
        panel.clear()

        assert panel.aggregator.points == []
        assert panel.log_view.toPlainText() == ""
        assert panel.error_label.text() == ""
    finally:
        panel.close()


def test_results_csv_helpers_emit_metrics(monkeypatch, tmp_path):
    import io

    stream = io.StringIO()
    monkeypatch.setattr(yolo_worker.sys, "__stdout__", stream)
    csv_path = tmp_path / "results.csv"
    csv_path.write_text(
        "epoch,time,train/box_loss,metrics/mAP50-95(B),lr/pg0\n"
        "0,1.5,2.5,0.1,0.0001\n"
        "1,3.0,2.0,0.2,0.0002\n",
        encoding="utf-8",
    )

    rows, start = yolo_worker._read_results_rows(str(csv_path))
    assert len(rows) == 2
    assert yolo_worker._emit_results_rows(rows, start) == 2

    lines = [
        line
        for line in stream.getvalue().splitlines()
        if line.startswith(yolo_worker.EVENT_PREFIX)
    ]
    payloads = [
        json.loads(line[len(yolo_worker.EVENT_PREFIX) :]) for line in lines
    ]
    assert payloads[0]["event"] == "training_metrics"
    assert payloads[0]["epoch"] == 1
    assert payloads[0]["metrics"]["train/box_loss"] == 2.5
    assert payloads[1]["epoch"] == 2
    assert payloads[1]["metrics"]["metrics/mAP50-95(B)"] == 0.2


def test_results_path_only_for_explicit_project_and_name(tmp_path):
    args = {"project": str(tmp_path), "name": "exp"}

    assert yolo_worker._results_csv_path(args).endswith("results.csv")
    assert yolo_worker._results_csv_path({"project": "", "name": "exp"}) == ""


def test_progress_bar_uses_metrics_and_log_epoch(app):
    panel = _panel()
    try:
        panel.set_total_epochs(100)
        panel.ingest(
            {"event": "training_metrics", "epoch": 10, "metrics": {"loss": 2.0}}
        )
        panel.append_log("Epoch 12/100: 50%|#####     | 50/100")
        panel._refresh()

        assert panel.progress_bar.maximum() == 100
        assert panel.progress_bar.value() == 12
        assert panel._kpi_values["loss"].text() == "2"
    finally:
        panel.close()


def test_early_stop_keeps_the_real_epoch_instead_of_100_percent(app):
    panel = _panel()
    try:
        panel.set_total_epochs(100)
        panel.ingest(
            {"event": "training_metrics", "epoch": 10, "metrics": {"loss": 1.0}}
        )
        current, total, early = panel.finish_training()

        assert (current, total, early) == (10, 100, True)
        assert panel.progress_bar.maximum() == 100
        assert panel.progress_bar.value() == 10
    finally:
        panel.close()


def test_full_run_finishes_at_100_percent(app):
    panel = _panel()
    try:
        panel.set_total_epochs(100)
        panel.ingest(
            {"event": "training_metrics", "epoch": 100, "metrics": {"loss": 1.0}}
        )
        current, total, early = panel.finish_training()

        assert (current, total, early) == (100, 100, False)
        assert panel.progress_bar.value() == 100
    finally:
        panel.close()
