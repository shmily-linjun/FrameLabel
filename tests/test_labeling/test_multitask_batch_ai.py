"""Batch AI for classification / object attributes (T29 Batch 3b).

The dataset database is the only annotation store: batch flags update
``image_file.flags_json`` and batch object attributes update
``annotation_object.attributes_json``; legacy ``<image>.json`` sidecars are
never read or written.
"""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.classifier.utils import (
    ClassificationBatch,
    MultiTaskBatch,
)
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.widgets.classifier_dialog import (
    ClassifierDialog,
)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _shape(label="car", shape_id="s1", attributes=None):
    return {
        "label": label,
        "score": None,
        "points": [
            [10.0, 10.0],
            [60.0, 10.0],
            [60.0, 60.0],
            [10.0, 60.0],
        ],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": dict(attributes or {}),
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _write_image(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QtGui.QImage(80, 80, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("red"))
    assert image.save(str(path))
    return path


def _make_repository(root, name="classifier-batch"):
    database = DatasetDatabase.create(
        Path(root) / "xanylabeling.db", name=name
    )
    return database, DatasetRepository(database)


def _operator_service(name="tester"):
    session = SimpleNamespace(
        operator_name=name, is_logged_in=bool(name)
    )
    return SimpleNamespace(session=session)


def _seed(repository, rel_path, annotation, *, editor="alice"):
    image_id = repository.add_image(rel_path, width=80, height=80)
    repository.save_annotation(
        image_id,
        annotation,
        editor=editor,
        modified_at="2026-01-01T00:00:00+08:00",
    )
    return image_id


def _write_legacy_sidecar(image_path, flags, shapes=None, custom="legacy"):
    sidecar = Path(image_path).with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "flags": flags,
                "shapes": shapes or [],
                "custom": custom,
                "checked": True,
            }
        ),
        encoding="utf-8",
    )
    return sidecar


class _FakeWorker(QtCore.QObject):
    finished = QtCore.pyqtSignal(str, bool, str)
    completed = QtCore.pyqtSignal()

    def __init__(self, *args, stats=None, payload=None):
        super().__init__()
        self.stats = stats if stats is not None else {}
        self.payload = payload or '{"color":"red"}'
        self.cancelled = False

    def start(self):
        self.stats["running"] = self.stats.get("running", 0) + 1
        self.stats["maximum"] = max(
            self.stats.get("maximum", 0), self.stats["running"]
        )
        self.stats["starts"] = self.stats.get("starts", 0) + 1
        QtCore.QTimer.singleShot(10, self.done)

    def done(self):
        self.finished.emit(self.payload, True, "")
        self.stats["running"] -= 1
        self.completed.emit()

    def cancel(self):
        self.cancelled = True


def _run_loop(app, milliseconds=120):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()
    app.processEvents()


