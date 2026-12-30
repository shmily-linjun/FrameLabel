"""Tests for T35 Qt-free model evaluation preparation and panel wiring."""

from __future__ import annotations

import ast
import copy
import os
import os.path as osp
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtCore, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.evaluation.preparation import (
    NoMatchingEvaluationImagesError,
    PreparedModelRun,
    prepare_model_run,
)
from anylabeling.services.evaluation.snapshot import snapshot_hash
from anylabeling.services.evaluation.store import EvaluationStore
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow

REPO_ROOT = osp.abspath(osp.join(osp.dirname(__file__), "..", ".."))


def _box(label="bolt"):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [[1, 1], [9, 1], [9, 9], [1, 9]],
        "description": "",
        "group_id": None,
        "flags": {},
        "difficult": False,
        "score": 1.0,
    }


def _make_repo(tmp_path, count=2):
    root = tmp_path / "dataset"
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name="demo")
    repository = DatasetRepository(database)
    ids = []
    for index in range(count):
        name = f"img{index}.png"
        image_id = repository.add_image(name, width=32, height=32)
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[_box(f"cls{index}")],
                flags={"checked_flag": index == 0},
            ),
            editor="tester",
            modified_at="2026-12-29T00:00:00Z",
        )
        ids.append(image_id)
    return database, repository, root, ids


def _path_mapping(root, ids, count):
    mapping = {}
    for i in range(count):
        key = osp.normcase(osp.abspath(str(root / f"img{i}.png")))
        mapping[key] = ids[i]
    return mapping


