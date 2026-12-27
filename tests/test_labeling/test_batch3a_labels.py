"""T29 Batch 3a DB-only boundaries for the Classes tab category editor.

The label manager used to scan the folder for ``<image>.json`` sidecars and
rewrite them when categories were renamed or deleted.  Batch 3a removed those
read/write paths: the dataset database is the only authority.  Without a
database the panel shows no category rows, refuses every edit and leaves the
legacy JSON untouched; with a database the rewrite returns ``True`` only when
it changed database rows.  These tests pin that contract on real temporary
databases (never the platform database).
"""

import os
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.widgets.label_manager import LabelManagerPanel
from anylabeling.views.labeling.widgets.unique_label_qlist_widget import (
    UniqueLabelQListWidget,
)
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    make_dataset,
    write_image,
    write_xlabel_json,
)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _shape(label, offset=0):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [
            [offset, 0],
            [offset + 4, 0],
            [offset + 4, 4],
            [offset, 4],
        ],
    }


def _legacy_sidecar(image, labels):
    write_xlabel_json(
        image.with_suffix(".json"),
        {"shapes": [{"label": label, "points": [[0, 0]]} for label in labels]},
    )


def _make_root_dataset(tmp_path, labels_per_image, name="batch3a-labels"):
    """Create legacy sidecars plus a real temporary dataset database."""

    root = tmp_path / "dataset"
    root.mkdir()
    images = []
    annotations = {}
    for index, labels in enumerate(labels_per_image):
        image = write_image(root / f"{index}.png", (32, 32))
        _legacy_sidecar(image, labels)
        images.append(image)
        annotations[image.name] = {
            "shapes": [
                _shape(label, position * 10)
                for position, label in enumerate(labels)
            ]
        }
    make_dataset(
        root,
        images=[image.name for image in images],
        annotations=annotations,
        name=name,
    )
    database = DatasetDatabase.open(root / "xanylabeling.db")
    repository = DatasetRepository(database)
    return database, repository, root, images


def _db_labels(repository, image):
    row = repository.find_image(Path(image).name)
    annotation = repository.load_annotation(row["id"])
    return [shape["label"] for shape in annotation.shapes]


class _PanelHost(QtWidgets.QWidget):
    """Minimal ``LabelingWidget`` surface used by the label manager panel."""

    def __init__(self, files, repository=None, dataset_root=None):
        super().__init__()
        self.file_list_widget = QtWidgets.QListWidget()
        for path in files:
            self.file_list_widget.addItem(str(path))
        self.unique_label_list = UniqueLabelQListWidget()
        self.label_info = {}
        self.output_dir = None
        self.filename = str(files[0]) if files else None
        self.loaded_file = None
        self.dataset_repository = repository
        self.dataset_root = (
            str(dataset_root) if dataset_root is not None else None
        )
        self.visibility_calls = 0
        self.label_dialog = Mock()

    def _get_rgb_by_label(self, label, skip_label_info=False):
        return (0, 255, 0)

    def apply_label_visibility(self):
        self.visibility_calls += 1

    def _refresh_statistics_if_visible(self):
        pass

    def load_file(self, filename):
        self.loaded_file = filename

    def tr(self, text):
        return text

    def status(self, *_args, **_kwargs):
        pass


