import os
from types import SimpleNamespace

import pytest

from anylabeling.services.auto_training.ultralytics import general
from anylabeling.services.formats.yaml_io import load_yaml_config
from anylabeling.services.auto_training.ultralytics.general import (
    resolve_prepared_dataset,
)
from anylabeling.views.training.dataset_panel import DatasetPanel
from anylabeling.views.training.ultralytics_controller import (
    UltralyticsController,
)
from anylabeling.views.training.ultralytics_page import UltralyticsConfigPage


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-8", "gbk"])
def test_load_yaml_config_supports_dataset_encodings(tmp_path, encoding):
    data_path = tmp_path / f"data-{encoding}.yaml"
    data_path.write_bytes("names:\n  0: 中文标签\n".encode(encoding))

    assert load_yaml_config(str(data_path)) == {"names": {0: "中文标签"}}


def test_wsl_dataset_paths_are_normalized_for_windows(monkeypatch, tmp_path):
    data_file = "//wsl.localhost/Ubuntu-24.04/home/user/project/data.yaml"
    mapped_root = "//wsl.localhost/Ubuntu-24.04/home/user/datasets/coco"
    monkeypatch.setattr(
        general,
        "load_yaml_config",
        lambda _path: {
            "path": "/home/user/datasets/coco",
            "train": "images/train",
            "val": "images/val",
            "names": ["cat"],
        },
    )
    monkeypatch.setattr(
        general.os.path,
        "isdir",
        lambda path: path.replace("\\", "/")
        in {
            mapped_root,
            f"{mapped_root}/images/train",
            f"{mapped_root}/images/val",
        },
    )
    monkeypatch.setattr(general, "get_dataset_path", lambda: str(tmp_path))

    resolved_path, error = resolve_prepared_dataset(data_file)

    assert error == ""
    assert resolved_path is not None
    resolved_data = load_yaml_config(resolved_path)
    assert resolved_data["path"] == mapped_root
    assert resolved_data["train"] == "images/train"
    assert resolved_data["val"] == "images/val"


def test_wsl_dataset_reports_checked_mapped_path(monkeypatch):
    data_file = "//wsl.localhost/Ubuntu-24.04/home/user/project/data.yaml"
    monkeypatch.setattr(
        general,
        "load_yaml_config",
        lambda _path: {
            "path": "/home/user/missing",
            "train": "images/train",
            "val": "images/val",
        },
    )
    monkeypatch.setattr(general.os.path, "isdir", lambda _path: False)

    resolved_path, error = resolve_prepared_dataset(data_file)

    assert resolved_path is None
    assert "/home/user/missing" in error
    assert "//wsl.localhost/Ubuntu-24.04/home/user/missing" in error


def test_reload_dataset_without_a_path_shows_export_guidance():
    # P2: the data page moved to DatasetPanel; the dialog delegates to it.
    calls = []
    panel = SimpleNamespace(
        config_widgets={"data": SimpleNamespace(text=lambda: "  ")},
        dataset_status_label=SimpleNamespace(setText=calls.append),
        export_hint=SimpleNamespace(setVisible=calls.append),
        _clear_dataset_tables=lambda: calls.append("cleared"),
        update_ratio_state=lambda _snapshot: calls.append("ratio"),
        tr=lambda text: text,
    )

    DatasetPanel.reload_dataset(panel)

    assert panel.dataset_snapshot is None
    assert panel.class_mapping == {}
    assert calls[0] == "cleared"
    assert "Export the project first" in calls[1]
    assert calls[-2:] == [True, "ratio"]


def test_config_next_rejects_a_dataset_without_image_folder(tmp_path):
    data_path = tmp_path / "data.yaml"
    data_path.write_text("names: [cat]\n", encoding="utf-8")
    started_calls = []
    page = SimpleNamespace(
        environment_ready=True,
        environment_error=None,
        selected_task_type="Detect",
        external_environment=False,
        training_data_directory=str(tmp_path / "work"),
        names=[],
        _tr=lambda text: text,
        append_training_log=lambda _message: None,
        window=SimpleNamespace(
            data_panel=SimpleNamespace(
                current_data_source=lambda: "yaml",
                _dataset_path_for_inspection=lambda path: path,
            )
        ),
    )
    page.validate_training_dataset = lambda path: (
        UltralyticsConfigPage.validate_training_dataset(page, path)
    )
    page._data_panel = lambda: page.window.data_panel
    controller = SimpleNamespace(
        page=page,
        _current_config={
            "basic": {
                "env": "",
                "data": str(data_path),
                "project": str(tmp_path),
                "name": "exp",
            }
        },
        _apply_training_environment=lambda *_args: None,
        _tr=lambda text: text,
        append_log=lambda _message: None,
        total_epochs=0,
        training_manager=SimpleNamespace(
            start_training=lambda args: started_calls.append(args)
            or (True, "")
        ),
    )

    started, message = UltralyticsController.start(
        controller, controller.training_manager, {}, "", False
    )

    assert started is False
    assert message.startswith("The selected dataset is not usable.")
    assert "no image folder" in message
    assert started_calls == []


