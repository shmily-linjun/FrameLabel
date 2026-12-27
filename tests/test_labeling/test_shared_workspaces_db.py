"""T29 Batch 3b: VQA and Chatbot shared workspaces are database-backed.

The dataset database is the only annotation store.  VQA answers live in
``image_file.extra_json["vqaData"]`` and chat histories in
``image_file.extra_json["chat_history"]`` (T29 Batch 3b):

* the open image keeps using the main window's ``other_data`` save path;
* component/title/option rewrites, batch chat results and imports write the
  database through the repository and keep every other annotation field;
* exports are user deliverables built from the database;
* legacy ``<image>.json`` sidecars are input-only: never read as the
  persistence source and never rewritten;
* without a dataset every operation fails explicitly and does not touch JSON.

The tests use real temporary databases, the real dialogs' visible methods and
the normal ``FileSession`` load / ``AnnotationEditor`` save path with a light
host, so no network or model call is involved.
"""

import json
import os
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.importer import import_xlabel_folder
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.annotation_editor import AnnotationEditor
from anylabeling.views.labeling.file_session import FileSession
from anylabeling.views.labeling.operator.gate import OperatorGate
from anylabeling.views.labeling.relations import RelationController
from anylabeling.views.labeling.vqa.utils import AIWorkerThread
from anylabeling.views.labeling.widgets import chatbot_dialog, vqa_dialog
from anylabeling.views.labeling.widgets.chatbot_dialog import ChatbotDialog
from anylabeling.views.labeling.widgets.vqa_dialog import VQADialog
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    sha256_file,
    write_image,
    write_xlabel_json,
)

AUTHOR = "alice"
STAMP = "2026-01-02T03:04:05+08:00"


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


@pytest.fixture()
def no_qt_timer(monkeypatch):
    """VQADialog schedules cosmetic QTimer single-shots; keep tests instant."""

    monkeypatch.setattr(
        vqa_dialog, "QTimer", SimpleNamespace(singleShot=lambda *a, **k: None)
    )