def test_batch_parallel_and_preserves_other_annotation_data(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    root = tmp_path
    current = str(_write_image(root / "current.jpg"))
    other = str(_write_image(root / "other.jpg"))
    sidecar = _write_legacy_sidecar(
        other,
        {"cat": True},
        shapes=[{"label": "sidecar-car", "attributes": {"color": "green"}}],
    )
    sidecar_before = _sha256(sidecar)

    database, repository = _make_repository(root, name="attrs")
    try:
        other_id = _seed(
            repository,
            "other.jpg",
            ImageAnnotation(
                shapes=[
                    _shape(
                        "car",
                        "s1",
                        attributes={"color": "blue", "other": "keep"},
                    )
                ],
                flags={"keep": True},
                tags=["keep"],
                extra={"custom": "keep"},
            ),
        )
        image = QtGui.QImage(80, 80, QtGui.QImage.Format.Format_RGB32)
        image.fill(QtGui.QColor("red"))
        shape = Shape(label="car", shape_type="rectangle")
        shape.points = [QtCore.QPointF(10, 10), QtCore.QPointF(60, 60)]
        shape.attributes = {"color": "blue"}
        owner = QtWidgets.QWidget()
        owner.label_widget = SimpleNamespace(
            filename=current,
            image=image,
            canvas=SimpleNamespace(shapes=[shape]),
            attributes={"car": {"color": ["red", "blue"]}},
            attribute_widget_types={},
            dataset_repository=repository,
            dataset_root=str(root),
            operator_service=_operator_service(),
            tr=lambda text: text,
        )
        path = QtGui.QPainterPath()
        path.addRect(10, 10, 50, 50)
        owner.image_label = SimpleNamespace(
            object_path=lambda shape: path, focus_selected_object=Mock()
        )
        owner.multitask_form = SimpleNamespace(
            set_value=lambda s, k, v: s.attributes.update({k: v})
        )
        owner.object_combo = SimpleNamespace(currentIndex=lambda: 0)
        owner.select_object = Mock()
        owner._ai_workers = set()
        owner._multitask_batch_errors = []
        stats = {}
        workers = []

        def make_worker(*args):
            worker = _FakeWorker(*args, stats=stats)
            workers.append(worker)
            return worker

        with (
            patch(
                "anylabeling.views.labeling.classifier.utils.AIWorkerThread",
                make_worker,
            ),
            patch.object(QtWidgets.QMessageBox, "information"),
        ):
            batch = MultiTaskBatch(
                owner, [current, other], "@image @object @attributes", 2
            )
            owner._multitask_batch = batch
            batch.start()
            _run_loop(app)

        assert stats["maximum"] == 2
        assert len(workers) == 2
        assert batch.succeeded == 2
        assert batch.failed == 0
        owner.select_object.assert_called_with(0)
        owner.image_label.focus_selected_object.assert_called_once()
        assert shape.attributes["color"] == "red"

        saved = repository.load_annotation(other_id)
        assert saved.shapes[0]["attributes"] == {
            "color": "red",
            "other": "keep",
        }
        assert [item["label"] for item in saved.shapes] == ["car"]
        assert saved.flags == {"keep": True}
        assert saved.tags == ["keep"]
        assert saved.extra == {"custom": "keep"}
        assert saved.editor == "tester"
        assert saved.modified_at
    finally:
        database.close()
        owner.close()

    assert _sha256(sidecar) == sidecar_before
    assert sorted(root.rglob("*.json")) == [sidecar]


def test_batch_detects_annotation_changes_before_writing(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    root = tmp_path
    other = str(_write_image(root / "other.jpg"))
    _write_legacy_sidecar(other, {"cat": True})
    database, repository = _make_repository(root, name="attrs-change")
    owner = QtWidgets.QWidget()
    try:
        other_id = _seed(
            repository,
            "other.jpg",
            ImageAnnotation(
                shapes=[
                    _shape("car", "s1", attributes={"color": "blue"})
                ],
                flags={"cat": True},
                extra={"custom": "keep"},
            ),
        )
        owner.label_widget = SimpleNamespace(
            filename="current.jpg",
            canvas=SimpleNamespace(shapes=[]),
            attributes={"car": {"color": ["red", "blue"]}},
            attribute_widget_types={},
            dataset_repository=repository,
            dataset_root=str(root),
            operator_service=_operator_service(),
            tr=lambda text: text,
        )
        owner._multitask_batch_errors = []
        batch = MultiTaskBatch(owner, [other], "@image", 1)
        job = batch.queue[0]
        worker = object()
        batch.running[worker] = job

        changed = repository.load_annotation(other_id)
        changed.extra = {"custom": "keep", "external": True}
        repository.save_annotation(other_id, changed)

        batch.result(worker, '{"color":"red"}', True, "")
        assert batch.failed == 1
        assert batch.succeeded == 0
        assert any(
            "Annotation changed during processing" in error
            for error in owner._multitask_batch_errors
        )
        saved = repository.load_annotation(other_id)
        assert saved.shapes[0]["attributes"] == {"color": "blue"}
        assert saved.extra == {"custom": "keep", "external": True}
        batch.running.clear()
        batch.progress.canceled.disconnect(batch.cancel)
        batch.progress.close()
    finally:
        database.close()
        owner.close()


def test_batch_cancel_discards_pending_results():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    owner = QtWidgets.QWidget()
    owner.label_widget = SimpleNamespace(
        filename=None,
        canvas=SimpleNamespace(shapes=[]),
        attributes={},
        attribute_widget_types={},
    )
    owner._multitask_batch_errors = []
    batch = MultiTaskBatch(owner, [], "@image", 1)
    worker = Mock()
    owner._ai_workers = {worker}
    owner._multitask_batch = batch
    batch.running[worker] = ("test.jpg", None, {}, None)
    batch.queue.append(("pending.jpg", None, {}, None))
    batch.total = 2
    batch.cancel()
    worker.cancel.assert_called_once()
    assert not batch.queue
    batch.result(worker, '{"color":"red"}', True, "")
    assert batch.succeeded == 0
    with patch.object(QtWidgets.QMessageBox, "information"):
        batch.completed(worker)
    assert batch.finished
    owner.close()


def test_classification_batch_parallel_and_preserves_annotations(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    root = tmp_path
    names = ("current", "existing", "new")
    paths = [str(_write_image(root / f"{name}.jpg")) for name in names]
    existing_sidecar = _write_legacy_sidecar(
        paths[1],
        {"cat": True, "dog": False, "other": True},
        shapes=[{"label": "sidecar"}],
        custom="sidecar",
    )
    new_sidecar = _write_legacy_sidecar(
        paths[2], {"cat": True, "dog": False}
    )
    sidecar_before = {
        existing_sidecar: _sha256(existing_sidecar),
        new_sidecar: _sha256(new_sidecar),
    }

    database, repository = _make_repository(root, name="cls")
    parent = None
    dialog = None
    try:
        current_id = _seed(
            repository,
            "current.jpg",
            ImageAnnotation(
                shapes=[_shape("keep", "s-current")],
                flags={"cat": True, "dog": False, "other": True},
                extra={"custom": "keep"},
            ),
        )
        existing_id = _seed(
            repository,
            "existing.jpg",
            ImageAnnotation(
                shapes=[_shape("keep", "s-existing")],
                flags={"cat": True, "dog": False, "other": True},
                tags=["keep"],
                extra={"custom": "keep"},
            ),
        )
        new_id = _seed(
            repository,
            "new.jpg",
            ImageAnnotation(),
        )

        parent = QtWidgets.QWidget()
        parent.image_list = list(paths)
        parent.filename = paths[0]
        parent.image_path = paths[0]
        parent.image = QtGui.QImage(paths[0])
        parent.flag_widget = QtWidgets.QListWidget()
        for label in ("cat", "dog"):
            item = QtWidgets.QListWidgetItem(label)
            item.setFlags(
                item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable
            )
            item.setCheckState(QtCore.Qt.CheckState.Unchecked)
            parent.flag_widget.addItem(item)
        parent.canvas = QtWidgets.QWidget()
        parent.canvas.shapes = []
        parent.attributes = {}
        parent.attribute_widget_types = {}
        parent.dataset_repository = repository
        parent.dataset_root = str(root)
        parent.dataset_image_id = current_id
        parent.operator_service = _operator_service()
        parent.output_dir = None
        parent._config = {
            "auto_save": False,
            "shortcuts": {},
            "label_flags": {},
        }
        parent.set_dirty = Mock()
        dialog = ClassifierDialog(parent)
        dialog._multitask_batch_errors = []
        stats = {}
        workers = []

        def make_worker(*args):
            worker = _FakeWorker(
                *args, stats=stats, payload='{"cat":false,"dog":true}'
            )
            workers.append(worker)
            return worker

        with (
            patch(
                "anylabeling.views.labeling.classifier.utils.AIWorkerThread",
                make_worker,
            ),
            patch.object(QtWidgets.QMessageBox, "information"),
        ):
            batch = ClassificationBatch(dialog, paths, "@image classify", 2)
            dialog._multitask_batch = batch
            batch.start()
            _run_loop(app)

        assert stats["maximum"] == 2
        assert len(workers) == 3
        assert batch.succeeded == 3
        assert batch.failed == 0

        # The current image was updated in the UI and persisted through the
        # dialog's database path.
        assert dialog.checkbox_group.get_selected_flags() == {
            "cat": False,
            "dog": True,
        }
        parent.set_dirty.assert_called()
        for image_id, name in (
            (current_id, "current.jpg"),
            (existing_id, "existing.jpg"),
            (new_id, "new.jpg"),
        ):
            saved = repository.load_annotation(image_id)
            expected_flags = {"cat": False, "dog": True}
            if name != "new.jpg":
                # Unrelated pre-existing flags are preserved on annotated
                # images; the brand-new image only receives the batch flags.
                expected_flags["other"] = True
            assert saved.flags == expected_flags
            assert saved.editor == "tester"
            assert saved.modified_at

        existing = repository.load_annotation(existing_id)
        assert [item["label"] for item in existing.shapes] == ["keep"]
        assert existing.tags == ["keep"]
        assert existing.extra == {"custom": "keep"}
        current = repository.load_annotation(current_id)
        assert [item["label"] for item in current.shapes] == ["keep"]
        assert current.extra == {"custom": "keep"}
    finally:
        if dialog is not None:
            dialog.close()
        if parent is not None:
            parent.close()
            parent.deleteLater()
        database.close()

    for path, digest in sidecar_before.items():
        assert _sha256(path) == digest
    assert sorted(root.rglob("*.json")) == sorted(sidecar_before)


def test_classification_batch_rejects_invalid_and_changed_results(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    root = tmp_path
    image_path = str(_write_image(root / "image.jpg"))
    sidecar = _write_legacy_sidecar(
        image_path, {"cat": True, "dog": False}
    )
    sidecar_before = _sha256(sidecar)
    database, repository = _make_repository(root, name="cls-reject")
    owner = QtWidgets.QWidget()
    try:
        image_id = _seed(
            repository,
            "image.jpg",
            ImageAnnotation(
                flags={"cat": True, "dog": False},
                extra={"custom": "keep"},
            ),
        )
        owner.labels = ["cat", "dog"]
        owner.is_multiclass = True
        owner.label_widget = SimpleNamespace(
            filename="other.jpg",
            dataset_repository=repository,
            dataset_root=str(root),
            operator_service=_operator_service(),
            tr=lambda text: text,
        )
        owner._multitask_batch_errors = []
        batch = ClassificationBatch(owner, [image_path], "@image", 1)
        worker = object()
        batch.running[worker] = batch.queue[0]

        batch.result(worker, '{"cat":true,"dog":true}', True, "")
        assert batch.failed == 1

        changed = repository.load_annotation(image_id)
        changed.extra = {"custom": "keep", "external": True}
        repository.save_annotation(image_id, changed)
        batch.result(worker, '{"cat":false,"dog":true}', True, "")
        assert batch.failed == 2
        assert batch.succeeded == 0
        assert any(
            "Annotation changed during processing" in error
            for error in owner._multitask_batch_errors
        )
        saved = repository.load_annotation(image_id)
        assert saved.flags == {"cat": True, "dog": False}
        assert saved.extra == {"custom": "keep", "external": True}
        batch.running.clear()
        batch.progress.canceled.disconnect(batch.cancel)
        batch.progress.close()
    finally:
        database.close()
        owner.close()

    assert _sha256(sidecar) == sidecar_before
    assert sorted(root.rglob("*.json")) == [sidecar]


def test_batch_without_dataset_refuses_without_reading_sidecars(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    root = tmp_path
    current = str(_write_image(root / "current.jpg"))
    other = str(_write_image(root / "other.jpg"))
    sidecar = _write_legacy_sidecar(
        other,
        {"cat": True},
        shapes=[{"label": "sidecar", "attributes": {"color": "green"}}],
    )
    sidecar_before = _sha256(sidecar)
    image = QtGui.QImage(80, 80, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("red"))
    shape = Shape(label="car", shape_type="rectangle")
    shape.points = [QtCore.QPointF(10, 10), QtCore.QPointF(60, 60)]
    shape.attributes = {"color": "blue"}
    owner = QtWidgets.QWidget()
    owner.label_widget = SimpleNamespace(
        filename=current,
        image=image,
        canvas=SimpleNamespace(shapes=[shape]),
        attributes={"car": {"color": ["red", "blue"]}},
        attribute_widget_types={},
        dataset_repository=None,
        dataset_root=None,
        tr=lambda text: text,
    )
    owner.image_label = SimpleNamespace(
        object_path=lambda shape: QtGui.QPainterPath(),
        focus_selected_object=Mock(),
    )
    owner.multitask_form = SimpleNamespace(set_value=Mock())
    owner.object_combo = SimpleNamespace(currentIndex=lambda: 0)
    owner.select_object = Mock()
    owner._ai_workers = set()
    owner._multitask_batch_errors = []
    started = []

    def fail_worker(*args):
        started.append(args)
        raise AssertionError("AI worker must not start without a dataset")

    with (
        patch(
            "anylabeling.views.labeling.classifier.utils.AIWorkerThread",
            fail_worker,
        ),
        patch.object(QtWidgets.QMessageBox, "warning") as warning,
        patch.object(QtWidgets.QMessageBox, "information"),
    ):
        batch = MultiTaskBatch(
            owner, [current, other], "@image @object @attributes", 1
        )
        # The legacy sidecar is not read: only the current canvas object is
        # queued.
        assert batch.total == 1
        batch.start()
        assert started == []
    warning.assert_called_once()
    assert "Open a dataset before saving annotations." in warning.call_args.args[2]
    owner.close()

    assert _sha256(sidecar) == sidecar_before
    assert sorted(root.rglob("*.json")) == [sidecar]


def test_classification_batch_without_dataset_refuses_without_json(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    root = tmp_path
    current = str(_write_image(root / "current.jpg"))
    other = str(_write_image(root / "other.jpg"))
    sidecar = _write_legacy_sidecar(
        other, {"cat": True, "dog": False}
    )
    sidecar_before = _sha256(sidecar)
    owner = QtWidgets.QWidget()
    owner.labels = ["cat", "dog"]
    owner.is_multiclass = True
    owner.label_widget = SimpleNamespace(
        filename=current,
        dataset_repository=None,
        dataset_root=None,
        tr=lambda text: text,
    )
    owner._ai_workers = set()
    owner._multitask_batch_errors = []
    started = []

    def fail_worker(*args):
        started.append(args)
        raise AssertionError("AI worker must not start without a dataset")

    with (
        patch(
            "anylabeling.views.labeling.classifier.utils.AIWorkerThread",
            fail_worker,
        ),
        patch.object(QtWidgets.QMessageBox, "warning") as warning,
        patch.object(QtWidgets.QMessageBox, "information"),
    ):
        batch = ClassificationBatch(
            owner, [current, other], "@image classify", 1
        )
        assert batch.total == 1
        batch.start()
        assert started == []
    warning.assert_called_once()
    assert "Open a dataset before saving annotations." in warning.call_args.args[2]
    owner.close()

    assert _sha256(sidecar) == sidecar_before
    assert sorted(root.rglob("*.json")) == [sidecar]
