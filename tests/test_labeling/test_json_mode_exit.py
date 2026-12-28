"""T29 Batch 2: the core JSON annotation mode is gone (DB-only).

These tests pin the new boundary:

* without a dataset, load/save/delete fail explicitly and never write JSON;
* X-AnyLabeling JSON is input-only: Open File, Recent and ``--filename``
  explain that and never create a dataset/JSON-mode state;
* ``import_image_folder`` no longer accepts ``auto_db`` and the main CLI no
  longer accepts ``--output``;
* Save As / Change Output Dir actions, menus, shortcuts and settings are
  removed; the main app only saves to the dataset database;
* legacy XLABEL folders and Import Project still build a database read-only;
* DB save/attributes/delete-to-trash never create or rewrite source JSON;
* T31 inbox/destination entry points keep working.
"""

import copy
import inspect
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtTest, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.inbox import inbox_root
from anylabeling.views.labeling import file_session as file_session_module
from anylabeling.views.labeling.file_session import FileSession
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.settings.schema import (
    SETTINGS_KEYS,
    defaults_map,
    fields_for_primary,
    load_template_config,
)
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    load_annotation,
    login_operator,
    open_dataset_image,
    sha256_file,
    write_image,
    write_xlabel_json,
)


@pytest.fixture
def make_window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    config_file = tmp_path / "config.yaml"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(app_config, "current_config_file", str(config_file))
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    created = []

    def create(filename=None):
        window = MainWindow(
            app,
            config=copy.deepcopy(load_template_config()),
            filename=filename,
        )
        window.resize(1600, 1000)
        window.show()
        app.processEvents()
        created.append(window)
        return window

    yield create
    for window in reversed(created):
        view = window.labeling_widget.view
        try:
            view.dirty = False
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        window.close()
        app.removeEventFilter(view)
        window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def window(make_window):
    return make_window()


def _rect(label, x, shape_id=None):
    shape = Shape(label=label, shape_type="rectangle")
    shape.points = [
        QtCore.QPointF(x, 20),
        QtCore.QPointF(x + 40, 20),
        QtCore.QPointF(x + 40, 60),
        QtCore.QPointF(x, 60),
    ]
    if shape_id is not None:
        shape.other_data["shape_id"] = shape_id
    shape.close()
    return shape


def _legacy_shapes():
    return [
        {
            "label": "cat",
            "points": [[10, 10], [50, 10], [50, 50], [10, 50]],
            "shape_type": "rectangle",
            "flags": {"occluded": True},
            "group_id": 2,
            "description": "old",
            "difficult": True,
            "attributes": {"color": "red"},
            "kie_linking": [[0, 1]],
            "shape_id": "s1",
        },
        {
            "label": "dog",
            "points": [[60, 10], [100, 10], [100, 50], [60, 50]],
            "shape_type": "rectangle",
            "flags": {},
            "group_id": None,
            "description": "",
            "difficult": False,
            "attributes": {},
            "kie_linking": [],
            "shape_id": "s2",
        },
    ]


def _legacy_annotation(image_name, shapes=None, **overrides):
    data = {
        "version": "4.3.2",
        "flags": {"blurry": True},
        "shapes": _legacy_shapes() if shapes is None else shapes,
        "imagePath": image_name,
        "imageData": None,
        "imageHeight": 64,
        "imageWidth": 64,
        "tags": ["defect", "reviewed"],
        "description": "legacy description",
        "split": "train",
        "author": "legacy-author",
        "modified_at": "2026-01-02T03:04:05Z",
        "relations": [
            {
                "subject_id": "s1",
                "object_id": "s2",
                "label": "near",
                "score": 0.5,
            }
        ],
    }
    data.update(overrides)
    return data


def _write_legacy_folder(root, second=False):
    root = Path(root)
    write_image(root / "a.png", (64, 64), (255, 255, 255))
    write_xlabel_json(root / "a.json", _legacy_annotation("a.png"))
    if second:
        write_image(root / "b.png", (64, 64), (200, 200, 200))
        write_xlabel_json(
            root / "b.json",
            _legacy_annotation(
                "b.png",
                shapes=[
                    {
                        "label": "bike",
                        "points": [[5, 5], [40, 5], [40, 40], [5, 40]],
                        "shape_type": "rectangle",
                        "shape_id": "b-shape",
                    }
                ],
                relations=[],
            ),
        )
    return root