# -- fixtures and helpers ---------------------------------------------------
def _shape(label, shape_id, x=0):
    return {
        "label": label,
        "score": None,
        "points": [[x, 0.0], [x + 8.0, 0.0], [x + 8.0, 8.0], [x, 8.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _relation(subject="s1", target="s2", label="near"):
    return {
        "subject_id": subject,
        "object_id": target,
        "label": label,
        "score": 0.5,
    }


def _annotation(
    *,
    extra=None,
    shapes=None,
    tags=None,
    flags=None,
    relations=None,
    description="description",
    split="train",
):
    return ImageAnnotation(
        shapes=list(shapes or []),
        flags=dict(flags or {}),
        tags=list(tags or []),
        description=description,
        split=split,
        relations=list(relations or []),
        extra=dict(extra or {}),
    )


def _make_database(root, images, annotations=None, name="shared-workspaces"):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
    repository = DatasetRepository(database)
    image_ids = {}
    for rel_path, (width, height) in images.items():
        path = root / rel_path
        write_image(path, (width, height))
        image_ids[rel_path] = repository.add_image(
            rel_path,
            width=width,
            height=height,
            content_sha256=sha256_file(path),
        )
    for rel_path, annotation in (annotations or {}).items():
        repository.save_annotation(
            image_ids[rel_path],
            annotation,
            editor=AUTHOR,
            modified_at=STAMP,
        )
    return database, repository, image_ids


def _write_legacy_sidecar(image_path, payload, root):
    sidecar = Path(image_path).with_suffix(".json")
    write_xlabel_json(sidecar, payload)
    return sidecar, sha256_file(sidecar)


def _database_files(root):
    root = Path(root)
    return sorted(
        path.name
        for path in root.iterdir()
        if path.name not in {"xanylabeling.db", "xanylabeling.db-wal"}
        and not path.name.endswith(".db-shm")
    )


class _WorkspaceHost(QtWidgets.QWidget):
    """Light host: real DB load/save, mocked window callbacks."""

    def __init__(
        self,
        repository,
        dataset_root,
        image_path,
        *,
        operator="tester",
        auto_save=True,
    ):
        super().__init__()
        self.dataset_repository = repository
        self.dataset_root = str(dataset_root)
        self.dataset_image_id = None
        self.filename = str(image_path)
        self.image_path = str(image_path)
        self.image_list = [str(image_path)]
        self.output_dir = None
        self.other_data = {}
        self.dirty = False
        self._config = {"auto_save": auto_save}
        self.status_messages = []
        self.operator_service = SimpleNamespace(
            session=SimpleNamespace(
                operator_name=operator, is_logged_in=bool(operator)
            )
        )
        self.operator_gate = OperatorGate(self, self.operator_service)
        self.canvas = SimpleNamespace(relations=[])
        self.label_list = []
        self.flag_widget = QtWidgets.QListWidget()
        self.shape_text_edit = QtWidgets.QPlainTextEdit(self)
        self.actions = SimpleNamespace(save=mock.Mock(), undo=mock.Mock())
        self.label_manager_widget = None
        self.files = SimpleNamespace(
            row_of=mock.Mock(return_value=None), refresh_row=mock.Mock()
        )
        self._update_file_row_after_save = mock.Mock()
        self._refresh_statistics_if_visible = mock.Mock()
        self._on_tags_persisted = mock.Mock()
        self.error_message = mock.Mock()
        assert FileSession(self)._prepare_database_file(
            str(image_path), repository
        )
        self.canvas.relations = list(self.other_data.get("relations") or [])

    def tr(self, text):
        return text

    def _relation_data_for_shapes(self, shapes):
        return RelationController(self)._relation_data_for_shapes(shapes)

    def _prepare_attribution(self, shapes, flags):
        return self.operator_gate.prepare_attribution(shapes, flags)

    def save_labels(self, filename):
        return AnnotationEditor(self).save_labels(filename)

    def set_dirty(self):
        self.dirty = True
        if self._config.get("auto_save", True):
            self.save_labels(self.filename)

    def status(self, message, *args, **kwargs):
        self.status_messages.append(message)

    def load_file(self, filename):
        return FileSession(self)._prepare_database_file(
            str(filename), self.dataset_repository
        )


class _NoDatasetHost(QtWidgets.QWidget):
    """Host with an image list but no dataset database."""

    def __init__(self, image_paths, other_data=None):
        super().__init__()
        image_paths = [str(path) for path in image_paths]
        self.dataset_repository = None
        self.dataset_root = None
        self.dataset_image_id = None
        self.filename = image_paths[0] if image_paths else None
        self.image_path = self.filename
        self.image_list = image_paths
        self.output_dir = None
        self.other_data = dict(other_data or {})
        self.dirty = False
        self.status_messages = []
        self.error_message = mock.Mock()
        self.operator_service = SimpleNamespace(
            session=SimpleNamespace(operator_name="", is_logged_in=False)
        )
        self.operator_gate = OperatorGate(self, self.operator_service)

    def tr(self, text):
        return text

    def set_dirty(self):
        self.dirty = True

    def status(self, message, *args, **kwargs):
        self.status_messages.append(message)


def _vqa_components():
    return {
        "components": [
            {"title": "question", "type": "QLineEdit", "options": []},
            {
                "title": "choice",
                "type": "QRadioButton",
                "options": ["A", "B"],
            },
        ]
    }


def _make_vqa_dialog(host, tmp_path, monkeypatch):
    config_path = Path(tmp_path) / "vqa_components.json"
    config_path.write_text(
        json.dumps(_vqa_components(), ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(
        vqa_dialog,
        "get_components_config_path",
        lambda: str(config_path),
    )
    return VQADialog(host)


def _vqa_component(dialog, title):
    return next(
        component
        for component in dialog.custom_components
        if component["title"] == title
    )


def _set_radio_value(dialog, title, value):
    widget = _vqa_component(dialog, title)["widget"]
    for item in widget.layout().itemList:
        radio = item.widget()
        if radio and (radio.toolTip() or radio.text()) == value:
            radio.setChecked(True)


class _DummyChatMessage(QtWidgets.QLabel):
    def __init__(self, role, content, provider, parent, is_error=False):
        super().__init__(content, parent)


def _make_chatbot_dialog(host, monkeypatch):
    monkeypatch.setattr(chatbot_dialog, "ChatMessage", _DummyChatMessage)
    dialog = ChatbotDialog.__new__(ChatbotDialog)
    QtWidgets.QDialog.__init__(dialog, host)
    dialog.chat_history = []
    dialog.default_provider = "ollama"
    dialog.chat_container = QtWidgets.QWidget(dialog)
    dialog.chat_messages_layout = QtWidgets.QVBoxLayout(dialog.chat_container)
    dialog.chat_messages_layout.addStretch()
    dialog.scroll_to_bottom = mock.Mock()
    dialog.update_image_preview = mock.Mock()
    dialog.update_import_buttons_visibility = mock.Mock()
    return dialog


def _close_dialog(dialog):
    try:
        dialog.hide()
    except Exception:  # noqa: BLE001 - best-effort teardown
        pass
    dialog.deleteLater()
    QtWidgets.QApplication.processEvents()


def _close_host(host):
    host.close()
    host.deleteLater()
    QtWidgets.QApplication.processEvents()


# -- VQA: current image -----------------------------------------------------
def test_vqa_current_image_roundtrip_is_database_extra(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    database, repository, image_ids = _make_database(
        root,
        {"a.png": (32, 24)},
        {
            "a.png": _annotation(
                extra={
                    "vqaData": {"question": "old", "choice": "A"},
                    "keep": {"nested": 1},
                },
                tags=["t1"],
                description="kept description",
                split="val",
            )
        },
    )
    image = root / "a.png"
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "vqaData": {"question": "legacy"},
            "shapes": [{"label": "legacy-shape"}],
        },
        root,
    )
    files_before = _database_files(root)
    host = _WorkspaceHost(
        repository, root, image, operator="bob", auto_save=True
    )
    dialog = _make_vqa_dialog(host, tmp_path, monkeypatch)
    try:
        # The open image was loaded from the database, not from the sidecar.
        assert host.other_data["vqaData"] == {
            "question": "old",
            "choice": "A",
        }
        question = _vqa_component(dialog, "question")["widget"]
        assert question.toPlainText() == "old"

        question.setPlainText("new question")
        _set_radio_value(dialog, "choice", "B")
        qt_app.processEvents()

        loaded = repository.load_annotation(image_ids["a.png"])
        assert loaded.extra == {
            "vqaData": {"question": "new question", "choice": "B"},
            "keep": {"nested": 1},
        }
        assert loaded.tags == ["t1"]
        assert loaded.description == "kept description"
        assert loaded.split == "val"
        # The normal save path stamped the logged-in operator.
        assert loaded.editor == "bob"
        assert loaded.modified_at
        # The legacy sidecar is neither read as the source nor rewritten.
        assert sha256_file(sidecar) == sidecar_hash
        assert _database_files(root) == files_before

        # Reloading the image reads the new values back from ``extra``.
        host2 = _WorkspaceHost(repository, root, image, auto_save=False)
        dialog2 = _make_vqa_dialog(host2, tmp_path, monkeypatch)
        try:
            assert host2.other_data["vqaData"] == {
                "question": "new question",
                "choice": "B",
            }
            assert _vqa_component(dialog2, "question")[
                "widget"
            ].toPlainText() == "new question"
            buttons = {
                (radio.toolTip() or radio.text()): radio.isChecked()
                for item in _vqa_component(dialog2, "choice")[
                    "widget"
                ].layout().itemList
                for radio in [item.widget()]
                if radio
            }
            assert buttons == {"A": False, "B": True}
        finally:
            _close_dialog(dialog2)
            _close_host(host2)
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()
    assert sha256_file(sidecar) == sidecar_hash


# -- VQA: component/title/option batch rewrites -----------------------------
def test_vqa_batch_updates_write_database_and_preserve_annotation_fields(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    annotations = {
        "a.png": _annotation(
            extra={
                "vqaData": {
                    "question": "qa",
                    "choice": "A",
                    "extra_key": 1,
                },
                "keep": {"nested": True},
            },
            shapes=[_shape("cat", "a1"), _shape("dog", "a2", 8)],
            tags=["old"],
            flags={"blurry": True},
            relations=[_relation("a1", "a2")],
            description="desc a",
            split="val",
        ),
        "b.png": _annotation(
            extra={
                "vqaData": {"question": "qb", "choice": "C"},
                "keep": "b",
            },
            shapes=[_shape("bird", "b1")],
            tags=["old-b"],
            flags={"reviewed": True},
            description="desc b",
            split="test",
        ),
    }
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24), "b.png": (40, 30)}, annotations
    )
    sidecars = {}
    for rel in ("a.png", "b.png"):
        sidecar, digest = _write_legacy_sidecar(
            root / rel,
            {
                "vqaData": {"question": f"legacy-{rel}"},
                "shapes": [{"label": "legacy-shape"}],
            },
            root,
        )
        sidecars[sidecar] = digest
    files_before = _database_files(root)
    host = _WorkspaceHost(
        repository, root, root / "a.png", auto_save=False
    )
    dialog = _make_vqa_dialog(host, tmp_path, monkeypatch)
    try:
        # 1. Rename a component in every image (the JSON helper is gone).
        result = dialog.update_labels_title("question", "prompt")
        assert result.changed == 2
        assert result.failed == []
        assert "prompt" in host.other_data["vqaData"]
        assert "question" not in host.other_data["vqaData"]

        # 2. Map one option value across the dataset.
        result = dialog.update_modified_options("choice", {"A": "B"})
        assert result.updated == ["a.png"]
        assert result.unchanged == ["b.png"]
        assert host.other_data["vqaData"]["choice"] == "B"

        # 3. Add a component default to every image and mirror it in memory.
        result = dialog.add_component_to_all_labels(
            {"title": "note", "type": "QLineEdit", "options": []}
        )
        assert result.changed == 2
        assert host.other_data["vqaData"]["note"] is None

        # 4. Reset answers that referenced a removed option.
        result = dialog.reset_deleted_options_to_default(
            "choice", {"B"}, "QRadioButton", ["A", "C"]
        )
        assert result.updated == ["a.png"]
        assert host.other_data["vqaData"]["choice"] == "A"

        # 5. Remove a deleted component from every image.
        result = dialog.clean_all_labels_for_component("note")
        assert result.changed == 2
        assert "note" not in host.other_data["vqaData"]

        annotation_a = repository.load_annotation(image_ids["a.png"])
        annotation_b = repository.load_annotation(image_ids["b.png"])
        assert annotation_a.extra == {
            "vqaData": {
                "prompt": "qa",
                "choice": "A",
                "extra_key": 1,
            },
            "keep": {"nested": True},
        }
        assert annotation_b.extra == {
            "vqaData": {"prompt": "qb", "choice": "C"},
            "keep": "b",
        }

        # Every other annotation field and attribution is preserved.
        assert [shape["label"] for shape in annotation_a.shapes] == [
            "cat",
            "dog",
        ]
        assert [shape["shape_id"] for shape in annotation_a.shapes] == [
            "a1",
            "a2",
        ]
        assert annotation_a.tags == ["old"]
        assert annotation_a.flags == {"blurry": True}
        assert annotation_a.relations == [_relation("a1", "a2")]
        assert annotation_a.description == "desc a"
        assert annotation_a.split == "val"
        assert annotation_a.editor == AUTHOR
        assert annotation_a.modified_at == STAMP
        assert [shape["label"] for shape in annotation_b.shapes] == [
            "bird"
        ]
        assert annotation_b.tags == ["old-b"]
        assert annotation_b.flags == {"reviewed": True}
        assert annotation_b.description == "desc b"
        assert annotation_b.split == "test"
        assert annotation_b.editor == AUTHOR
        assert annotation_b.modified_at == STAMP

        # No sidecar was read or written; no new JSON file appeared.
        assert {path: sha256_file(path) for path in sidecars} == sidecars
        assert _database_files(root) == files_before
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


def test_vqa_batch_failure_is_reported_and_other_images_still_save(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    annotations = {
        rel: _annotation(
            extra={"vqaData": {"question": "old"}},
            shapes=[_shape("cat", f"{rel}-s1")],
        )
        for rel in ("a.png", "b.png")
    }
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24), "b.png": (32, 24)}, annotations
    )
    sidecars = {}
    for rel in ("a.png", "b.png"):
        sidecar, digest = _write_legacy_sidecar(
            root / rel, {"vqaData": {"question": "legacy"}}, root
        )
        sidecars[sidecar] = digest
    files_before = _database_files(root)

    original_save = repository.save_annotation
    failing_id = image_ids["b.png"]

    def flaky_save(image_id, annotation, **kwargs):
        if int(image_id) == int(failing_id):
            raise RuntimeError("disk full")
        return original_save(image_id, annotation, **kwargs)

    monkeypatch.setattr(repository, "save_annotation", flaky_save)
    host = _WorkspaceHost(
        repository, root, root / "a.png", auto_save=False
    )
    dialog = _make_vqa_dialog(host, tmp_path, monkeypatch)
    try:
        result = dialog.update_modified_options("question", {"old": "new"})
        assert result.updated == ["a.png"]
        assert result.failed == ["b.png"]
        host.error_message.assert_called_once()
        title, message = host.error_message.call_args.args
        assert title == "Error saving label data"
        assert "b.png" in message
        assert repository.load_annotation(
            image_ids["a.png"]
        ).extra["vqaData"] == {"question": "new"}
        assert repository.load_annotation(
            image_ids["b.png"]
        ).extra["vqaData"] == {"question": "old"}
        assert {path: sha256_file(path) for path in sidecars} == sidecars
        assert _database_files(root) == files_before
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