def test_panel_without_database_reads_no_json_and_disables_category_editing(
    app, tmp_path
):
    """No dataset DB: no rows, no edits, and the legacy JSON stays untouched."""

    root = tmp_path / "legacy-folder"
    root.mkdir()
    images = []
    for index, labels in enumerate((["cat", "dog"], ["cat", "dog"])):
        image = write_image(root / f"{index}.png", (32, 32))
        _legacy_sidecar(image, labels)
        images.append(image)
    sidecars_before = json_snapshot(root)
    files_before = sorted(path.name for path in root.iterdir())
    assert sorted(Path(path).name for path in sidecars_before) == [
        "0.json",
        "1.json",
    ]

    host = _PanelHost(images, dataset_root=root)
    panel = LabelManagerPanel(host)
    try:
        # No Python-level file read may happen: the panel has no JSON
        # fallback for the category list or for any edit.
        with patch(
            "builtins.open",
            side_effect=AssertionError("label manager opened a file"),
        ) as opened:
            panel.set_editing_enabled(True)
            panel.ensure_built()

            # No repository: rows are not scanned from the legacy JSON.
            assert panel.table.rowCount() == 0
            assert panel._collect_rows([str(image) for image in images]) == []
            assert panel.from_input.maximum() == 2
            assert panel.to_input.value() == 2
            assert panel.range_button.isEnabled() is False
            assert panel.selected_label() is None
            assert panel._dataset_key() == ("none", str(root))

            # Reordering needs a dataset database and explains why it is off.
            assert panel.move_up_button.isEnabled() is False
            assert panel.move_down_button.isEnabled() is False
            assert "dataset database" in panel.move_up_button.toolTip()

            # Every edit path refuses instead of falling back to JSON.
            assert (
                panel._rewrite_files(
                    [str(image) for image in images],
                    {"cat": "feline"},
                    set(),
                )
                is False
            )
            with patch(
                "anylabeling.views.labeling.widgets.label_manager.Popup"
            ) as popup:
                panel.apply_changes()
            popup.assert_not_called()

            with patch(
                "anylabeling.views.labeling.widgets.label_manager.Popup"
            ) as popup, patch.object(
                QtWidgets.QInputDialog, "getMultiLineText"
            ) as get_text:
                panel.import_categories()
            get_text.assert_not_called()
            assert popup.call_args.args[0] == (
                "Batch import is only available for dataset folders."
            )

            with patch(
                "anylabeling.views.labeling.widgets.label_manager.Popup"
            ) as popup, patch.object(
                QtWidgets.QMessageBox, "question"
            ) as question:
                panel._apply_status(["cat"], "disabled")
                panel._delete_categories(["cat"])
            question.assert_not_called()
            messages = [call.args[0] for call in popup.call_args_list]
            assert messages == [
                "Category status is only available for dataset folders.",
                "Deleting categories is only available for dataset folders.",
            ]
        opened.assert_not_called()

        # No database was created and no source JSON was read or rewritten.
        assert not (root / "xanylabeling.db").exists()
        assert json_snapshot(root) == sidecars_before
        assert sorted(path.name for path in root.iterdir()) == files_before
    finally:
        panel.close()
        host.close()


def test_rewrite_files_returns_false_without_authority(app, tmp_path):
    """``_rewrite_files`` fails loudly without a DB, root, rows or category."""

    database, repository, root, images = _make_root_dataset(
        tmp_path, [["cat"]]
    )
    image = images[0]
    sidecars_before = json_snapshot(tmp_path)
    db_before = _db_labels(repository, image)

    host = _PanelHost(images, repository=repository, dataset_root=root)
    panel = LabelManagerPanel(host)
    try:
        panel.set_editing_enabled(True)
        panel.ensure_built()

        # No dataset repository.
        host.dataset_repository = None
        assert (
            panel._rewrite_files([str(image)], {"cat": "feline"}, set())
            is False
        )

        # Repository without a dataset root.
        host.dataset_repository = repository
        host.dataset_root = None
        assert (
            panel._rewrite_files([str(image)], {"cat": "feline"}, set())
            is False
        )

        # Files that are not registered in the dataset database.
        host.dataset_root = str(root)
        unregistered = write_image(root / "unregistered.png", (32, 32))
        assert (
            panel._rewrite_files(
                [str(unregistered)], {"cat": "feline"}, set()
            )
            is False
        )

        # Unknown category names cannot be renamed or deleted.
        assert (
            panel._rewrite_files([str(image)], {"missing": "x"}, set())
            is False
        )
        assert (
            panel._rewrite_files([str(image)], {}, {"missing"}) is False
        )

        # Nothing leaked into the database or the source JSON.
        assert _db_labels(repository, image) == db_before
        assert json_snapshot(tmp_path) == sidecars_before
    finally:
        panel.close()
        host.close()
        database.close()


def test_rewrite_files_returns_true_and_writes_database_only(app, tmp_path):
    """A database rewrite returns True and never touches the source JSON."""

    database, repository, root, images = _make_root_dataset(
        tmp_path, [["cat"]]
    )
    image = images[0]
    repository.ensure_category("spare")
    repository.ensure_category("obsolete")
    sidecars_before = json_snapshot(tmp_path)
    assert [row["name"] for row in repository.category_counts()] == [
        "cat",
        "spare",
        "obsolete",
    ]

    host = _PanelHost(images, repository=repository, dataset_root=root)
    panel = LabelManagerPanel(host)
    try:
        panel.set_editing_enabled(True)
        panel.ensure_built()

        # Renaming an empty category row writes the database.
        assert (
            panel._rewrite_files([str(image)], {"spare": "renamed"}, set())
            is True
        )
        assert [row["name"] for row in repository.category_counts()] == [
            "cat",
            "renamed",
            "obsolete",
        ]

        # Deleting an empty category row writes the database.
        assert (
            panel._rewrite_files([str(image)], {}, {"obsolete"}) is True
        )
        assert [row["name"] for row in repository.category_counts()] == [
            "cat",
            "renamed",
        ]

        # The image's objects are untouched and no source JSON was written or
        # added (the legacy sidecar list and hashes are identical).
        assert _db_labels(repository, image) == ["cat"]
        assert json_snapshot(tmp_path) == sidecars_before
    finally:
        panel.close()
        host.close()
        database.close()
