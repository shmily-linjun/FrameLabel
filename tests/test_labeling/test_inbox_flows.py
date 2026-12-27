"""T31 UI flows: default inbox, import destinations and inbox transfers.

The tests drive the real ``MainWindow``/``LabelingWidget`` against temporary
datasets and a temporary platform database, so no user data or machine-level
``platform.db`` is touched.  Image creation is synchronous where the flow is
synchronous (transfers) and waits for the background import job otherwise.
"""

import copy
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.image_import import sha256_file
from anylabeling.services.dataset.inbox import (
    INBOX_DISPLAY_NAME,
    inbox_db_path,
    inbox_root,
    is_inbox_path,
)
from anylabeling.services.dataset.inbox_transfer import (
    execute_inbox_transfer,
    list_transfers,
    plan_inbox_transfer,
)
from anylabeling.services.dataset.registry import RegistryStore
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.training.dataset.view import KEPT_SPLITS
from anylabeling.views.labeling.file_list.constants import FILE_COL_NAME
from anylabeling.views.labeling.file_session import FileSession
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.widgets.import_destination_dialog import (
    ImportDestinationDialog,
)
from anylabeling.views.labeling.widgets.inbox_ledger_dialog import (
    InboxLedgerDialog,
)
from anylabeling.views.labeling.widgets.inbox_transfer_dialog import (
    InboxTransferDialog,
)
from anylabeling.views.mainwindow import MainWindow


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def registry(tmp_path):
    """Isolated platform DB + dataset registry for every test."""

    return RegistryStore(db_path=str(tmp_path / "platform.db"))


@pytest.fixture
def make_window(tmp_path, monkeypatch, registry):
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
    # Injected before the window is built so the startup ``--filename`` path
    # already sees the temporary registry.
    monkeypatch.setattr(
        MainWindow, "_dataset_registry", lambda self: registry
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
            panel = getattr(view, "evaluation_panel", None)
            if panel is not None:
                panel.shutdown()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        window.close()
        app.removeEventFilter(view)
        window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def window(make_window):
    return make_window()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _same_path(first, second):
    return os.path.normcase(os.path.abspath(str(first))) == os.path.normcase(
        os.path.abspath(str(second))
    )


def _write_image(path, color=(255, 255, 255)):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QtGui.QImage(
        QtCore.QSize(8, 8), QtGui.QImage.Format.Format_RGB32
    )
    image.fill(QtGui.QColor(*color))
    assert image.save(str(path))
    return path


def _sha(path):
    return sha256_file(str(path))


def _rect_shape(label="bolt"):
    shape = Shape(label=label, shape_type="rectangle")
    shape.points = [
        QtCore.QPointF(1, 1),
        QtCore.QPointF(6, 1),
        QtCore.QPointF(6, 6),
        QtCore.QPointF(1, 6),
    ]
    shape.close()
    return shape


def _annotation(label="bolt", tags=("reviewed",), description="from inbox"):
    return ImageAnnotation(
        shapes=[_rect_shape(label).to_dict()],
        flags={"blur": True},
        tags=list(tags),
        description=description,
        split="none",
        extra={"origin": "inbox"},
    )


def _wait_until(predicate, timeout_ms=8000):
    app = QtWidgets.QApplication.instance()
    elapsed = QtCore.QElapsedTimer()
    elapsed.start()
    while elapsed.elapsed() < timeout_ms:
        if app is not None:
            app.processEvents()
        if predicate():
            return True
        QtCore.QThread.msleep(5)
    if app is not None:
        app.processEvents()
    return bool(predicate())


def _make_dataset(root, name, images=(), annotations=None):
    """Create a dataset database at ``root`` with optional images/rows."""

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
    repository = DatasetRepository(database)
    try:
        image_ids = {}
        for file_name, color in images:
            image = _write_image(root / file_name, color)
            image_ids[file_name] = repository.add_image(
                file_name,
                width=8,
                height=8,
                content_sha256=_sha(image),
            )
        for file_name, spec in (annotations or {}).items():
            repository.save_annotation(
                image_ids[file_name],
                spec["annotation"],
                editor=spec.get("editor", "bob"),
                modified_at=spec.get(
                    "modified_at", "2026-12-20T00:00:00Z"
                ),
            )
    finally:
        database.close()
    return root


def _seed_inbox(view, files, annotations=None):
    """Write ``files`` into the open inbox, add rows and annotations."""

    root = Path(inbox_root())
    repository = view.dataset_repository
    assert repository is not None
    images = {}
    for file_name, color in files:
        image = _write_image(root / file_name, color)
        image_id = repository.add_image(
            file_name, width=8, height=8, content_sha256=_sha(image)
        )
        images[file_name] = image_id
    for file_name, spec in (annotations or {}).items():
        repository.save_annotation(
            images[file_name],
            spec["annotation"],
            editor=spec.get("editor", "alice"),
            modified_at=spec.get("modified_at", "2026-12-27T00:00:00Z"),
        )
    view.import_image_folder(str(root))
    return images


def _read_dataset(root):
    """Return ``(rows, annotations_by_rel_path, category_names)``."""

    database = DatasetDatabase.open(Path(root) / "xanylabeling.db")
    try:
        repository = DatasetRepository(database)
        rows = repository.list_images()
        annotations = {
            row["rel_path"]: repository.load_annotation(row["id"])
            for row in rows
        }
        categories = [
            entry["name"] for entry in repository.list_categories()
        ]
        return rows, annotations, categories
    finally:
        database.close()


def _json_files(*roots):
    found = []
    for root in roots:
        base = Path(root)
        if base.exists():
            found.extend(
                str(path)
                for path in base.rglob("*.json")
                if ".trash" not in path.parts
            )
    return found


def _drive_destination(monkeypatch, choice="cancel"):
    """Patch the destination dialog's event loop and select ``choice``.

    ``choice`` is ``"cancel"``, ``"default"``, or ``(kind, root)``.
    Returns a dict capturing the dialog, its default row and all rows.
    """

    captured = {}

    def fake_exec(dialog):
        captured["dialog"] = dialog
        captured["default"] = dialog.selected_target()
        captured["rows"] = [
            dialog.list_widget.item(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            for row in range(dialog.list_widget.count())
        ]
        if choice == "cancel":
            return QtWidgets.QDialog.DialogCode.Rejected
        if choice != "default":
            kind, root = choice
            assert dialog.select_target(kind, root), (kind, root)
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ImportDestinationDialog, "exec", fake_exec)
    return captured


def _drive_transfer(
    monkeypatch, *, target_db_path=None, mode="move", cancel=False
):
    captured = {}

    def fake_exec(dialog):
        captured["dialog"] = dialog
        if target_db_path is not None:
            assert dialog.select_target(db_path=str(target_db_path))
        dialog.set_mode(mode)
        captured["target"] = dialog.selected_target()
        captured["mode"] = dialog.selected_mode()
        if cancel:
            return QtWidgets.QDialog.DialogCode.Rejected
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(InboxTransferDialog, "exec", fake_exec)
    return captured


def _capture_boxes(monkeypatch):
    captured = {"information": [], "warning": [], "critical": []}
    for kind in ("information", "warning", "critical"):
        monkeypatch.setattr(
            QtWidgets.QMessageBox,
            kind,
            lambda *args, _kind=kind, **kwargs: captured[_kind].append(
                (args[1], args[2])
            ),
        )
    return captured


def _context_action(widget, row, wanted, monkeypatch, *, trigger=True):
    """Open the row context menu and pick the action containing ``wanted``.

    With ``trigger=False`` the menu only records the available actions (the
    menu is dismissed without running the command).
    """

    captured = {}

    def fake_exec(menu, *args, **kwargs):
        captured["action"] = None
        captured["texts"] = [
            action.text()
            for action in menu.actions()
            if not action.isSeparator()
        ]
        for action in menu.actions():
            if wanted in action.text():
                captured["action"] = action
                return action if trigger else None
        return None

    monkeypatch.setattr(QtWidgets.QMenu, "exec", fake_exec)
    table = widget.file_list_widget
    table.itemAt = lambda point: table.item(row, FILE_COL_NAME)
    widget.files.pop_context_menu(QtCore.QPoint(0, 0))
    return captured


def _fake_operator(operator_id=7, name="alice"):
    return SimpleNamespace(
        session=SimpleNamespace(
            operator=SimpleNamespace(id=operator_id, name=name)
        ),
        current_operator_name=lambda: name,
    )


def _prepare_transfer(
    window,
    registry,
    tmp_path,
    *,
    inbox_files,
    inbox_annotations=None,
    project_files=(),
    project_annotations=None,
    project_name="Project A",
    folder="ProjectA",
):
    """Project dataset (registered) + open inbox seeded with images."""

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / folder,
        project_name,
        project_files,
        project_annotations,
    )
    registry.add_from_folder(str(project), display_name=project_name)
    view.open_inbox()
    image_ids = _seed_inbox(view, inbox_files, inbox_annotations)
    return view, project, image_ids


