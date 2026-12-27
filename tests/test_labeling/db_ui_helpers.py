"""Shared DB-only UI helpers for the T29 Batch 2 test migration.

The legacy UI tests drove ``LabelingWidget`` with loose ``.json`` sidecars.
The dataset database is now the only annotation store, so those tests create
a real temporary dataset (``xanylabeling.db``), register real images and open
them through the normal folder-import path.  Keeping the setup here avoids
copying the same database bootstrap into every test module.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository


def write_image(path, size=(320, 240), color=(40, 40, 40)):
    """Write a real image (Qt is the common image backend in these tests)."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QtGui.QImage(
        QtCore.QSize(int(size[0]), int(size[1])),
        QtGui.QImage.Format.Format_RGB32,
    )
    if isinstance(color, str):
        image.fill(QtGui.QColor(color))
    else:
        image.fill(QtGui.QColor(*color))
    assert image.save(str(path))
    return path


def write_xlabel_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_snapshot(root):
    """Return ``{path: sha256}`` for the source JSON files below ``root``."""

    root = Path(root)
    return {
        str(path): sha256_file(path)
        for path in sorted(root.rglob("*.json"))
        if ".trash" not in path.parts
    }


def _as_annotation(value):
    if isinstance(value, ImageAnnotation):
        return value
    return ImageAnnotation(**value)


def make_dataset(root, images=(), annotations=None, name="test-dataset"):
    """Create ``xanylabeling.db`` under ``root`` with real images/rows."""

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
    repository = DatasetRepository(database)
    image_ids = {}
    try:
        for spec in images:
            if isinstance(spec, str):
                rel_path, width, height = spec, 320, 240
            elif len(spec) == 2:
                rel_path, size = spec
                width, height = int(size[0]), int(size[1])
            else:
                rel_path, width, height = spec
                width, height = int(width), int(height)
            image_path = root / rel_path
            if image_path.is_file():
                image = QtGui.QImage(str(image_path))
                if not image.isNull():
                    width, height = image.width(), image.height()
            else:
                write_image(image_path, (width, height))
            image_ids[rel_path] = repository.add_image(
                rel_path,
                width=width,
                height=height,
                content_sha256=sha256_file(image_path),
            )
        for rel_path, annotation in (annotations or {}).items():
            repository.save_annotation(
                image_ids[rel_path], _as_annotation(annotation)
            )
    finally:
        database.close()
    return root


def login_operator(view, name="tester", operator_id=1):
    """Log in as the test operator so auto-save never opens the dialog."""

    from anylabeling.services.identity.store import Operator

    session = view.operator_service.session
    current = getattr(session, "operator", None)
    if (
        getattr(session, "is_logged_in", False)
        and getattr(current, "name", None) == name
    ):
        return
    view.operator_service.session.login(
        Operator(id=operator_id, name=name, is_admin=True)
    )


def open_image(view, path):
    """Select and load a registered dataset image, returning its path."""

    app = QtWidgets.QApplication.instance()
    path = str(path)
    index = view.fn_to_index.get(path)
    if index is None:
        normalized = {
            os.path.normcase(str(key)): value
            for key, value in view.fn_to_index.items()
        }
        index = normalized.get(os.path.normcase(path))
        if index is None:
            raise AssertionError(
                f"image is not in the dataset file list: {path}"
            )
        path = view._file_path_at(index)
    if view.file_list_widget.currentRow() != index:
        view.file_list_widget.setCurrentRow(index)
        if app is not None:
            app.processEvents()
    if str(view.filename) != path or view.image_data is None:
        assert view.load_file(path), f"failed to load dataset image: {path}"
    return path


def open_dataset_image(
    window,
    root,
    name="image.png",
    *,
    size=(320, 240),
    color=(40, 40, 40),
    annotation=None,
    login=True,
):
    """Create/open a one-image dataset and load the image.

    Returns the absolute image path string.  ``annotation`` is persisted
    through the dataset repository before the folder is opened.
    """

    view = (
        window.labeling_widget.view
        if hasattr(window, "labeling_widget")
        else window
    )
    root = Path(root)
    image_path = write_image(root / name, size, color)
    if not (root / "xanylabeling.db").exists():
        make_dataset(
            root,
            [(name, size[0], size[1])],
            annotations=(
                {name: annotation} if annotation is not None else None
            ),
        )
    view.import_image_folder(str(root))
    open_image(view, image_path)
    if login:
        login_operator(view)
    return str(image_path)


def load_annotation(view, path):
    """Load the database annotation for a dataset image path."""

    root = Path(view.dataset_root)
    relative = Path(path).resolve().relative_to(root.resolve()).as_posix()
    image = view.dataset_repository.find_image(relative)
    assert image is not None, relative
    return view.dataset_repository.load_annotation(image["id"])