def test_vqa_malformed_extra_is_reported_and_not_overwritten(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    annotations = {
        "a.png": _annotation(
            extra={"vqaData": {"question": "old"}},
            shapes=[_shape("cat", "a1")],
        ),
        "b.png": _annotation(
            extra={"vqaData": "not-a-mapping"},
            shapes=[_shape("dog", "b1")],
        ),
    }
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24), "b.png": (32, 24)}, annotations
    )
    host = _WorkspaceHost(
        repository, root, root / "a.png", auto_save=False
    )
    dialog = _make_vqa_dialog(host, tmp_path, monkeypatch)
    try:
        result = dialog.add_component_to_all_labels(
            {"title": "note", "type": "QLineEdit", "options": []}
        )
        assert result.updated == ["a.png"]
        assert result.failed == ["b.png"]
        host.error_message.assert_called_once()
        assert repository.load_annotation(
            image_ids["a.png"]
        ).extra["vqaData"] == {"question": "old", "note": None}
        malformed = repository.load_annotation(image_ids["b.png"])
        assert malformed.extra == {"vqaData": "not-a-mapping"}
        assert [shape["label"] for shape in malformed.shapes] == ["dog"]
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


# -- VQA: exports and @label references -------------------------------------
def test_vqa_export_is_built_from_database_not_sidecars(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    annotations = {
        "a.png": _annotation(
            extra={
                "vqaData": {"question": "db-a", "choice": "A"},
                "keep": "a",
            },
            shapes=[_shape("db-shape-a", "a1")],
        ),
        "b.png": _annotation(
            extra={
                "vqaData": {"question": "db-b", "choice": "B"},
                "keep": "b",
            },
            shapes=[_shape("db-shape-b", "b1")],
        ),
    }
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24), "b.png": (40, 30)}, annotations
    )
    sidecars = {}
    for rel in ("a.png", "b.png"):
        sidecar, digest = _write_legacy_sidecar(
            root / rel,
            {
                "vqaData": {"question": f"legacy-{rel}"},
                "shapes": [{"label": "legacy-shape"}],
            },
            root,
        )
        sidecars[sidecar] = digest
    files_before = _database_files(root)

    host = _WorkspaceHost(
        repository, root, root / "a.png", auto_save=False
    )
    dialog = _make_vqa_dialog(host, tmp_path, monkeypatch)
    export_path = tmp_path / "vqa_labels.jsonl"
    export_config = {
        "image": "image",
        "width": "width",
        "height": "height",
        "question": "question",
        "shapes": "shapes",
    }
    try:
        # Unsaved current-page edit (auto-save off) must reach the export.
        question = _vqa_component(dialog, "question")["widget"]
        question.setPlainText("current-unsaved")
        assert repository.load_annotation(
            image_ids["a.png"]
        ).extra["vqaData"]["question"] == "db-a"

        count = dialog.export_vqa_labels(str(export_path), export_config)
        assert count == 2
        rows = [
            json.loads(line)
            for line in export_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert [row["image"] for row in rows] == ["a.png", "b.png"]
        assert [row["question"] for row in rows] == [
            "current-unsaved",
            "db-b",
        ]
        assert [(row["width"], row["height"]) for row in rows] == [
            (32, 24),
            (40, 30),
        ]
        assert [
            [shape["label"] for shape in row["shapes"]] for row in rows
        ] == [["db-shape-a"], ["db-shape-b"]]

        # The flush persisted only ``extra.vqaData`` with attribution intact.
        flushed = repository.load_annotation(image_ids["a.png"])
        assert flushed.extra == {
            "vqaData": {"question": "current-unsaved", "choice": "A"},
            "keep": "a",
        }
        assert flushed.editor == AUTHOR
        assert flushed.modified_at == STAMP
        assert [shape["label"] for shape in flushed.shapes] == [
            "db-shape-a"
        ]

        assert {path: sha256_file(path) for path in sidecars} == sidecars
        assert _database_files(root) == files_before
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


def test_vqa_label_references_read_database_in_worker_thread(
    qt_app, tmp_path
):
    root = tmp_path / "dataset"
    database, repository, image_ids = _make_database(
        root,
        {"a.png": (32, 24)},
        {
            "a.png": _annotation(
                extra={"vqaData": {"question": "db-value"}},
                shapes=[_shape("db-shape", "a1")],
            )
        },
    )
    image = root / "a.png"
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "vqaData": {"question": "legacy-value"},
            "shapes": [{"label": "legacy-shape"}],
        },
        root,
    )
    host = _WorkspaceHost(repository, root, image, auto_save=False)
    worker = AIWorkerThread(
        "@label.question|@label.imagePath|@label.shapes",
        "",
        {},
        str(image),
        [],
        host,
    )
    try:
        # No sidecar read is allowed while resolving @label references.
        with mock.patch(
            "builtins.open",
            side_effect=AssertionError("VQA @label read a file"),
        ) as opened:
            payload = worker.get_label_data()
            assert payload["vqaData"] == {"question": "db-value"}
            assert payload["imagePath"] == "a.png"
            assert payload["imageHeight"] == 24
            assert payload["imageWidth"] == 32
            assert [shape["label"] for shape in payload["shapes"]] == [
                "db-shape"
            ]
            prompt = worker.process_special_references(
                "@label.question|@label.imagePath|@label.shapes"
            )
            assert "db-value" in prompt
            assert "a.png" in prompt
            assert "db-shape" in prompt
            assert "legacy" not in prompt
            opened.assert_not_called()

        # A worker thread opens its own connection instead of reusing the
        # GUI thread's repository connection.
        results = []
        errors = []

        def resolve():
            try:
                results.append(worker.get_label_data())
            except Exception as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)

        thread = threading.Thread(target=resolve)
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert errors == []
        assert results[0]["vqaData"] == {"question": "db-value"}
        assert [shape["label"] for shape in results[0]["shapes"]] == [
            "db-shape"
        ]
        assert sha256_file(sidecar) == sidecar_hash
    finally:
        _close_host(host)
        database.close()