class _RecordingRegistry:
    """Delegates to a real temp RegistryStore while recording calls."""

    def __init__(self, real):
        self.real = real
        self.db_path = real.db_path
        self.calls = []

    def get_by_path(self, path):
        self.calls.append(("get_by_path", str(path)))
        return self.real.get_by_path(path)

    def list(self):
        self.calls.append(("list",))
        return self.real.list()

    def add_from_folder(self, folder, display_name=""):
        self.calls.append(("add_from_folder", str(folder), display_name))
        return self.real.add_from_folder(folder, display_name=display_name)

    def touch(self, uuid):
        self.calls.append(("touch", uuid))
        return self.real.touch(uuid)


# ---------------------------------------------------------------------------
# Destination dialog unit tests
# ---------------------------------------------------------------------------
def test_destination_dialog_defaults_to_inbox_without_current_dataset(window):
    view = window.labeling_widget.view
    files = ["C:/incoming/a.png", "C:/incoming/b.png"]
    projects = [
        {
            "kind": "project",
            "name": "Project A",
            "root": str(Path("C:/projects/A")),
            "db_path": str(Path("C:/projects/A/xanylabeling.db")),
        },
        {
            "kind": "project",
            "name": "Project B",
            "root": str(Path("C:/projects/B")),
            "db_path": str(Path("C:/projects/B/xanylabeling.db")),
        },
    ]
    dialog = ImportDestinationDialog(
        view,
        files=files,
        project_datasets=projects,
        current_dataset=None,
        inbox_target={
            "kind": "inbox",
            "name": INBOX_DISPLAY_NAME,
            "root": str(Path("C:/work/xanylabeling_data/inbox")),
            "db_path": str(Path("C:/work/xanylabeling_data/inbox/xanylabeling.db")),
        },
    )
    try:
        rows = [
            dialog.list_widget.item(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            for row in range(dialog.list_widget.count())
        ]
        assert [row["kind"] for row in rows] == ["inbox", "project", "project"]
        selected = dialog.selected_target()
        assert selected["kind"] == "inbox"
        assert selected["name"] == INBOX_DISPLAY_NAME
        assert "2" in dialog.files_label.text()
        assert "a.png" in dialog.files_label.text()
        # The dialog only reads paths: constructing it must not create the
        # inbox, and nothing was written to the platform database.
        assert not Path(inbox_root()).exists()
        assert dialog.select_target("project", str(Path("C:/projects/B")))
        assert dialog.selected_target()["name"] == "Project B"
        dialog.reject()
    finally:
        dialog.deleteLater()


def test_destination_dialog_defaults_to_current_dataset(window):
    view = window.labeling_widget.view
    current = {
        "kind": "current",
        "name": "Project A",
        "root": "C:/projects/A",
        "db_path": "C:/projects/A/xanylabeling.db",
    }
    projects = [
        {
            "kind": "project",
            "name": "Project A",
            "root": "C:/projects/A",
            "db_path": "C:/projects/A/xanylabeling.db",
        },
        {
            "kind": "project",
            "name": "Project B",
            "root": "C:/projects/B",
            "db_path": "C:/projects/B/xanylabeling.db",
        },
    ]
    dialog = ImportDestinationDialog(
        view,
        files=["C:/incoming/a.png"],
        project_datasets=projects,
        current_dataset=current,
        inbox_target={
            "kind": "inbox",
            "name": INBOX_DISPLAY_NAME,
            "root": "C:/work/xanylabeling_data/inbox",
            "db_path": "",
        },
    )
    try:
        rows = [
            dialog.list_widget.item(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            for row in range(dialog.list_widget.count())
        ]
        # Current first, then inbox, then other projects (current de-duped).
        assert [row["kind"] for row in rows] == ["current", "inbox", "project"]
        assert rows[2]["name"] == "Project B"
        assert dialog.selected_target()["kind"] == "current"
        dialog.reject()
    finally:
        dialog.deleteLater()


def test_destination_dialog_does_not_duplicate_open_inbox(window):
    view = window.labeling_widget.view
    inbox = {
        "kind": "inbox",
        "name": INBOX_DISPLAY_NAME,
        "root": "C:/work/xanylabeling_data/inbox",
        "db_path": "C:/work/xanylabeling_data/inbox/xanylabeling.db",
    }
    dialog = ImportDestinationDialog(
        view,
        files=["C:/incoming/a.png"],
        current_dataset=dict(inbox, kind="current", name=INBOX_DISPLAY_NAME),
        inbox_target=inbox,
        project_datasets=[],
    )
    try:
        rows = [
            dialog.list_widget.item(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            for row in range(dialog.list_widget.count())
        ]
        assert len(rows) == 1
        assert rows[0]["kind"] == "current"
        assert dialog.selected_target()["kind"] == "current"
        dialog.reject()
    finally:
        dialog.deleteLater()


def test_transfer_dialog_defaults_to_move_and_first_target(window):
    view = window.labeling_widget.view
    targets = [
        {
            "uuid": "u1",
            "db_path": "C:/projects/B/xanylabeling.db",
            "root_path": "C:/projects/B",
            "display_name": "Project B",
            "last_opened_at": "2026-12-27T10:00:00Z",
        },
        {
            "uuid": "u2",
            "db_path": "C:/projects/A/xanylabeling.db",
            "root_path": "C:/projects/A",
            "display_name": "Project A",
            "last_opened_at": "",
        },
    ]
    dialog = InboxTransferDialog(
        view,
        targets=targets,
        selected_count=2,
        selected_names=["a.png", "b.png"],
    )
    try:
        assert dialog.target_combo.count() == 2
        assert dialog.selected_target()["display_name"] == "Project B"
        assert dialog.selected_mode() == "move"
        assert "2" in dialog.selection_label.text()
        assert "a.png" in dialog.selection_label.text()
        assert dialog.select_target(
            db_path="C:/projects/A/xanylabeling.db"
        )
        assert dialog.selected_target()["display_name"] == "Project A"
        dialog.set_mode("copy")
        assert dialog.selected_mode() == "copy"
        assert dialog.copy_radio.isChecked()
        assert not dialog.move_radio.isChecked()
        dialog.set_mode("move")
        assert dialog.selected_mode() == "move"
        dialog.reject()
    finally:
        dialog.deleteLater()


# ---------------------------------------------------------------------------
# Startup / open inbox
# ---------------------------------------------------------------------------
def test_startup_does_not_open_or_materialize_inbox(window):
    view = window.labeling_widget.view
    app = QtWidgets.QApplication.instance()
    for _ in range(3):
        app.processEvents()
    assert view.dataset_repository is None
    assert view.filename is None
    assert not Path(inbox_root()).exists()
    assert not Path(inbox_db_path()).exists()

    file_labels = [
        action.text()
        for action in view.menus.file.actions()
        if not action.isSeparator()
    ]
    assert view.tr("Open Inbox") in file_labels
    assert view.tr("Import Files…") in file_labels
    assert view.tr("Inbox Transfer Ledger…") in file_labels
    assert view.tr("Import Files…") == view.actions.import_files.text()
    assert view.tr("Open Inbox") == view.actions.open_inbox.text()
    assert (
        view.tr("Inbox Transfer Ledger…")
        == view.actions.inbox_ledger.text()
    )


def test_open_inbox_creates_opens_and_registers_empty_inbox(
    window, registry, monkeypatch
):
    view = window.labeling_widget.view
    recorder = _RecordingRegistry(registry)
    view.dataset_registry = recorder
    errors = []
    monkeypatch.setattr(
        view, "error_message", lambda title, message: errors.append((title, message))
    )

    view.actions.open_inbox.trigger()

    assert errors == []
    assert view.dataset_root is not None
    assert _same_path(view.dataset_root, inbox_root())
    assert Path(inbox_db_path()).is_file()
    assert is_inbox_path(view.dataset_root)
    assert view.dataset_repository is not None
    assert view.file_list_widget.count() == 0
    assert view.filename is None
    # The record shows the registry was passed through and the inbox added.
    added = [
        call for call in recorder.calls if call[0] == "add_from_folder"
    ]
    assert added and _same_path(added[0][1], inbox_root())
    entry = registry.get_by_path(inbox_db_path())
    assert entry is not None
    assert entry.display_name == INBOX_DISPLAY_NAME
    assert entry.last_opened_at
    uuid_before = entry.uuid

    # Opening again is idempotent: same database, one registry row.
    view.open_inbox()
    entries = [
        item
        for item in registry.list()
        if _same_path(item.db_path, inbox_db_path())
    ]
    assert len(entries) == 1
    assert entries[0].uuid == uuid_before
    assert view.file_list_widget.count() == 0
    assert errors == []


# ---------------------------------------------------------------------------
# No dataset: single-image entries route through the destination dialog
# ---------------------------------------------------------------------------
def test_open_file_chooses_inbox_and_imports(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    source = _write_image(tmp_path / "incoming" / "a.png", (200, 10, 10))
    _write_image(tmp_path / "incoming" / "z_other.png", (1, 2, 3))
    captured = _drive_destination(monkeypatch, ("inbox", None))
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "inbox"
    assert [row["kind"] for row in captured["rows"]] == ["inbox"]
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.image_data is not None
    )
    rows = view.dataset_repository.list_images()
    assert rows[0]["split"] == "none"
    assert rows[0]["rel_path"].endswith("a.png")
    assert view.filename.endswith("a.png")
    assert Path(view.filename).is_file()
    assert source.is_file()
    assert _json_files(inbox_root(), tmp_path / "incoming") == []
    # Only the inbox was materialized; the extra incoming file was ignored.
    assert [item.display_name for item in registry.list()] == [
        INBOX_DISPLAY_NAME
    ]


def test_open_file_chooses_project_dataset(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(tmp_path / "projects" / "A", "Project A")
    registry.add_from_folder(str(project), display_name="Project A")
    source = _write_image(tmp_path / "incoming" / "a.png", (200, 10, 10))
    captured = _drive_destination(monkeypatch, ("project", str(project)))
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "inbox"
    assert [row["kind"] for row in captured["rows"]] == [
        "inbox",
        "project",
    ]
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, project)
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.image_data is not None
    )
    rows, annotations, _categories = _read_dataset(project)
    assert rows[0]["split"] == "none"
    assert rows[0]["rel_path"].endswith("a.png")
    assert annotations[rows[0]["rel_path"]].split == "none"
    assert Path(view.filename).is_file()
    assert source.is_file()
    assert _json_files(project, tmp_path / "incoming") == []
    # Choosing a project dataset must not materialize the inbox.
    assert not Path(inbox_root()).exists()
    assert [item.display_name for item in registry.list()] == ["Project A"]


def test_open_file_cancel_has_no_side_effects(window, registry, tmp_path, monkeypatch):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    source = _write_image(tmp_path / "incoming" / "a.png", (200, 10, 10))
    captured = _drive_destination(monkeypatch, "cancel")
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "inbox"
    assert view.dataset_repository is None
    assert view.filename is None
    assert view.file_list_widget.count() == 0
    assert not Path(inbox_root()).exists()
    assert registry.list() == []
    assert _json_files(tmp_path / "incoming") == []
    assert source.is_file()


def test_import_files_multi_image_uses_one_destination(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    first = _write_image(tmp_path / "incoming" / "a.png", (200, 10, 10))
    second = _write_image(tmp_path / "incoming" / "b.png", (10, 200, 10))
    captured = _drive_destination(monkeypatch, ("inbox", None))
    monkeypatch.setattr(
        session_module,
        "choose_open_files",
        lambda *args, **kwargs: [str(first), str(second)],
    )

    view.import_files_dialog()

    assert captured["default"]["kind"] == "inbox"
    assert len(captured["rows"]) == 1
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 2
        and view.filename is not None
        and view.image_data is not None
    )
    rows = view.dataset_repository.list_images()
    assert {row["split"] for row in rows} == {"none"}
    assert sorted(Path(row["rel_path"]).name for row in rows) == [
        "a.png",
        "b.png",
    ]
    assert {Path(path).name for path in view.image_list} == {
        "a.png",
        "b.png",
    }
    assert view.filename in view.image_list
    assert _json_files(inbox_root(), tmp_path / "incoming") == []
    # Only the inbox target was created/registered.
    assert [item.display_name for item in registry.list()] == [
        INBOX_DISPLAY_NAME
    ]


def test_import_files_cancel_has_no_side_effects(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    first = _write_image(tmp_path / "incoming" / "a.png", (200, 10, 10))
    seen = _drive_destination(monkeypatch, "cancel")
    monkeypatch.setattr(
        session_module,
        "choose_open_files",
        lambda *args, **kwargs: [str(first)],
    )

    view.import_files_dialog()

    assert "dialog" in seen
    assert view.dataset_repository is None
    assert view.filename is None
    assert view.file_list_widget.count() == 0
    assert not Path(inbox_root()).exists()
    assert registry.list() == []
    assert _json_files(tmp_path / "incoming") == []
    assert first.is_file()


def test_load_recent_image_routes_through_destination(
    window, registry, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    source = _write_image(tmp_path / "incoming" / "recent.png", (40, 150, 90))

    _drive_destination(monkeypatch, "cancel")
    view.load_recent(str(source))
    assert view.dataset_repository is None
    assert not Path(inbox_root()).exists()
    assert registry.list() == []

    _drive_destination(monkeypatch, ("inbox", None))
    view.load_recent(str(source))
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.image_data is not None
    )
    assert view.filename.endswith("recent.png")
    assert source.is_file()
    assert _json_files(inbox_root(), tmp_path / "incoming") == []


def test_dropped_image_routes_through_destination(
    window, registry, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    source = _write_image(tmp_path / "incoming" / "drop.png", (120, 90, 200))

    _drive_destination(monkeypatch, "cancel")
    view.import_dropped_image_files([str(source)])
    assert view.dataset_repository is None
    assert not Path(inbox_root()).exists()
    assert registry.list() == []

    captured = _drive_destination(monkeypatch, ("inbox", None))
    view.import_dropped_image_files([str(source), "C:/not-an-image.txt"])
    assert captured["default"]["kind"] == "inbox"
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.image_data is not None
    )
    assert view.filename.endswith("drop.png")
    assert _json_files(inbox_root(), tmp_path / "incoming") == []


def test_startup_filename_cancel_keeps_no_half_loaded_state(
    make_window, registry, tmp_path, monkeypatch
):
    source = _write_image(tmp_path / "incoming" / "cli.png", (200, 120, 10))
    captured = _drive_destination(monkeypatch, "cancel")

    window = make_window(filename=str(source))

    assert _wait_until(lambda: "dialog" in captured)
    view = window.labeling_widget.view
    assert captured["default"]["kind"] == "inbox"
    assert view.dataset_repository is None
    assert view.filename is None
    assert view.file_list_widget.count() == 0
    assert not Path(inbox_root()).exists()
    assert registry.list() == []
    assert source.is_file()
    assert _json_files(tmp_path / "incoming") == []


def test_startup_filename_accepts_inbox_destination(
    make_window, registry, tmp_path, monkeypatch
):
    source = _write_image(tmp_path / "incoming" / "cli.png", (200, 120, 10))
    captured = _drive_destination(monkeypatch, ("inbox", None))

    window = make_window(filename=str(source))

    assert _wait_until(lambda: "dialog" in captured)
    view = window.labeling_widget.view
    assert captured["default"]["kind"] == "inbox"
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.image_data is not None
    )
    assert view.filename.endswith("cli.png")
    rows = view.dataset_repository.list_images()
    assert rows[0]["split"] == "none"
    assert _json_files(inbox_root(), tmp_path / "incoming") == []
    assert [item.display_name for item in registry.list()] == [
        INBOX_DISPLAY_NAME
    ]


# ---------------------------------------------------------------------------
# Current dataset open: locate inside, route outside
# ---------------------------------------------------------------------------
def test_open_file_existing_image_locates_without_destination(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10)), ("b.png", (20, 20, 20))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    assert _same_path(view.filename, project / "a.png")
    before = list(view.image_list)
    assert len(before) == 2

    monkeypatch.setattr(
        ImportDestinationDialog,
        "exec",
        lambda self: (_ for _ in ()).throw(
            AssertionError("destination dialog must not open")
        ),
    )
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(project / "b.png"),
    )
    view.open_file()

    assert _same_path(view.filename, project / "b.png")
    assert view.file_list_widget.currentRow() == 1
    assert list(view.image_list) == before
    assert view.image_data is not None
    assert _json_files(project) == []
    assert len(view.dataset_repository.list_images()) == 2

    # Open Recent for an image already inside the open dataset locates it too.
    view.load_recent(str(project / "a.png"))
    assert _same_path(view.filename, project / "a.png")
    assert view.file_list_widget.currentRow() == 0
    assert list(view.image_list) == before
    assert _json_files(project) == []