def test_preparation_module_is_qt_free_and_loads_no_qt_or_views():
    path = osp.join(
        REPO_ROOT, "anylabeling", "services", "evaluation", "preparation.py"
    )
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            assert not name.startswith(("PyQt6", "PySide6"))
            assert not name.startswith("anylabeling.views")

    code = (
        "import sys\n"
        "import anylabeling.services.evaluation.preparation\n"
        "bad = [m for m in sys.modules "
        "if m.startswith(('PyQt6', 'PySide6', 'anylabeling.views'))]\n"
        "raise SystemExit(1 if bad else 0)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr


def test_prepare_model_run_builds_tasks_snapshot_and_persists_run(tmp_path):
    database, repository, root, ids = _make_repo(tmp_path, count=2)
    try:
        store = EvaluationStore(database)
        path_map = _path_mapping(root, ids, 2)
        paths = [str(root / f"img{i}.png") for i in range(2)]
        config = {
            "display_name": "Model A",
            "type": "yolo11",
            "model_path": "model_a.onnx",
            "classes": ["cls0", "cls1"],
            "iou_threshold": 0.45,
            "nms_threshold": 0.6,
        }
        prepared = prepare_model_run(
            repository,
            store,
            paths=paths,
            path_to_id=path_map,
            model_key="model-a",
            config=config,
            conf=0.3,
            app_version="test-version",
        )
        assert isinstance(prepared, PreparedModelRun)
        assert prepared.image_count == 2
        assert [t["image_id"] for t in prepared.tasks] == ids
        for index, task in enumerate(prepared.tasks):
            assert task["path"] == paths[index]
            assert task["ground_truth"][0]["label"] == f"cls{index}"
            assert task["ground_truth_flags"] == {"checked_flag": index == 0}

        assert prepared.params == {"conf": 0.3, "iou": 0.45}
        expected_rows = [
            {"id": image_id, "updated_at": "", "object_count": 1}
            for image_id in ids
        ]
        expected_annotations = {
            image_id: {
                "shapes": repository.load_annotation(image_id).shapes,
                "flags": repository.load_annotation(image_id).flags,
            }
            for image_id in ids
        }
        assert prepared.snapshot_hash == snapshot_hash(
            expected_rows, expected_annotations
        )

        stored = store.get_run(prepared.run["id"])
        assert stored["status"] == "running"
        assert stored["model_key"] == "model-a"
        assert stored["model_name"] == "Model A"
        assert stored["model_type"] == "yolo11"
        assert stored["model_path"] == "model_a.onnx"
        assert stored["classes"] == ["cls0", "cls1"]
        assert stored["params"] == prepared.params
        assert stored["match_params"] == {"match_iou": 0.5, "tn_scope": "image"}
        assert stored["snapshot_hash"] == prepared.snapshot_hash
        assert stored["image_count"] == 2
        assert stored["app_version"] == "test-version"
        # Annotation tables untouched and no predictions stored yet.
        assert [r["object_count"] for r in repository.image_summaries()] == [
            1,
            1,
        ]
        assert store.counts_for_run(prepared.run["id"]) == {}
    finally:
        database.close()


@pytest.mark.parametrize(
    ("overrides", "expected_iou"),
    [
        ({"iou_threshold": 0.5, "nms_threshold": 0.6, "iou": 0.7}, 0.5),
        ({"nms_threshold": 0.6, "iou": 0.7}, 0.6),
        ({"iou": 0.7}, 0.7),
        ({}, None),
    ],
)
def test_prepare_model_run_iou_priority_and_unmapped_paths(
    tmp_path, overrides, expected_iou
):
    database, repository, root, ids = _make_repo(tmp_path, count=1)
    try:
        store = EvaluationStore(database)
        prepared = prepare_model_run(
            repository,
            store,
            paths=[str(root / "img0.png"), str(root / "not_in_db.png")],
            path_to_id=_path_mapping(root, ids, 1),
            model_key="m",
            config={"type": "yolo11", **overrides},
            conf=0.25,
        )
        assert prepared.image_count == 1
        assert prepared.params["iou"] == expected_iou
        assert prepared.run["image_count"] == 1
    finally:
        database.close()


def test_prepare_model_run_skips_failed_loads_and_records_errors(
    tmp_path, monkeypatch
):
    database, repository, root, ids = _make_repo(tmp_path, count=2)
    try:
        store = EvaluationStore(database)
        original = repository.load_annotation

        def flaky(image_id):
            if image_id == ids[0]:
                raise RuntimeError("corrupt row")
            return original(image_id)

        monkeypatch.setattr(repository, "load_annotation", flaky)
        prepared = prepare_model_run(
            repository,
            store,
            paths=[str(root / "img0.png"), str(root / "img1.png")],
            path_to_id=_path_mapping(root, ids, 2),
            model_key="m",
            config={},
            conf=0.2,
        )
        assert prepared.image_count == 1
        assert prepared.tasks[0]["image_id"] == ids[1]
        assert prepared.load_errors == ("corrupt row",)
        assert store.get_run(prepared.run["id"])["image_count"] == 1
    finally:
        database.close()


@pytest.mark.parametrize("mode", ["unmapped", "load_fail"])
def test_prepare_model_run_no_matching_images_creates_no_run(
    tmp_path, monkeypatch, mode
):
    database, repository, root, ids = _make_repo(tmp_path, count=1)
    try:
        store = EvaluationStore(database)
        if mode == "load_fail":
            path_map = _path_mapping(root, ids, 1)

            def fail(image_id):
                raise RuntimeError(f"cannot load {image_id}")

            monkeypatch.setattr(repository, "load_annotation", fail)
        else:
            path_map = {}

        with pytest.raises(NoMatchingEvaluationImagesError) as excinfo:
            prepare_model_run(
                repository,
                store,
                paths=[str(root / "img0.png")],
                path_to_id=path_map,
                model_key="m",
                config={},
                conf=0.2,
            )
        if mode == "load_fail":
            assert excinfo.value.load_errors == (f"cannot load {ids[0]}",)
        assert store.list_runs() == []
    finally:
        database.close()


def test_prepare_model_run_create_run_error_propagates_unchanged(
    tmp_path, monkeypatch
):
    database, repository, root, ids = _make_repo(tmp_path, count=1)
    try:
        store = EvaluationStore(database)

        def fail_create(**kwargs):
            raise RuntimeError("db write exploded")

        monkeypatch.setattr(store, "create_run", fail_create)
        with pytest.raises(RuntimeError, match="db write exploded"):
            prepare_model_run(
                repository,
                store,
                paths=[str(root / "img0.png")],
                path_to_id=_path_mapping(root, ids, 1),
                model_key="m",
                config={},
                conf=0.2,
            )
        assert store.list_runs() == []
    finally:
        database.close()


# -- Panel integration tests (offscreen Qt, one shared MainWindow) ---------
# On this machine's small page file, creating a new full MainWindow per test
# on top of the other evaluation UI tests can hit a native Qt abort in
# MainWindow.__init__. One module-scoped offscreen window keeps the real
# panel->controller wiring while avoiding repeated heavy Qt window teardown.


@pytest.fixture(scope="module")
def shared_window(tmp_path_factory):
    # Avoid stale QSvgRenderer entries cached across earlier UI tests' GC
    # (pre-existing cross-test LRU cache pollution noted in report section 16).
    from anylabeling.views.labeling.pointcloud import icons as pc_icons

    pc_icons._svg_renderer.cache_clear()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    work_dir = tmp_path_factory.mktemp("prep_ui_work")
    old_work_dir = app_config._work_directory
    old_config_file = app_config.current_config_file
    settings_class = QtCore.QSettings

    app_config._work_directory = str(work_dir)
    config_file = work_dir / "config.yaml"
    config_file.write_text("{}", encoding="utf-8")
    app_config.current_config_file = str(config_file)
    orig_qsettings = QtCore.QSettings
    QtCore.QSettings = lambda *args: settings_class(
        str(work_dir / "settings.ini"), settings_class.Format.IniFormat
    )
    main_window = None
    try:
        main_window = MainWindow(
            app, config=copy.deepcopy(load_template_config())
        )
        main_window.resize(1400, 900)
        main_window.show()
        app.processEvents()
        yield main_window
    finally:
        QtCore.QSettings = orig_qsettings
        if main_window is not None:
            view = main_window.labeling_widget.view
            view.dataset_read_only = False
            view.dirty = False
            manager = view.auto_labeling_widget.model_manager
            manager.model_configs[:] = [
                cfg for cfg in manager.model_configs
                if cfg.get("name") != "fake_prep_model"
            ]
            if getattr(view, "evaluation_panel", None) is not None:
                view.evaluation_panel.shutdown()
            main_window.close()
            app.removeEventFilter(view)
            main_window.deleteLater()
            app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        app_config._work_directory = old_work_dir
        app_config.current_config_file = old_config_file


def _open_panel_dataset(window, tmp_path):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    view.dataset_read_only = False
    view.dirty = False
    panel = view.evaluation_panel
    manager = view.auto_labeling_widget.model_manager
    model_cfg = {
        "name": "fake_prep_model",
        "type": "yolo11",
        "provider": "Others",
        "is_custom_model": True,
        "display_name": "Fake Prep",
        "model_path": "fake_prep.onnx",
        "classes": ["cls0", "cls1"],
        "config_file": "fake_prep.yaml",
        "iou_threshold": 0.55,
    }
    # Remove any leftover model entry from a previous test before appending.
    manager.model_configs[:] = [
        cfg for cfg in manager.model_configs
        if cfg.get("name") != "fake_prep_model"
    ]

    root = tmp_path / "panel_dataset"
    root.mkdir(exist_ok=True)
    for index in range(2):
        Image.new("RGB", (32, 32), (100 + index, 120, 140)).save(
            root / f"img{index}.png"
        )
    database = DatasetDatabase.create(root / "xanylabeling.db", name="demo")
    try:
        repository = DatasetRepository(database)
        for index in range(2):
            image_id = repository.add_image(
                f"img{index}.png", width=32, height=32
            )
            repository.save_annotation(
                image_id,
                ImageAnnotation(shapes=[_box(f"cls{index}")], flags={}),
                editor="tester",
                modified_at="2026-12-29T00:00:00Z",
            )
    finally:
        database.close()

    manager.model_configs.append(model_cfg)
    view.import_image_folder(str(root))
    app.processEvents()
    panel._add_model_to_dataset_list(model_cfg)
    panel._refresh_models()
    panel.model_combo.setCurrentIndex(
        panel.model_combo.findData("fake_prep_model")
    )
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("listed"))
    assert panel.model_combo.currentData() == "fake_prep_model"
    assert panel.store is not None
    return view, panel


