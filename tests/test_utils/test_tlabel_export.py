"""Tests for the ``.tlabel`` export flow (fork.90).

The writer is covered by ``test_formats_tlabel``; these cases pin the wiring:
which store is read (dataset tables first, sidecar only for JSON folders),
where files land, and which fields the export can rebuild.
"""

import json
import os
import shutil
import uuid
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PIL import Image
from PyQt6 import QtWidgets

from anylabeling.services.dataset import DatasetDatabase, DatasetRepository
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.importer import import_xlabel_folder
from anylabeling.services.formats import tlabel
from anylabeling.views.labeling.utils.export import export_tlabel_annotation


@pytest.fixture(autouse=True)
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def export_root():
    root = (
        Path(__file__).resolve().parents[2]
        / "temporary"
        / "tlabel-tests"
        / f"tlabel-export-{uuid.uuid4().hex[:10]}"
    )
    root.mkdir(parents=True)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def make_dataset(root, names=("a",)):
    image_dir = root / "dataset" / "images" / "train"
    image_dir.mkdir(parents=True)
    for name in names:
        Image.fromarray(np.zeros((100, 200, 3), np.uint8)).save(
            image_dir / f"{name}.png"
        )
    import_xlabel_folder(str(root / "dataset"))
    database = DatasetDatabase.open(root / "dataset" / "xanylabeling.db")
    return DatasetRepository(database), database, image_dir


def rectangle(label="划伤@side@线状@严重"):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [[80.0, 30.0], [120.0, 30.0], [120.0, 70.0], [80.0, 70.0]],
    }


def polygon(label="压伤@RT"):
    return {
        "label": label,
        "shape_type": "polygon",
        "points": [[10.0, 20.0], [60.0, 20.0], [60.0, 50.0], [10.0, 50.0]],
    }


def write_annotation(repository, image_path, shapes, **kwargs):
    image = repository.find_image(image_path)
    annotation = ImageAnnotation(
        shapes=shapes,
        tags=list(kwargs.get("tags") or []),
        extra=dict(kwargs.get("extra") or {}),
        editor=str(kwargs.get("editor") or ""),
        modified_at=str(kwargs.get("modified_at") or ""),
    )
    repository.save_annotation(
        image["id"],
        annotation,
        editor=kwargs.get("editor") or None,
        modified_at=kwargs.get("modified_at") or None,
    )
    return image


def make_host(repository, images, root=None):
    host = QtWidgets.QWidget()
    host.filename = str(images[0])
    host.image_list = [str(image) for image in images]
    host.output_dir = None
    host.dataset_repository = repository
    host.dataset_root = str(root) if root else None
    host.may_continue = mock.Mock(return_value=True)
    return host


def run_export(
    host, save_path, *, save_images=False, skip_empty=False, compute_hash=True
):
    """Drive the exporter with a real destination dialog body.

    ``configure`` is called by the exporter itself and populates the dialog
    with real widgets, so the flags must be applied *after* it ran.
    """

    dialog = mock.Mock()

    def fake_choose(_host, *, source_root, default_parent, default_name,
                    configure):
        configure(dialog)
        flags = (save_images, skip_empty, False, False, False)
        for option, value in zip(dialog.export_options, flags):
            option.setChecked(value)
        dialog.tlabel_hash_checkbox.setChecked(compute_hash)
        return str(save_path), dialog

    with (
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_export_destination",
            side_effect=fake_choose,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export.create_export_directory",
            return_value=True,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export.Popup"
        ) as popup,
    ):
        os.makedirs(save_path, exist_ok=True)
        export_tlabel_annotation(host, "hbb")
    return popup