def test_dropped_registered_files_locate_first_without_dialog(
    window, registry, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10)), ("b.png", (20, 20, 20))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    monkeypatch.setattr(
        ImportDestinationDialog,
        "exec",
        lambda self: (_ for _ in ()).throw(
            AssertionError("destination dialog must not open")
        ),
    )

    view.import_dropped_image_files(
        [str(project / "b.png"), str(project / "a.png")]
    )

    assert _same_path(view.filename, project / "b.png")
    assert view.file_list_widget.count() == 2
    assert view.image_data is not None
    assert len(view.dataset_repository.list_images()) == 2
    assert _json_files(project) == []


def test_open_external_image_with_current_dataset_defaults_current(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    source = _write_image(tmp_path / "incoming" / "x.png", (200, 0, 0))
    captured = _drive_destination(monkeypatch, "default")
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "current"
    assert [row["kind"] for row in captured["rows"]] == [
        "current",
        "inbox",
    ]
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, project)
        and len(view.dataset_repository.list_images()) == 2
        and view.filename is not None
        and view.filename.endswith("x.png")
        and view.image_data is not None
    )
    rows, _annotations, _categories = _read_dataset(project)
    assert {Path(row["rel_path"]).name for row in rows} == {
        "a.png",
        "x.png",
    }
    assert {row["split"] for row in rows} == {"none"}
    assert source.is_file()
    assert not Path(inbox_root()).exists()
    assert _json_files(project, tmp_path / "incoming") == []
    assert [item.display_name for item in registry.list()] == ["Project A"]