# -- VQA: no dataset ---------------------------------------------------------
def test_vqa_without_dataset_fails_explicitly_and_never_touches_json(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "loose"
    image = write_image(root / "a.png", (32, 24))
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "vqaData": {"question": "legacy"},
            "shapes": [{"label": "legacy-shape"}],
        },
        root,
    )
    files_before = _database_files(root)
    host = _NoDatasetHost(
        [image], other_data={"vqaData": {"question": "local"}}
    )
    dialog = _make_vqa_dialog(host, tmp_path, monkeypatch)
    export_path = tmp_path / "vqa_export.jsonl"
    try:
        with mock.patch(
            "builtins.open",
            side_effect=AssertionError("VQA no-dataset opened a file"),
        ) as opened:
            dialog.update_modified_options("question", {"local": "changed"})
            dialog.update_labels_title("question", "prompt")
            dialog.add_component_to_all_labels(
                {"title": "note", "type": "QLineEdit", "options": []}
            )
            dialog.reset_deleted_options_to_default(
                "question", {"local"}, "QRadioButton", ["local", "other"]
            )
            dialog.clean_all_labels_for_component("note")
            assert (
                dialog.export_vqa_labels(
                    str(export_path),
                    {"image": "image", "question": "question"},
                )
                is None
            )
            opened.assert_not_called()

        assert host.error_message.call_count >= 5
        for call in host.error_message.call_args_list:
            assert call.args == (
                "Error saving label data",
                "Open a dataset before saving annotations.",
            )
        assert not export_path.exists()
        assert sha256_file(sidecar) == sidecar_hash
        assert _database_files(root) == files_before
        assert not (root / "xanylabeling.db").exists()
    finally:
        _close_dialog(dialog)
        _close_host(host)


