"""QTimer polling adapter for background import jobs (offscreen)."""

import os
import threading
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling.services.dataset.import_job import (
    ImportJob,
    ImportJobCancelled,
)
from anylabeling.views.labeling.import_job_runner import ImportJobRunner


@pytest.fixture(scope="module")
def qt_app():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _wait_until(predicate, timeout_ms=5000):
    app = QtWidgets.QApplication.instance()
    elapsed = QtCore.QElapsedTimer()
    elapsed.start()
    while elapsed.elapsed() < timeout_ms:
        if app is not None:
            app.processEvents()
        if predicate():
            return True
        QTest.qWait(5)
    if app is not None:
        app.processEvents()
    return bool(predicate())


def test_runner_forwards_progress_and_result(qt_app):
    started = threading.Event()
    release = threading.Event()
    progress = []
    finished = []
    failed = []
    cancelled = []

    def task(*, progress, cancel_check):
        started.set()
        release.wait(2)
        progress(1, 2)
        progress(2, 2)
        return {"answer": 42}

    runner = ImportJobRunner()
    runner.progress_changed.connect(
        lambda done, total: progress.append((done, total))
    )
    runner.finished.connect(finished.append)
    runner.failed.connect(failed.append)
    runner.cancelled.connect(cancelled.append)
    runner.start(ImportJob(task))
    assert started.wait(2)
    assert runner.is_running() is True
    assert runner.current_job is not None

    release.set()
    assert _wait_until(lambda: finished)
    assert finished == [{"answer": 42}]
    assert progress == [(1, 2), (2, 2)]
    assert failed == []
    assert cancelled == []
    assert runner.is_running() is False
    assert runner.current_job is None


def test_runner_forwards_failure(qt_app):
    errors = []

    def task(*, progress, cancel_check):
        raise RuntimeError("import exploded")

    runner = ImportJobRunner()
    runner.failed.connect(errors.append)
    runner.start(ImportJob(task))
    assert _wait_until(lambda: errors)
    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    assert str(errors[0]) == "import exploded"
    assert runner.is_running() is False


def test_runner_cancel_reaches_worker_and_emits_cancelled(qt_app):
    started = threading.Event()
    gate = threading.Event()
    cancelled = []

    def task(*, progress, cancel_check):
        started.set()
        gate.wait(2)
        if cancel_check():
            raise ImportJobCancelled("stop requested")
        return "finished"

    runner = ImportJobRunner()
    runner.cancelled.connect(cancelled.append)
    runner.start(ImportJob(task))
    assert started.wait(2)
    assert runner.cancel() is True
    gate.set()
    assert _wait_until(lambda: cancelled)
    assert len(cancelled) == 1
    assert isinstance(cancelled[0], ImportJobCancelled)
    assert runner.is_running() is False
    assert runner.cancel() is False


def test_runner_forwards_cancelled_result_payload(qt_app):
    report = SimpleNamespace(cancelled=True, imported_images=0)
    cancelled = []

    def task(*, progress, cancel_check):
        progress(0, 1)
        return report

    runner = ImportJobRunner()
    runner.cancelled.connect(cancelled.append)
    runner.start(
        ImportJob(
            task,
            cancelled_result=lambda result: bool(
                getattr(result, "cancelled", False)
            ),
        )
    )
    assert _wait_until(lambda: cancelled)
    assert cancelled == [report]
    assert runner.is_running() is False


def test_runner_rejects_start_while_active(qt_app):
    started = threading.Event()
    gate = threading.Event()

    def task(*, progress, cancel_check):
        started.set()
        gate.wait(2)
        return "ok"

    runner = ImportJobRunner()
    runner.start(ImportJob(task))
    assert started.wait(2)
    with pytest.raises(RuntimeError):
        runner.start(ImportJob(task))
    assert runner.cancel() is True
    gate.set()
    assert _wait_until(lambda: not runner.is_running())