def test_export_writes_a_tlabel_beside_the_mirrored_path(export_root):
    repository, database, image_dir = make_dataset(export_root)
    try:
        write_annotation(
            repository,
            "images/train/a.png",
            [rectangle()],
            tags=["等级-3", "缺陷-划伤", "位置-side", "形状-线状", "程度-严重"],
            extra={
                "tlabel": {
                    "version": "v4.0",
                    "tag_keys": ["V", "PJC"],
                    "labels": {"isLabeled": True, "isLabelOK": False},
                }
            },
            editor="tester",
            modified_at="2026-10-21T23:34:34+08:00",
        )
        host = make_host(
            repository, [image_dir / "a.png"], export_root / "dataset"
        )
        save_path = export_root / "out"
        run_export(host, save_path, compute_hash=False)

        written = save_path / "images" / "train" / "a.tlabel"
        assert written.is_file()
        document = json.loads(written.read_text(encoding="utf-8"))
        assert document["imageWidth"] == 200
        assert document["imageHeight"] == 100
        assert document["sourceFileName"] == "a.png"
        assert document["annotatedBy"] == "tester"
        assert document["annotatedAt"] == "2026/10/21 23:34:34"
        assert document["version"] == "v4.0"
        assert document["tags"] == {"V": "", "PJC": ""}
        bbox = document["bboxes"][0]
        assert bbox["objectName"] == "划伤@side@线状@严重"
        assert bbox["ybox"] == pytest.approx([0.5, 0.5, 0.2, 0.4])
        assert bbox["gradeId"] == 3
        assert bbox["mutilLabel"] == [
            {"dimen": "缺陷", "dvalue": "划伤"},
            {"dimen": "位置", "dvalue": "side"},
            {"dimen": "形状", "dvalue": "线状"},
            {"dimen": "程度", "dvalue": "严重"},
        ]
        assert document["segments"] == []
        assert document["imageHash"] is None
    finally:
        database.close()


def test_export_writes_polygons_as_quadbox_segments(export_root):
    repository, database, image_dir = make_dataset(export_root)
    try:
        write_annotation(
            repository,
            "images/train/a.png",
            [rectangle(), polygon()],
            tags=["等级-4"],
        )
        host = make_host(
            repository, [image_dir / "a.png"], export_root / "dataset"
        )
        save_path = export_root / "out"
        run_export(host, save_path, compute_hash=False)

        document = json.loads(
            (save_path / "images" / "train" / "a.tlabel").read_text(
                encoding="utf-8"
            )
        )
        segment = document["segments"][0]
        assert segment["shapeType"] == "quadbox"
        assert segment["objectName"] == "压伤@RT"
        assert segment["rbox"] == pytest.approx(
            {"x": 0.05, "y": 0.2, "w": 0.25, "h": 0.3}
        )
        assert segment["gradeId"] == 4
    finally:
        database.close()


def test_export_computes_the_image_hash_when_asked(export_root):
    repository, database, image_dir = make_dataset(export_root)
    try:
        write_annotation(repository, "images/train/a.png", [rectangle()])
        host = make_host(
            repository, [image_dir / "a.png"], export_root / "dataset"
        )
        save_path = export_root / "out"
        run_export(host, save_path, compute_hash=True)

        document = json.loads(
            (save_path / "images" / "train" / "a.tlabel").read_text(
                encoding="utf-8"
            )
        )
        assert document["imageHash"] == tlabel.file_md5(
            str(image_dir / "a.png")
        )
    finally:
        database.close()


def test_export_skips_empty_annotations_on_request(export_root):
    repository, database, image_dir = make_dataset(export_root)
    try:
        write_annotation(repository, "images/train/a.png", [])
        host = make_host(
            repository, [image_dir / "a.png"], export_root / "dataset"
        )
        save_path = export_root / "out"
        popup = run_export(host, save_path, skip_empty=True, compute_hash=False)

        assert not (save_path / "images" / "train" / "a.tlabel").exists()
        assert "Skipped" in popup.call_args.args[0]
    finally:
        database.close()


def test_export_falls_back_to_the_json_sidecar(export_root):
    image_dir = export_root / "plain"
    image_dir.mkdir()
    Image.fromarray(np.zeros((100, 200, 3), np.uint8)).save(
        image_dir / "b.png"
    )
    (image_dir / "b.json").write_text(
        json.dumps(
            {
                "imageWidth": 200,
                "imageHeight": 100,
                "shapes": [rectangle()],
                "tags": ["等级-2"],
                "author": "tester",
                "modified_at": "2026-10-21T23:34:34+08:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    host = make_host(None, [image_dir / "b.png"])
    save_path = export_root / "out"
    run_export(host, save_path, compute_hash=False)

    document = json.loads(
        (save_path / "b.tlabel").read_text(encoding="utf-8")
    )
    assert document["bboxes"][0]["objectName"] == "划伤@side@线状@严重"
    assert document["bboxes"][0]["gradeId"] == 2
    assert document["annotatedBy"] == "tester"
