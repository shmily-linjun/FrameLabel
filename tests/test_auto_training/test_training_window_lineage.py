"""TrainingWindow lineage hook tests (T33, fork.121).

The training shell records the actual training input in the machine-scoped
``platform.db`` when ``training_started`` arrives, updates the run on
completed/error/stopped and records the exported model.  These tests drive the
real ``TrainingWindow`` with a fake controller/manager and a real temporary
YAML dataset, and check the safety rules:

* an invalid dataset never writes a lineage row (and does not create the
  platform database);
* a lineage failure never breaks the training state machine, log or export;
* the platform path is the monkeypatchable ``default_database_path``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import (
    DATABASE_FILENAME,
    DatasetDatabase,
)
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.formats.yaml_io import save_yaml_config
from anylabeling.services.training import lineage
from anylabeling.services.training.dataset.view import (
    build_database_training_view,
)
from anylabeling.views.training import training_window as shell_module
from anylabeling.views.training.framework import TrainingFrameworkController
from anylabeling.views.training.training_window import TrainingWindow

UTC_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


# --- fakes -----------------------------------------------------------------
class FakeManager(QObject):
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
        self.exported = []

    def stop_training(self, wait=False):
        self.stopped.append(wait)
        return True

    def start_training(self, args, python_executable=None, external=False):
        self.started.append((args, python_executable, external))
        self.is_training = True
        self.training_started.emit(dict(args))
        return True, ""

    def start_export(self, class_name, weights, output_dir, **kwargs):
        self.exported.append((class_name, weights, output_dir))
        return True, ""


class FakeController(TrainingFrameworkController):
    key = "ultralytics"
    window_title = "Fake Training"
    export_label = "Export"
    supports_preview = False

    def __init__(self, args=None):
        self.args = dict(
            args or {"dataset_dir": "x", "output_dir": "y"}
        )
        self.manager = FakeManager()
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
        return {"epochs": 3}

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
        return manager.start_export(
            args.get("class_name", ""),
            args.get("weights", ""),
            args.get("output_dir", ""),
        )

    def register_export(self, export_data, args):
        self.registered = (export_data, args)
        return self.config_path


class FakeWidget:
    def __init__(self):
        self.loaded = []
        self.visible = True

    def load_custom_model_config(self, path):
        self.loaded.append(path)
        return True

    def isVisible(self):
        return self.visible


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


# --- helpers ---------------------------------------------------------------
def _image_bytes(split: str, name: str) -> bytes:
    return f"image:{split}/{name}".encode("utf-8")


def _make_dataset(root: Path) -> Path:
    """Three-image YOLO dataset: train/a, train/b, val/c."""

    root = Path(root)
    images = {
        "train": [
            ("a.jpg", "0 0.5 0.5 0.2 0.2\n"),
            ("b.jpg", "1 0.4 0.4 0.1 0.1\n"),
        ],
        "val": [("c.jpg", "0 0.3 0.3 0.1 0.1\n")],
    }
    for split, entries in images.items():
        (root / "images" / split).mkdir(parents=True, exist_ok=True)
        (root / "labels" / split).mkdir(parents=True, exist_ok=True)
        for name, label in entries:
            (root / "images" / split / name).write_bytes(
                _image_bytes(split, name)
            )
            (root / "labels" / split / (name.rsplit(".", 1)[0] + ".txt")).write_text(
                label, encoding="utf-8"
            )
    data = {
        "path": str(root).replace("\\", "/"),
        "nc": 2,
        "names": ["cat", "dog"],
        "train": "images/train",
        "val": "images/val",
    }
    data_yaml = root / "data.yaml"
    assert save_yaml_config(data, str(data_yaml))
    return data_yaml


def _yaml_args(data_yaml, **extra):
    args = {
        "data": str(data_yaml),
        "model": "yolo11n.pt",
        "project": str(Path(data_yaml).parent.parent / "project"),
        "name": "exp1",
        "device": ["0"],
        "epochs": 4,
    }
    args.update(extra)
    return args


def _shape(label: str, shape_id: str) -> dict:
    return {
        "label": label,
        "score": None,
        "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _build_database_dataset(root: Path) -> dict:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(
        str(root / DATABASE_FILENAME), name="db-demo"
    )
    repository = DatasetRepository(database)
    ids = {}
    for rel, split, payload in (
        ("images/train/a.png", "train", b"db-a"),
        ("images/val/b.png", "val", b"db-b"),
    ):
        image_path = root / rel
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(payload)
        image_id = repository.add_image(
            rel, width=20, height=15, split=split
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[_shape("bolt", "shape-" + rel.replace("/", "-"))],
                tags=[],
            ),
        )
        ids[rel] = image_id
    return {
        "database": database,
        "repository": repository,
        "ids": ids,
        "db_path": root / DATABASE_FILENAME,
        "uuid": repository.dataset()["uuid"],
        "root": root,
    }


def _prepare_env(monkeypatch, platform: Path, operator: str = "测试员"):
    """Point lineage and the operator at the disposable test state."""

    monkeypatch.setattr(
        "anylabeling.services.identity.session.default_database_path",
        lambda: str(platform),
    )
    monkeypatch.setattr(
        "anylabeling.services.identity.get_operator_service",
        lambda: SimpleNamespace(current_operator_name=operator),
    )
    # The data panel's dataset-center lookup reads/writes the real user's
    # platform registry; keep these window tests off the machine DB.
    monkeypatch.setattr(
        shell_module.DatasetPanel,
        "dataset_center_entries",
        lambda self: [],
    )
    return platform


def _window(tmp_path: Path, controller: FakeController):
    host = QWidget()
    host.auto_labeling_widget = FakeWidget()
    window = TrainingWindow(
        controller, str(tmp_path / "training-settings.json"), host
    )
    return host, window


def _close(host, window):
    try:
        window.close()
    finally:
        host.close()


def _platform_rows(platform: Path):
    return {
        "runs": lineage.list_runs(platform_db_path=str(platform)),
        "images": [
            row
            for run in lineage.list_runs(platform_db_path=str(platform))
            for row in lineage.images_for_run(
                run["run_uuid"], platform_db_path=str(platform)
            )
        ],
    }


# --- start / complete / export --------------------------------------------
def test_start_records_run_and_completed_and_export_update_it(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    states = []
    window.state_changed.connect(states.append)
    try:
        # The operator selected this data.yaml in the data panel.
        window.config_widgets["data"].setText(str(data_yaml))
        window.on_start_clicked()

        assert warnings == []
        assert controller.manager.started
        assert platform.is_file()
        runs = lineage.list_runs(platform_db_path=str(platform))
        assert len(runs) == 1
        run = runs[0]
        assert run["status"] == "running"
        assert run["run_uuid"] == window._lineage_run_uuid
        assert window._lineage_run["run_uuid"] == run["run_uuid"]
        assert run["framework"] == "ultralytics"
        assert run["model_name"] == "yolo11n.pt"
        assert run["operator_name"] == "测试员"
        assert run["image_count"] == 3
        assert run["train_count"] == 2
        assert run["val_count"] == 1
        assert run["dataset_mode"] == "yaml"
        assert run["dataset_uuid"] == ""
        assert run["dataset_path"] == os.path.abspath(data_yaml)
        assert run["dataset_root"] == os.path.abspath(data_yaml.parent)
        assert run["data_yaml"] == os.path.abspath(data_yaml)
        assert UTC_ISO_RE.match(run["started_at"])
        assert run["finished_at"] == ""

        images = lineage.images_for_run(
            run["run_uuid"], platform_db_path=str(platform)
        )
        assert [row["rel_path"] for row in images] == [
            "images/train/a.jpg",
            "images/train/b.jpg",
            "images/val/c.jpg",
        ]
        assert [row["split"] for row in images] == ["train", "train", "val"]
        assert all(row["content_sha256"] for row in images)
        assert all(row["label_sha256"] for row in images)

        log_text = window.metrics_panel.log_text()
        assert (
            f"Training lineage: run {run['run_uuid'][:8]} (3 images)"
            in log_text
        )
        assert states[0]["state"] == "running"
        assert not window.start_btn.isEnabled()
        assert window.stop_btn.isEnabled()
        assert not window.export_btn.isEnabled()

        # Completion: status/finished_at/best_weights are updated, membership
        # and snapshot fields stay untouched.
        best_weights = str(
            tmp_path / "project" / "exp1" / "weights" / "best.pt"
        )
        controller.manager.training_completed.emit(
            {"best_weights": best_weights}
        )
        completed = lineage.get_run(
            run["run_uuid"], platform_db_path=str(platform)
        )
        assert completed["status"] == "completed"
        assert UTC_ISO_RE.match(completed["finished_at"])
        assert completed["best_weights"] == best_weights
        assert completed["snapshot_hash"] == run["snapshot_hash"]
        assert completed["image_count"] == 3
        assert lineage.images_for_run(
            run["run_uuid"], platform_db_path=str(platform)
        ) == images
        assert "Training finished:" in window.metrics_panel.log_text()
        assert states[-1]["state"] == "completed"
        assert window.export_btn.isEnabled()

        # Export: the exported model and registration config are attached to
        # the run; the model is still loaded into the auto-labeling panel.
        exported_model = tmp_path / "exports" / "model.onnx"
        exported_config = tmp_path / "exports" / "model.yaml"
        controller.config_path = str(exported_config)
        window._on_exported({"model_path": str(exported_model)})
        assert host.auto_labeling_widget.loaded == [str(exported_config)]
        assert controller.registered is not None
        assert "Applied model configuration:" in window.metrics_panel.log_text()
        exported = lineage.get_run(
            run["run_uuid"], platform_db_path=str(platform)
        )
        assert exported["exported_model_path"] == os.path.abspath(
            exported_model
        )
        assert exported["model_config_path"] == os.path.abspath(
            exported_config
        )
        assert exported["status"] == "completed"
        assert exported["snapshot_hash"] == run["snapshot_hash"]

        # The recorded lineage answers the user questions.
        image_a = tmp_path / "dataset" / "images" / "train" / "a.jpg"
        hit = lineage.runs_for_image(
            image_path=str(image_a), platform_db_path=str(platform)
        )
        assert [row["run_uuid"] for row in hit] == [run["run_uuid"]]
        assert hit[0]["matched_by"] == "sha+path"
        assert hit[0]["content_matches"] is True
        assert [row["rel_path"] for row in hit[0]["membership"]] == [
            "images/train/a.jpg"
        ]
        assert [
            row["run_uuid"]
            for row in lineage.runs_for_model(
                model_path=str(exported_model),
                platform_db_path=str(platform),
            )
        ] == [run["run_uuid"]]
        assert [
            row["run_uuid"]
            for row in lineage.runs_for_dataset(
                dataset_path=str(data_yaml),
                platform_db_path=str(platform),
            )
        ] == [run["run_uuid"]]

        # Re-exporting updates to the latest model/config.
        second_model = tmp_path / "exports" / "v2" / "model.onnx"
        second_config = tmp_path / "exports" / "v2" / "model.yaml"
        controller.config_path = str(second_config)
        window._on_exported({"model_path": str(second_model)})
        updated = lineage.get_run(
            run["run_uuid"], platform_db_path=str(platform)
        )
        assert updated["exported_model_path"] == os.path.abspath(second_model)
        assert updated["model_config_path"] == os.path.abspath(second_config)
        assert (
            lineage.runs_for_model(
                model_path=str(exported_model),
                platform_db_path=str(platform),
            )
            == []
        )
        assert [
            row["run_uuid"]
            for row in lineage.runs_for_model(
                model_path=str(second_model),
                platform_db_path=str(platform),
            )
        ] == [run["run_uuid"]]
    finally:
        _close(host, window)


def test_error_and_stopped_runs_update_the_recorded_status(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")

    # Failed training.
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    states = []
    window.state_changed.connect(states.append)
    try:
        window.on_start_clicked()
        run_uuid = window._lineage_run_uuid
        assert run_uuid
        controller.manager.training_error.emit("CUDA out of memory")
        failed = lineage.get_run(run_uuid, platform_db_path=str(platform))
        assert failed["status"] == "failed"
        assert failed["error"] == "CUDA out of memory"
        assert UTC_ISO_RE.match(failed["finished_at"])
        assert failed["best_weights"] == ""
        assert states[-1]["state"] == "error"
        assert window.metrics_panel.status_label.text() == window._tr(
            "Error"
        )
        assert lineage.get_run(run_uuid, platform_db_path=str(platform))[
            "image_count"
        ] == 3
    finally:
        _close(host, window)

    # Stopped training (streaming stop, no error message).
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    try:
        window.on_start_clicked()
        run_uuid = window._lineage_run_uuid
        controller.manager.training_stopped.emit()
        stopped = lineage.get_run(run_uuid, platform_db_path=str(platform))
        assert stopped["status"] == "stopped"
        assert stopped["error"] == ""
        assert stopped["best_weights"] == ""
        assert UTC_ISO_RE.match(stopped["finished_at"])
        assert window.metrics_panel.status_label.text()
        assert window._lineage_run_uuid == run_uuid
    finally:
        _close(host, window)

    # Both runs are kept (append-only audit), newest first.
    runs = lineage.list_runs(platform_db_path=str(platform))
    assert [row["status"] for row in runs] == ["stopped", "failed"]
    assert all(row["image_count"] == 3 for row in runs)


def test_started_and_completed_without_a_run_do_not_record_anything(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    try:
        assert window._lineage_run_uuid == ""
        # e.g. the controller re-used an existing model and emits completed
        # without a training_started event: nothing to finish.
        controller.manager.training_completed.emit(
            {"best_weights": str(tmp_path / "weights" / "best.pt")}
        )
        assert window.best_weights
        assert window._lineage_run_uuid == ""
        assert lineage.list_runs(platform_db_path=str(platform)) == []

        # Export before any recorded run: the model is still loaded, no row.
        controller.config_path = str(tmp_path / "out" / "model.yaml")
        window._on_exported(
            {"model_path": str(tmp_path / "out" / "model.onnx")}
        )
        assert host.auto_labeling_widget.loaded == [
            str(tmp_path / "out" / "model.yaml")
        ]
        assert lineage.list_runs(platform_db_path=str(platform)) == []
    finally:
        _close(host, window)


# --- invalid dataset / legacy fake args ------------------------------------
def test_invalid_dataset_records_nothing_and_keeps_training_running(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    assert not platform.exists()
    controller = FakeController(
        {
            "dataset_dir": str(tmp_path / "missing-dataset"),
            "output_dir": str(tmp_path / "out"),
        }
    )
    host, window = _window(tmp_path, controller)
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    states = []
    window.state_changed.connect(states.append)
    try:
        window.on_start_clicked()

        # Training itself started and the UI is in the running state.
        assert warnings == []
        assert len(controller.manager.started) == 1
        assert states[0]["state"] == "running"
        assert not window.start_btn.isEnabled()
        assert window.stop_btn.isEnabled()
        assert window.metrics_panel.status_label.text() == window._tr(
            "Training"
        )

        # No lineage row, no platform database, no remembered run uuid.
        assert window._lineage_run_uuid == ""
        assert window._lineage_run is None
        assert not platform.exists()
        log_text = window.metrics_panel.log_text()
        assert "Training lineage was not recorded:" in log_text
        assert "Training lineage: run" not in log_text

        # Later signals from the still-running training do not touch lineage.
        controller.manager.training_stopped.emit()
        assert lineage.list_runs(platform_db_path=str(platform)) == []
        assert window._lineage_run_uuid == ""
        assert states[-1]["state"] == "stopped"
    finally:
        _close(host, window)


def test_default_fake_args_do_not_write_the_platform_db(
    app, tmp_path, monkeypatch
):
    """The pre-T33 fake controller args (dataset_dir="x") stay side-effect free."""

    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    assert not platform.exists()
    controller = FakeController()  # {"dataset_dir": "x", "output_dir": "y"}
    host, window = _window(tmp_path, controller)
    try:
        window.on_start_clicked()
        assert controller.manager.started
        assert window._lineage_run_uuid == ""
        assert not platform.exists()
        assert "Training lineage was not recorded:" in (
            window.metrics_panel.log_text()
        )
    finally:
        _close(host, window)


# --- lineage failures must not affect training -----------------------------
def test_lineage_start_failure_does_not_break_training(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    states = []
    window.state_changed.connect(states.append)

    def boom(*args, **kwargs):
        raise RuntimeError("lineage subsystem exploded")

    monkeypatch.setattr(lineage, "start_training_run", boom)
    try:
        window.on_start_clicked()
        assert controller.manager.started
        assert states[0]["state"] == "running"
        assert not window.start_btn.isEnabled()
        assert window.stop_btn.isEnabled()
        assert window.metrics_panel.status_label.text() == window._tr(
            "Training"
        )
        assert window._lineage_run_uuid == ""
        log_text = window.metrics_panel.log_text()
        assert "Training lineage was not recorded:" in log_text
        assert "lineage subsystem exploded" in log_text
        assert not platform.exists()
    finally:
        _close(host, window)


def test_lineage_finish_and_export_failures_do_not_break_the_ui(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    states = []
    window.state_changed.connect(states.append)
    try:
        window.on_start_clicked()
        run_uuid = window._lineage_run_uuid
        assert run_uuid

        def boom_finish(*args, **kwargs):
            raise RuntimeError("finish exploded")

        monkeypatch.setattr(lineage, "finish_training_run", boom_finish)
        best_weights = str(tmp_path / "project" / "exp1" / "weights" / "best.pt")
        controller.manager.training_completed.emit(
            {"best_weights": best_weights}
        )
        # The training UI completed exactly as without lineage.
        assert window.best_weights == best_weights
        assert states[-1]["state"] == "completed"
        assert window.export_btn.isEnabled()
        assert "Training finished:" in window.metrics_panel.log_text()
        # The DB row is still "running" because the update failed (kept, not
        # lost); the failure was swallowed.
        run = lineage.get_run(run_uuid, platform_db_path=str(platform))
        assert run["status"] == "running"
        assert run["best_weights"] == ""

        def boom_export(*args, **kwargs):
            raise RuntimeError("export exploded")

        monkeypatch.setattr(lineage, "record_exported_model", boom_export)
        controller.config_path = str(tmp_path / "out" / "model.yaml")
        window._on_exported(
            {"model_path": str(tmp_path / "out" / "model.onnx")}
        )
        # Export registered and loaded the model despite the lineage failure.
        assert controller.registered is not None
        assert host.auto_labeling_widget.loaded == [
            str(tmp_path / "out" / "model.yaml")
        ]
        assert "Applied model configuration:" in window.metrics_panel.log_text()
        run = lineage.get_run(run_uuid, platform_db_path=str(platform))
        assert run["exported_model_path"] == ""
        assert run["model_config_path"] == ""
    finally:
        _close(host, window)


def test_source_assembly_failure_falls_back_to_the_training_arguments(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)

    def broken_source():
        raise RuntimeError("data panel is in a bad state")

    monkeypatch.setattr(window, "_lineage_source", broken_source)
    try:
        window.on_start_clicked()
        runs = lineage.list_runs(platform_db_path=str(platform))
        assert len(runs) == 1
        run = runs[0]
        assert run["dataset_mode"] == "yaml"
        assert run["dataset_path"] == os.path.abspath(data_yaml)
        assert run["dataset_root"] == os.path.abspath(data_yaml.parent)
        assert run["image_count"] == 3
        assert window._lineage_run_uuid == run["run_uuid"]
        assert "Training lineage: run" in window.metrics_panel.log_text()
    finally:
        _close(host, window)


# --- database source -------------------------------------------------------
def test_database_source_is_recorded_from_the_data_panel(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    db_root = tmp_path / "db-dataset"
    built = _build_database_dataset(db_root)
    try:
        view = build_database_training_view(
            built["repository"], str(tmp_path / "work"), task_type="Detect"
        )
    finally:
        built["database"].close()
    import json

    manifest = json.loads(
        Path(view.manifest_path).read_text(encoding="utf-8")
    )
    controller = FakeController(
        {
            "data": view.data_yaml,
            "model": "yolo11n.pt",
            "epochs": 2,
        }
    )
    host, window = _window(tmp_path, controller)
    repository_stub = SimpleNamespace(
        db=SimpleNamespace(path=str(built["db_path"])),
        dataset=lambda: {"uuid": built["uuid"]},
    )
    monkeypatch.setattr(
        window.data_panel, "current_data_source", lambda: "database"
    )
    monkeypatch.setattr(
        window.data_panel,
        "snapshot",
        lambda: SimpleNamespace(root=str(db_root)),
    )
    monkeypatch.setattr(
        window.data_panel, "source_repository", repository_stub, raising=False
    )
    window.config_widgets["data"].setText(str(built["db_path"]))
    try:
        window.on_start_clicked()
        runs = lineage.list_runs(platform_db_path=str(platform))
        assert len(runs) == 1
        run = runs[0]
        assert run["dataset_mode"] == "database"
        assert run["dataset_uuid"] == built["uuid"]
        assert run["dataset_path"] == os.path.abspath(built["db_path"])
        assert run["dataset_root"] == os.path.abspath(db_root)
        assert run["data_yaml"] == os.path.abspath(view.data_yaml)
        assert run["source_fingerprint"] == manifest["fingerprint"]
        assert run["image_count"] == 2
        assert run["train_count"] == 1
        assert run["val_count"] == 1
        assert run["classes"] == ["bolt"]

        images = lineage.images_for_run(
            run["run_uuid"], platform_db_path=str(platform)
        )
        by_name = {Path(row["image_path"]).name: row for row in images}
        assert set(by_name) == {"a.png", "b.png"}
        a_row = by_name["a.png"]
        assert a_row["source_image_id"] == built["ids"]["images/train/a.png"]
        assert a_row["source_rel_path"] == "images/train/a.png"
        assert a_row["rel_path"] == "images/train/a.png"
        assert a_row["source_path"] == os.path.abspath(
            db_root / "images/train/a.png"
        )
        assert a_row["source_dataset_uuid"] == built["uuid"]
        assert a_row["image_path"] == os.path.abspath(
            Path(view.view_dir) / "images" / "train" / "a.png"
        )
        b_row = by_name["b.png"]
        assert b_row["source_image_id"] == built["ids"]["images/val/b.png"]
        assert b_row["split"] == "val"

        # Image-level query by the source image (the DB's file) finds the run.
        hit = lineage.runs_for_image(
            image_path=str(db_root / "images/train/a.png"),
            platform_db_path=str(platform),
        )
        assert [row["run_uuid"] for row in hit] == [run["run_uuid"]]
        assert hit[0]["matched_by"] == "sha+path"
        assert hit[0]["content_matches"] is True
        assert hit[0]["membership"][0]["source_rel_path"] == (
            "images/train/a.png"
        )
        assert [
            row["run_uuid"]
            for row in lineage.runs_for_dataset(
                dataset_uuid=built["uuid"],
                platform_db_path=str(platform),
            )
        ] == [run["run_uuid"]]
    finally:
        _close(host, window)


# --- window close boundary -------------------------------------------------
def test_closing_the_window_while_training_leaves_the_run_running(
    app, tmp_path, monkeypatch
):
    platform = _prepare_env(monkeypatch, tmp_path / "platform" / "platform.db")
    data_yaml = _make_dataset(tmp_path / "dataset")
    controller = FakeController(_yaml_args(data_yaml))
    host, window = _window(tmp_path, controller)
    try:
        window.on_start_clicked()
        run_uuid = window._lineage_run_uuid
        assert run_uuid
        window.show()
        window.close()
        # T22: closing hides the window and training keeps running.  The run
        # record stays "running" until a terminal event arrives.
        assert not window.isVisible()
        assert controller.manager.stopped == []
        assert window._lineage_run_uuid == run_uuid
        run = lineage.get_run(run_uuid, platform_db_path=str(platform))
        assert run["status"] == "running"
        assert run["finished_at"] == ""

        # The background worker still reaches the hidden window; completion
        # closes the run that was recorded at start.
        controller.manager.training_completed.emit(
            {"best_weights": str(tmp_path / "weights" / "best.pt")}
        )
        run = lineage.get_run(run_uuid, platform_db_path=str(platform))
        assert run["status"] == "completed"
        assert UTC_ISO_RE.match(run["finished_at"])
    finally:
        _close(host, window)
