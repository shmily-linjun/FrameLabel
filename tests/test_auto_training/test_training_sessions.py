"""Training multi-session isolation tests (T23, fork.126).

T22 allowed several top-level training windows; T23 gives each window its own
session so settings, materialized datasets and default run directories never
cross windows.  The tests cover:

* the Qt-free ``TrainingSessionRegistry`` (primary vs additional layout,
  release/reuse, per-framework counters, standalone legacy sessions);
* per-window ``TrainingManager``/``ExportManager`` instances and their
  external worker payload roots (the base-weight cache stays shared);
* real Ultralytics/RF-DETR windows: independent settings files, default
  project/output directories, titles and dataset materialization;
* two training windows running/completing/exporting at once, including the
  T33 lineage hooks (per-window ``platform.db`` runs);
* the host multi-window lifecycle (busy detection, exit confirmation, show/
  focus cycling, destroyed-window bookkeeping) and failed-start rollback.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QWidget,
)

from anylabeling.services.auto_training.rfdetr import (
    config as rfdetr_config,
)
from anylabeling.services.auto_training.ultralytics import (
    config as ultralytics_config,
)
from anylabeling.services.auto_training.ultralytics import (
    exporter as exporter_module,
)
from anylabeling.services.auto_training.ultralytics import (
    trainer as trainer_module,
)
from anylabeling.services.auto_training.ultralytics.exporter import (
    ExportManager,
    get_export_manager,
)
from anylabeling.services.auto_training.ultralytics.trainer import (
    TrainingManager,
    get_training_manager,
    get_training_weights_dir,
)
from anylabeling.services.training import lineage
from anylabeling.services.training.runtime import (
    environment as runtime_environment,
)
from anylabeling.services.training.runtime.session import (
    TrainingSession,
    TrainingSessionRegistry,
)
from anylabeling.views.labeling import label_widget as label_widget_module
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.special_workspaces import SpecialWorkspaces
from anylabeling.views.training import (
    ultralytics_controller as controller_module,
)
from anylabeling.views.training.dataset_panel import DatasetPanel
from anylabeling.views.training.framework import (
    TrainingFrameworkController,
)
from anylabeling.views.training.rfdetr_dialog import (
    RFDETRConfigPage,
    RFDETRController,
    RFDETRDialog,
)
from anylabeling.views.training.training_window import TrainingWindow
from anylabeling.views.training.ultralytics_controller import (
    UltralyticsController,
)
from anylabeling.views.training.ultralytics_dialog import (
    UltralyticsDialog,
)
from anylabeling.views.training.ultralytics_page import (
    UltralyticsConfigPage,
)


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _restore_training_roots(tmp_path, monkeypatch):
    """Keep every test off the user's work directory and restore globals."""

    monkeypatch.setattr(
        runtime_environment,
        "get_work_directory",
        lambda: str(tmp_path / "work"),
    )
    old_ultralytics = ultralytics_config._trainer_root_dir
    old_rfdetr = rfdetr_config._trainer_root_dir
    yield
    ultralytics_config._trainer_root_dir = old_ultralytics
    rfdetr_config._trainer_root_dir = old_rfdetr


@pytest.fixture
def dialog_env(monkeypatch):
    """Make real training dialogs hermetic (no probe, no dataset registry)."""

    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    monkeypatch.setattr(
        DatasetPanel, "dataset_center_entries", lambda self: []
    )


def _work_base(framework):
    return runtime_environment.resolve_training_data_directory(
        None, framework
    )


def _write_dataset(root, splits=None):
    """A small YOLO dataset (3 train / 2 val images by default)."""

    root = Path(root)
    splits = splits or {"train": 3, "val": 2}
    for split, count in splits.items():
        images = root / "images" / split
        labels = root / "labels" / split
        images.mkdir(parents=True, exist_ok=True)
        labels.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            name = f"{split}_{index}.jpg"
            (images / name).write_bytes(b"\xff\xd8\xff")
            (labels / f"{split}_{index}.txt").write_text(
                "0 0.5 0.5 0.2 0.2\n1 0.4 0.4 0.1 0.1\n",
                encoding="utf-8",
            )
    lines = [f"path: {str(root).replace(os.sep, '/')}"]
    for split in ("train", "val", "test"):
        if split in splits:
            lines.append(f"{split}: images/{split}")
    lines.extend(["nc: 2", "names:\n  0: bolt\n  1: nut"])
    data_yaml = root / "data.yaml"
    data_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data_yaml


def _new_host():
    host = QWidget()
    host.dataset_root = ""
    return host