def test_open_external_image_with_current_dataset_can_choose_inbox(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    source = _write_image(tmp_path / "incoming" / "x.png", (200, 0, 0))
    captured = _drive_destination(monkeypatch, ("inbox", None))
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "current"
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.filename.endswith("x.png")
        and view.image_data is not None
    )
    project_rows, _annotations, _categories = _read_dataset(project)
    assert len(project_rows) == 1
    inbox_rows = view.dataset_repository.list_images()
    assert inbox_rows[0]["split"] == "none"
    assert inbox_rows[0]["rel_path"].endswith("x.png")
    assert source.is_file()
    assert _json_files(project, inbox_root(), tmp_path / "incoming") == []
    assert {item.display_name for item in registry.list()} == {
        "Project A",
        INBOX_DISPLAY_NAME,
    }


def test_open_external_image_with_current_dataset_can_choose_other_project(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project_a = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    project_b = _make_dataset(
        tmp_path / "projects" / "B",
        "Project B",
        [("b.png", (20, 20, 20))],
    )
    registry.add_from_folder(str(project_a), display_name="Project A")
    registry.add_from_folder(str(project_b), display_name="Project B")
    view.import_image_folder(str(project_a))
    source = _write_image(tmp_path / "incoming" / "x.png", (200, 0, 0))
    captured = _drive_destination(
        monkeypatch, ("project", str(project_b))
    )
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "current"
    assert [row["kind"] for row in captured["rows"]] == [
        "current",
        "inbox",
        "project",
    ]
    assert captured["rows"][2]["name"] == "Project B"
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, project_b)
        and len(view.dataset_repository.list_images()) == 2
        and view.filename is not None
        and view.filename.endswith("x.png")
        and view.image_data is not None
    )
    b_rows = _read_dataset(project_b)[0]
    assert {Path(row["rel_path"]).name for row in b_rows} == {
        "b.png",
        "x.png",
    }
    a_rows = _read_dataset(project_a)[0]
    assert {Path(row["rel_path"]).name for row in a_rows} == {"a.png"}
    assert source.is_file()
    assert not Path(inbox_root()).exists()
    assert _json_files(project_a, project_b, tmp_path / "incoming") == []
    assert {item.display_name for item in registry.list()} == {
        "Project A",
        "Project B",
    }


def test_open_external_image_while_inbox_open_defaults_current_inbox(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.open_inbox()
    source = _write_image(
        tmp_path / "incoming" / "into_inbox.png", (200, 0, 0)
    )
    captured = _drive_destination(monkeypatch, "default")
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(source),
    )

    view.open_file()

    assert captured["default"]["kind"] == "current"
    assert captured["default"]["name"] == INBOX_DISPLAY_NAME
    # The open inbox is not listed a second time as a separate target.
    assert [row["kind"] for row in captured["rows"]] == [
        "current",
        "project",
    ]
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.filename.endswith("into_inbox.png")
        and view.image_data is not None
    )
    rows = view.dataset_repository.list_images()
    assert rows[0]["split"] == "none"
    assert rows[0]["rel_path"].endswith("into_inbox.png")
    assert len(_read_dataset(project)[0]) == 1
    assert source.is_file()
    assert _json_files(inbox_root(), project, tmp_path / "incoming") == []


def test_dropped_external_file_with_current_dataset_defaults_current(
    window, registry, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    source = _write_image(tmp_path / "incoming" / "d.png", (60, 70, 80))
    captured = _drive_destination(monkeypatch, "default")

    view.import_dropped_image_files([str(source)])

    assert captured["default"]["kind"] == "current"
    assert [row["kind"] for row in captured["rows"]] == [
        "current",
        "inbox",
    ]
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, project)
        and len(view.dataset_repository.list_images()) == 2
        and view.filename is not None
        and view.filename.endswith("d.png")
        and view.image_data is not None
    )
    assert source.is_file()
    assert not Path(inbox_root()).exists()
    assert _json_files(project, tmp_path / "incoming") == []