def _hint_message():
    return (
        "Only image files can be opened directly; %s is not an image. "
        "X-AnyLabeling JSON files are input-only: import them with "
        "File → Import Project (X-AnyLabeling), a folder import, or "
        "an upload entry."
    )


def test_actions_without_dataset_fail_and_write_no_json(
    window, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    image_path = write_image(tmp_path / "loose.png")
    errors = []
    monkeypatch.setattr(
        view,
        "error_message",
        lambda title, message: errors.append((title, message)),
    )
    # Auto-save/attribution must not block on the operator login dialog.
    login_operator(view)

    assert view.dataset_repository is None
    assert view.load_file(str(image_path)) is False
    assert (
        view.statusBar().currentMessage()
        == view.tr("Open a dataset before opening images.")
    )
    assert view.filename is None
    assert view.image_path is None
    assert view.image_data is None
    assert view.dataset_root is None

    label_path = image_path.with_suffix(".json")
    assert view.save_labels(str(label_path)) is False
    assert errors[-1] == (
        "Error saving label data",
        "Open a dataset before saving annotations.",
    )
    assert view.save_file() is False
    assert (
        view.statusBar().currentMessage()
        == view.tr("Open a dataset before saving annotations.")
    )
    assert view._save_file(str(label_path)) is False
    assert (
        view.statusBar().currentMessage()
        == view.tr("Open a dataset before saving annotations.")
    )

    assert view.save_attributes([_rect("cat", 20)]) is False
    assert errors[-1] == (
        "Error saving label data",
        "Open a dataset before saving annotations.",
    )

    assert view.delete_file() is False
    assert (
        view.statusBar().currentMessage()
        == view.tr("No dataset image is open.")
    )
    assert view.delete_image_file() is False
    assert (
        view.statusBar().currentMessage()
        == view.tr("No dataset image is open.")
    )

    assert not label_path.exists()
    assert not (tmp_path / "xanylabeling.db").exists()
    assert image_path.is_file()


def test_json_input_rejected_by_open_file_and_recent(
    window, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    json_path = write_xlabel_json(
        tmp_path / "labels.json", _legacy_annotation("image.png")
    )
    before = sha256_file(json_path)
    seen = {}

    def fake_choose(parent, title, directory, filters):
        seen.update(title=title, filters=filters)
        return str(json_path)

    monkeypatch.setattr(
        file_session_module, "choose_open_file", fake_choose
    )
    assert view.open_file() is False
    message = view.statusBar().currentMessage()
    assert message == _hint_message() % "labels.json"
    assert "*.json" not in seen["filters"]
    assert "*.png" in seen["filters"]
    assert seen["title"].endswith("Choose Image File")

    assert view.load_recent(str(json_path)) is False
    assert view.statusBar().currentMessage() == _hint_message() % "labels.json"

    # No JSON-mode state, dataset, or file was created.
    assert view.dataset_repository is None
    assert view.dataset_root is None
    assert view.filename is None
    assert view.image_path is None
    assert view.label_file is None
    assert not (tmp_path / "xanylabeling.db").exists()
    assert sha256_file(json_path) == before
    assert sorted(path.name for path in tmp_path.glob("*.json")) == [
        "labels.json"
    ]
    assert not list(tmp_path.glob("*.db"))


def test_startup_filename_json_is_rejected_without_dataset(
    make_window, tmp_path
):
    json_path = write_xlabel_json(
        tmp_path / "labels.json", _legacy_annotation("image.png")
    )
    before = sha256_file(json_path)

    window = make_window(filename=str(json_path))
    app = QtWidgets.QApplication.instance()
    QtTest.QTest.qWait(100)
    app.processEvents()
    view = window.labeling_widget.view

    assert view.filename is None
    assert view.image_path is None
    assert view.label_file is None
    assert view.dataset_repository is None
    assert view.dataset_root is None
    assert (
        view.statusBar().currentMessage()
        == _hint_message() % "labels.json"
    )
    assert not (tmp_path / "xanylabeling.db").exists()
    assert sha256_file(json_path) == before
    assert sorted(path.name for path in tmp_path.glob("*.json")) == [
        "labels.json"
    ]
    assert not list(tmp_path.glob("*.db"))


def test_import_image_folder_rejects_auto_db_argument(window, tmp_path):
    view = window.labeling_widget.view
    folder = tmp_path / "images"
    write_image(folder / "a.png")

    with pytest.raises(TypeError):
        view.import_image_folder(str(folder), auto_db=False)
    assert not (folder / "xanylabeling.db").exists()
    with pytest.raises(TypeError):
        FileSession(view).import_image_folder(str(folder), auto_db=False)
    assert not (folder / "xanylabeling.db").exists()

    assert "auto_db" not in inspect.signature(
        LabelingWidget.import_image_folder
    ).parameters
    assert "auto_db" not in inspect.signature(
        FileSession.import_image_folder
    ).parameters

    # The remaining signature still opens the folder as a dataset.
    view.import_image_folder(str(folder))
    assert (folder / "xanylabeling.db").is_file()
    assert view.dataset_repository is not None


def test_main_cli_rejects_output_option(monkeypatch, capsys):
    from anylabeling import app as app_module

    monkeypatch.setattr(
        sys, "argv", ["anylabeling", "--output=out.json"]
    )
    with pytest.raises(SystemExit) as exit_info:
        app_module.main()
    assert exit_info.value.code == 2
    assert (
        "unrecognized arguments: --output=out.json"
        in capsys.readouterr().err
    )


_REMOVED_MAIN_APP_ACTIONS = ("save_as", "change_output_dir")
_REMOVED_MAIN_APP_ACTION_TEXTS = ("Save As", "Change Output Dir")
_REMOVED_MAIN_APP_METHODS = (
    "save_file_as",
    "save_file_dialog",
    "change_output_dir_dialog",
)
_REMOVED_MAIN_APP_SHORTCUTS = ("save_as", "save_to")
_REMOVED_MAIN_APP_SHORTCUT_TEXT = "Ctrl+Shift+S"

# Tokens that only existed for the main-app Save As / Change Output Dir
# actions.  Point-cloud keeps its own ``save_as`` in a separate module.
_REMOVED_SOURCE_TOKENS = {
    "views/labeling/actions/builder.py": (
        "save_as",
        "change_output_dir",
        "Save As",
        "Change Output Dir",
        "Change where annotations are loaded/saved",
        "save-as",
    ),
    "views/labeling/actions/menus.py": ("save_as", "change_output_dir"),
    "views/labeling/label_widget.py": (
        "save_file_as",
        "save_file_dialog",
        "change_output_dir_dialog",
    ),
    "views/labeling/file_session.py": (
        "save_file_as",
        "save_file_dialog",
        "change_output_dir_dialog",
        "Save As is not available",
        "output directory is not available",
    ),
    "views/labeling/settings/schema.py": (
        "save_as",
        "save_to",
        "Save As",
        "Save To",
    ),
    "views/labeling/settings/runtime_applier.py": (
        "save_as",
        "save_to",
        "change_output_dir",
    ),
    "views/labeling/settings/dialog.py": (
        "save_as",
        "save_to",
        "Save labels to another file.",
        "Change the output directory.",
    ),
    "configs/xanylabeling_config.yaml": (
        "save_as",
        "save_to",
        "Ctrl+Shift+S",
    ),
}


def test_save_as_and_change_output_dir_are_removed(window):
    """T29 close: the DB-only main app has no Save As or output directory."""

    view = window.labeling_widget.view
    actions = view.actions

    # 1. No dead action, menu entry, method or shortcut binding remains.
    for name in _REMOVED_MAIN_APP_ACTIONS:
        assert not hasattr(actions, name), name
    for name in _REMOVED_MAIN_APP_METHODS:
        assert not hasattr(view, name), name
        assert not hasattr(FileSession, name), name

    file_menu_texts = [
        action.text()
        for action in view.menus.file.actions()
        if not action.isSeparator()
    ]
    assert "Save" in file_menu_texts
    assert "Save Automatically" in file_menu_texts
    assert "Save With Image Data" in file_menu_texts
    for text in _REMOVED_MAIN_APP_ACTION_TEXTS:
        assert text not in file_menu_texts

    window_action_texts = {
        action.text() for action in window.findChildren(QtGui.QAction)
    }
    assert not (set(_REMOVED_MAIN_APP_ACTION_TEXTS) & window_action_texts)
    bound_shortcuts = {
        action.shortcut().toString()
        for action in window.findChildren(QtGui.QAction)
        if not action.shortcut().isEmpty()
    }
    assert _REMOVED_MAIN_APP_SHORTCUT_TEXT not in bound_shortcuts

    # 2. The remaining registry order and the shape-present gate are intact.
    assert actions.file_menu_actions == (
        actions.open,
        actions.open_video,
        actions.open_dir,
        actions.save,
        actions.close,
    )
    assert actions.on_shapes_present == (actions.delete,)

    # 3. Shortcut config, template and settings schema no longer expose them.
    shortcuts = view._config["shortcuts"]
    for key in _REMOVED_MAIN_APP_SHORTCUTS:
        assert key not in shortcuts, key
    assert shortcuts["save"] == "Ctrl+S"
    template = load_template_config()
    for key in _REMOVED_MAIN_APP_SHORTCUTS:
        assert key not in template["shortcuts"], key
        assert f"shortcuts.{key}" not in SETTINGS_KEYS
    defaults = defaults_map()
    assert defaults["shortcuts.save"] == "Ctrl+S"
    for key in _REMOVED_MAIN_APP_SHORTCUTS:
        assert f"shortcuts.{key}" not in defaults
    shortcut_labels = {
        field.label for field in fields_for_primary("Shortcuts")
    }
    assert "Save" in shortcut_labels
    assert not ({"Save As", "Save To"} & shortcut_labels)


def test_save_as_and_change_output_dir_symbols_are_removed_from_sources():
    source_root = Path(__file__).resolve().parents[2] / "anylabeling"
    for relative_path, tokens in _REMOVED_SOURCE_TOKENS.items():
        source = (source_root / relative_path).read_text(encoding="utf-8")
        for token in tokens:
            assert token not in source, f"{token!r} still in {relative_path}"


def test_legacy_xlabel_folder_import_creates_dataset_without_rewriting_json(
    window, tmp_path
):
    folder = _write_legacy_folder(tmp_path / "legacy")
    before = json_snapshot(folder)
    image_path = folder / "a.png"
    view = window.labeling_widget.view

    view.import_image_folder(str(folder))

    assert (folder / "xanylabeling.db").is_file()
    repository = view.dataset_repository
    assert repository is not None
    assert view.dataset_root == str(folder.resolve())
    assert view.filename == str(image_path)
    rows = repository.image_summaries()
    assert [row["rel_path"] for row in rows] == ["a.png"]
    annotation = repository.load_annotation(rows[0]["id"])
    assert annotation.relations == [
        {
            "subject_id": "s1",
            "object_id": "s2",
            "label": "near",
            "score": 0.5,
        }
    ]
    assert annotation.tags == ["defect", "reviewed"]
    assert annotation.flags == {"blurry": True}
    assert annotation.description == "legacy description"
    assert annotation.split == "train"
    assert annotation.editor == "legacy-author"
    assert annotation.modified_at == "2026-01-02T03:04:05Z"
    shapes = {shape["label"]: shape for shape in annotation.shapes}
    assert set(shapes) == {"cat", "dog"}
    assert shapes["cat"]["attributes"] == {"color": "red"}
    assert shapes["cat"]["flags"] == {"occluded": True}
    assert shapes["cat"]["group_id"] == 2
    assert shapes["cat"]["difficult"] is True
    assert shapes["cat"]["kie_linking"] == [[0, 1]]
    assert shapes["cat"]["shape_id"] == "s1"

    # The source JSON files are read-only input for the importer.
    assert json_snapshot(folder) == before


def test_import_project_path_still_accepts_xlabel_json_input(
    window, tmp_path, monkeypatch
):
    folder = _write_legacy_folder(tmp_path / "project", second=True)
    before = json_snapshot(folder)
    view = window.labeling_widget.view
    monkeypatch.setattr(
        file_session_module,
        "choose_directory",
        lambda parent, title, directory: str(folder),
    )
    captured = []

    def fake_information(parent, title, text, *args, **kwargs):
        captured.append((title, text))
        return QtWidgets.QMessageBox.StandardButton.Ok

    monkeypatch.setattr(
        QtWidgets.QMessageBox, "information", fake_information
    )

    view.import_project_dialog()

    assert (folder / "xanylabeling.db").is_file()
    repository = view.dataset_repository
    assert repository is not None
    assert view.dataset_root == str(folder.resolve())
    rows = repository.image_summaries()
    assert [row["rel_path"] for row in rows] == ["a.png", "b.png"]
    assert len(repository.load_annotation(rows[0]["id"]).shapes) == 2
    assert [
        shape["label"]
        for shape in repository.load_annotation(rows[1]["id"]).shapes
    ] == ["bike"]
    assert captured and captured[0][0] == "Import Project"
    assert "Images: 2" in captured[0][1]
    assert "Labeled: 2" in captured[0][1]
    assert json_snapshot(folder) == before


def test_database_save_and_attributes_leave_source_json_untouched(
    window, tmp_path
):
    folder = _write_legacy_folder(tmp_path / "legacy")
    image_path = folder / "a.png"
    before = json_snapshot(folder)
    view = window.labeling_widget.view
    view.import_image_folder(str(folder))
    login_operator(view)

    assert [shape.label for shape in view.canvas.shapes] == ["cat", "dog"]
    view.canvas.shapes[0].label = "tiger"
    # DB mode uses the image path as the save identity, never a sidecar.
    assert view.get_label_file() == str(image_path)
    assert view.save_file() is True
    first_saved = load_annotation(view, image_path)
    assert [shape["label"] for shape in first_saved.shapes] == [
        "tiger",
        "dog",
    ]
    assert first_saved.editor == "tester"
    assert first_saved.modified_at

    view.canvas.shapes[0].attributes = {"color": "blue"}
    assert view.save_attributes(view.canvas.shapes)

    saved = load_annotation(view, image_path)
    assert [shape["label"] for shape in saved.shapes] == ["tiger", "dog"]
    assert saved.shapes[0]["attributes"] == {"color": "blue"}
    assert saved.tags == ["defect", "reviewed"]
    assert saved.editor == "tester"
    assert saved.modified_at

    assert json_snapshot(folder) == before
    assert not (folder / "cat.json").exists()
    assert not (folder / "dog.json").exists()


def test_database_delete_moves_image_to_recycle_bin_without_touching_json(
    window, tmp_path, monkeypatch
):
    folder = _write_legacy_folder(tmp_path / "legacy", second=True)
    before = json_snapshot(folder)
    view = window.labeling_widget.view
    view.import_image_folder(str(folder))
    login_operator(view)
    repository = view.dataset_repository
    assert repository is not None
    first_id = repository.find_image("a.png")["id"]
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes,
    )

    assert view.delete_file() is True

    assert not (folder / "a.png").exists()
    assert (folder / ".trash" / str(first_id) / "a.png").is_file()
    assert repository.find_image("a.png") is None
    assert [row["rel_path"] for row in repository.image_summaries()] == [
        "b.png"
    ]
    assert [row["rel_path"] for row in repository.list_trash()] == ["a.png"]
    assert view.filename == str(folder / "b.png")

    # The legacy JSON sidecar remains input-only and unchanged.
    assert (folder / "a.json").is_file()
    assert json_snapshot(folder) == before


def test_t31_inbox_still_opens(window, tmp_path):
    view = window.labeling_widget.view
    view.open_inbox()
    QtTest.QTest.qWait(100)
    QtWidgets.QApplication.processEvents()

    root = Path(inbox_root())
    assert (root / "xanylabeling.db").is_file()
    assert view.dataset_repository is not None
    assert view.dataset_root == str(root.resolve())


def test_external_image_still_uses_t31_destination_flow(
    window, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    image_path = write_image(tmp_path / "outside.png")
    asked = []

    def fake_destination(self, files):
        asked.append(list(files))
        return None

    monkeypatch.setattr(
        FileSession, "_ask_import_destination", fake_destination
    )

    assert view.open_external_file(str(image_path)) is False
    assert asked == [[str(image_path)]]
    assert view.statusBar().currentMessage() == view.tr("Import cancelled.")
    assert view.dataset_repository is None
    assert not (tmp_path / "xanylabeling.db").exists()
    assert not image_path.with_suffix(".json").exists()