@pytest.fixture
def short_root():
    """A short temporary root for deeply nested session materializations.

    ``tmp_path`` lives under the repository's ``temporary/runs/pytest-*``
    base, and stacking ``work/xanylabeling_data/trainer/<framework>/sessions/
    session-NN-id/views/detect/...`` on top of it can exceed the Windows
    MAX_PATH limit.  The test cleans this directory up afterwards.
    """

    root = Path(tempfile.mkdtemp(prefix="xal-t23-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# 1. TrainingSessionRegistry (Qt-free)
# ---------------------------------------------------------------------------
def test_registry_primary_keeps_legacy_paths_and_additional_sessions_isolate(
    tmp_path,
):
    base = tmp_path / "trainer" / "ultralytics"
    registry = TrainingSessionRegistry(
        base_roots={"ultralytics": str(base)}
    )
    assert registry.base_root("ultralytics") == str(base)

    first = registry.allocate("ultralytics")
    assert isinstance(first, TrainingSession)
    assert first.framework == "ultralytics"
    assert first.primary is True
    assert first.is_primary is True
    assert first.ordinal == 1
    assert first.label == ""
    assert first.root == str(base)
    assert first.settings_path == os.path.join(str(base), "settings.json")
    assert first.training_data_directory == str(base)
    assert first.default_project_dir == os.path.join(str(base), "runs")
    assert len(first.session_id) == 32

    second = registry.allocate("ultralytics")
    assert second.primary is False
    assert second.ordinal == 2
    assert second.label == "S2"
    assert second.session_id != first.session_id
    assert second.root == os.path.join(
        str(base),
        "sessions",
        f"session-02-{second.session_id[:8]}",
    )
    assert second.training_data_directory == second.root
    assert second.settings_path == os.path.join(
        second.root, "settings.json"
    )
    assert second.default_project_dir == os.path.join(second.root, "runs")
    for attribute in (
        "root",
        "settings_path",
        "training_data_directory",
        "default_project_dir",
    ):
        assert getattr(first, attribute) != getattr(second, attribute)

    third = registry.allocate("ultralytics")
    assert third.ordinal == 3
    assert third.label == "S3"
    assert third.root == os.path.join(
        str(base),
        "sessions",
        f"session-03-{third.session_id[:8]}",
    )
    assert len({first.root, second.root, third.root}) == 3
    assert len(
        {first.settings_path, second.settings_path, third.settings_path}
    ) == 3
    assert registry.active("ultralytics") == [first, second, third]
    # Allocation only hands out paths; no directory is created eagerly.
    assert not (tmp_path / "trainer").exists()


def test_releasing_primary_reuses_base_only_while_other_sessions_exist(
    tmp_path,
):
    base = str(tmp_path / "trainer" / "ultralytics")
    registry = TrainingSessionRegistry(base_roots={"ultralytics": base})
    first = registry.allocate("ultralytics")
    second = registry.allocate("ultralytics")
    third = registry.allocate("ultralytics")

    assert registry.release(first) is True
    assert registry.release(first) is False
    assert registry.active("ultralytics") == [second, third]

    # With additional sessions still alive the next window is a primary again
    # (base), and it never shares base with another active window.
    replacement = registry.allocate("ultralytics")
    assert replacement.primary is True
    assert replacement.label == ""
    assert replacement.ordinal == 4
    assert replacement.root == base
    assert replacement.session_id != first.session_id
    assert replacement.settings_path == os.path.join(base, "settings.json")
    active = registry.active("ultralytics")
    assert active == [second, third, replacement]
    assert [session.root for session in active].count(base) == 1
    assert len({session.root for session in active}) == 3
    assert len({session.settings_path for session in active}) == 3

    # A second release of an already-released session touches nothing.
    assert registry.release(first) is False
    assert registry.active("ultralytics") == active

    for session in list(active):
        assert registry.release(session) is True
    assert registry.active("ultralytics") == []
    # All windows gone: the ordinal counter restarts at a primary.
    reborn = registry.allocate("ultralytics")
    assert reborn.primary is True
    assert reborn.ordinal == 1
    assert reborn.root == base


def test_standalone_session_is_not_registered_and_keeps_legacy_paths(
    tmp_path,
):
    base = str(tmp_path / "trainer" / "ultralytics")
    registry = TrainingSessionRegistry(base_roots={"ultralytics": base})
    standalone = registry.standalone("ultralytics")
    assert standalone.primary is True
    assert standalone.root == base
    assert standalone.settings_path == os.path.join(base, "settings.json")
    assert standalone.training_data_directory == base
    assert standalone.default_project_dir == os.path.join(base, "runs")
    assert registry.active() == []

    first = registry.allocate("ultralytics")
    assert first.primary is True
    assert first.ordinal == 1
    assert registry.active("ultralytics") == [first]
    assert registry.release(standalone) is False
    assert registry.active("ultralytics") == [first]

    second = registry.allocate("ultralytics")
    legacy = registry.standalone("ultralytics")
    assert legacy.primary is True
    assert legacy.root == base
    assert registry.active("ultralytics") == [first, second]


def test_frameworks_have_independent_primaries_ordinals_and_active_lists(
    tmp_path,
):
    ultra_base = str(tmp_path / "trainer" / "ultralytics")
    rf_base = str(tmp_path / "trainer" / "rfdetr")
    registry = TrainingSessionRegistry(
        base_roots={"ultralytics": ultra_base, "rfdetr": rf_base}
    )
    ultra_first = registry.allocate("ultralytics")
    rf_first = registry.allocate("rfdetr")
    ultra_second = registry.allocate("ultralytics")
    rf_second = registry.allocate("rfdetr")

    assert ultra_first.root == ultra_base
    assert rf_first.root == rf_base
    assert ultra_second.root.startswith(
        os.path.join(ultra_base, "sessions")
    )
    assert rf_second.root.startswith(os.path.join(rf_base, "sessions"))
    assert ultra_second.label == "S2"
    assert rf_second.label == "S2"
    assert registry.active("ultralytics") == [ultra_first, ultra_second]
    assert registry.active("rfdetr") == [rf_first, rf_second]
    assert registry.active() == [
        ultra_first,
        ultra_second,
        rf_first,
        rf_second,
    ]

    # Releasing every Ultralytics window does not disturb RF-DETR.
    assert registry.release(ultra_first) is True
    assert registry.release(ultra_second) is True
    assert registry.active("ultralytics") == []
    assert registry.active("rfdetr") == [rf_first, rf_second]
    ultra_reborn = registry.allocate("ultralytics")
    assert ultra_reborn.primary is True
    assert ultra_reborn.ordinal == 1
    assert ultra_reborn.root == ultra_base
    assert registry.active("rfdetr") == [rf_first, rf_second]


def test_registry_default_resolver_uses_the_runtime_work_directory(tmp_path):
    registry = TrainingSessionRegistry()
    work = str(tmp_path / "work")
    expected_ultralytics = os.path.join(
        work, "xanylabeling_data", "trainer", "ultralytics"
    )
    expected_rfdetr = os.path.join(
        work, "xanylabeling_data", "trainer", "rfdetr"
    )
    assert registry.base_root("ultralytics") == expected_ultralytics
    assert registry.base_root("rfdetr") == expected_rfdetr
    first = registry.allocate("ultralytics")
    second = registry.allocate("ultralytics")
    assert first.root == expected_ultralytics
    assert second.root.startswith(
        os.path.join(expected_ultralytics, "sessions")
    )


def test_registry_accepts_an_injected_base_root_resolver(tmp_path):
    calls = []

    def resolver(framework):
        calls.append(framework)
        return str(tmp_path / f"roots-{framework}")

    registry = TrainingSessionRegistry(base_root_resolver=resolver)
    first = registry.allocate("ultralytics")
    second = registry.allocate("ultralytics")
    rfdetr = registry.allocate("rfdetr")
    assert calls == ["ultralytics", "rfdetr"]
    assert first.root == str(tmp_path / "roots-ultralytics")
    assert second.root.startswith(os.path.join(first.root, "sessions"))
    assert rfdetr.root == str(tmp_path / "roots-rfdetr")
    assert registry.base_root("ultralytics") == first.root


def test_many_sessions_get_unique_windows_safe_paths(tmp_path):
    base = str(tmp_path / "trainer" / "ultralytics")
    registry = TrainingSessionRegistry(base_roots={"ultralytics": base})
    sessions = [registry.allocate("ultralytics") for _ in range(25)]
    assert len({session.session_id for session in sessions}) == 25
    assert len({session.root for session in sessions}) == 25
    assert len({session.settings_path for session in sessions}) == 25
    assert [session.ordinal for session in sessions] == list(range(1, 26))
    assert [session.label for session in sessions] == [""] + [
        f"S{number}" for number in range(2, 26)
    ]
    invalid = set('<>:"|?*')
    for session in sessions:
        assert session.root == session.training_data_directory
        assert session.settings_path == os.path.join(
            session.root, "settings.json"
        )
        assert session.default_project_dir == os.path.join(
            session.root, "runs"
        )
        relative = os.path.relpath(session.root, base)
        assert not (invalid & set(relative))
        assert session.session_id[:8] in session.root or session.primary


# ---------------------------------------------------------------------------
# 2. Per-window controllers / managers
# ---------------------------------------------------------------------------
def _two_controllers(registry):
    first_session = registry.allocate("ultralytics")
    second_session = registry.allocate("ultralytics")
    return (
        first_session,
        second_session,
        UltralyticsController(session=first_session),
        UltralyticsController(session=second_session),
    )


def test_two_controllers_use_independent_managers_and_session_roots(tmp_path):
    registry = TrainingSessionRegistry()
    first_session, second_session, first, second = _two_controllers(registry)
    base = registry.base_root("ultralytics")
    work_base = _work_base("ultralytics")
    assert os.path.normcase(base) == os.path.normcase(work_base)

    # Session bindings and paths.
    assert first.session is first_session
    assert second.session is second_session
    assert first.training_data_directory == first_session.root
    assert second.training_data_directory == second_session.root
    assert first.training_data_directory == base
    assert second.training_data_directory == second_session.root
    assert second.training_data_directory.startswith(
        os.path.join(base, "sessions")
    )
    assert first.default_project_dir == os.path.join(base, "runs")
    assert second.default_project_dir == second_session.default_project_dir
    assert first.settings_path == os.path.join(base, "settings.json")
    assert second.settings_path == second_session.settings_path
    assert first.settings_path != second.settings_path

    # One manager pair per window, never the legacy process-wide singletons.
    assert isinstance(first.training_manager, TrainingManager)
    assert isinstance(second.training_manager, TrainingManager)
    assert isinstance(first.export_manager, ExportManager)
    assert isinstance(second.export_manager, ExportManager)
    assert first.training_manager is not second.training_manager
    assert first.export_manager is not second.export_manager
    assert first.training_manager is not get_training_manager()
    assert first.export_manager is not get_export_manager()
    assert first.training_manager.callbacks[0].__self__ is (
        first.event_redirector
    )
    assert second.training_manager.callbacks[0].__self__ is (
        second.event_redirector
    )
    assert first.export_manager.callbacks[0].__self__ is (
        first.export_event_redirector
    )
    assert second.export_manager.callbacks[0].__self__ is (
        second.export_event_redirector
    )
    assert (
        first.training_manager.callbacks
        != second.training_manager.callbacks
    )
    assert first.export_manager.callbacks != second.export_manager.callbacks

    # The global root stays on the shared base: only the base-weight cache is
    # shared (T23 boundary).
    assert ultralytics_config.get_trainer_root_dir() == base
    assert get_training_weights_dir() == os.path.join(base, "weights")

    # configure_environment only changes the manager pair it is called on.
    second_python = second.training_manager.python_executable
    second_export_python = second.export_manager.python_executable
    first._apply_training_environment("/opt/first/python", True)
    assert first.training_manager.python_executable == "/opt/first/python"
    assert first.export_manager.python_executable == "/opt/first/python"
    assert first.training_manager.external_environment is True
    assert second.training_manager.python_executable == second_python
    assert second.export_manager.python_executable == second_export_python


def test_external_train_and_export_payloads_use_their_own_session_root(
    tmp_path, monkeypatch
):
    registry = TrainingSessionRegistry()
    first_session, second_session, first, second = _two_controllers(registry)
    base = registry.base_root("ultralytics")

    train_payloads = []

    def fake_train_payload(action, args=None, paths=None, options=None):
        train_payloads.append(
            {
                "action": action,
                "args": args,
                "paths": paths,
                "options": options,
            }
        )
        return str(tmp_path / f"train-{len(train_payloads)}.json")

    monkeypatch.setattr(
        trainer_module, "create_worker_payload", fake_train_payload
    )
    for controller in (first, second):
        controller.training_manager.configure_environment(
            "C:/env/python.exe", auto_install_packages=False
        )
        controller.training_manager._create_payload(
            {
                "model": "yolo11n.pt",
                "data": "/data/data.yaml",
                "project": "/runs",
                "name": "exp",
            }
        )
    assert [payload["action"] for payload in train_payloads] == [
        "train",
        "train",
    ]
    assert train_payloads[0]["paths"]["data_directory"] == first_session.root
    assert (
        train_payloads[1]["paths"]["data_directory"] == second_session.root
    )
    assert (
        train_payloads[0]["paths"]["data_directory"]
        != train_payloads[1]["paths"]["data_directory"]
    )
    for payload in train_payloads:
        assert payload["paths"]["weights_directory"] == os.path.join(
            base, "weights"
        )
        assert payload["paths"]["weights_directory"] == (
            get_training_weights_dir()
        )
        assert payload["options"] == {"auto_install_packages": False}
        assert payload["args"]["model"] == "yolo11n.pt"

    export_payloads = []

    def fake_export_payload(action, args=None, paths=None, options=None):
        export_payloads.append(
            {
                "action": action,
                "args": args,
                "paths": paths,
                "options": options,
            }
        )
        return str(tmp_path / f"export-{len(export_payloads)}.json")

    monkeypatch.setattr(
        exporter_module, "create_worker_payload", fake_export_payload
    )
    for controller in (first, second):
        controller.export_manager.configure_environment(
            "C:/env/python.exe", auto_install_packages=False
        )
        # Stop before the worker spawns: only the payload paths matter here.
        controller.export_manager.stop_event.set()
        controller.export_manager._external_export_worker(
            "C:/model/best.pt", "onnx"
        )
    assert [payload["action"] for payload in export_payloads] == [
        "export",
        "export",
    ]
    assert (
        export_payloads[0]["paths"]["data_directory"] == first_session.root
    )
    assert (
        export_payloads[1]["paths"]["data_directory"] == second_session.root
    )
    for payload in export_payloads:
        assert payload["paths"]["weights_path"] == "C:/model/best.pt"
        assert payload["args"] == {"format": "onnx"}
    assert first.export_manager.is_exporting is False
    assert second.export_manager.is_exporting is False


def test_controller_run_state_export_registration_and_logs_stay_per_window(
    tmp_path, monkeypatch
):
    registry = TrainingSessionRegistry()
    _first_session, _second_session, first, second = _two_controllers(
        registry
    )
    first_project = tmp_path / "runs-one" / "exp"
    second_project = tmp_path / "runs-two" / "exp"
    for project in (first_project, second_project):
        project.mkdir(parents=True)
    first.current_project_path = str(first_project)
    second.current_project_path = str(second_project)
    first._current_args = {"epochs": 7}
    first._current_config = {"basic": {"pose_config": "/one/pose.yaml"}}
    second._current_args = {"epochs": 9}
    second._current_config = {"basic": {"pose_config": "/two/pose.yaml"}}

    first_logs = []
    second_logs = []
    first_completed = []
    first.signals.training_log.connect(first_logs.append)
    second.signals.training_log.connect(second_logs.append)
    first.signals.training_completed.connect(first_completed.append)

    first._on_training_event("training_completed", {"results": "ok"})
    assert first.training_status == "completed"
    assert second.training_status == "idle"
    assert first_completed == [
        {
            "results": "ok",
            "best_weights": os.path.join(
                str(first_project), "weights", "best.pt"
            ),
        }
    ]
    assert "Training completed successfully!" in first_logs
    assert second_logs == []

    first._on_export_event(
        "export_completed",
        {"exported_path": "/one/best.onnx", "format": "onnx"},
    )
    assert first.exported_onnx_path == "/one/best.onnx"
    assert second.exported_onnx_path is None
    assert any("Export completed" in line for line in first_logs)
    assert second_logs == []

    # Training logs are written under each window's own run directory.
    for controller, project, marker in (
        (first, first_project, "log-one"),
        (second, second_project, "log-two"),
    ):
        controller.window = SimpleNamespace(
            log_view=SimpleNamespace(
                toPlainText=lambda _marker=marker: _marker
            )
        )
        controller.training_status = "completed"
        controller.save_training_logs_to_file()
        files = sorted(
            (project / "logs").glob("training_log_completed_*.txt")
        )
        assert len(files) == 1
        assert files[0].read_text(encoding="utf-8") == marker
    assert all(
        path.read_text(encoding="utf-8") == "log-one"
        for path in (first_project / "logs").glob("*")
    )

    # register_export resolves the project from this controller's own state.
    captured = []

    def fake_auto_labeling_config(project_path, model_path, pose_config):
        captured.append((project_path, model_path, pose_config))
        return str(tmp_path / "registered" / "model.yaml")

    monkeypatch.setattr(
        controller_module,
        "create_auto_labeling_config",
        fake_auto_labeling_config,
    )
    config_path = first.register_export(
        {"model_path": str(first_project / "weights" / "best.onnx")}, {}
    )
    assert config_path == str(tmp_path / "registered" / "model.yaml")
    assert captured == [
        (
            str(first_project),
            str(first_project / "weights" / "best.onnx"),
            "/one/pose.yaml",
        )
    ]
    assert second.current_project_path == str(second_project)
    assert second._current_config == {
        "basic": {"pose_config": "/two/pose.yaml"}
    }


def test_controller_reads_only_its_own_saved_settings(tmp_path):
    base = str(tmp_path / "injected" / "ultralytics")
    registry = TrainingSessionRegistry(base_roots={"ultralytics": base})
    primary = registry.allocate("ultralytics")
    Path(primary.settings_path).parent.mkdir(parents=True, exist_ok=True)
    Path(primary.settings_path).write_text(
        json.dumps({"basic": {"name": "primary-name"}}), encoding="utf-8"
    )
    primary_controller = UltralyticsController(session=primary)
    assert primary_controller.saved_basic_config["name"] == "primary-name"

    # The additional window ignores the primary's file until its own exists.
    second = registry.allocate("ultralytics")
    second_controller = UltralyticsController(session=second)
    assert second_controller.saved_basic_config == {}
    Path(second.settings_path).parent.mkdir(parents=True, exist_ok=True)
    Path(second.settings_path).write_text(
        json.dumps({"basic": {"name": "second-name"}}), encoding="utf-8"
    )
    reread_controller = UltralyticsController(session=second)
    assert reread_controller.saved_basic_config["name"] == "second-name"


def test_training_manager_copies_the_session_settings_into_the_run(tmp_path):
    run_root = tmp_path / "runs" / "exp"
    run_root.mkdir(parents=True)
    session_root = tmp_path / "session"
    session_root.mkdir()
    settings = session_root / "settings.json"
    settings.write_text(
        json.dumps({"basic": {"name": "session-two"}}), encoding="utf-8"
    )
    manager = TrainingManager(
        data_directory=str(session_root), settings_path=str(settings)
    )
    manager._save_settings_config(
        {"project": str(run_root.parent), "name": run_root.name}
    )
    copied = json.loads(
        (run_root / "settings.json").read_text(encoding="utf-8")
    )
    assert copied == {"basic": {"name": "session-two"}}


# ---------------------------------------------------------------------------
# 3. Real Ultralytics windows: settings / defaults / materialization
# ---------------------------------------------------------------------------
def test_primary_and_additional_ultralytics_windows_isolate_settings(
    app, tmp_path, dialog_env
):
    host = _new_host()
    registry = TrainingSessionRegistry()
    first_session = registry.allocate("ultralytics")
    first = UltralyticsDialog(host, session=first_session)
    try:
        assert first.training_session is first_session
        assert first.settings_path == first_session.settings_path
        assert first.controller.settings_path == first_session.settings_path
        assert (
            first.controller.training_data_directory == first_session.root
        )
        assert (
            first.controller.default_project_dir
            == first_session.default_project_dir
        )
        assert first.config_widgets["project"].text() == os.path.join(
            first_session.default_project_dir, "detect"
        )
        assert first.windowTitle() == first.controller.window_title

        first.config_widgets["name"].setText("first-exp")
        first.config_widgets["epochs"].setValue(7)
        first._save_settings()
        first_settings_path = Path(first_session.settings_path)
        assert first_settings_path.is_file()
        first_settings = json.loads(
            first_settings_path.read_text(encoding="utf-8")
        )
        assert first_settings["basic"]["name"] == "first-exp"
        assert first_settings["train"]["epochs"] == 7
        assert first_settings["basic"]["project"] == os.path.join(
            first_session.default_project_dir, "detect"
        )

        # The second window is a new session: it must not load the primary
        # window's saved values even though the primary saved to the base file.
        second_session = registry.allocate("ultralytics")
        second = UltralyticsDialog(host, session=second_session)
        try:
            assert second.training_session is second_session
            assert second_session.label == "S2"
            assert second.settings_path == second_session.settings_path
            assert second.settings_path != first.settings_path
            assert second_session.root.startswith(
                os.path.join(first_session.root, "sessions")
            )
            assert (
                second.controller.training_data_directory
                == second_session.root
            )
            assert second.controller.training_data_directory != (
                first.controller.training_data_directory
            )
            assert second.config_widgets["project"].text() == os.path.join(
                second_session.default_project_dir, "detect"
            )
            assert second.config_widgets["project"].text() != (
                first.config_widgets["project"].text()
            )
            assert second.windowTitle() == (
                f"{second.controller.window_title} [{second_session.label}]"
            )
            assert not Path(second_session.settings_path).exists()
            assert second.config_widgets["name"].text() == "exp"
            assert second.config_widgets["epochs"].value() == 100

            second.config_widgets["name"].setText("second-exp")
            second.config_widgets["epochs"].setValue(13)
            second._save_settings()
            second_settings = json.loads(
                Path(second_session.settings_path).read_text(
                    encoding="utf-8"
                )
            )
            assert second_settings["basic"]["name"] == "second-exp"
            assert second_settings["train"]["epochs"] == 13
            assert second_settings["basic"]["project"] == os.path.join(
                second_session.default_project_dir, "detect"
            )
            # The primary window's file is untouched.
            assert (
                json.loads(first_settings_path.read_text(encoding="utf-8"))
                == first_settings
            )
            assert "second-exp" not in first_settings_path.read_text(
                encoding="utf-8"
            )

            # A fresh third window (another additional session) inherits
            # neither of the two saved configurations.
            third_session = registry.allocate("ultralytics")
            third = UltralyticsDialog(host, session=third_session)
            try:
                assert third.config_widgets["name"].text() == "exp"
                assert third.config_widgets["epochs"].value() == 100
                assert third.config_widgets["project"].text() == os.path.join(
                    third_session.default_project_dir, "detect"
                )
                assert third.windowTitle() == (
                    f"{third.controller.window_title} "
                    f"[{third_session.label}]"
                )
            finally:
                third.close()
        finally:
            second.close()
    finally:
        first.close()
        host.close()


def test_ultralytics_dialog_without_session_keeps_legacy_base_paths(
    app, dialog_env
):
    host = _new_host()
    dialog = UltralyticsDialog(host)
    try:
        base = _work_base("ultralytics")
        assert dialog.training_session.primary is True
        assert dialog.training_session.root == base
        assert dialog.settings_path == os.path.join(base, "settings.json")
        assert dialog.controller.training_data_directory == base
        assert dialog.controller.default_project_dir == os.path.join(
            base, "runs"
        )
        assert dialog.config_widgets["project"].text() == os.path.join(
            base, "runs", "detect"
        )
        assert dialog.windowTitle() == dialog.controller.window_title
    finally:
        dialog.close()
        host.close()


def test_parallel_ultralytics_windows_materialize_into_their_own_sessions(
    app, tmp_path, dialog_env, short_root
):
    # A flat dataset (no train/val split) forces real materialization under
    # each window's session root.
    data_yaml = _write_dataset(tmp_path / "dataset", {"none": 4})
    host = _new_host()
    base = str(short_root / "u")
    registry = TrainingSessionRegistry(base_roots={"ultralytics": base})
    first_session = registry.allocate("ultralytics")
    second_session = registry.allocate("ultralytics")
    assert first_session.root == base
    assert second_session.root.startswith(
        os.path.join(base, "sessions")
    )
    first = UltralyticsDialog(host, session=first_session)
    second = UltralyticsDialog(host, session=second_session)
    try:
        for dialog in (first, second):
            dialog.data_panel.set_dataset_path(str(data_yaml))
            dialog.tab_widget.setCurrentIndex(1)
            dialog.config_page.selected_task_type = "Detect"

        args = []
        projects = []
        for dialog in (first, second):
            config = dialog.config_page.get_current_config()
            config["basic"].update(
                {"model": "yolo11n.pt", "name": "exp", "device": "cpu"}
            )
            projects.append(config["basic"]["project"])
            args.append(dialog.config_page.get_training_args(config))

        assert projects == [
            os.path.join(first_session.default_project_dir, "detect"),
            os.path.join(second_session.default_project_dir, "detect"),
        ]
        assert projects[0] != projects[1]
        assert os.path.isfile(args[0]["data"])
        assert os.path.isfile(args[1]["data"])
        assert args[0]["data"] != args[1]["data"]
        first_view = Path(args[0]["data"])
        second_view = Path(args[1]["data"])
        assert first_view.is_relative_to(
            Path(first_session.root) / "views"
        )
        assert second_view.is_relative_to(
            Path(second_session.root) / "views"
        )
        assert not second_view.is_relative_to(
            Path(first_session.root) / "views" / "detect"
        )
        assert args[0]["project"] == os.path.join(
            first_session.root, "runs", "detect"
        )
        assert args[1]["project"] == os.path.join(
            second_session.root, "runs", "detect"
        )

        # The controller's run path (used for logs, exports and lineage) is
        # resolved from each window's own default runs root.
        first.controller.collect_args()
        second.controller.collect_args()
        assert first.controller.current_project_path == os.path.join(
            first_session.default_project_dir, "detect", "exp"
        )
        assert second.controller.current_project_path == os.path.join(
            second_session.default_project_dir, "detect", "exp"
        )
        assert (
            first.controller.current_project_path
            != second.controller.current_project_path
        )
        assert first.controller._current_args["project"] == os.path.join(
            first_session.default_project_dir, "detect"
        )
        assert second.controller._current_args["project"] == os.path.join(
            second_session.default_project_dir, "detect"
        )
    finally:
        first.close()
        second.close()
        host.close()


# ---------------------------------------------------------------------------
# 4. Real RF-DETR windows
# ---------------------------------------------------------------------------
def test_primary_and_additional_rfdetr_windows_isolate_sessions(
    app, tmp_path, dialog_env
):
    host = _new_host()
    registry = TrainingSessionRegistry()
    first_session = registry.allocate("rfdetr")
    first = RFDETRDialog(host, session=first_session)
    try:
        assert first.training_session is first_session
        assert first.settings_path == first_session.settings_path
        assert first.controller.session is first_session
        assert first.controller.settings_path == first_session.settings_path
        assert (
            first.controller.default_project_dir
            == first_session.default_project_dir
        )
        assert first.config_page.output_edit.text() == (
            first_session.default_project_dir
        )
        assert first.windowTitle() == first.controller.window_title
        first.config_page.output_edit.setText(str(tmp_path / "out-one"))
        first.config_page.epochs_spin.setValue(5)
        first._save_settings()
        first_settings_path = Path(first_session.settings_path)
        first_settings = json.loads(
            first_settings_path.read_text(encoding="utf-8")
        )
        assert first_settings["output_dir"] == str(tmp_path / "out-one")
        assert first_settings["epochs"] == 5

        second_session = registry.allocate("rfdetr")
        second = RFDETRDialog(host, session=second_session)
        try:
            assert second.training_session is second_session
            assert second_session.label == "S2"
            assert second.settings_path == second_session.settings_path
            assert second.settings_path != first.settings_path
            assert second.windowTitle() == (
                f"{second.controller.window_title} [{second_session.label}]"
            )
            assert second.config_page.output_edit.text() == (
                second_session.default_project_dir
            )
            assert second.config_page.output_edit.text() != (
                first_session.default_project_dir
            )
            assert second.controller.default_project_dir == (
                second_session.default_project_dir
            )
            assert second_session.default_project_dir != (
                first_session.default_project_dir
            )
            # Fresh additional window: neither the first window's output_dir
            # nor its epochs were loaded.
            assert second.config_page.output_edit.text() == (
                second_session.default_project_dir
            )
            assert second.config_page.epochs_spin.value() == 100

            second.config_page.output_edit.setText(str(tmp_path / "out-two"))
            second.config_page.epochs_spin.setValue(9)
            second._save_settings()
            second_settings = json.loads(
                Path(second_session.settings_path).read_text(
                    encoding="utf-8"
                )
            )
            assert second_settings["output_dir"] == str(tmp_path / "out-two")
            assert second_settings["epochs"] == 9
            assert (
                json.loads(first_settings_path.read_text(encoding="utf-8"))
                == first_settings
            )
            assert (
                second_settings["output_dir"]
                != first_settings["output_dir"]
            )
        finally:
            second.close()
    finally:
        first.close()
        host.close()


def test_rfdetr_dialog_without_session_keeps_legacy_base_paths(
    app, dialog_env
):
    host = _new_host()
    dialog = RFDETRDialog(host)
    try:
        base = _work_base("rfdetr")
        assert dialog.training_session.primary is True
        assert dialog.training_session.root == base
        assert dialog.settings_path == os.path.join(base, "settings.json")
        assert dialog.controller.default_project_dir == os.path.join(
            base, "runs"
        )
        assert dialog.config_page.output_edit.text() == os.path.join(
            base, "runs"
        )
        assert dialog.windowTitle() == dialog.controller.window_title
    finally:
        dialog.close()
        host.close()


def test_rfdetr_page_with_controller_stub_falls_back_to_framework_default(
    app,
):
    page = RFDETRConfigPage(SimpleNamespace())
    try:
        assert page.output_edit.text() == (
            rfdetr_config.get_default_project_dir()
        )
    finally:
        page.close()


def test_rfdetr_controller_standalone_uses_its_base_paths(app):
    base = _work_base("rfdetr")
    controller = RFDETRController()
    assert controller.session.primary is True
    assert controller.session.root == base
    assert controller.default_project_dir == os.path.join(base, "runs")
    assert controller.settings_path == os.path.join(base, "settings.json")
    page = RFDETRConfigPage(controller)
    try:
        assert page.output_edit.text() == os.path.join(base, "runs")
    finally:
        page.close()


# ---------------------------------------------------------------------------
# 5. Two windows running / completing / exporting + T33 lineage
# ---------------------------------------------------------------------------
class _FakeWindowManager(QObject):
    training_log = pyqtSignal(str)
    training_started = pyqtSignal(dict)
    training_completed = pyqtSignal(dict)
    training_error = pyqtSignal(str)
    training_stopped = pyqtSignal()
    export_completed = pyqtSignal(dict)
    training_metrics = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.is_training = False
        self.started = []
        self.stopped = []

    def stop_training(self, wait=False):
        self.stopped.append(wait)
        return True

    def start_training(self, args, python_executable=None, external=False):
        self.started.append((args, python_executable, external))
        self.is_training = True
        self.training_started.emit(dict(args))
        return True, ""

    def start_export(self, class_name, weights, output_dir, **kwargs):
        return True, ""


class _FakeWindowController(TrainingFrameworkController):
    key = "ultralytics"
    window_title = "Fake Training"
    export_label = "Export"
    supports_preview = False

    def __init__(self, args):
        self.args = dict(args)
        self.manager = _FakeWindowManager()
        self.registered = None
        self.page = None
        self.config_path = ""

    def build_config_page(self, parent):
        self.page = QLabel("config page")
        return self.page

    def collect_args(self):
        return dict(self.args)

    def validate_args(self, args):
        return []

    def collect_settings(self):
        return {"epochs": 4}

    def apply_settings(self, settings):
        pass

    def default_python(self):
        return "C:/python.exe"

    def create_environment_manager(self):
        return None

    def create_manager(self):
        return self.manager

    def start(self, manager, args, python, external):
        return manager.start_training(
            args, python_executable=python, external=external
        )

    def start_export(self, manager, args, python, external):
        return True, ""

    def register_export(self, export_data, args):
        self.registered = (export_data, args)
        return self.config_path


class _FakeAutoLabelingWidget:
    def __init__(self):
        self.loaded = []
        self.visible = True

    def load_custom_model_config(self, path):
        self.loaded.append(path)
        return True

    def isVisible(self):
        return self.visible


def _prepare_lineage_env(monkeypatch, platform):
    monkeypatch.setattr(
        "anylabeling.services.identity.session.default_database_path",
        lambda: str(platform),
    )
    monkeypatch.setattr(
        "anylabeling.services.identity.get_operator_service",
        lambda: SimpleNamespace(current_operator_name="测试员"),
    )
    monkeypatch.setattr(
        DatasetPanel, "dataset_center_entries", lambda self: []
    )


def test_two_windows_run_complete_and_export_with_independent_lineage(
    app, tmp_path, monkeypatch
):
    platform = tmp_path / "platform" / "platform.db"
    _prepare_lineage_env(monkeypatch, platform)
    data_yaml = _write_dataset(tmp_path / "dataset")
    args = {
        "data": str(data_yaml),
        "model": "yolo11n.pt",
        "project": str(tmp_path / "project"),
        "name": "exp1",
        "device": ["0"],
        "epochs": 4,
    }
    first_controller = _FakeWindowController(args)
    second_controller = _FakeWindowController(args)
    first_host = QWidget()
    first_host.auto_labeling_widget = _FakeAutoLabelingWidget()
    second_host = QWidget()
    second_host.auto_labeling_widget = _FakeAutoLabelingWidget()
    first = TrainingWindow(
        first_controller, str(tmp_path / "s1" / "settings.json"), first_host
    )
    second = TrainingWindow(
        second_controller,
        str(tmp_path / "s2" / "settings.json"),
        second_host,
    )
    try:
        first.config_widgets["data"].setText(str(data_yaml))
        second.config_widgets["data"].setText(str(data_yaml))
        first.on_start_clicked()
        second.on_start_clicked()
        assert first_controller.manager.is_training is True
        assert second_controller.manager.is_training is True
        first_run = first._lineage_run_uuid
        second_run = second._lineage_run_uuid
        assert first_run and second_run
        assert first_run != second_run
        assert first.best_weights == ""
        assert second.best_weights == ""

        # Window 1 completes while window 2 keeps training.
        first_weights = str(
            tmp_path / "project" / "exp1" / "weights" / "best.pt"
        )
        first_controller.manager.is_training = False
        first_controller.manager.training_completed.emit(
            {"best_weights": first_weights}
        )
        assert first.best_weights == first_weights
        assert first.export_btn.isEnabled()
        assert second.best_weights == ""
        assert second.export_btn.isEnabled() is False
        assert second.stop_btn.isEnabled() is True
        assert "Training finished" in first.metrics_panel.log_text()
        assert "Training finished" not in second.metrics_panel.log_text()
        assert first._lineage_run_uuid == first_run
        assert second._lineage_run_uuid == second_run

        # Window 1 exports; window 2's auto-labeling widget is untouched.
        first_model = tmp_path / "exports" / "one.onnx"
        first_config = tmp_path / "exports" / "one.yaml"
        first_controller.config_path = str(first_config)
        first._on_exported({"model_path": str(first_model)})
        assert first_host.auto_labeling_widget.loaded == [str(first_config)]
        assert second_host.auto_labeling_widget.loaded == []
        first_row = lineage.get_run(
            first_run, platform_db_path=str(platform)
        )
        second_row = lineage.get_run(
            second_run, platform_db_path=str(platform)
        )
        assert first_row["status"] == "completed"
        assert first_row["exported_model_path"] == os.path.abspath(
            str(first_model)
        )
        assert first_row["model_config_path"] == os.path.abspath(
            str(first_config)
        )
        assert second_row["status"] == "running"
        assert second_row["exported_model_path"] == ""
        assert second_row["best_weights"] == ""

        # Window 2 completes and exports separately.
        second_weights = str(
            tmp_path / "project" / "exp2" / "weights" / "best.pt"
        )
        second_controller.manager.is_training = False
        second_controller.manager.training_completed.emit(
            {"best_weights": second_weights}
        )
        second_model = tmp_path / "exports" / "two.onnx"
        second_config = tmp_path / "exports" / "two.yaml"
        second_controller.config_path = str(second_config)
        second._on_exported({"model_path": str(second_model)})
        assert first.best_weights == first_weights
        assert second.best_weights == second_weights
        assert first_host.auto_labeling_widget.loaded == [str(first_config)]
        assert second_host.auto_labeling_widget.loaded == [
            str(second_config)
        ]
        runs = lineage.list_runs(platform_db_path=str(platform))
        by_uuid = {row["run_uuid"]: row for row in runs}
        assert set(by_uuid) == {first_run, second_run}
        assert by_uuid[first_run]["exported_model_path"] == os.path.abspath(
            str(first_model)
        )
        assert by_uuid[first_run]["best_weights"] == first_weights
        assert by_uuid[second_run]["exported_model_path"] == (
            os.path.abspath(str(second_model))
        )
        assert by_uuid[second_run]["model_config_path"] == os.path.abspath(
            str(second_config)
        )
        assert by_uuid[second_run]["best_weights"] == second_weights
        assert first_run[:8] in first.metrics_panel.log_text()
        assert second_run[:8] in second.metrics_panel.log_text()
        assert first_run[:8] not in second.metrics_panel.log_text()
        assert second_run[:8] not in first.metrics_panel.log_text()
    finally:
        for host, window in (
            (first_host, first),
            (second_host, second),
        ):
            try:
                window.close()
            finally:
                host.close()


# ---------------------------------------------------------------------------
# 6. Host multi-window lifecycle
# ---------------------------------------------------------------------------
def _recording_window(name, actions, verdict):
    def prepare():
        actions.append(("prepare", name))
        return verdict[0]

    return SimpleNamespace(
        prepare_for_application_close=prepare,
        close=lambda: actions.append(("close", name)),
    )


def _close_host(windows, *, with_list=True):
    host = SimpleNamespace(
        training_dialog=None,
        rfdetr_dialog=None,
        pointcloud_window=None,
        may_continue=lambda: True,
        settings=SimpleNamespace(setValue=lambda *_args: None),
        filename="image.png",
        recent_files=[],
        last_open_dir=None,
        _settings_controller=SimpleNamespace(close_session=lambda: None),
        _config={},
        dirty=False,
        canvas=None,
        tr=lambda text: text,
        error_message=lambda *_args: None,
    )
    if with_list:
        host._training_windows = list(windows)
    return host


def test_has_active_training_checks_every_window_once(app):
    busy_first = [False]
    busy_second = [True]
    first = SimpleNamespace(is_busy=lambda: busy_first[0])
    second = SimpleNamespace(is_busy=lambda: busy_second[0])
    host = SimpleNamespace(
        _training_windows=[first, second],
        training_dialog=second,
        rfdetr_dialog=None,
    )
    assert LabelingWidget.has_active_training(host) is True
    assert LabelingWidget.has_active_training(host, exclude=second) is False
    busy_first[0] = True
    assert (
        LabelingWidget.has_active_training(host, exclude=second) is True
    )

    # A window tracked in both the list and the legacy attr is checked once.
    checks = []
    single = SimpleNamespace(
        is_busy=lambda: checks.append(True) or False
    )
    duplicate_host = SimpleNamespace(
        _training_windows=[single, single],
        training_dialog=single,
        rfdetr_dialog=None,
    )
    assert LabelingWidget.has_active_training(duplicate_host) is False
    assert checks == [True]

    # Legacy hosts without _training_windows still inspect both attributes.
    legacy_first = SimpleNamespace(is_busy=lambda: False)
    legacy_second = SimpleNamespace(is_busy=lambda: True)
    legacy = SimpleNamespace(
        training_dialog=legacy_first, rfdetr_dialog=legacy_second
    )
    assert LabelingWidget.has_active_training(legacy) is True
    assert (
        LabelingWidget.has_active_training(
            legacy, exclude=legacy_second
        )
        is False
    )


def test_close_event_requires_every_training_window_to_approve(
    app, monkeypatch
):
    monkeypatch.setattr(
        label_widget_module, "save_config", lambda *_args: None
    )

    # A refusal on the second window keeps every window open (two-phase).
    actions = []
    first = _recording_window("w1", actions, [True])
    second = _recording_window("w2", actions, [False])
    host = _close_host([first, second])
    host.training_dialog = second
    event = QCloseEvent()
    LabelingWidget.closeEvent(host, event)
    assert not event.isAccepted()
    assert actions == [("prepare", "w1"), ("prepare", "w2")]

    # A refusal on the first window stops before asking the later windows.
    actions.clear()
    first = _recording_window("w1", actions, [False])
    second = _recording_window("w2", actions, [True])
    host = _close_host([first, second])
    event = QCloseEvent()
    LabelingWidget.closeEvent(host, event)
    assert not event.isAccepted()
    assert actions == [("prepare", "w1")]

    # All windows approve: all of them are closed, then the exit continues.
    actions.clear()
    first = _recording_window("w1", actions, [True])
    second = _recording_window("w2", actions, [True])
    third = _recording_window("w3", actions, [True])
    host = _close_host([first, second, third])
    host.training_dialog = second
    host.rfdetr_dialog = first
    event = QCloseEvent()
    LabelingWidget.closeEvent(host, event)
    assert event.isAccepted()
    assert actions == [
        ("prepare", "w1"),
        ("prepare", "w2"),
        ("prepare", "w3"),
        ("close", "w1"),
        ("close", "w2"),
        ("close", "w3"),
    ]

    # Legacy host without _training_windows: both attrs are still covered.
    actions.clear()
    first = _recording_window("w1", actions, [True])
    second = _recording_window("w2", actions, [True])
    legacy = _close_host([], with_list=False)
    legacy.training_dialog = first
    legacy.rfdetr_dialog = second
    event = QCloseEvent()
    LabelingWidget.closeEvent(legacy, event)
    assert event.isAccepted()
    assert actions == [
        ("prepare", "w1"),
        ("prepare", "w2"),
        ("close", "w1"),
        ("close", "w2"),
    ]


def test_show_training_window_focuses_last_and_cycles(app):
    focused = []

    def make_window(name):
        return SimpleNamespace(
            focus_window=lambda _name=name: focused.append(_name)
        )

    first = make_window("w1")
    second = make_window("w2")
    host = SimpleNamespace(
        _training_windows=[first, second],
        training_dialog=second,
        rfdetr_dialog=None,
        _last_training_window=None,
        tr=lambda text: text,
        status=lambda _message: None,
        _foreground_training_window=lambda: None,
    )
    LabelingWidget.show_training_window(host)
    assert focused == ["w2"]
    assert host._last_training_window is second

    # The target is not the foreground window: focus it again.
    LabelingWidget.show_training_window(host)
    assert focused == ["w2", "w2"]

    # Target is foreground with parallel windows: cycle to the next one.
    host._foreground_training_window = lambda: second
    LabelingWidget.show_training_window(host)
    assert focused[-1] == "w1"
    assert host._last_training_window is first
    host._foreground_training_window = lambda: first
    LabelingWidget.show_training_window(host)
    assert focused[-1] == "w2"
    assert host._last_training_window is second

    # A stale (destroyed) remembered window falls back to the last window.
    host._last_training_window = SimpleNamespace(
        focus_window=lambda: None
    )
    host._foreground_training_window = lambda: None
    focused.clear()
    LabelingWidget.show_training_window(host)
    assert focused == ["w2"]
    assert host._last_training_window is second

    # A single window never cycles.
    host._training_windows = [first]
    host.training_dialog = first
    host._last_training_window = first
    host._foreground_training_window = lambda: first
    focused.clear()
    LabelingWidget.show_training_window(host)
    assert focused == ["w1"]

    messages = []
    empty = SimpleNamespace(
        _training_windows=[],
        training_dialog=None,
        rfdetr_dialog=None,
        _last_training_window=None,
        tr=lambda text: text,
        status=messages.append,
        _foreground_training_window=lambda: None,
    )
    LabelingWidget.show_training_window(empty)
    assert messages == ["No training window is open"]


def test_active_training_window_and_stop_cover_parallel_windows(app):
    stops = []

    def make_window(name, busy, visible):
        return SimpleNamespace(
            is_busy=lambda: busy,
            isVisible=lambda: visible,
            stop_training=lambda: stops.append(name),
        )

    hidden_busy = make_window("w1", True, False)
    visible_busy = make_window("w2", True, True)
    host = SimpleNamespace(
        _training_windows=[hidden_busy, visible_busy],
        training_dialog=visible_busy,
        rfdetr_dialog=None,
    )
    host._active_training_window = lambda: (
        LabelingWidget._active_training_window(host)
    )
    assert LabelingWidget._active_training_window(host) is visible_busy
    LabelingWidget._stop_active_training(host)
    assert stops == ["w2"]

    # No visible busy window: fall back to the first busy one, then the last.
    visible_busy.isVisible = lambda: False
    assert LabelingWidget._active_training_window(host) is hidden_busy
    stops.clear()
    LabelingWidget._stop_active_training(host)
    assert stops == ["w1"]
    idle_first = make_window("w3", False, False)
    idle_second = make_window("w4", False, False)
    idle_host = SimpleNamespace(
        _training_windows=[idle_first, idle_second],
        training_dialog=idle_second,
        rfdetr_dialog=None,
    )
    idle_host._active_training_window = lambda: (
        LabelingWidget._active_training_window(idle_host)
    )
    assert LabelingWidget._active_training_window(idle_host) is idle_second
    stops.clear()
    LabelingWidget._stop_active_training(idle_host)
    assert stops == ["w4"]

    # Legacy host without _training_windows: attributes are still considered.
    legacy = SimpleNamespace(
        training_dialog=idle_first, rfdetr_dialog=idle_second
    )
    assert LabelingWidget._active_training_window(legacy) is idle_second


class _StateWindow(QObject):
    state_changed = pyqtSignal(dict)

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.focused = []
        self.stopped = []
        self.busy = False
        self.visible = False

    def focus_window(self):
        self.focused.append(self.name)

    def stop_training(self):
        self.stopped.append(True)

    def is_busy(self):
        return self.busy

    def isVisible(self):
        return self.visible


class _TrainingHostWindow(QMainWindow):
    """Minimal QMainWindow exposing the LabelingWidget training methods."""

    attach_training_window = LabelingWidget.attach_training_window
    _active_training_window = LabelingWidget._active_training_window
    _stop_active_training = LabelingWidget._stop_active_training
    _on_training_state = LabelingWidget._on_training_state
    show_training_window = LabelingWidget.show_training_window
    has_active_training = LabelingWidget.has_active_training

    def __init__(self):
        super().__init__()
        self._training_windows = []
        self._last_training_window = None
        self.training_dialog = None
        self.rfdetr_dialog = None

    def _foreground_training_window(self):
        return None


def test_attach_training_window_tracks_both_windows_in_the_status_bar(app):
    host = _TrainingHostWindow()
    first = _StateWindow("w1")
    second = _StateWindow("w2")
    try:
        host.attach_training_window(first)
        host.attach_training_window(second)
        host.attach_training_window(first)  # duplicate is ignored
        assert host._training_windows == [first, second]
        assert host.training_status_widget.isHidden()

        first.state_changed.emit(
            {"state": "running", "epoch": 2, "total": 10}
        )
        app.processEvents()
        assert host._last_training_window is first
        assert host.training_status_label.text() == "Training: 2/10"
        assert host.training_progress.maximum() == 10
        assert host.training_progress.value() == 2
        assert host.training_stop_btn.isEnabled() is True
        assert (
            host.training_status_widget.isHidden() is False
        )

        second.state_changed.emit(
            {"state": "completed", "epoch": 10, "total": 10}
        )
        app.processEvents()
        assert host._last_training_window is second
        assert host.training_status_label.text() == "Training finished"
        assert host.training_stop_btn.isEnabled() is False

        # The status-bar click focuses the window that emitted last.
        host.show_training_window()
        assert second.focused == ["w2"]

        # Stop is forwarded to the active (first busy) window.
        first.busy = True
        first.state_changed.emit(
            {"state": "running", "epoch": 3, "total": 10}
        )
        app.processEvents()
        host._stop_active_training()
        assert second.stopped == []
        assert first.stopped == [True]
        assert host._last_training_window is first
    finally:
        host.close()
        host.deleteLater()


def test_destroyed_handler_removes_only_its_own_window_and_session(tmp_path):
    ultra_base = str(tmp_path / "trainer" / "ultralytics")
    rf_base = str(tmp_path / "trainer" / "rfdetr")
    registry = TrainingSessionRegistry(
        base_roots={"ultralytics": ultra_base, "rfdetr": rf_base}
    )
    ultra_first = registry.allocate("ultralytics")
    ultra_second = registry.allocate("ultralytics")
    rf_first = registry.allocate("rfdetr")
    ultra_window_one = SimpleNamespace(training_session=ultra_first)
    ultra_window_two = SimpleNamespace(training_session=ultra_second)
    rf_window = SimpleNamespace(training_session=rf_first)
    host = SimpleNamespace(
        training_dialog=ultra_window_two,
        rfdetr_dialog=rf_window,
        _training_windows=[
            ultra_window_one,
            ultra_window_two,
            rf_window,
        ],
        _last_training_window=rf_window,
        _training_session_registry=registry,
    )
    workspace = SpecialWorkspaces(host)

    # Destroying an older Ultralytics window removes only that window/session;
    # the newer Ultralytics window stays current and RF-DETR is untouched.
    workspace.on_training_dialog_destroyed(
        ultra_window_one, ultra_first
    )
    assert host.training_dialog is ultra_window_two
    assert host.rfdetr_dialog is rf_window
    assert host._training_windows == [ultra_window_two, rf_window]
    assert registry.active("ultralytics") == [ultra_second]
    assert registry.active("rfdetr") == [rf_first]

    # A repeated callback for the already-removed window must not release the
    # still-active second session.
    workspace.on_training_dialog_destroyed(
        ultra_window_one, ultra_first
    )
    assert host.training_dialog is ultra_window_two
    assert registry.active("ultralytics") == [ultra_second]

    # Legacy no-argument call: falls back to the current (last) window.
    workspace.on_training_dialog_destroyed()
    assert host.training_dialog is None
    assert host._training_windows == [rf_window]
    assert registry.active("ultralytics") == []
    assert registry.active("rfdetr") == [rf_first]
    assert host._last_training_window is rf_window

    # RF-DETR destruction touches neither other framework nor remaining state.
    workspace.on_rfdetr_dialog_destroyed()
    assert host.rfdetr_dialog is None
    assert host._training_windows == []
    assert registry.active() == []
    assert host._last_training_window is None

    # All sessions released: a new window is a primary again.
    reborn = registry.allocate("ultralytics")
    assert reborn.primary is True
    assert reborn.ordinal == 1
    assert reborn.root == ultra_base


def test_destroying_the_current_window_tracks_the_older_same_framework_window(
    tmp_path,
):
    registry = TrainingSessionRegistry(
        base_roots={"ultralytics": str(tmp_path / "ultra")}
    )
    ultra_first = registry.allocate("ultralytics")
    ultra_second = registry.allocate("ultralytics")
    rf_session = registry.allocate("rfdetr")
    older = SimpleNamespace(training_session=ultra_first)
    newer = SimpleNamespace(training_session=ultra_second)
    rf_window = SimpleNamespace(training_session=rf_session)
    host = SimpleNamespace(
        training_dialog=newer,
        rfdetr_dialog=rf_window,
        _training_windows=[older, newer, rf_window],
        _last_training_window=newer,
        _training_session_registry=registry,
    )
    SpecialWorkspaces(host).on_training_dialog_destroyed(
        newer, ultra_second
    )
    # The newest Ultralytics window is gone: the older one becomes current
    # again, and only that window's session is released.
    assert host.training_dialog is older
    assert host.rfdetr_dialog is rf_window
    assert host._training_windows == [older, rf_window]
    assert registry.active("ultralytics") == [ultra_first]
    assert registry.active("rfdetr") == [rf_session]
    assert host._last_training_window is rf_window

    # Then the older window becomes current; its own destruction clears the
    # attribute without touching RF-DETR.
    SpecialWorkspaces(host).on_training_dialog_destroyed()
    assert host.training_dialog is None
    assert host._training_windows == [rf_window]
    assert registry.active("ultralytics") == []
    assert registry.active("rfdetr") == [rf_session]


# ---------------------------------------------------------------------------
# 7. Window-start rollback + RF-DETR multi-window host path
# ---------------------------------------------------------------------------
class _FakeDestroyedSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, window):
        for callback in list(self.callbacks):
            callback(window)


def _fake_host_for_start():
    host = SimpleNamespace(
        training_dialog=None,
        rfdetr_dialog=None,
        _training_windows=[],
        _last_training_window=None,
        error_message=lambda *_args: None,
    )

    def attach(window):
        if not any(
            existing is window for existing in host._training_windows
        ):
            host._training_windows.append(window)

    host.attach_training_window = attach
    host.on_training_dialog_destroyed = (
        lambda dialog=None, session=None: SpecialWorkspaces(
            host
        ).on_training_dialog_destroyed(dialog, session)
    )
    host.on_rfdetr_dialog_destroyed = (
        lambda dialog=None, session=None: SpecialWorkspaces(
            host
        ).on_rfdetr_dialog_destroyed(dialog, session)
    )
    return host


def test_start_training_failure_releases_the_session_and_reports_error(
    monkeypatch,
):
    errors = []
    host = _fake_host_for_start()
    host.error_message = lambda title, message: errors.append(
        (title, message)
    )

    def exploding_dialog(_parent, session=None):
        raise RuntimeError("dialog exploded")

    monkeypatch.setattr(
        "anylabeling.views.labeling.special_workspaces.UltralyticsDialog",
        exploding_dialog,
    )
    LabelingWidget.start_training(host, "ultralytics")
    registry = host._training_session_registry
    assert registry.active("ultralytics") == []
    assert host.training_dialog is None
    assert host._training_windows == []
    assert errors == [
        ("Start Error", "Failed to start training dialog: dialog exploded")
    ]

    class ShowFailsDialog:
        def __init__(self, _parent, session=None):
            self.training_session = session
            self.destroyed = _FakeDestroyedSignal()

        def showNormal(self):
            raise RuntimeError("show failed")

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def close(self):
            pass

        def deleteLater(self):
            pass

    # Failure while attaching the window to the host: the session is released
    # and the partially tracked window is rolled back.
    def failing_attach(_window):
        raise RuntimeError("attach failed")

    good_attach = host.attach_training_window
    host.attach_training_window = failing_attach
    monkeypatch.setattr(
        "anylabeling.views.labeling.special_workspaces.UltralyticsDialog",
        ShowFailsDialog,
    )
    LabelingWidget.start_training(host, "ultralytics")
    assert registry.active("ultralytics") == []
    assert host.training_dialog is None
    assert host._training_windows == []
    assert errors[-1] == (
        "Start Error",
        "Failed to start training dialog: attach failed",
    )
    host.attach_training_window = good_attach

    # Failure after the window was attached: the window and session are both
    # rolled back and the error reaches the host.
    LabelingWidget.start_training(host, "ultralytics")
    assert registry.active("ultralytics") == []
    assert host.training_dialog is None
    assert host._training_windows == []
    assert errors[-1] == (
        "Start Error",
        "Failed to start training dialog: show failed",
    )

    # The RF-DETR branch uses its own message and releases its own session.
    errors.clear()

    def exploding_rfdetr(_parent, session=None):
        raise RuntimeError("rf dialog exploded")

    monkeypatch.setattr(
        "anylabeling.views.labeling.special_workspaces.RFDETRDialog",
        exploding_rfdetr,
    )
    LabelingWidget.start_training(host, "rfdetr")
    assert registry.active("rfdetr") == []
    assert host.rfdetr_dialog is None
    assert host._training_windows == []
    assert errors == [
        ("Start Error", "Failed to start RF-DETR dialog: rf dialog exploded")
    ]


def test_every_rfdetr_start_creates_a_window_with_its_own_session(
    monkeypatch,
):
    host = _fake_host_for_start()
    created = []

    class FakeRFDETRDialog:
        def __init__(self, _parent, session=None):
            self.training_session = session
            self.destroyed = _FakeDestroyedSignal()
            created.append(self)

        def showNormal(self):
            pass

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def close(self):
            pass

        def deleteLater(self):
            pass

    monkeypatch.setattr(
        "anylabeling.views.labeling.special_workspaces.RFDETRDialog",
        FakeRFDETRDialog,
    )
    LabelingWidget.start_training(host, "rfdetr")
    first = host.rfdetr_dialog
    LabelingWidget.start_training(host, "rfdetr")
    second = host.rfdetr_dialog
    assert len(created) == 2
    assert first is not second
    assert host._training_windows == [first, second]
    assert host.training_dialog is None
    assert host._last_training_window is second
    registry = host._training_session_registry
    assert registry.active("ultralytics") == []
    first_session = first.training_session
    second_session = second.training_session
    assert first_session.primary is True
    assert second_session.primary is False
    assert second_session.label == "S2"
    assert second_session.root != first_session.root
    assert second_session.root.startswith(
        os.path.join(first_session.root, "sessions")
    )
    assert registry.active("rfdetr") == [first_session, second_session]

    # Destroying one window releases only that RF-DETR session.
    first.destroyed.emit(first)
    assert host._training_windows == [second]
    assert host.rfdetr_dialog is second
    assert registry.active("rfdetr") == [second_session]
    second.destroyed.emit(second)
    assert host._training_windows == []
    assert host.rfdetr_dialog is None
    assert registry.active("rfdetr") == []


def test_start_training_works_on_a_host_without_a_window_list(monkeypatch):
    """Legacy SimpleNamespace hosts (no _training_windows) still work."""

    host = SimpleNamespace(
        training_dialog=None,
        rfdetr_dialog=None,
        _last_training_window=None,
        error_message=lambda *_args: None,
    )
    host.attach_training_window = lambda _window: None

    class FakeDialog:
        def __init__(self, _parent, session=None):
            self.training_session = session
            self.destroyed = _FakeDestroyedSignal()

        def showNormal(self):
            pass

        def raise_(self):
            pass

        def activateWindow(self):
            pass

    monkeypatch.setattr(
        "anylabeling.views.labeling.special_workspaces.UltralyticsDialog",
        FakeDialog,
    )
    LabelingWidget.start_training(host, "ultralytics")
    first = host.training_dialog
    assert isinstance(first, FakeDialog)
    assert first.training_session.primary is True
    registry = host._training_session_registry
    assert registry.active("ultralytics") == [first.training_session]

    first.destroyed.emit(first)
    assert host.training_dialog is None
    assert registry.active("ultralytics") == []
    assert host._last_training_window is None