def test_import_files_external_with_current_dataset_defaults_current(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    first = _write_image(tmp_path / "incoming" / "x.png", (200, 0, 0))
    second = _write_image(tmp_path / "incoming" / "y.png", (0, 200, 0))
    captured = _drive_destination(monkeypatch, "default")
    monkeypatch.setattr(
        session_module,
        "choose_open_files",
        lambda *args, **kwargs: [str(first), str(second)],
    )

    view.import_files_dialog()

    assert captured["default"]["kind"] == "current"
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, project)
        and len(view.dataset_repository.list_images()) == 3
        and view.filename is not None
        and Path(view.filename).name in {"x.png", "y.png"}
        and view.image_data is not None
    )
    rows = view.dataset_repository.list_images()
    assert {Path(row["rel_path"]).name for row in rows} == {
        "a.png",
        "x.png",
        "y.png",
    }
    assert first.is_file() and second.is_file()
    assert not Path(inbox_root()).exists()
    assert _json_files(project, tmp_path / "incoming") == []


def test_external_file_inside_current_root_but_unregistered(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    extra = _write_image(project / "extra.png", (220, 10, 10))
    extra_hash = _sha(extra)
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))

    # Registering an untracked image inside the root is an external-file flow:
    # the destination dialog appears and the current dataset is the default.
    captured = _drive_destination(monkeypatch, "default")
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(extra),
    )
    view.open_file()

    assert captured["default"]["kind"] == "current"
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, project)
        and len(view.dataset_repository.list_images()) == 2
        and view.filename is not None
        and view.filename.endswith("extra.png")
        and view.image_data is not None
    )
    rows, _annotations, _categories = _read_dataset(project)
    assert {row["rel_path"] for row in rows} == {"a.png", "extra.png"}
    assert _sha(extra) == extra_hash
    assert list(project.glob("imported/**/extra.png")) == []
    assert not Path(inbox_root()).exists()
    assert _json_files(project) == []

    # A second untracked file may be sent to the inbox instead; the project
    # root and its database stay untouched.
    extra2 = _write_image(project / "extra2.png", (221, 10, 10))
    extra2_hash = _sha(extra2)
    _drive_destination(monkeypatch, ("inbox", None))
    monkeypatch.setattr(
        session_module,
        "choose_open_file",
        lambda *args, **kwargs: str(extra2),
    )
    view.open_file()
    assert _wait_until(
        lambda: view.dataset_repository is not None
        and _same_path(view.dataset_root, inbox_root())
        and len(view.dataset_repository.list_images()) == 1
        and view.filename is not None
        and view.filename.endswith("extra2.png")
        and view.image_data is not None
    )
    project_rows, _annotations, _categories = _read_dataset(project)
    assert {row["rel_path"] for row in project_rows} == {
        "a.png",
        "extra.png",
    }
    assert _sha(extra2) == extra2_hash
    inbox_rows = view.dataset_repository.list_images()
    assert inbox_rows[0]["split"] == "none"
    assert inbox_rows[0]["rel_path"].endswith("extra2.png")
    assert _json_files(project, inbox_root()) == []


def test_explicit_import_images_dialog_stays_direct(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    source = _write_image(tmp_path / "incoming" / "direct.png", (33, 33, 33))
    confirms = []
    monkeypatch.setattr(
        FileSession,
        "_confirm_image_import",
        lambda self, plan: confirms.append(plan) or True,
    )
    monkeypatch.setattr(
        ImportDestinationDialog,
        "exec",
        lambda self: (_ for _ in ()).throw(
            AssertionError("destination dialog must not open")
        ),
    )
    monkeypatch.setattr(
        session_module,
        "choose_open_files",
        lambda *args, **kwargs: [str(source)],
    )

    view.import_images_dialog()

    assert _wait_until(
        lambda: view.dataset_repository is not None
        and len(view.dataset_repository.list_images()) == 2
        and view.filename is not None
        and view.image_data is not None
    )
    assert confirms, "the explicit current-dataset import keeps its confirmation"
    rows = view.dataset_repository.list_images()
    assert {Path(row["rel_path"]).name for row in rows} == {
        "a.png",
        "direct.png",
    }
    assert _same_path(view.filename, project / "a.png")
    assert not Path(inbox_root()).exists()
    assert _json_files(project, tmp_path / "incoming") == []


# ---------------------------------------------------------------------------
# Inbox -> project dataset transfers
# ---------------------------------------------------------------------------
def test_context_menu_transfer_only_in_inbox(
    window, registry, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    project = _make_dataset(
        tmp_path / "projects" / "A",
        "Project A",
        [("a.png", (10, 10, 10))],
    )
    registry.add_from_folder(str(project), display_name="Project A")
    view.import_image_folder(str(project))
    captured = _context_action(
        view, 0, "Transfer to Project Dataset…", monkeypatch, trigger=False
    )
    assert captured["action"] is None
    assert (
        view.tr("Transfer to Project Dataset…") not in captured["texts"]
    )

    view.open_inbox()
    _seed_inbox(view, [("x.png", (99, 10, 10))])
    captured = _context_action(
        view, 0, "Transfer to Project Dataset…", monkeypatch, trigger=False
    )
    assert captured["action"] is not None
    assert (
        view.tr("Transfer to Project Dataset…") in captured["texts"]
    )


def test_transfer_move_via_context_menu_records_ledger(
    window, registry, tmp_path, monkeypatch
):
    view, project, image_ids = _prepare_transfer(
        window,
        registry,
        tmp_path,
        inbox_files=[("a.png", (200, 0, 0)), ("b.png", (0, 200, 0))],
        inbox_annotations={
            "a.png": {"annotation": _annotation(), "editor": "alice"}
        },
        project_files=[("keep.png", (5, 5, 5))],
    )
    view.operator_service = _fake_operator(operator_id=7, name="alice")
    target_db = project / "xanylabeling.db"
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="move")
    source_path = Path(inbox_root()) / "a.png"
    source_hash = _sha(source_path)
    old_list = list(view.image_list)
    assert [Path(path).name for path in old_list] == ["a.png", "b.png"]
    assert _same_path(view.filename, source_path)

    captured = _context_action(
        view, 0, "Transfer to Project Dataset…", monkeypatch
    )
    assert captured["action"] is not None

    # Target dataset: original image + moved image with annotation, tags,
    # ownership and categories; no JSON sidecars and split remains none.
    rows, annotations, categories = _read_dataset(project)
    assert {row["rel_path"] for row in rows} == {"a.png", "keep.png"}
    moved_annotation = annotations["a.png"]
    assert moved_annotation.split == "none"
    assert moved_annotation.split not in KEPT_SPLITS
    assert moved_annotation.tags == ["reviewed"]
    assert moved_annotation.editor == "alice"
    assert moved_annotation.flags == {"blur": True}
    assert moved_annotation.description == "from inbox"
    assert moved_annotation.shapes[0]["label"] == "bolt"
    assert moved_annotation.extra["origin"] == "inbox"
    transfer_extra = moved_annotation.extra["inbox_transfer"]
    assert transfer_extra["mode"] == "move"
    assert transfer_extra["source_rel_path"] == "a.png"
    assert transfer_extra["source_db_path"] == inbox_db_path()
    assert "bolt" in categories
    assert _sha(project / "a.png") == source_hash
    assert _json_files(project) == []

    # Inbox: moved row/file gone, neighbour selected and loaded.
    repository = view.dataset_repository
    assert repository.find_image("a.png") is None
    assert repository.find_image("b.png") is not None
    assert not source_path.exists()
    assert (Path(inbox_root()) / "b.png").is_file()
    assert view.file_list_widget.count() == 1
    assert _same_path(view.filename, Path(inbox_root()) / "b.png")
    assert view.image_data is not None
    assert _same_path(view.dataset_root, inbox_root())

    # Ledger records operator, source/target and mode.
    entries = list_transfers(
        platform_db_path=registry.db_path, source_db_path=inbox_db_path()
    )
    assert len(entries) == 1
    entry = entries[0]
    assert entry["mode"] == "move"
    assert entry["result"] == "moved"
    assert entry["source_rel_path"] == "a.png"
    assert entry["target_rel_path"] == "a.png"
    assert entry["operator_name"] == "alice"
    assert entry["operator_id"] == 7
    assert _same_path(entry["target_db_path"], target_db)
    assert entry["details"]["source_retained"] is False

    assert boxes["warning"] == []
    assert len(boxes["information"]) == 1
    summary = boxes["information"][0][1]
    assert "Target dataset: Project A" in summary
    assert "Moved: 1" in summary
    assert "Ledger entries: 1" in summary


def test_transfer_copy_keeps_source_and_records_copy(
    window, registry, tmp_path, monkeypatch
):
    view, project, _image_ids = _prepare_transfer(
        window,
        registry,
        tmp_path,
        inbox_files=[("a.png", (200, 0, 0))],
        inbox_annotations={
            "a.png": {"annotation": _annotation(), "editor": "alice"}
        },
    )
    target_db = project / "xanylabeling.db"
    view.operator_service = SimpleNamespace(
        session=SimpleNamespace(operator=None),
        current_operator_name=lambda: "",
    )
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="copy")
    source_path = Path(inbox_root()) / "a.png"
    source_hash = _sha(source_path)

    view.transfer_inbox_images([str(source_path)])

    rows, annotations, _categories = _read_dataset(project)
    assert [row["rel_path"] for row in rows] == ["a.png"]
    assert rows[0]["split"] == "none"
    assert annotations["a.png"].shapes[0]["label"] == "bolt"
    assert annotations["a.png"].tags == ["reviewed"]
    assert _sha(project / "a.png") == source_hash

    # The inbox keeps the active row, the file and its annotation.
    assert view.dataset_repository.find_image("a.png") is not None
    assert source_path.is_file()
    assert view.dataset_repository.load_annotation(
        view.dataset_repository.find_image("a.png")["id"]
    ).tags == ["reviewed"]
    assert view.file_list_widget.count() == 1
    assert _same_path(view.filename, source_path)
    assert _same_path(view.dataset_root, inbox_root())

    entries = list_transfers(
        platform_db_path=registry.db_path, source_db_path=inbox_db_path()
    )
    assert len(entries) == 1
    assert entries[0]["mode"] == "copy"
    assert entries[0]["result"] == "copied"
    assert entries[0]["source_rel_path"] == "a.png"
    assert entries[0]["target_rel_path"] == "a.png"
    # No logged-in operator: the ledger row keeps the transfer unattributed.
    assert entries[0]["operator_id"] is None
    assert entries[0]["operator_name"] == ""
    assert entries[0]["details"]["source_retained"] is True
    assert boxes["warning"] == []
    copy_summary = boxes["information"][0][1]
    assert "Copied: 1" in copy_summary
    assert "Moved: 0" in copy_summary
    assert "Ledger entries: 1" in copy_summary