def test_panel_run_evaluation_uses_prepared_plan_and_starts_controller(
    shared_window, tmp_path, monkeypatch
):
    _view, panel = _open_panel_dataset(shared_window, tmp_path)
    calls = []

    def fake_start(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(panel._controller, "start", fake_start)
    panel.run_evaluation()

    assert len(calls) == 1
    call = calls[0]
    assert call["store"] is panel.store
    assert len(call["tasks"]) == 2
    assert call["params"]["iou"] == 0.55
    assert call["params"]["conf"] == float(panel.conf_spin.value())
    assert panel.progress.maximum() == 2
    assert panel.status_label.text() == panel.tr("Evaluating…")

    run = panel.store.get_run(call["run_id"])
    assert run is not None and run["status"] == "running"
    assert run["model_key"] == "fake_prep_model"
    assert run["image_count"] == 2
    assert run["snapshot_hash"] != ""
    assert panel._worker is None


def test_panel_run_evaluation_no_matching_images_skips_run(
    shared_window, tmp_path, monkeypatch
):
    view, panel = _open_panel_dataset(shared_window, tmp_path)
    calls = []
    monkeypatch.setattr(
        view.dataset_repository,
        "load_annotation",
        lambda image_id: (_ for _ in ()).throw(RuntimeError("bad gt")),
    )
    monkeypatch.setattr(
        panel._controller,
        "start",
        lambda **kwargs: calls.append(kwargs) or True,
    )

    panel.run_evaluation()
    assert panel.status_label.text() == panel.tr(
        "No matching dataset images were found."
    )
    assert calls == []
    assert panel.store.list_runs() == []


def test_panel_run_evaluation_create_run_error_reported(
    shared_window, tmp_path, monkeypatch
):
    _view, panel = _open_panel_dataset(shared_window, tmp_path)
    calls = []

    def fail_create(**kwargs):
        raise RuntimeError("disk full test")

    monkeypatch.setattr(panel.store, "create_run", fail_create)
    monkeypatch.setattr(
        panel._controller,
        "start",
        lambda **kwargs: calls.append(kwargs) or True,
    )

    panel.run_evaluation()
    assert "disk full test" in panel.status_label.text()
    assert calls == []
    assert panel.store.list_runs() == []


def test_panel_run_evaluation_read_only_guard_still_blocks(
    shared_window, tmp_path, monkeypatch
):
    view, panel = _open_panel_dataset(shared_window, tmp_path)
    calls = []
    monkeypatch.setattr(view, "dataset_read_only", True, raising=False)
    monkeypatch.setattr(
        panel._controller,
        "start",
        lambda **kwargs: calls.append(kwargs) or True,
    )

    panel.run_evaluation()
    assert calls == []
    assert panel.store.list_runs() == []