def test_config_next_requires_a_task_type(tmp_path):
    page = SimpleNamespace(
        environment_ready=True,
        environment_error=None,
        selected_task_type=None,
        external_environment=False,
        training_data_directory=str(tmp_path / "work"),
        names=[],
        _tr=lambda text: text,
        append_training_log=lambda _message: None,
    )
    page.validate_training_dataset = lambda path: (
        UltralyticsConfigPage.validate_training_dataset(page, path)
    )
    page._data_panel = lambda: None
    controller = SimpleNamespace(
        page=page,
        _current_config={
            "basic": {
                "env": "",
                "data": "x",
                "project": str(tmp_path),
                "name": "exp",
            }
        },
        _apply_training_environment=lambda *_args: None,
        _tr=lambda text: text,
        append_log=lambda _message: None,
        total_epochs=0,
        training_manager=SimpleNamespace(
            start_training=lambda _args: (True, "")
        ),
    )

    started, message = UltralyticsController.start(
        controller, controller.training_manager, {}, "", False
    )

    assert started is False
    assert message == "Please select a task type first"


def test_get_training_args_reuses_prepared_dataset(monkeypatch, tmp_path):
    dataset_root = tmp_path / "dataset"
    (dataset_root / "images" / "train").mkdir(parents=True)
    (dataset_root / "images" / "val").mkdir(parents=True)
    data_path = tmp_path / "data.yaml"
    data_path.write_text(
        f"path: {dataset_root}\n"
        "train: images/train\n"
        "val: images/val\n"
        "names: [cat]\n",
        encoding="utf-8",
    )
    for split in ("train", "val"):
        image = dataset_root / "images" / split / "a.jpg"
        image.write_bytes(b"\xff\xd8\xff")
        label_dir = dataset_root / "labels" / split
        label_dir.mkdir(parents=True, exist_ok=True)
        (label_dir / "a.txt").write_text(
            "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
        )
    logs = []
    page = SimpleNamespace(
        selected_task_type="Detect",
        training_data_directory=str(tmp_path / "work"),
        append_training_log=logs.append,
        window=SimpleNamespace(
            data_panel=SimpleNamespace(
                get_current_class_mapping=lambda: {},
                _dataset_path_for_inspection=lambda path: path,
            )
        ),
    )
    page._data_panel = lambda: page.window.data_panel
    config = {
        "basic": {
            "data": str(data_path),
            "model": "yolo11n.pt",
            "project": str(tmp_path / "runs"),
            "name": "exp",
            "device": "cpu",
            "dataset_ratio": 0.8,
            "pose_config": "",
        },
        "checkpoint": {},
    }

    train_args = UltralyticsConfigPage.get_training_args(page, config)

    assert train_args["data"] == str(data_path)
    assert not any("Training view" in log for log in logs)


def test_dataset_path_resolution_falls_back_to_the_raw_path():
    # P2: the panel asks the hosting framework for a resolver; when the
    # resolver fails (or none is installed) the raw path is inspected.
    panel = SimpleNamespace(path_resolver=lambda _path: ("C:/resolved/data.yaml", ""))

    assert (
        DatasetPanel._dataset_path_for_inspection(panel, "/raw/data.yaml")
        == "C:/resolved/data.yaml"
    )

    panel.path_resolver = lambda _path: (None, "Dataset YAML must define 'path'")

    assert (
        DatasetPanel._dataset_path_for_inspection(panel, "/raw/data.yaml")
        == "/raw/data.yaml"
    )

    panel.path_resolver = None
    assert (
        DatasetPanel._dataset_path_for_inspection(panel, "/raw/data.yaml")
        == "/raw/data.yaml"
    )


@pytest.mark.parametrize("prepared", [True, False])
def test_training_logs_the_dataset_before_preparation(
    prepared, tmp_path, monkeypatch
):
    dataset_root = str(tmp_path / "dataset")
    if prepared:
        for split in ("train", "val"):
            os.makedirs(os.path.join(dataset_root, "images", split))
    else:
        os.makedirs(os.path.join(dataset_root, "images", "none"))
    data_path = os.path.join(dataset_root, "data.yaml")
    with open(data_path, "w", encoding="utf-8") as handle:
        handle.write(
            f"path: {dataset_root.replace(os.sep, '/')}\n"
            + ("train: images/train\nval: images/val\n" if prepared else "")
            + "names: [cat]\n"
        )
    logs = []
    snapshot = SimpleNamespace(
        data_yaml=data_path,
        root=dataset_root,
        total_images=2,
        names=["cat"],
    )
    config = {
        "basic": {
            "project": str(tmp_path),
            "name": "exp",
            "data": data_path,
            "model": "yolo11n.pt",
            "pose_config": "",
        }
    }
    page = SimpleNamespace(
        environment_ready=True,
        environment_error=None,
        selected_task_type="Detect",
        external_environment=True,
        training_data_directory=str(tmp_path / "work"),
        names=[],
        get_current_config=lambda: config,
        validate_training_dataset=lambda _path: (snapshot, ""),
        append_training_log=logs.append,
        get_training_args=lambda _config: {},
    )
    controller = SimpleNamespace(
        page=page,
        _current_config=config,
        _apply_training_environment=lambda *_args: None,
        _log_training_start=lambda snapshot: (
            logs.append(
                "Dataset: %s (%d images, %d classes)"
                % (
                    snapshot.data_yaml or snapshot.root,
                    snapshot.total_images,
                    len(snapshot.names),
                )
            ),
            logs.append("Preparing training..."),
        ),
        current_project_path=None,
        total_epochs=0,
        append_log=logs.append,
        _tr=lambda text: text,
        signals=SimpleNamespace(),
        training_manager=SimpleNamespace(
            start_training=lambda _args: (True, "")
        ),
    )

    started, _message = UltralyticsController.start(
        controller, controller.training_manager, {}, "", True
    )

    assert started is True
    assert logs[0].startswith("Dataset: ")
    assert "images, 1 classes" in logs[0]
    assert logs[1] == "Preparing training..."