def _conflict_transfer_setup(window, registry, tmp_path):
    target_annotation = _annotation(
        label="target-label", tags=("orig",), description="target"
    )
    inbox_annotation = _annotation(
        label="inbox-label", tags=("reviewed",), description="inbox"
    )
    return _prepare_transfer(
        window,
        registry,
        tmp_path,
        inbox_files=[("c.png", (77, 77, 77))],
        inbox_annotations={
            "c.png": {"annotation": inbox_annotation, "editor": "alice"}
        },
        project_files=[("c.png", (77, 77, 77))],
        project_annotations={
            "c.png": {"annotation": target_annotation, "editor": "bob"}
        },
    )


def test_conflict_dialog_buttons_return_skip_keep_or_cancel(
    window, monkeypatch
):
    view = window.labeling_widget.view
    conflicts = [
        SimpleNamespace(conflict_detail="路径冲突：c.png"),
        SimpleNamespace(conflict_detail="内容冲突：d.png"),
    ]
    seen = {}

    def make_exec(button_text):
        def fake_exec(box):
            seen["text"] = box.text()
            seen["info"] = box.informativeText()
            seen["buttons"] = [button.text() for button in box.buttons()]
            default = box.defaultButton()
            seen["default"] = default.text() if default is not None else ""
            for button in box.buttons():
                if button.text() == button_text:
                    button.click()
                    return 0
            raise AssertionError(
                "button %r not found in %r"
                % (button_text, seen["buttons"])
            )

        return fake_exec

    session = FileSession(view)
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "exec",
        make_exec(view.tr("Skip Conflicts")),
    )
    assert (
        session._ask_transfer_conflict_resolution(conflicts) == "skip"
    )
    assert "2" in seen["text"]
    assert "路径冲突" in seen["info"]
    assert "内容冲突" in seen["info"]
    assert len(seen["buttons"]) == 3
    assert set(seen["buttons"]) == {
        view.tr("Skip Conflicts"),
        view.tr("Keep Source as New Copy"),
        view.tr("Cancel"),
    }
    assert seen["default"] == view.tr("Cancel")

    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "exec",
        make_exec(view.tr("Keep Source as New Copy")),
    )
    assert (
        session._ask_transfer_conflict_resolution(conflicts)
        == "keep_source"
    )

    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "exec",
        make_exec(view.tr("Cancel")),
    )
    assert session._ask_transfer_conflict_resolution(conflicts) == "cancel"


def test_transfer_conflict_skip_keeps_target(
    window, registry, tmp_path, monkeypatch
):
    view, project, _image_ids = _conflict_transfer_setup(
        window, registry, tmp_path
    )
    target_db = project / "xanylabeling.db"
    target_hash = _sha(project / "c.png")
    choices = []
    monkeypatch.setattr(
        FileSession,
        "_ask_transfer_conflict_resolution",
        lambda self, conflicts: choices.append(list(conflicts)) or "skip",
    )
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="move")
    source_path = Path(inbox_root()) / "c.png"

    view.transfer_inbox_images([str(source_path)])

    assert choices and len(choices[0]) == 1
    assert choices[0][0].conflict in ("path", "content", "path_and_content")
    rows, annotations, _categories = _read_dataset(project)
    assert [row["rel_path"] for row in rows] == ["c.png"]
    assert annotations["c.png"].shapes[0]["label"] == "target-label"
    assert annotations["c.png"].tags == ["orig"]
    assert annotations["c.png"].editor == "bob"
    assert _sha(project / "c.png") == target_hash
    assert sorted(path.name for path in project.glob("*.png")) == ["c.png"]

    assert view.dataset_repository.find_image("c.png") is not None
    assert source_path.is_file()
    assert view.dataset_repository.load_annotation(
        view.dataset_repository.find_image("c.png")["id"]
    ).shapes[0]["label"] == "inbox-label"
    assert list_transfers(platform_db_path=registry.db_path) == []
    assert boxes["warning"] == []
    summary = boxes["information"][0][1]
    assert "Skipped conflicts: 1" in summary
    assert "Moved: 0" in summary
    assert "Ledger entries: 0" in summary


