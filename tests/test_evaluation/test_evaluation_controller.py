"""Safety tests for the evaluation controller's store error handling."""

from __future__ import annotations

from unittest.mock import Mock

from anylabeling.views.labeling.evaluation_controller import (
    EvaluationController,
)


def test_completed_run_store_failure_emits_failure_and_clears_pending():
    controller = EvaluationController()
    controller.store = Mock()
    controller.store.finish_run.side_effect = RuntimeError("db closed")
    controller._pending_run_id = 7
    failed = []
    completed = []
    controller.run_failed.connect(failed.append)
    controller.run_completed.connect(completed.append)

    controller._on_run_completed({"status": "completed", "metrics": {}})

    assert failed == ["db closed"]
    assert completed == []
    assert controller.pending_run_id is None


def test_failed_run_store_failure_still_clears_pending():
    controller = EvaluationController()
    controller.store = Mock()
    controller.store.finish_run.side_effect = RuntimeError("db closed")
    controller._pending_run_id = 8
    failed = []
    controller.run_failed.connect(failed.append)

    controller._on_run_failed("model failed")

    assert failed == ["model failed"]
    assert controller.pending_run_id is None