# -- Chatbot: current image --------------------------------------------------
def test_chatbot_current_image_chat_roundtrip_clear_and_reload(
    qt_app, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    history = [
        {"role": "user", "content": "db question", "image": None},
        {"role": "assistant", "content": "db answer", "image": None},
    ]
    database, repository, image_ids = _make_database(
        root,
        {"a.png": (32, 24)},
        {
            "a.png": _annotation(
                extra={"chat_history": history, "keep": "yes"},
                tags=["t1"],
                description="kept description",
                split="val",
            )
        },
    )
    image = root / "a.png"
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "chat_history": [
                {"role": "user", "content": "legacy chat", "image": None}
            ]
        },
        root,
    )
    files_before = _database_files(root)
    host = _WorkspaceHost(
        repository, root, image, operator="bob", auto_save=True
    )
    dialog = _make_chatbot_dialog(host, monkeypatch)
    try:
        dialog.load_initial_data()
        assert [
            (message["role"], message["content"])
            for message in dialog.chat_history
        ] == [("user", "db question"), ("assistant", "db answer")]
        assert "legacy chat" not in [
            message["content"] for message in dialog.chat_history
        ]

        dialog.add_message("assistant", "new answer")
        assert host.other_data["chat_history"][-1]["content"] == (
            "new answer"
        )
        # ``on_stream_finished`` calls set_dirty() after a streamed answer.
        host.set_dirty()
        qt_app.processEvents()

        loaded = repository.load_annotation(image_ids["a.png"])
        assert loaded.extra["keep"] == "yes"
        assert [message["content"] for message in loaded.extra[
            "chat_history"
        ]] == ["db question", "db answer", "new answer"]
        assert loaded.tags == ["t1"]
        assert loaded.description == "kept description"
        assert loaded.split == "val"
        assert loaded.editor == "bob"
        assert loaded.modified_at
        assert sha256_file(sidecar) == sidecar_hash
        assert _database_files(root) == files_before

        # Reload from the database in a fresh dialog.
        host2 = _WorkspaceHost(repository, root, image, auto_save=True)
        dialog2 = _make_chatbot_dialog(host2, monkeypatch)
        try:
            dialog2.load_initial_data()
            assert [
                message["content"] for message in dialog2.chat_history
            ] == ["db question", "db answer", "new answer"]

            with mock.patch.object(
                QtWidgets.QMessageBox,
                "exec",
                return_value=QtWidgets.QMessageBox.StandardButton.Yes,
            ):
                dialog2.clear_conversation()
            assert dialog2.chat_history == []
            assert host2.other_data["chat_history"] == []
            host2.set_dirty()
            cleared = repository.load_annotation(image_ids["a.png"])
            assert cleared.extra["chat_history"] == []
            assert cleared.extra["keep"] == "yes"
            assert cleared.tags == ["t1"]
            assert sha256_file(sidecar) == sidecar_hash
        finally:
            _close_dialog(dialog2)
            _close_host(host2)
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()
    assert sha256_file(sidecar) == sidecar_hash