def test_transfer_conflict_keep_source_creates_unique_copy(
    window, registry, tmp_path, monkeypatch
):
    view, project, _image_ids = _conflict_transfer_setup(
        window, registry, tmp_path
    )
    target_db = project / "xanylabeling.db"
    target_hash = _sha(project / "c.png")
    choices = []
    monkeypatch.setattr(
        FileSession,
        "_ask_transfer_conflict_resolution",
        lambda self, conflicts: choices.append(list(conflicts))
        or "keep_source",
    )
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="move")
    source_path = Path(inbox_root()) / "c.png"
    source_hash = _sha(source_path)

    view.transfer_inbox_images([str(source_path)])

    assert choices and len(choices[0]) == 1
    rows, annotations, _categories = _read_dataset(project)
    assert len(rows) == 2
    original = next(row for row in rows if row["rel_path"] == "c.png")
    new_row = next(row for row in rows if row["rel_path"] != "c.png")
    assert new_row["rel_path"] != "c.png"
    assert new_row["rel_path"].endswith(".png")
    assert "inbox" in new_row["rel_path"].lower()
    assert new_row["split"] == "none"
    assert _sha(project / "c.png") == target_hash
    assert _sha(project / new_row["rel_path"]) == source_hash
    # The existing target annotation is untouched.
    assert annotations["c.png"].shapes[0]["label"] == "target-label"
    assert annotations["c.png"].tags == ["orig"]
    assert annotations["c.png"].editor == "bob"
    # The source image was moved to the unique target path with its annotation.
    moved = annotations[new_row["rel_path"]]
    assert moved.shapes[0]["label"] == "inbox-label"
    assert moved.tags == ["reviewed"]
    assert moved.editor == "alice"
    assert moved.extra["inbox_transfer"]["mode"] == "move"

    assert view.dataset_repository.find_image("c.png") is None
    assert not source_path.exists()
    assert view.file_list_widget.count() == 0
    assert view.filename is None
    assert _same_path(view.dataset_root, inbox_root())

    entries = list_transfers(
        platform_db_path=registry.db_path, source_db_path=inbox_db_path()
    )
    assert len(entries) == 1
    assert entries[0]["mode"] == "move"
    assert entries[0]["result"] == "moved"
    assert entries[0]["target_rel_path"] == new_row["rel_path"]
    assert boxes["warning"] == []
    summary = boxes["information"][0][1]
    assert "Moved: 1" in summary
    assert "Skipped conflicts: 0" in summary
    assert "Ledger entries: 1" in summary


def test_transfer_conflict_keep_source_copy_keeps_original(
    window, registry, tmp_path, monkeypatch
):
    view, project, _image_ids = _conflict_transfer_setup(
        window, registry, tmp_path
    )
    target_db = project / "xanylabeling.db"
    target_hash = _sha(project / "c.png")
    monkeypatch.setattr(
        FileSession,
        "_ask_transfer_conflict_resolution",
        lambda self, conflicts: "keep_source",
    )
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="copy")
    source_path = Path(inbox_root()) / "c.png"
    source_hash = _sha(source_path)

    view.transfer_inbox_images([str(source_path)])

    rows, annotations, _categories = _read_dataset(project)
    assert len(rows) == 2
    original = next(row for row in rows if row["rel_path"] == "c.png")
    new_row = next(row for row in rows if row["rel_path"] != "c.png")
    assert original["rel_path"] == "c.png"
    assert new_row["rel_path"] != "c.png"
    assert new_row["rel_path"].endswith(".png")
    assert _sha(project / "c.png") == target_hash
    assert _sha(project / new_row["rel_path"]) == source_hash
    assert annotations["c.png"].shapes[0]["label"] == "target-label"
    assert annotations[new_row["rel_path"]].shapes[0]["label"] == (
        "inbox-label"
    )
    # Copy mode: the source image, row and annotation stay in the inbox.
    assert view.dataset_repository.find_image("c.png") is not None
    assert source_path.is_file()
    assert _sha(source_path) == source_hash
    assert view.file_list_widget.count() == 1
    assert _same_path(view.filename, source_path)

    entries = list_transfers(
        platform_db_path=registry.db_path, source_db_path=inbox_db_path()
    )
    assert len(entries) == 1
    assert entries[0]["mode"] == "copy"
    assert entries[0]["result"] == "copied"
    assert entries[0]["target_rel_path"] == new_row["rel_path"]
    assert entries[0]["details"]["source_retained"] is True
    assert boxes["warning"] == []
    summary = boxes["information"][0][1]
    assert "Copied: 1" in summary
    assert "Moved: 0" in summary
    assert "Ledger entries: 1" in summary


def test_transfer_cancel_has_no_side_effects(
    window, registry, tmp_path, monkeypatch
):
    view, project, _image_ids = _conflict_transfer_setup(
        window, registry, tmp_path
    )
    target_db = project / "xanylabeling.db"
    target_hash = _sha(project / "c.png")
    source_path = Path(inbox_root()) / "c.png"
    source_hash = _sha(source_path)
    boxes = _capture_boxes(monkeypatch)

    # Cancelling the transfer dialog does nothing.
    _drive_transfer(
        monkeypatch, target_db_path=target_db, mode="move", cancel=True
    )
    view.transfer_inbox_images([str(source_path)])
    assert boxes["information"] == []
    assert boxes["warning"] == []
    assert list_transfers(platform_db_path=registry.db_path) == []

    # Cancelling the conflict decision also does nothing.
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="move")
    choices = []
    monkeypatch.setattr(
        FileSession,
        "_ask_transfer_conflict_resolution",
        lambda self, conflicts: choices.append(len(conflicts)) or "cancel",
    )
    view.transfer_inbox_images([str(source_path)])
    assert choices == [1]
    assert boxes["information"] == []
    assert list_transfers(platform_db_path=registry.db_path) == []

    rows, annotations, _categories = _read_dataset(project)
    assert [row["rel_path"] for row in rows] == ["c.png"]
    assert _sha(project / "c.png") == target_hash
    assert annotations["c.png"].shapes[0]["label"] == "target-label"
    assert view.dataset_repository.find_image("c.png") is not None
    assert source_path.is_file()
    assert _sha(source_path) == source_hash
    assert view.file_list_widget.count() == 1
    assert _same_path(view.filename, source_path)


def test_transfer_without_project_dataset_prompts(
    window, registry, monkeypatch
):
    view = window.labeling_widget.view
    view.open_inbox()
    _seed_inbox(view, [("a.png", (200, 0, 0))])
    source_path = Path(inbox_root()) / "a.png"
    boxes = _capture_boxes(monkeypatch)

    view.transfer_inbox_images([str(source_path)])

    assert len(boxes["information"]) == 1
    assert "No project dataset" in boxes["information"][0][1]
    assert list_transfers(platform_db_path=registry.db_path) == []
    assert view.dataset_repository.find_image("a.png") is not None
    assert source_path.is_file()
    assert view.file_list_widget.count() == 1


