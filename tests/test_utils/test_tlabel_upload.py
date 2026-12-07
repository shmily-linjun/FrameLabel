"""Tests for the ``.tlabel`` import flow (fork.90).

The scope decision is pinned here: the importer never walks the tree looking
for ``.tlabel`` files; it looks for ``<stem>.tlabel`` next to every image that
is already registered in the dataset.  The storage assertions run against a
real dataset database so the tags/attribution/provenance columns are covered.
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
from anylabeling.services.dataset.importer import import_xlabel_folder
from anylabeling.views.labeling.utils.tlabel_upload import (
    upload_tlabel_annotation,
)


@pytest.fixture(autouse=True)
def qt_app():
    """Widgets need a QApplication before they are constructed."""

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def dataset_root():
    root = (
        Path(__file__).resolve().parents[2]
        / "temporary"
        / "tlabel-tests"
        / f"tlabel-upload-{uuid.uuid4().hex[:10]}"
    )
    root.mkdir(parents=True)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def tlabel_document(name="划伤@side@线状@严重"):
    return {
        "imageWidth": 200,
        "imageHeight": 100,
        "sourceFileName": "a.png",
        "bboxes": [
            {
                "ybox": [0.5, 0.5, 0.2, 0.4],
                "objectId": 0,
                "objectName": name,
                "objectCode": "",
                "gradeId": 3,
                "confidence": 0.0,
                "mutilLabel": [
                    {"dimen": "缺陷", "dvalue": "划伤"},
                    {"dimen": "位置", "dvalue": "side"},
                    {"dimen": "形状", "dvalue": "线状"},
                    {"dimen": "程度", "dvalue": "严重"},
                ],
            }
        ],
        "segments": [],
        "tags": {"V": "", "PJC": ""},
        "labels": {"isLabeled": True, "isLabelOK": False},
        "isMutilLabel": True,
        "version": "v4.0",
        "annotatedBy": "tester",
        "annotatedAt": "2026/10/21 23:34:34",
        "imageHash": "",
    }


def make_dataset(root, names=("a",)):
    image_dir = root / "images" / "train"
    image_dir.mkdir(parents=True)
    for name in names:
        Image.fromarray(np.zeros((100, 200, 3), np.uint8)).save(
            image_dir / f"{name}.png"
        )
    import_xlabel_folder(str(root))
    database = DatasetDatabase.open(root / "xanylabeling.db")
    return DatasetRepository(database), database, image_dir


def make_host(root, repository, images):
    host = QtWidgets.QWidget()
    host.filename = str(images[0])
    host.image_list = [str(image) for image in images]
    host.dataset_root = str(root)
    host.dataset_repository = repository
    host.files = mock.Mock()
    host.files.row_of.return_value = None
    host.load_file = mock.Mock()
    host._refresh_statistics_if_visible = mock.Mock()
    return host


def run_upload(host, mode="hbb", preserve=False, verify=False):
    dialog = mock.Mock()
    dialog.exec.return_value = 1
    dialog.preserve_existing = preserve
    dialog.verify_hash = verify
    with (
        mock.patch(
            "anylabeling.views.labeling.utils.tlabel_upload.TLabelUploadDialog",
            return_value=dialog,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.tlabel_upload.UploadConfirmDialog"
        ) as confirm,
        mock.patch(
            "anylabeling.views.labeling.utils.tlabel_upload.UploadProgressDialog"
        ) as progress,
        mock.patch(
            "anylabeling.views.labeling.utils.tlabel_upload.Popup"
        ) as popup,
    ):
        confirm.return_value.ask_annotations.return_value = True
        progress.return_value.wasCanceled.return_value = False
        upload_tlabel_annotation(host, mode)
    return popup


def test_upload_reads_the_sibling_tlabel_into_the_database(dataset_root):
    repository, database, image_dir = make_dataset(dataset_root)
    try:
        image_path = image_dir / "a.png"
        (image_dir / "a.tlabel").write_text(
            json.dumps(tlabel_document(), ensure_ascii=False),
            encoding="utf-8",
        )
        host = make_host(dataset_root, repository, [image_path])
        popup = run_upload(host)

        image = repository.find_image("images/train/a.png")
        annotation = repository.load_annotation(image["id"])
        assert [shape["label"] for shape in annotation.shapes] == [
            "划伤@side@线状@严重"
        ]
        assert annotation.shapes[0]["shape_type"] == "rectangle"
        assert annotation.tags == [
            "等级-3",
            "缺陷-划伤",
            "位置-side",
            "形状-线状",
            "程度-严重",
        ]
        assert annotation.editor == "tester"
        assert annotation.modified_at.startswith("2026-10-21T23:34:34")
        assert annotation.extra["tlabel"]["version"] == "v4.0"
        assert image["source_label_path"] == "images/train/a.tlabel"
        assert image["source_label_format"] == "tlabel"
        popup.assert_called_once()
        host.load_file.assert_called_once_with(str(image_path))
    finally:
        database.close()


def test_upload_skips_images_without_a_tlabel(dataset_root):
    repository, database, image_dir = make_dataset(dataset_root)
    try:
        host = make_host(dataset_root, repository, [image_dir / "a.png"])
        popup = run_upload(host)
        image = repository.find_image("images/train/a.png")
        assert repository.load_annotation(image["id"]).shapes == []
        assert image["source_label_path"] is None
        message = popup.call_args.args[0]
        assert "Skipped" in message
    finally:
        database.close()


def test_upload_reports_a_hash_mismatch(dataset_root):
    repository, database, image_dir = make_dataset(dataset_root)
    try:
        document = tlabel_document()
        document["imageHash"] = "0" * 32
        (image_dir / "a.tlabel").write_text(
            json.dumps(document, ensure_ascii=False), encoding="utf-8"
        )
        host = make_host(dataset_root, repository, [image_dir / "a.png"])
        popup = run_upload(host, verify=True)
        message = popup.call_args.args[0]
        assert "imageHash" in message
    finally:
        database.close()


def test_upload_refuses_a_folder_without_a_dataset():
    host = mock.Mock()
    host.dataset_repository = None
    host.dataset_root = None
    with mock.patch(
        "anylabeling.views.labeling.utils.tlabel_upload.Popup"
    ) as popup:
        upload_tlabel_annotation(host, "hbb")
    popup.assert_called_once()


def test_upload_rejects_an_unknown_mode(dataset_root):
    repository, database, image_dir = make_dataset(dataset_root)
    try:
        host = make_host(dataset_root, repository, [image_dir / "a.png"])
        with pytest.raises(ValueError):
            upload_tlabel_annotation(host, "pose")
    finally:
        database.close()