# -- Chatbot: batch results --------------------------------------------------
def test_chatbot_batch_results_write_database_and_report_failures(
    qt_app, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    annotations = {
        "a.png": _annotation(
            extra={"chat_history": [], "keep": "a"},
            shapes=[_shape("cat", "a1")],
            tags=["tag-a"],
            flags={"blurry": True},
            description="desc a",
            split="val",
        ),
        "b.png": _annotation(
            extra={"keep": "b"},
            shapes=[_shape("dog", "b1", 8)],
            tags=["tag-b"],
            description="desc b",
            split="test",
        ),
    }
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24), "b.png": (32, 24)}, annotations
    )
    unregistered = write_image(root / "c.png", (32, 24))
    sidecars = {}
    for rel in ("a.png", "b.png", "c.png"):
        sidecar, digest = _write_legacy_sidecar(
            root / rel,
            {
                "chat_history": [
                    {"role": "user", "content": "legacy", "image": None}
                ],
                "shapes": [{"label": "legacy-shape"}],
            },
            root,
        )
        sidecars[sidecar] = digest
    files_before = _database_files(root)
    host = _WorkspaceHost(
        repository, root, root / "a.png", auto_save=False
    )
    dialog = _make_chatbot_dialog(host, monkeypatch)
    try:
        dialog.batch_prompt = "What is shown?"
        dialog.batch_results = {
            str(root / "a.png"): {
                "filename": str(root / "a.png"),
                "content": "answer a",
                "error": None,
            },
            str(root / "b.png"): {
                "filename": str(root / "b.png"),
                "content": "answer b",
                "error": None,
            },
            str(unregistered): {
                "filename": str(unregistered),
                "content": "answer c",
                "error": None,
            },
        }
        dialog.current_index = 0
        dialog.progress_dialog = mock.Mock()
        dialog.navigate_image = mock.Mock()
        with mock.patch.object(
            chatbot_dialog.QMessageBox, "information"
        ) as info:
            dialog.finish_batch_processing()

        info.assert_called_once()
        assert info.call_args.args[0] is dialog
        assert info.call_args.args[1] == "Batch Processing Complete"
        assert info.call_args.args[2] == (
            "Processed 2 images successfully.\n1 images failed."
        )
        dialog.progress_dialog.close.assert_called_once_with()
        dialog.navigate_image.assert_called_once_with(index=0)
        assert not hasattr(dialog, "current_index")

        annotation_a = repository.load_annotation(image_ids["a.png"])
        annotation_b = repository.load_annotation(image_ids["b.png"])
        expected_user = "What is shown?"
        assert annotation_a.extra["chat_history"] == [
            {
                "role": "user",
                "content": expected_user,
                "image": str(root / "a.png"),
            },
            {"role": "assistant", "content": "answer a", "image": None},
        ]
        assert annotation_a.extra["keep"] == "a"
        assert [shape["label"] for shape in annotation_a.shapes] == ["cat"]
        assert annotation_a.tags == ["tag-a"]
        assert annotation_a.flags == {"blurry": True}
        assert annotation_a.description == "desc a"
        assert annotation_a.split == "val"
        assert annotation_a.editor == AUTHOR
        assert annotation_a.modified_at == STAMP
        assert annotation_b.extra["chat_history"] == [
            {
                "role": "user",
                "content": expected_user,
                "image": str(root / "b.png"),
            },
            {"role": "assistant", "content": "answer b", "image": None},
        ]
        assert annotation_b.extra["keep"] == "b"
        assert [shape["label"] for shape in annotation_b.shapes] == ["dog"]
        assert annotation_b.editor == AUTHOR
        assert annotation_b.modified_at == STAMP
        assert repository.find_image("c.png") is None

        # Neither the registered nor the unregistered legacy sidecar changed.
        assert {path: sha256_file(path) for path in sidecars} == sidecars
        assert _database_files(root) == files_before
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


def test_chatbot_batch_without_dataset_fails_and_never_writes_json(
    qt_app, tmp_path, monkeypatch
):
    root = tmp_path / "loose"
    image = write_image(root / "a.png", (32, 24))
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "chat_history": [
                {"role": "user", "content": "legacy", "image": None}
            ],
            "shapes": [{"label": "legacy-shape"}],
        },
        root,
    )
    files_before = _database_files(root)
    host = _NoDatasetHost([image])
    dialog = _make_chatbot_dialog(host, monkeypatch)
    try:
        dialog.batch_prompt = "What is shown?"
        dialog.batch_results = {
            str(image): {
                "filename": str(image),
                "content": "answer a",
                "error": None,
            }
        }
        dialog.current_index = 0
        dialog.progress_dialog = mock.Mock()
        dialog.navigate_image = mock.Mock()
        with mock.patch(
            "builtins.open",
            side_effect=AssertionError("Chatbot batch opened a file"),
        ) as opened, mock.patch.object(
            chatbot_dialog.QMessageBox, "information"
        ) as info:
            dialog.finish_batch_processing()
            opened.assert_not_called()

        info.assert_called_once()
        message = info.call_args.args[2]
        assert message.startswith(
            "Open a dataset before saving annotations."
        )
        assert "Processed 0 images successfully." in message
        assert "1 images failed." in message
        assert (
            "Open a dataset before saving annotations."
            in host.status_messages
        )
        dialog.progress_dialog.close.assert_called_once_with()
        dialog.navigate_image.assert_called_once_with(index=0)
        assert sha256_file(sidecar) == sidecar_hash
        assert _database_files(root) == files_before
        assert not (root / "xanylabeling.db").exists()
    finally:
        _close_dialog(dialog)
        _close_host(host)