def test_transfer_partial_failure_rolls_back_and_summarizes(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.services.dataset import inbox_transfer as transfer_module

    view, project, _image_ids = _prepare_transfer(
        window,
        registry,
        tmp_path,
        inbox_files=[("a.png", (200, 0, 0)), ("b.png", (0, 200, 0))],
        inbox_annotations={
            "a.png": {"annotation": _annotation()},
            "b.png": {"annotation": _annotation()},
        },
        project_files=[("keep.png", (5, 5, 5))],
    )
    target_db = project / "xanylabeling.db"
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(monkeypatch, target_db_path=target_db, mode="move")
    original_plan = transfer_module.plan_inbox_transfer
    blocker = project / "b.png"

    def sabotaged_plan(**kwargs):
        plan = original_plan(**kwargs)
        # Race condition after planning: the second target path gets occupied
        # right before execution, so only that image must fail.
        if kwargs.get("conflict_policy") == "skip" and not blocker.exists():
            blocker.mkdir()
            (blocker / "occupied.txt").write_text("x", encoding="utf-8")
        return plan

    monkeypatch.setattr(
        transfer_module, "plan_inbox_transfer", sabotaged_plan
    )

    view.transfer_inbox_images(
        [
            str(Path(inbox_root()) / "a.png"),
            str(Path(inbox_root()) / "b.png"),
        ]
    )

    rows, annotations, _categories = _read_dataset(project)
    assert {row["rel_path"] for row in rows} == {"a.png", "keep.png"}
    assert "a.png" in annotations
    # b.png failed and was rolled back: its source row and file still exist.
    assert view.dataset_repository.find_image("a.png") is None
    assert view.dataset_repository.find_image("b.png") is not None
    assert not (Path(inbox_root()) / "a.png").exists()
    assert (Path(inbox_root()) / "b.png").is_file()
    entries = list_transfers(platform_db_path=registry.db_path)
    assert len(entries) == 1
    assert entries[0]["source_rel_path"] == "a.png"
    assert boxes["warning"], boxes
    summary = boxes["warning"][0][1]
    assert "Moved: 1" in summary
    assert "Failed: 1" in summary
    assert "Ledger entries: 1" in summary
    # The list is refreshed and the surviving neighbour becomes current.
    assert view.file_list_widget.count() == 1
    assert _same_path(view.filename, Path(inbox_root()) / "b.png")
    assert view.image_data is not None


def test_ledger_dialog_lists_current_inbox_transfers_and_filters(
    window, registry, tmp_path, monkeypatch
):
    view, project, _image_ids = _prepare_transfer(
        window,
        registry,
        tmp_path,
        inbox_files=[
            ("a.png", (200, 0, 0)),
            ("b.png", (0, 200, 0)),
            ("q.png", (0, 0, 200)),
        ],
        inbox_annotations={
            "a.png": {"annotation": _annotation(), "editor": "alice"}
        },
        project_files=[("keep.png", (5, 5, 5))],
    )
    boxes = _capture_boxes(monkeypatch)
    _drive_transfer(
        monkeypatch,
        target_db_path=project / "xanylabeling.db",
        mode="move",
    )
    view.transfer_inbox_images([str(Path(inbox_root()) / "a.png")])
    assert boxes["information"], "the transfer summary must be shown"

    # A transfer from a different source dataset must not appear in the
    # filtered (current-inbox) ledger view.
    other = _make_dataset(
        tmp_path / "other_inbox",
        "Other Inbox",
        [("x.png", (9, 88, 77))],
    )
    other_rows = _read_dataset(other)[0]
    plan = plan_inbox_transfer(
        source_db_path=str(other / "xanylabeling.db"),
        target_db_path=str(project / "xanylabeling.db"),
        image_ids=[other_rows[0]["id"]],
        mode="copy",
        conflict_policy="skip",
    )
    execute_inbox_transfer(
        plan,
        operator_name="remote",
        platform_db_path=registry.db_path,
    )

    captured = {}

    def fake_exec(dialog):
        captured["dialog"] = dialog
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(InboxLedgerDialog, "exec", fake_exec)
    view.open_inbox_ledger()
    dialog = captured["dialog"]
    assert dialog.row_count() == 1
    assert dialog.cell_text(0, 3) == QtCore.QCoreApplication.translate(
        "InboxLedgerDialog", "Inbox"
    )
    assert dialog.cell_text(0, 4) == "ProjectA"
    assert dialog.cell_text(0, 5) == "a.png"
    assert dialog.cell_text(0, 6) == "a.png"
    assert dialog.cell_text(0, 2) == QtCore.QCoreApplication.translate(
        "InboxLedgerDialog", "Move"
    )
    assert dialog.cell_text(0, 7) == QtCore.QCoreApplication.translate(
        "InboxLedgerDialog", "Moved"
    )
    assert dialog.header_label.text() == (
        QtCore.QCoreApplication.translate(
            "InboxLedgerDialog",
            "Transfers from this inbox (newest first):",
        )
    )

    # With no dataset open the dialog shows the unfiltered recent ledger.
    view.close_dataset()
    view.open_inbox_ledger()
    dialog_all = captured["dialog"]
    assert dialog_all.row_count() == 2
    assert {
        dialog_all.cell_text(row, 5) for row in range(2)
    } == {"a.png", "x.png"}
    assert dialog_all.header_label.text() == (
        QtCore.QCoreApplication.translate(
            "InboxLedgerDialog",
            "Inbox transfers (newest first, at most 200):",
        )
    )


def test_ledger_dialog_empty_state_and_explicit_filter(window, monkeypatch):
    view = window.labeling_widget.view
    captured = {}

    def fake_exec(dialog):
        captured["dialog"] = dialog
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(InboxLedgerDialog, "exec", fake_exec)
    view.open_inbox_ledger()
    empty = captured["dialog"]
    assert empty.row_count() == 0
    assert not empty.empty_label.isHidden()
    assert empty.table.isHidden()

    rows = [
        {
            "created_at": "2026-12-27T10:00:00.000Z",
            "operator_name": "alice",
            "mode": "move",
            "result": "moved",
            "source_db_path": "C:/a/xanylabeling.db",
            "target_db_path": "C:/projects/A/xanylabeling.db",
            "source_rel_path": "a.png",
            "target_rel_path": "a.png",
            "note": "",
            "transfer_uuid": "t1",
            "details": {
                "source_root": "C:/a",
                "target_root": "C:/projects/A",
                "source_retained": False,
            },
        },
        {
            "created_at": "2026-12-27T11:00:00.000Z",
            "operator_name": "bob",
            "mode": "copy",
            "result": "copied",
            "source_db_path": "C:/b/xanylabeling.db",
            "target_db_path": "C:/projects/A/xanylabeling.db",
            "source_rel_path": "b.png",
            "target_rel_path": "b.png",
            "note": "conflict=content; policy=keep_source",
            "transfer_uuid": "t2",
            "details": {
                "source_root": "C:/b",
                "target_root": "C:/projects/A",
                "source_retained": True,
            },
        },
    ]
    filtered = InboxLedgerDialog(
        view,
        transfers=rows,
        filter_source_db_path="C:/a/xanylabeling.db",
    )
    try:
        assert filtered.row_count() == 1
        assert filtered.cell_text(0, 0) == "2026-12-27 10:00:00"
        assert filtered.cell_text(0, 1) == "alice"
        assert filtered.cell_text(0, 2) == QtCore.QCoreApplication.translate(
            "InboxLedgerDialog", "Move"
        )
        assert filtered.cell_text(0, 7) == (
            QtCore.QCoreApplication.translate(
                "InboxLedgerDialog", "Moved"
            )
        )
        assert filtered.cell_text(0, 8) == "—"
        assert filtered.table.item(0, 5).toolTip() == "a.png\nt1"
    finally:
        filtered.deleteLater()

    all_rows = InboxLedgerDialog(view, transfers=rows)
    try:
        assert all_rows.row_count() == 2
        assert all_rows.cell_text(1, 8) == (
            "conflict=content; policy=keep_source"
        )
        assert all_rows.table.isHidden() is False
        assert all_rows.empty_label.isHidden()
    finally:
        all_rows.deleteLater()

    loaded = {"rows": rows[:1]}
    refreshed = InboxLedgerDialog(view, loader=lambda: loaded["rows"])
    try:
        assert refreshed.row_count() == 1
        loaded["rows"] = rows
        refreshed.refresh()
        assert refreshed.row_count() == 2
    finally:
        refreshed.deleteLater()


def test_file_menu_actions_wire_import_and_ledger(
    window, registry, tmp_path, monkeypatch
):
    from anylabeling.views.labeling import file_session as session_module

    view = window.labeling_widget.view
    picked = []
    monkeypatch.setattr(
        session_module,
        "choose_open_files",
        lambda *args, **kwargs: picked.append("choose") or [],
    )
    view.actions.import_files.trigger()
    assert picked == ["choose"]
    assert view.dataset_repository is None
    assert view.filename is None

    captured = {}

    def fake_exec(dialog):
        captured["dialog"] = dialog
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(InboxLedgerDialog, "exec", fake_exec)
    view.actions.inbox_ledger.trigger()
    dialog = captured["dialog"]
    assert dialog.row_count() == 0
    assert not dialog.empty_label.isHidden()
