"""Background image import jobs (Qt-free service layer)."""

from __future__ import annotations

import ast
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from anylabeling.services.dataset import import_job as import_job_module
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.image_import import (
    ImageImportCancelled,
    ImageImportOptions,
    ImageImportReport,
)
from anylabeling.services.dataset.import_job import (
    ImportJob,
    ImportJobCancelled,
    ImportJobEventKind,
    ImportJobState,
    create_image_import_execute_job,
    create_image_import_scan_job,
)
from anylabeling.services.dataset.repository import DatasetRepository


class _Cancelled(Exception):
    """Task-specific cancellation exception used by one test."""


def _write_image(path, color=(200, 30, 30), size=(6, 4)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def _target_db(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "xanylabeling.db"
    database = DatasetDatabase.create(db_path, name="Target")
    database.close()
    return db_path


def _scan_plan(target_db, source):
    scan = create_image_import_scan_job(
        target_db, [source], options=ImageImportOptions()
    )
    scan.start()
    assert scan.wait(10)
    events = scan.drain()
    assert events[-1].kind is ImportJobEventKind.FINISHED
    return scan, events, events[-1].result


def test_job_publishes_progress_then_finished_result():
    def task(*, progress, cancel_check):
        for index in range(3):
            progress(index, 3)
        return {"answer": 42}

    job = ImportJob(task, name="test-import-job")
    assert job.state is ImportJobState.PENDING
    assert job.running is False
    assert job.done is False
    assert job.wait(0.01) is False

    job.start()
    assert job.wait(5)
    events = job.drain()

    assert [event.kind for event in events] == [
        ImportJobEventKind.PROGRESS,
        ImportJobEventKind.PROGRESS,
        ImportJobEventKind.PROGRESS,
        ImportJobEventKind.FINISHED,
    ]
    assert [(event.done, event.total) for event in events[:-1]] == [
        (0, 3),
        (1, 3),
        (2, 3),
    ]
    assert events[-1].result == {"answer": 42}
    assert events[-1].error is None
    assert job.state is ImportJobState.FINISHED
    assert job.running is False
    assert job.done is True
    assert job.cancelled is False
    assert job.result == {"answer": 42}
    assert job.error is None
    assert job.drain() == []


def test_job_runs_task_on_a_worker_thread():
    main_thread = threading.get_ident()
    started = threading.Event()
    release = threading.Event()
    observed = {}

    def task(*, progress, cancel_check):
        observed["thread"] = threading.get_ident()
        observed["name"] = threading.current_thread().name
        started.set()
        release.wait(2)
        return "done"

    job = ImportJob(task, name="worker-thread-test")
    job.start()
    assert started.wait(2)
    assert job.running is True
    assert observed["thread"] != main_thread
    assert observed["name"] == "worker-thread-test"
    # start() must return while the task is still blocked in the worker.
    release.set()
    assert job.wait(2)
    assert job.result == "done"


def test_job_cancel_before_start_ends_cancelled():
    observed = []

    def task(*, progress, cancel_check):
        observed.append(cancel_check())
        if cancel_check():
            raise ImportJobCancelled("stop requested")
        return "never"

    job = ImportJob(task)
    assert job.cancel() is True
    assert job.cancel_requested is True
    assert job.cancelled is False
    job.start()
    assert job.wait(5)

    events = job.drain()
    assert [event.kind for event in events] == [
        ImportJobEventKind.CANCELLED
    ]
    assert isinstance(events[0].error, ImportJobCancelled)
    assert events[0].message == "stop requested"
    assert observed == [True]
    assert job.state is ImportJobState.CANCELLED
    assert job.cancelled is True
    assert job.result is None
    assert job.cancel() is False


def test_job_cancel_while_running_is_observed_by_task():
    started = threading.Event()
    gate = threading.Event()
    observed = []

    def task(*, progress, cancel_check):
        started.set()
        gate.wait(2)
        observed.append(cancel_check())
        if cancel_check():
            raise ImportJobCancelled("cancelled during run")
        return "finished"

    job = ImportJob(task)
    job.start()
    assert started.wait(2)
    assert job.cancel() is True
    assert job.cancel_requested is True
    gate.set()
    assert job.wait(5)

    events = job.drain()
    assert [event.kind for event in events] == [
        ImportJobEventKind.CANCELLED
    ]
    assert isinstance(events[0].error, ImportJobCancelled)
    assert observed == [True]
    assert job.state is ImportJobState.CANCELLED
    assert job.cancelled is True


def test_job_reports_exception_as_failed_event():
    def task(*, progress, cancel_check):
        progress(0, 1)
        raise ValueError("boom")

    job = ImportJob(task)
    job.start()
    assert job.wait(5)
    events = job.drain()

    assert [event.kind for event in events] == [
        ImportJobEventKind.PROGRESS,
        ImportJobEventKind.FAILED,
    ]
    failed = events[-1]
    assert isinstance(failed.error, ValueError)
    assert str(failed.error) == "boom"
    assert failed.message == "boom"
    assert job.state is ImportJobState.FAILED
    assert job.error is failed.error
    assert job.result is None
    assert job.cancelled is False
    assert job.done is True


def test_job_custom_cancel_exception_marks_cancelled():
    def task(*, progress, cancel_check):
        raise _Cancelled("operator cancelled")

    job = ImportJob(task, cancel_exceptions=(_Cancelled,))
    job.start()
    assert job.wait(5)
    events = job.drain()

    assert [event.kind for event in events] == [
        ImportJobEventKind.CANCELLED
    ]
    assert isinstance(events[0].error, _Cancelled)
    assert job.state is ImportJobState.CANCELLED
    assert job.cancelled is True
    assert job.error is events[0].error
    assert job.result is None


def test_job_cancelled_result_predicate_publishes_result():
    report = SimpleNamespace(cancelled=True, imported=2)

    def task(*, progress, cancel_check):
        progress(0, 2)
        progress(2, 2)
        return report

    job = ImportJob(
        task,
        cancelled_result=lambda result: bool(
            getattr(result, "cancelled", False)
        ),
    )
    job.start()
    assert job.wait(5)
    events = job.drain()

    assert [event.kind for event in events] == [
        ImportJobEventKind.PROGRESS,
        ImportJobEventKind.PROGRESS,
        ImportJobEventKind.CANCELLED,
    ]
    assert events[-1].result is report
    assert job.state is ImportJobState.CANCELLED
    assert job.cancelled is True
    assert job.result is report
    assert job.error is None


def test_job_events_can_be_consumed_with_poll():
    def task(*, progress, cancel_check):
        progress(1, 1)
        return "ok"

    job = ImportJob(task)
    job.start()
    assert job.wait(5)

    first = job.poll(1)
    second = job.poll(1)
    assert first is not None and first.kind is ImportJobEventKind.PROGRESS
    assert second is not None and second.kind is ImportJobEventKind.FINISHED
    assert second.result == "ok"
    assert job.poll(0.01) is None
    assert job.drain() == []
    assert job.next_event(0.01) is None


def test_job_cannot_be_started_twice():
    job = ImportJob(lambda *, progress, cancel_check: "ok")
    job.start()
    assert job.wait(5)
    with pytest.raises(RuntimeError):
        job.start()
    assert job.cancel() is False
    assert job.state is ImportJobState.FINISHED


def test_import_job_service_has_no_qt_or_view_imports():
    source_path = Path(import_job_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = "." * node.level + module
            imported.add(module)
            imported.update(alias.name for alias in node.names)

    assert {"threading", "queue"} <= imported
    forbidden = (
        "PyQt6",
        "PySide6",
        "anylabeling.views",
        "QThread",
        "QtCore",
        "QtWidgets",
    )
    assert not [name for name in imported if name.startswith(forbidden)]
    assert "Qt" not in {
        name.split(".")[0] for name in imported
    }


def test_image_import_jobs_plan_and_execute(dataset_tmp):
    target_root = dataset_tmp / "target"
    target_db = _target_db(target_root)
    source = dataset_tmp / "source"
    _write_image(source / "sub" / "first.png")
    _write_image(source / "second.png")

    scan, scan_events, plan = _scan_plan(target_db, source)
    assert scan.state is ImportJobState.FINISHED
    assert any(
        event.kind is ImportJobEventKind.PROGRESS
        for event in scan_events
    )
    assert plan.image_count == 2
    assert plan.copy_count == 2
    assert plan.namespace

    execute = create_image_import_execute_job(
        plan, options=ImageImportOptions()
    )
    execute.start()
    assert execute.wait(10)
    events = execute.drain()
    assert events[-1].kind is ImportJobEventKind.FINISHED
    report = events[-1].result
    assert isinstance(report, ImageImportReport)
    assert report.errors == []
    assert report.copied == 2
    assert report.imported_images == 2
    assert report.cancelled is False
    assert execute.state is ImportJobState.FINISHED
    assert execute.cancelled is False
    assert len(report.imported_rel_paths) == 2
    for rel_path in report.imported_rel_paths:
        assert (target_root / rel_path).is_file()

    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        rel_paths = {row["rel_path"] for row in repository.list_images()}
    finally:
        database.close()
    assert rel_paths == set(report.imported_rel_paths)


def test_image_import_scan_job_cancelled_before_start(dataset_tmp):
    target_root = dataset_tmp / "target"
    target_db = _target_db(target_root)
    source = dataset_tmp / "source"
    _write_image(source / "first.png")

    scan = create_image_import_scan_job(
        target_db, [source], options=ImageImportOptions()
    )
    assert scan.cancel() is True
    scan.start()
    assert scan.wait(10)
    events = scan.drain()

    assert [event.kind for event in events] == [
        ImportJobEventKind.CANCELLED
    ]
    assert isinstance(events[0].error, ImageImportCancelled)
    assert scan.state is ImportJobState.CANCELLED
    assert scan.cancelled is True
    assert scan.result is None
    assert not (target_root / "imported").exists()


def test_image_import_execute_job_reports_cancelled_result(dataset_tmp):
    target_root = dataset_tmp / "target"
    target_db = _target_db(target_root)
    source = dataset_tmp / "source"
    _write_image(source / "first.png")
    _write_image(source / "second.png")

    _scan, _scan_events, plan = _scan_plan(target_db, source)
    execute = create_image_import_execute_job(
        plan, options=ImageImportOptions()
    )
    assert execute.cancel() is True
    execute.start()
    assert execute.wait(10)
    events = execute.drain()

    assert events
    assert events[-1].kind is ImportJobEventKind.CANCELLED
    assert all(
        event.kind is ImportJobEventKind.PROGRESS
        for event in events[:-1]
    )
    report = events[-1].result
    assert isinstance(report, ImageImportReport)
    assert report.cancelled is True
    assert report.imported_images == 0
    assert execute.state is ImportJobState.CANCELLED
    assert execute.cancelled is True
    assert execute.result is report
    assert not (target_root / plan.namespace).exists()

    database = DatasetDatabase.open(target_db)
    try:
        assert DatasetRepository(database).list_images() == []
    finally:
        database.close()