# -- Chatbot: ShareGPT export / import --------------------------------------
def test_chatbot_export_and_import_are_database_backed(
    qt_app, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    image_a = root / "a.png"
    image_b = root / "b.png"
    annotations = {
        "a.png": _annotation(
            extra={
                "chat_history": [
                    {
                        "role": "user",
                        "content": "describe <image>",
                        "image": str(image_a),
                    },
                    {
                        "role": "assistant",
                        "content": "db-answer-a",
                        "image": None,
                    },
                ],
                "keep": "a",
            },
            shapes=[_shape("cat", "a1")],
            tags=["tag-a"],
            flags={"blurry": True},
            relations=[_relation("a1", "a2")],
            description="desc a",
            split="val",
        ),
        "b.png": _annotation(
            extra={
                "chat_history": [
                    {"role": "user", "content": "plain", "image": None},
                    {
                        "role": "assistant",
                        "content": "db-answer-b",
                        "image": None,
                    },
                ],
                "keep": "b",
            },
        ),
    }
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24), "b.png": (40, 30)}, annotations
    )
    sidecars = {}
    for rel in ("a.png", "b.png"):
        sidecar, digest = _write_legacy_sidecar(
            root / rel,
            {
                "chat_history": [
                    {"role": "user", "content": "legacy", "image": None}
                ]
            },
            root,
        )
        sidecars[sidecar] = digest
    files_before = _database_files(root)
    host = _WorkspaceHost(
        repository, root, root / "a.png", auto_save=False
    )
    dialog = _make_chatbot_dialog(host, monkeypatch)
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    try:
        with mock.patch.object(
            chatbot_dialog.QMessageBox, "information"
        ) as info:
            zip_path = dialog.export_sharegpt_dataset(str(export_dir))
        assert zip_path is not None and Path(zip_path).is_file()
        info.assert_called_once()
        with zipfile.ZipFile(zip_path) as archive:
            names = set(archive.namelist())
            json_names = [
                name for name in names if name.endswith(".json")
            ]
            assert len(json_names) == 1
            export_data = json.loads(
                archive.read(json_names[0]).decode("utf-8")
            )
            assert "images/a.png" in names
            assert "images/b.png" not in names
        assert export_data == [
            {
                "messages": [
                    {"role": "user", "content": "describe <image>"},
                    {"role": "assistant", "content": "db-answer-a"},
                ],
                "images": ["images/a.png"],
            },
            {
                "messages": [
                    {"role": "user", "content": "plain"},
                    {"role": "assistant", "content": "db-answer-b"},
                ],
                "images": [],
            },
        ]
        assert "legacy" not in json.dumps(export_data)
        assert {path: sha256_file(path) for path in sidecars} == sidecars
        assert _database_files(root) == files_before
        assert list(export_dir.glob("*.zip")) == [Path(zip_path)]

        # Import external ShareGPT JSON: registered images get the chat in
        # ``extra``; unregistered images are skipped, and no sidecar appears.
        incoming = tmp_path / "incoming.json"
        incoming.write_text(
            json.dumps(
                [
                    {
                        "messages": [
                            {
                                "role": "user",
                                "content": "<image> imported",
                            },
                            {
                                "role": "assistant",
                                "content": "imported answer",
                            },
                        ],
                        "images": ["images/a.png"],
                    },
                    {
                        "messages": [
                            {"role": "user", "content": "missing"},
                            {"role": "assistant", "content": "ignored"},
                        ],
                        "images": ["images/missing.png"],
                    },
                ]
            ),
            encoding="utf-8",
        )
        dialog.navigate_image = mock.Mock()
        with (
            mock.patch.object(
                chatbot_dialog.QMessageBox, "information"
            ) as info,
            mock.patch(
                "builtins.open",
                wraps=open,
            ) as opened,
        ):
            imported = dialog.import_sharegpt_dataset(str(incoming))

        # Only the external JSON is read (no <image>.json sidecar).
        read_paths = [
            str(call.args[0]) for call in opened.call_args_list if call.args
        ]
        assert read_paths == [str(incoming)]
        assert imported == 1
        info.assert_called_once()
        assert "Successfully imported 1 items to:" in info.call_args.args[2]
        dialog.navigate_image.assert_called_once_with(index=0)

        annotation_a = repository.load_annotation(image_ids["a.png"])
        assert annotation_a.extra["chat_history"] == [
            {
                "role": "user",
                "content": "<image> imported",
                "image": str(image_a),
            },
            {
                "role": "assistant",
                "content": "imported answer",
                "image": None,
            },
        ]
        assert annotation_a.extra["keep"] == "a"
        assert [shape["label"] for shape in annotation_a.shapes] == ["cat"]
        assert annotation_a.tags == ["tag-a"]
        assert annotation_a.flags == {"blurry": True}
        assert annotation_a.description == "desc a"
        assert annotation_a.split == "val"
        assert annotation_a.editor == AUTHOR
        assert annotation_a.modified_at == STAMP
        annotation_b = repository.load_annotation(image_ids["b.png"])
        assert [
            message["content"]
            for message in annotation_b.extra["chat_history"]
        ] == ["plain", "db-answer-b"]
        assert {path: sha256_file(path) for path in sidecars} == sidecars
        assert _database_files(root) == files_before
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


