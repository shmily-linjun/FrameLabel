"""Tests for importing a YOLO dataset (data.yaml) as a dataset (fork.66)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from anylabeling.services.dataset.connection import (  # noqa: E402
    DatasetDatabase,
)
from anylabeling.services.dataset.errors import (  # noqa: E402
    DatasetFormatError,
)
from anylabeling.services.dataset.repository import (  # noqa: E402
    DatasetRepository,
)
from anylabeling.services.dataset.yolo_dataset import (  # noqa: E402
    import_yolo_dataset,
    read_yolo_dataset,
)


def build_dataset(
    root, splits=(("train", 2), ("val", 1)), names=("bolt", "nut")
):
    for split, count in splits:
        images = root / "images" / split
        labels = root / "labels" / split
        images.mkdir(parents=True, exist_ok=True)
        labels.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            name = f"{split}_{index}.jpg"
            Image.new("RGB", (64, 48), "white").save(str(images / name))
            content = (
                "0 0.5 0.5 0.4 0.4\n1 0.2 0.2 0.1 0.1\n"
                if index % 2 == 0
                else "1 0.3 0.3 0.2 0.2\n"
            )
            (labels / f"{split}_{index}.txt").write_text(
                content, encoding="utf-8"
            )
    data_yaml = root / "data.yaml"
    lines = [f"path: {str(root).replace(os.sep, '/')}"]
    for split, _count in splits:
        lines.append(f"{split}: images/{split}")
    lines.append(f"nc: {len(names)}")
    lines.append("names:")
    lines.extend(
        f"  {index}: {name}" for index, name in enumerate(names)
    )
    data_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data_yaml


def test_read_yolo_dataset_resolves_root_names_and_splits(tmp_path):
    data_yaml = build_dataset(tmp_path)

    info = read_yolo_dataset(str(data_yaml))

    assert info.ok, info.error
    assert info.names == ("bolt", "nut")
    assert sorted(info.split_dirs) == ["train", "val"]


def test_read_yolo_dataset_reports_missing_names(tmp_path):
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("path: .\n", encoding="utf-8")

    info = read_yolo_dataset(str(data_yaml))

    assert not info.ok
    assert "names" in info.error


def test_read_yolo_dataset_rejects_pose_layout(tmp_path):
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text(
        "names: [person]\nkpt_shape: [17, 3]\n", encoding="utf-8"
    )

    info = read_yolo_dataset(str(data_yaml))

    assert not info.ok
    assert "Pose" in info.error


def test_import_yolo_dataset_creates_database_in_place(tmp_path):
    data_yaml = build_dataset(tmp_path)

    report = import_yolo_dataset(str(data_yaml), task="Detect")

    assert report.database_path == tmp_path / "xanylabeling.db"
    assert report.database_path.is_file()
    assert report.images == 3
    assert report.objects == 5
    assert report.labeled_images == 3
    assert report.missing_labels == 0
    assert report.errors == []
    assert report.categories == 2
    assert report.splits == {"train": 2, "val": 1}

    database = DatasetDatabase.open(str(report.database_path))
    try:
        repository = DatasetRepository(database)
        overview = repository.overview()
        assert overview["totals"]["images"] == 3
        assert overview["totals"]["objects"] == 5
        assert overview["splits"]["train"] == 2
        assert overview["splits"]["val"] == 1
        assert [row["name"] for row in overview["categories"]] == [
            "bolt",
            "nut",
        ]
        assert {
            row["name"]: row["object_count"]
            for row in overview["categories"]
        } == {"bolt": 2, "nut": 3}
        image = repository.find_image("images/train/train_0.jpg")
        assert image is not None
        annotation = repository.load_annotation(image["id"])
        assert annotation.split == "train"
        assert sorted(shape["label"] for shape in annotation.shapes) == [
            "bolt",
            "nut",
        ]
        assert len(annotation.shapes[0]["points"]) == 4
        assert image["width"] == 64 and image["height"] == 48
    finally:
        database.close()


def test_import_yolo_dataset_is_idempotent(tmp_path):
    data_yaml = build_dataset(tmp_path)
    import_yolo_dataset(str(data_yaml), task="Detect")

    again = import_yolo_dataset(str(data_yaml), task="Detect")

    assert again.images == 0
    assert again.skipped == 3


def test_import_yolo_dataset_reads_extra_split_directories(tmp_path):
    data_yaml = build_dataset(
        tmp_path, splits=(("train", 1), ("val", 1), ("none", 1))
    )

    report = import_yolo_dataset(str(data_yaml), task="Detect")

    assert report.splits["none"] == 1
    database = DatasetDatabase.open(str(report.database_path))
    try:
        overview = DatasetRepository(database).overview()
        assert overview["splits"]["none"] == 1
    finally:
        database.close()


def test_import_yolo_dataset_reports_missing_label_files(tmp_path):
    data_yaml = build_dataset(tmp_path)
    (tmp_path / "labels" / "val" / "val_0.txt").unlink()

    report = import_yolo_dataset(str(data_yaml), task="Detect")

    assert report.missing_labels == 1
    assert report.images == 3


def test_import_yolo_dataset_rejects_unusable_dataset(tmp_path):
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("names: [cat]\n", encoding="utf-8")

    with pytest.raises(DatasetFormatError):
        import_yolo_dataset(str(data_yaml), task="Detect")


def test_import_yolo_dataset_rejects_unknown_task(tmp_path):
    data_yaml = build_dataset(tmp_path)

    with pytest.raises(ValueError, match="unsupported task"):
        import_yolo_dataset(str(data_yaml), task="Classify")


class _FakeProgress:
    """Stand-in for ``UploadProgressDialog`` (no Qt widget in the test)."""

    def __init__(self, *args, **kwargs):
        self.values = []

    def setMaximum(self, value):
        pass

    def setValue(self, value):
        self.values.append(value)

    def isVisible(self):
        return True

    def show(self):
        pass

    def close(self):
        pass

    def setWindowTitle(self, title):
        pass

    def wasCanceled(self):
        return False


def test_open_yolo_dataset_imports_and_opens_the_folder(monkeypatch, tmp_path):
    from anylabeling.views.labeling import file_session as module
    from anylabeling.views.labeling import widgets
    from anylabeling.views.labeling.file_session import FileSession
    from anylabeling.views.labeling.widgets import upload_dialogs

    data_yaml = build_dataset(tmp_path)
    calls = []
    host = SimpleNamespace(
        may_continue=lambda: True,
        tr=lambda text: text,
        last_open_dir="",
        status=lambda message: calls.append(("status", message)),
        error_message=lambda title, message: calls.append(
            ("error", title, message)
        ),
        import_image_folder=lambda path: calls.append(("open", path)),
    )
    session = FileSession(host)
    session.ask_yolo_task = lambda: "Detect"
    session.import_image_folder = lambda path: calls.append(("open", path))
    monkeypatch.setattr(
        module,
        "choose_open_file",
        lambda *_a, **_k: str(data_yaml),
    )
    monkeypatch.setattr(
        upload_dialogs, "UploadProgressDialog", _FakeProgress
    )

    session.open_yolo_dataset()

    opened = [call for call in calls if call[0] == "open"]
    assert opened == [("open", str(tmp_path))]
    assert (tmp_path / "xanylabeling.db").is_file()
    status = [call for call in calls if call[0] == "status"]
    assert status and "3 images" in status[0][1]
    assert not [call for call in calls if call[0] == "error"]
    assert host.last_open_dir == str(tmp_path)


def test_open_yolo_dataset_reports_an_unusable_dataset(monkeypatch, tmp_path):
    from anylabeling.views.labeling import file_session as module
    from anylabeling.views.labeling.file_session import FileSession

    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("names: []\n", encoding="utf-8")
    calls = []
    host = SimpleNamespace(
        may_continue=lambda: True,
        tr=lambda text: text,
        last_open_dir="",
        status=lambda message: calls.append(("status", message)),
        error_message=lambda title, message: calls.append(
            ("error", title, message)
        ),
        import_image_folder=lambda path: calls.append(("open", path)),
    )
    session = FileSession(host)
    monkeypatch.setattr(
        module,
        "choose_open_file",
        lambda *_a, **_k: str(data_yaml),
    )

    session.open_yolo_dataset()

    assert [call for call in calls if call[0] == "error"]
    assert not [call for call in calls if call[0] == "open"]
