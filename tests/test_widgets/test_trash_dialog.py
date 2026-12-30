"""Offscreen tests for the recycle-bin dialog preview (fork.75)."""

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets  # noqa: E402

from anylabeling.services.dataset.codec import ImageAnnotation  # noqa: E402
from anylabeling.services.dataset.connection import DatasetDatabase  # noqa: E402
from anylabeling.services.dataset.repository import DatasetRepository  # noqa: E402
from anylabeling.views.labeling.widgets.trash_dialog import (  # noqa: E402
    TrashDialog,
)


@pytest.fixture()
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture()
def trash(app, tmp_path):
    root = tmp_path / "ds"
    (root / "images").mkdir(parents=True)
    database = DatasetDatabase.create(
        root / "xanylabeling.db", name="Demo"
    )
    repository = DatasetRepository(database)
    image_id = repository.add_image("images/a.png", split="train")
    repository.save_annotation(
        image_id,
        ImageAnnotation(
            shapes=[
                {
                    "label": "bolt",
                    "score": None,
                    "points": [[1.0, 1.0], [9.0, 9.0]],
                    "group_id": None,
                    "difficult": False,
                    "shape_type": "rectangle",
                    "flags": {},
                    "attributes": {},
                    "kie_linking": [],
                    "shape_id": "s1",
                    "review_status": "pending",
                }
            ]
        ),
    )
    # move the file to the trash folder and soft-delete the row
    from PIL import Image

    Image.new("RGB", (40, 30), "red").save(str(root / "images" / "a.png"))
    trash_dir = root / ".trash" / str(image_id)
    trash_dir.mkdir(parents=True)
    shutil.move(
        str(root / "images" / "a.png"),
        str(trash_dir / "a.png"),
    )
    repository.delete_image(image_id)
    yield repository, root, image_id
    database.close()


def test_trash_dialog_previews_the_selected_image(trash):
    repository, root, image_id = trash
    dialog = TrashDialog(repository=repository, root=root)
    try:
        dialog.table.selectRow(0)

        assert dialog.table.rowCount() == 1
        assert dialog.preview.pixmap() is not None
        assert not dialog.preview.pixmap().isNull()
        assert "images/a.png" in dialog.preview_info.text()
        assert "Train" in dialog.preview_info.text()
        assert dialog.preview_info.text().count("\n") >= 2
    finally:
        dialog.close()


def test_trash_dialog_reports_a_missing_file(trash):
    repository, root, image_id = trash
    (root / ".trash" / str(image_id) / "a.png").unlink()
    dialog = TrashDialog(repository=repository, root=root)
    try:
        dialog.table.selectRow(0)

        pixmap = dialog.preview.pixmap()
        assert pixmap is None or pixmap.isNull()
        assert "missing" in dialog.preview.text().lower()
    finally:
        dialog.close()


def test_trash_dialog_without_selection_clears_the_preview(trash):
    repository, root, _image_id = trash
    dialog = TrashDialog(repository=repository, root=root)
    try:
        dialog.table.clearSelection()
        dialog.table.setCurrentCell(-1, -1)
        dialog._show_preview()

        pixmap = dialog.preview.pixmap()
        assert pixmap is None or pixmap.isNull()
        assert "Select an image" in dialog.preview.text()
    finally:
        dialog.close()


def _logged_service():
    from types import SimpleNamespace

    return SimpleNamespace(
        session=SimpleNamespace(
            operator=SimpleNamespace(id=1, name="tester")
        )
    )


def _anon_service():
    from types import SimpleNamespace

    return SimpleNamespace(session=SimpleNamespace(operator=None))


def test_trash_dialog_write_actions_blocked_without_login(
    trash, monkeypatch
):
    repository, root, image_id = trash
    warnings = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        staticmethod(lambda *args, **kwargs: warnings.append(args)),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        staticmethod(
            lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes
        ),
    )
    dialog = TrashDialog(
        repository=repository,
        root=root,
        operator_service=_anon_service(),
    )
    try:
        dialog.table.selectRow(0)
        dialog._restore()
        dialog._purge()
        dialog._empty()
        assert len(warnings) == 3
        assert dialog.changed is False
        assert (root / ".trash" / str(image_id) / "a.png").is_file()
        assert (
            repository.get_image(image_id, include_deleted=True) is not None
        )
    finally:
        dialog.close()


def test_trash_dialog_write_actions_blocked_when_read_only(
    trash, monkeypatch
):
    repository, root, image_id = trash
    warnings = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        staticmethod(lambda *args, **kwargs: warnings.append(args)),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        staticmethod(
            lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes
        ),
    )
    dialog = TrashDialog(
        repository=repository,
        root=root,
        operator_service=_logged_service(),
        read_only=True,
    )
    try:
        dialog.table.selectRow(0)
        dialog._restore()
        dialog._purge()
        dialog._empty()
        assert len(warnings) == 3
        assert dialog.changed is False
        assert (root / ".trash" / str(image_id) / "a.png").is_file()
        assert (
            repository.get_image(image_id, include_deleted=True) is not None
        )
    finally:
        dialog.close()


def test_trash_dialog_restore_and_purge_with_login_use_service(
    trash, monkeypatch
):
    repository, root, image_id = trash
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        staticmethod(
            lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes
        ),
    )
    dialog = TrashDialog(
        repository=repository,
        root=root,
        operator_service=_logged_service(),
    )
    try:
        dialog.table.selectRow(0)
        dialog._restore()
        assert dialog.changed is True
        assert (root / "images" / "a.png").is_file()
        assert repository.find_image("images/a.png") is not None

        # Trash it again through repository, then purge from dialog.
        import shutil

        trash_dir = root / ".trash" / str(image_id)
        trash_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(
            str(root / "images" / "a.png"), str(trash_dir / "a.png")
        )
        repository.delete_image(image_id)
        dialog.refresh()
        dialog.table.selectRow(0)
        dialog._purge()
        assert repository.get_image(image_id, include_deleted=True) is None
        assert not trash_dir.exists()
    finally:
        dialog.close()