def test_chatbot_export_flushes_unsaved_current_chat_to_database(
    qt_app, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    database, repository, image_ids = _make_database(
        root,
        {"a.png": (32, 24)},
        {
            "a.png": _annotation(
                extra={
                    "chat_history": [
                        {"role": "user", "content": "old", "image": None},
                        {"role": "assistant", "content": "old-a", "image": None},
                    ],
                    "keep": "a",
                },
                shapes=[_shape("cat", "a1")],
            )
        },
    )
    image = root / "a.png"
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {"chat_history": [{"role": "user", "content": "legacy"}]},
        root,
    )
    host = _WorkspaceHost(repository, root, image, auto_save=False)
    dialog = _make_chatbot_dialog(host, monkeypatch)
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    try:
        # Auto-save is off: only the in-memory payload has the new message.
        host.other_data["chat_history"] = [
            {"role": "user", "content": "unsaved", "image": None},
            {"role": "assistant", "content": "unsaved-a", "image": None},
        ]
        with mock.patch.object(
            chatbot_dialog.QMessageBox, "information"
        ):
            zip_path = dialog.export_sharegpt_dataset(str(export_dir))
        assert zip_path is not None
        with zipfile.ZipFile(zip_path) as archive:
            json_name = next(
                name for name in archive.namelist() if name.endswith(".json")
            )
            export_data = json.loads(
                archive.read(json_name).decode("utf-8")
            )
        assert [
            message["content"] for message in export_data[0]["messages"]
        ] == ["unsaved", "unsaved-a"]
        flushed = repository.load_annotation(image_ids["a.png"])
        assert [
            message["content"]
            for message in flushed.extra["chat_history"]
        ] == ["unsaved", "unsaved-a"]
        assert flushed.extra["keep"] == "a"
        assert flushed.editor == AUTHOR
        assert flushed.modified_at == STAMP
        assert [shape["label"] for shape in flushed.shapes] == ["cat"]
        assert sha256_file(sidecar) == sidecar_hash
    finally:
        _close_dialog(dialog)
        _close_host(host)
        database.close()


def test_chatbot_sharegpt_without_dataset_rejects_without_reading_json(
    qt_app, tmp_path, monkeypatch
):
    root = tmp_path / "loose"
    image = write_image(root / "a.png", (32, 24))
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "chat_history": [
                {"role": "user", "content": "legacy", "image": None}
            ]
        },
        root,
    )
    import_file = tmp_path / "incoming.json"
    import_file.write_text(
        json.dumps(
            [
                {
                    "messages": [
                        {"role": "user", "content": "<image> x"}
                    ],
                    "images": ["images/a.png"],
                }
            ]
        ),
        encoding="utf-8",
    )
    import_hash = sha256_file(import_file)
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    files_before = _database_files(root)
    host = _NoDatasetHost([image])
    dialog = _make_chatbot_dialog(host, monkeypatch)
    dialog.navigate_image = mock.Mock()
    try:
        with mock.patch(
            "builtins.open",
            side_effect=AssertionError("Chatbot no-dataset opened a file"),
        ) as opened, mock.patch.object(
            chatbot_dialog.QMessageBox, "warning"
        ) as warning:
            assert dialog.export_sharegpt_dataset(str(export_dir)) is None
            assert dialog.import_sharegpt_dataset(str(import_file)) is None
            opened.assert_not_called()

        assert warning.call_count == 2
        for call in warning.call_args_list:
            assert call.args[2] == (
                "Open a dataset before saving annotations."
            )
        assert list(export_dir.iterdir()) == []
        assert sha256_file(import_file) == import_hash
        assert sha256_file(sidecar) == sidecar_hash
        assert _database_files(root) == files_before
        assert not (root / "xanylabeling.db").exists()
    finally:
        _close_dialog(dialog)
        _close_host(host)


# -- legacy sidecars are input-only -----------------------------------------
def test_legacy_sidecar_only_data_is_not_loaded_into_db_workspaces(
    qt_app, no_qt_timer, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    database, repository, image_ids = _make_database(
        root, {"a.png": (32, 24)}, {"a.png": _annotation()}
    )
    image = root / "a.png"
    sidecar, sidecar_hash = _write_legacy_sidecar(
        image,
        {
            "vqaData": {"question": "legacy-vqa"},
            "chat_history": [
                {"role": "user", "content": "legacy-chat", "image": None}
            ],
            "shapes": [{"label": "legacy-shape"}],
        },
        root,
    )
    files_before = _database_files(root)
    host = _WorkspaceHost(repository, root, image, auto_save=False)
    # The DB has neither vqaData nor chat_history; the legacy sidecar values
    # must not leak into the open image or into the database.
    assert "vqaData" not in host.other_data
    assert "chat_history" not in host.other_data
    vqa = _make_vqa_dialog(host, tmp_path, monkeypatch)
    chatbot = _make_chatbot_dialog(host, monkeypatch)
    try:
        assert _vqa_component(vqa, "question")["widget"].toPlainText() == ""
        chatbot.load_initial_data()
        assert chatbot.chat_history == []
        loaded = repository.load_annotation(image_ids["a.png"])
        assert loaded.extra == {}
        assert sha256_file(sidecar) == sidecar_hash
        assert _database_files(root) == files_before
    finally:
        _close_dialog(chatbot)
        _close_dialog(vqa)
        _close_host(host)
        database.close()


def test_legacy_vqa_and_chat_sidecar_is_input_compatible(tmp_path):
    root = tmp_path / "legacy"
    image = write_image(root / "a.png", (32, 24))
    sidecar = write_xlabel_json(
        root / "a.json",
        {
            "version": "4.3.2",
            "flags": {},
            "shapes": [],
            "imagePath": "a.png",
            "imageData": None,
            "imageHeight": 24,
            "imageWidth": 32,
            "tags": [],
            "description": "",
            "split": "train",
            "author": "alice",
            "modified_at": STAMP,
            "vqaData": {"question": "from-sidecar"},
            "chat_history": [
                {"role": "user", "content": "hello", "image": None},
                {"role": "assistant", "content": "hi", "image": None},
            ],
        },
    )
    before = sha256_file(sidecar)
    report = import_xlabel_folder(str(root))
    assert report.errors == []
    database = DatasetDatabase.open(report.database_path)
    try:
        repository = DatasetRepository(database)
        row = repository.find_image("a.png")
        assert row is not None
        annotation = repository.load_annotation(row["id"])
        assert annotation.extra == {
            "vqaData": {"question": "from-sidecar"},
            "chat_history": [
                {"role": "user", "content": "hello", "image": None},
                {"role": "assistant", "content": "hi", "image": None},
            ],
        }
    finally:
        database.close()
    # The importer only reads the legacy sidecar; it is never rewritten.
    assert sha256_file(sidecar) == before
    assert image.is_file()
