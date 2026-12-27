import base64
import json
import os.path as osp
import threading
from pathlib import Path
from PIL import Image

from PyQt6 import QtWidgets
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QVBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QProgressDialog,
    QDialog,
    QLabel,
    QLineEdit,
    QSpinBox,
    QPushButton,
    QDialogButtonBox,
    QApplication,
)

from anylabeling.app_info import __version__
from anylabeling.services.identity.attribution import (
    AUTHOR_FIELD,
    AUTHOR_NONE,
    format_timestamp,
    stamp_attribution,
)
from anylabeling.views.labeling.utils.theme import get_theme
from anylabeling.services.auto_labeling import (
    _BATCH_PROCESSING_AUTO_GRID_MODELS,
    _BATCH_PROCESSING_INVALID_MODELS,
    _BATCH_PROCESSING_TEXT_PROMPT_MODELS,
    _BATCH_PROCESSING_VIDEO_MODELS,
    _SKIP_DET_MODELS,
)
from anylabeling.services.auto_labeling.remote_context import (
    RemoteServerContext,
)
from anylabeling.services.auto_labeling.provenance import tag_auto_shapes
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetNotFoundError
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.schema import IMAGE_TAGS_FIELD
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils._io import io_open
from anylabeling.views.labeling.utils.image_tags import normalize_image_tags
from anylabeling.views.labeling.utils.file_meta import read_file_meta
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.style import get_dialog_style
from anylabeling.views.labeling.widgets.popup import Popup

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"

__all__ = ["run_all_images"]


def _count_images_with_existing_annotations(app, image_paths):
    """Count images whose saved annotations would be affected by replace."""

    repository = getattr(app, "dataset_repository", None)
    if repository is not None:
        root = getattr(app, "dataset_root", None)
        if not root:
            return len(image_paths)
        try:
            root_path = Path(root).resolve()
            rows = {
                row["rel_path"]: int(row["object_count"])
                for row in repository.image_summaries()
            }
        except Exception:  # noqa: BLE001 - conservative fallback
            return len(image_paths)
        affected = 0
        for image_path in image_paths:
            try:
                rel = (
                    Path(image_path)
                    .resolve()
                    .relative_to(root_path)
                    .as_posix()
                )
            except ValueError:
                continue
            if rows.get(rel, 0) > 0:
                affected += 1
        return affected

    affected = 0
    for image_path in image_paths:
        label_file = getattr(app, "files", None)
        label_path = (
            label_file.label_file_for(image_path)
            if label_file is not None
            else osp.splitext(image_path)[0] + ".json"
        )
        try:
            if read_file_meta(image_path, label_path).shape_count > 0:
                affected += 1
        except Exception:  # noqa: BLE001 - unreadable annotation is not a target
            continue
    return affected


def _is_gui_thread():
    """Return whether the caller runs on the widget/GUI thread."""

    app = QApplication.instance()
    if app is not None:
        return QThread.currentThread() == app.thread()
    return threading.current_thread() is threading.main_thread()


def _open_batch_repository(host):
    """Return ``(repository, owned_database)`` usable from this thread.

    ``DatasetDatabase`` connections are created with sqlite's default
    same-thread check.  Batch inference runs in ``BatchProcessingThread`` (a
    ``QThread``), so a worker must never touch the repository owned by the GUI
    thread.  Workers therefore receive an independent connection to the same
    database file; the caller closes it through the returned
    ``owned_database``.  GUI-thread callers reuse the host repository and own
    nothing.
    """

    host_repository = getattr(host, "dataset_repository", None)
    if host_repository is None:
        return None, None
    if _is_gui_thread():
        return host_repository, None
    database = getattr(host_repository, "db", None)
    path = getattr(database, "path", None)
    if not path:
        raise RuntimeError(
            "dataset repository is not backed by a database file"
        )
    worker_database = DatasetDatabase.open(path)
    try:
        worker_repository = DatasetRepository(worker_database)
    except Exception:
        worker_database.close()
        raise
    return worker_repository, worker_database


def _relative_to_dataset_root(image_file, dataset_root):
    """Return ``image_file`` relative to the dataset root as a POSIX path."""

    if not dataset_root:
        raise ValueError(
            "dataset root is not available for dataset database mode"
        )
    try:
        return (
            Path(image_file)
            .resolve()
            .relative_to(Path(dataset_root).resolve())
            .as_posix()
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"image is outside the dataset root: {image_file}"
        ) from exc


def _load_existing_shapes_for(host, image_file, repository=None):
    """Load skip-detection shapes from the active store for this thread."""

    owned_database = None
    if repository is None:
        repository, owned_database = _open_batch_repository(host)
    try:
        if repository is None:
            return load_existing_shapes(image_file)
        return load_existing_shapes(
            image_file,
            repository=repository,
            dataset_root=getattr(host, "dataset_root", None),
        )
    finally:
        if owned_database is not None:
            owned_database.close()


class BatchRangeDialog(QDialog):
    def __init__(
        self,
        image_count,
        start_index=1,
        parent=None,
        statuses=None,
        skip_statuses=(),
        allow_skip=True,
    ):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Auto Run"))
        self.setMinimumWidth(440)
        theme = get_theme()
        self.setStyleSheet(get_dialog_style() + f"""
            QLabel#rangeTitle {{ font-size: 18px; font-weight: 600; }}
            QLabel#rangeHint, QLabel#rangeSummary {{
                color: {theme["text_secondary"]};
                font-size: 12px;
            }}
            QSpinBox {{
                padding: 6px 12px;
                font-size: 14px;
            }}
            QPushButton {{ min-width: 60px; }}
            QPushButton#runButton {{
                background-color: {theme["primary"]};
                color: white;
                border-color: {theme["primary"]};
            }}
            QPushButton#runButton:hover {{
                background-color: {theme["primary_hover"]};
            }}
            QPushButton#runButton:pressed {{
                background-color: {theme["primary_pressed"]};
            }}
            """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)
        title = QLabel(self.tr("Image range"))
        title.setObjectName("rangeTitle")
        layout.addWidget(title)
        layout.addSpacing(6)
        hint = QLabel(self.tr("Select the first and last images to process."))
        hint.setObjectName("rangeHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(20)

        range_layout = QGridLayout()
        range_layout.setHorizontalSpacing(16)
        range_layout.setVerticalSpacing(8)
        range_layout.setColumnStretch(0, 1)
        range_layout.setColumnStretch(1, 1)
        self.from_input = QSpinBox()
        self.from_input.setRange(1, image_count)
        self.from_input.setValue(start_index)
        self.to_input = QSpinBox()
        self.to_input.setRange(start_index, image_count)
        self.to_input.setValue(image_count)
        self.from_input.valueChanged.connect(self.to_input.setMinimum)
        for column, (text, field) in enumerate(
            (
                (self.tr("From"), self.from_input),
                (self.tr("To"), self.to_input),
            )
        ):
            label = QLabel(text)
            label.setBuddy(field)
            field.setMinimumHeight(40)
            field.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            range_layout.addWidget(label, 0, column)
            range_layout.addWidget(field, 1, column)
        range_layout.setRowMinimumHeight(2, 8)
        skip_layout = QHBoxLayout()
        skip_layout.setContentsMargins(0, 0, 0, 0)
        skip_layout.setSpacing(12)
        skip_label = QLabel(self.tr("Skip statuses:"))
        skip_layout.addWidget(skip_label)
        skip_layout.addStretch()
        self.status_checkboxes = {}
        for status, text in (
            (False, self.tr("Pending")),
            (True, self.tr("Passed")),
            ("failed", self.tr("Failed")),
        ):
            checkbox = QCheckBox(text)
            checkbox.setChecked(allow_skip and status in skip_statuses)
            checkbox.setEnabled(allow_skip)
            self.status_checkboxes[status] = checkbox
            skip_layout.addWidget(checkbox)
        if not allow_skip:
            skip_label.setToolTip(
                self.tr(
                    "Status skipping is unavailable for video tracking and propagation."
                )
            )
            for checkbox in self.status_checkboxes.values():
                checkbox.setToolTip(skip_label.toolTip())
        range_layout.addLayout(skip_layout, 3, 0, 1, 2)
        range_layout.setRowMinimumHeight(4, 8)
        summary = QLabel()
        summary.setObjectName("rangeSummary")

        def update_summary():
            selected = self.to_input.value() - self.from_input.value() + 1
            selected_statuses = self.selected_skip_statuses()
            skipped = sum(
                status in selected_statuses
                for status in (statuses or [False] * image_count)[
                    self.from_input.value() - 1 : self.to_input.value()
                ]
            )
            summary.setText(
                self.tr("%s to process, %s skipped")
                % (selected - skipped, skipped)
                if selected_statuses
                else self.tr("%s of %s images selected")
                % (selected, image_count)
            )

        for checkbox in self.status_checkboxes.values():
            checkbox.toggled.connect(update_summary)
        self.from_input.valueChanged.connect(update_summary)
        self.to_input.valueChanged.connect(update_summary)
        update_summary()
        range_layout.addWidget(
            summary,
            5,
            0,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        cancel_button = QPushButton(self.tr("Cancel"))
        cancel_button.clicked.connect(self.reject)
        buttons.addWidget(cancel_button, 1)
        run_button = QPushButton(self.tr("Run"))
        run_button.setObjectName("runButton")
        run_button.setDefault(True)
        run_button.clicked.connect(self.accept)
        buttons.addWidget(run_button, 1)
        range_layout.addLayout(buttons, 5, 1)
        layout.addLayout(range_layout)

    def selected_skip_statuses(self):
        return [
            status
            for status, checkbox in self.status_checkboxes.items()
            if checkbox.isChecked()
        ]


class TextInputDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle(self.tr("Enter Text Prompt"))
        self.setFixedSize(400, 180)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.MSWindowsFixedSizeDialogHint
        )

        layout = QVBoxLayout()
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        prompt_label = QLabel(self.tr("Please enter your text prompt:"))
        prompt_label.setStyleSheet(
            f"font-size: 13px; color: {get_theme()['text']}; font-weight: 500;"
        )
        layout.addWidget(prompt_label)

        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText(self.tr("Enter prompt here..."))
        layout.addWidget(self.text_input)

        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)
        t = get_theme()
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {t["background"]};
                border-radius: 10px;
            }}

            QLineEdit {{
                border: 1px solid {t["border"]};
                border-radius: 8px;
                background-color: {t["background_secondary"]};
                font-size: 13px;
                height: 36px;
                padding: 0 12px;
                color: {t["text"]};
            }}

            QLineEdit:hover {{
                background-color: {t["background_hover"]};
            }}

            QLineEdit:focus {{
                border: 2px solid {t["highlight"]};
                background-color: {t["background_secondary"]};
            }}

            QPushButton {{
                min-width: 100px;
                height: 36px;
                border-radius: 8px;
                font-weight: 500;
                font-size: 13px;
            }}

            QPushButton[text="OK"] {{
                background-color: {t["primary"]};
                color: white;
                border: none;
            }}

            QPushButton[text="OK"]:hover {{
                background-color: {t["primary_hover"]};
            }}

            QPushButton[text="OK"]:pressed {{
                background-color: {t["primary"]};
            }}

            QPushButton[text="Cancel"] {{
                background-color: {t["surface"]};
                color: {t["text"]};
                border: 1px solid {t["border"]};
            }}

            QPushButton[text="Cancel"]:hover {{
                background-color: {t["background_hover"]};
            }}

            QPushButton[text="Cancel"]:pressed {{
                background-color: {t["surface"]};
            }}
        """)

    def get_input_text(self):
        if self.exec() == QDialog.DialogCode.Accepted:
            return self.text_input.text().strip()
        return ""


def get_image_size(image_path):
    with Image.open(image_path) as img:
        return img.size


def _load_existing_shapes_from_database(
    image_file, repository, dataset_root
):
    """Load skip-detection shapes from the dataset database."""

    relative = _relative_to_dataset_root(image_file, dataset_root)
    image = repository.find_image(relative)
    if image is None:
        logger.warning(
            "Image is not registered in the dataset; no existing shapes "
            "for %s",
            image_file,
        )
        return None
    try:
        annotation = repository.load_annotation(int(image["id"]))
        existing_shapes = []
        for shape_data in annotation.shapes:
            shape = Shape()
            shape.load_from_dict(shape_data, close=False)
            if shape.shape_type in ["rectangle", "rotation", "polygon"]:
                shape.selected = True
                existing_shapes.append(shape)
        return existing_shapes if existing_shapes else None
    except Exception as e:  # noqa: BLE001 - surfaced to the batch caller
        logger.error(
            "Failed to load existing shapes from the dataset database "
            f"for '{image_file}': {e}"
        )
        raise


def load_existing_shapes(image_file, repository=None, dataset_root=None):
    """
    Loads existing shapes for skip detection.

    In dataset database mode (``repository`` is given) the stored annotation
    is read from the dataset database; the JSON sidecar is not touched.
    Without a repository the legacy JSON sidecar is read.

    Args:
        image_file (str): The path to the image file.
        repository: The active dataset repository in DB mode, else None.
        dataset_root (str): The dataset root used to resolve ``image_file``
            to a database row in DB mode.

    Returns:
        list: A list of Shape objects, or None if no stored annotation shapes
              exist.
    """
    if repository is not None:
        return _load_existing_shapes_from_database(
            image_file, repository, dataset_root
        )
    label_file = osp.splitext(image_file)[0] + ".json"
    if not osp.exists(label_file):
        return None

    try:
        with io_open(label_file, "r") as f:
            data = json.load(f)

        shapes = data.get("shapes", [])
        if not shapes:
            return None

        existing_shapes = []
        for shape_data in shapes:
            shape = Shape()
            shape.load_from_dict(shape_data, close=False)
            if shape.shape_type in ["rectangle", "rotation", "polygon"]:
                shape.selected = True
                existing_shapes.append(shape)

        return existing_shapes if existing_shapes else None

    except Exception as e:
        logger.warning(f"Failed to load existing shapes: {e}")
        return None


def finish_processing(self, progress_dialog):
    if not getattr(self, "_batch_processing_active", False):
        progress_dialog.close()
        return

    try:
        target_file = self.image_list[self.current_index]
        self.import_image_folder(osp.dirname(target_file), load=False)
        target_index = self.fn_to_index[str(target_file)]
        signals_blocked = self.file_list_widget.blockSignals(True)
        try:
            self.file_list_widget.setCurrentRow(target_index)
        finally:
            self.file_list_widget.blockSignals(signals_blocked)
        self.load_file(target_file)
        QApplication.processEvents()
    finally:
        _reset_batch_processing_state(self)
        progress_dialog.close()

    popup = Popup(
        self.tr("Processing completed successfully!"),
        self,
        icon=new_icon_path("copy-green", "svg"),
    )
    popup.show_popup(self, position="center")


def cancel_operation(self):
    self.cancel_processing = True


def _start_batch_processing(self):
    self._batch_processing_active = True
    show_progress_dialog_and_process(self)


def _reset_batch_processing_state(self):
    self._batch_processing_active = False
    try:
        model_manager = self.auto_labeling_widget.model_manager
        loaded = getattr(model_manager, "loaded_model_config", None) or {}
        model = loaded.get("model")
        if model is not None and hasattr(model, "set_context"):
            model.set_context(None)
    except Exception:  # noqa: BLE001
        pass
    for attribute in (
        "text_prompt",
        "run_tracker",
        "image_index",
        "current_index",
        "_batch_start_index",
        "_batch_end_index",
        "_batch_image_list",
    ):
        if hasattr(self, attribute):
            delattr(self, attribute)


def _reset_auto_labeling_tracker(self):
    model_manager = self.auto_labeling_widget.model_manager
    if model_manager.loaded_model_config is None:
        return
    model_manager.set_auto_labeling_reset_tracker()


def _operator_name(host):
    """Return the active operator name, or ``""`` when none is logged in."""

    service = getattr(host, "operator_service", None)
    if service is None:
        gate = getattr(host, "operator_gate", None)
        service = getattr(gate, "service", None)
    session = getattr(service, "session", None)
    name = (
        getattr(session, "operator_name", "")
        if session is not None
        else ""
    )
    return name if isinstance(name, str) else ""


def _shape_relation_ids(shapes):
    return {
        shape.get("shape_id")
        for shape in shapes
        if isinstance(shape, dict) and shape.get("shape_id")
    }


def _merge_auto_labeling_relations(
    existing, auto_labeling_result, shapes
):
    """Keep relations whose endpoints survive and append incoming ones."""

    valid_ids = _shape_relation_ids(shapes)

    def valid(relation):
        return (
            isinstance(relation, dict)
            and relation.get("subject_id") in valid_ids
            and relation.get("object_id") in valid_ids
        )

    relations = [
        dict(relation)
        for relation in (existing.relations or ())
        if valid(relation)
    ]
    incoming = getattr(auto_labeling_result, "relations", None)
    if incoming is not None:
        for relation in incoming:
            if valid(relation):
                relations.append(dict(relation))
    return relations


def _prepare_auto_labeling_payload(host, auto_labeling_result):
    if auto_labeling_result is None:
        new_shapes = []
        new_description = ""
        new_tags = None
        new_flags = None
        replace = True
    else:
        auto_labeling = getattr(host, "auto_labeling_widget", None)
        model_manager = getattr(auto_labeling, "model_manager", None)
        model_config = getattr(model_manager, "loaded_model_config", None)
        tag_auto_shapes(auto_labeling_result.shapes, model_config)
        new_shapes = [
            shape.to_dict() for shape in auto_labeling_result.shapes
        ]
        new_description = auto_labeling_result.description
        new_tags = getattr(auto_labeling_result, "tags", None)
        new_flags = getattr(auto_labeling_result, "flags", None)
        replace = auto_labeling_result.replace
    auto_panel = getattr(host, "auto_labeling_widget", None)
    if getattr(auto_panel, "initial_preserve_annotations_state", False):
        # The panel's safe default is authoritative even when an adapter
        # hard-codes replace=True in its result.
        replace = False
    return new_shapes, new_description, new_tags, new_flags, replace


def _save_auto_labeling_result_to_database(
    host, image_file, auto_labeling_result, repository
):
    """Write one auto-labeling result into the dataset database."""

    new_shapes, new_description, new_tags, new_flags, replace = (
        _prepare_auto_labeling_payload(host, auto_labeling_result)
    )
    relative = _relative_to_dataset_root(
        image_file, getattr(host, "dataset_root", None)
    )
    image = repository.find_image(relative)
    if image is None:
        raise DatasetNotFoundError(
            f"image is not registered in the dataset: {relative}"
        )
    image_id = int(image["id"])
    existing = repository.load_annotation(image_id)

    new_description = str(new_description or "")
    shapes = (
        list(new_shapes)
        if replace
        else list(existing.shapes) + list(new_shapes)
    )
    description = (
        new_description
        if replace
        else (existing.description or "") + new_description
    )
    if new_tags is not None:
        tags = normalize_image_tags(
            new_tags, f"auto labeling result for {image_file}"
        )
    else:
        tags = list(existing.tags)
    flags = dict(existing.flags or {})
    if new_flags is not None:
        flags.update(new_flags)
    relations = _merge_auto_labeling_relations(
        existing, auto_labeling_result, shapes
    )
    # Machine-generated results count as a content change made by the
    # operator who started the run.  Without an operator, record the honest
    # sentinel instead of a stale name (same contract as the JSON path).
    operator_name = _operator_name(host)
    if operator_name:
        editor = operator_name
        modified_at = format_timestamp()
    else:
        editor = AUTHOR_NONE
        modified_at = ""
    annotation = ImageAnnotation(
        shapes=shapes,
        flags=flags,
        tags=tags,
        description=description,
        split=existing.split,
        relations=relations,
        extra=dict(existing.extra or {}),
        editor=editor,
        modified_at=modified_at,
    )
    repository.save_annotation(
        image_id,
        annotation,
        editor=editor,
        modified_at=modified_at,
    )
    return image_id


def save_auto_labeling_result(
    self, image_file, auto_labeling_result, *, repository=None
):
    """Save one auto-labeling result to the active annotation store.

    In dataset database mode the result is written through the dataset
    repository and no JSON sidecar is read or written.  ``repository`` lets a
    batch worker pass the independent connection it opened for its own thread;
    GUI-thread callers can omit it.  Database write failures are logged and
    re-raised instead of being reported as a successful save.
    """

    host_repository = getattr(self, "dataset_repository", None)
    if repository is not None or host_repository is not None:
        owned_database = None
        try:
            if repository is None:
                repository, owned_database = _open_batch_repository(self)
            if repository is None:
                raise RuntimeError(
                    "dataset database repository is not available"
                )
            _save_auto_labeling_result_to_database(
                self, image_file, auto_labeling_result, repository
            )
            return
        except Exception as e:
            logger.error(
                "Failed to save auto labeling result for image file "
                f"'{image_file}': {str(e)}"
            )
            raise
        finally:
            if owned_database is not None:
                owned_database.close()

    try:
        label_file = osp.splitext(image_file)[0] + ".json"
        if self.output_dir:
            label_file = osp.join(self.output_dir, osp.basename(label_file))

        new_shapes, new_description, new_tags, new_flags, replace = (
            _prepare_auto_labeling_payload(self, auto_labeling_result)
        )

        if osp.exists(label_file):
            with io_open(label_file, "r") as f:
                data = json.load(f)

            if replace:
                if (
                    data["shapes"] != new_shapes
                    or data.get("description", "") != new_description
                ):
                    data["checked"] = False
                data["shapes"] = new_shapes
                data["description"] = new_description
            else:
                if new_shapes or new_description:
                    data["checked"] = False
                data["shapes"].extend(new_shapes)
                if "description" in data:
                    data["description"] += new_description
                else:
                    data["description"] = new_description
            if new_tags is not None:
                tags = normalize_image_tags(
                    new_tags, f"auto labeling result for {image_file}"
                )
                if data.get(IMAGE_TAGS_FIELD) != tags:
                    data["checked"] = False
                data[IMAGE_TAGS_FIELD] = tags
        else:
            if self._config["store_data"]:
                with open(image_file, "rb") as f:
                    image_data = f.read()
                image_data = base64.b64encode(image_data).decode("utf-8")
            else:
                image_data = None

            image_path = osp.basename(image_file)
            image_width, image_height = get_image_size(image_file)

            data = {
                "version": __version__,
                "flags": {},
                "checked": False,
                "shapes": new_shapes,
                "imagePath": image_path,
                "imageData": image_data,
                "imageHeight": image_height,
                "imageWidth": image_width,
                "description": new_description,
            }
            if new_tags is not None:
                data[IMAGE_TAGS_FIELD] = normalize_image_tags(
                    new_tags, f"auto labeling result for {image_file}"
                )

        if new_flags is not None:
            flags = data.setdefault("flags", {})
            if any(
                key not in flags or flags[key] != value
                for key, value in new_flags.items()
            ):
                data["checked"] = False
            flags.update(new_flags)

        # Machine-generated results still count as a content change made by
        # the operator who started the run.  When no operator is available
        # (programmatic use), record the honest sentinel instead of a stale
        # name.
        operator_name = ""
        service = getattr(self, "operator_service", None)
        if service is not None:
            operator_name = service.session.operator_name
        if operator_name:
            stamp_attribution(data, operator_name)
        else:
            data[AUTHOR_FIELD] = AUTHOR_NONE
            data.pop("modified_at", None)

        with io_open(label_file, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    except Exception as e:
        logger.error(
            f"Failed to save auto labeling result for image file '{image_file}': {str(e)}"
        )


class BatchProcessingThread(QThread):
    progress_updated = pyqtSignal(int, str)
    processing_finished = pyqtSignal()
    error_occurred = pyqtSignal(str)

    def __init__(
        self,
        app,
        image_list,
        image_index,
        model_type,
        text_prompt,
        run_tracker,
        skip_detection,
    ):
        super().__init__()
        self.app = app
        self.image_list = image_list
        self.image_index = image_index
        self.model_type = model_type
        self.text_prompt = text_prompt
        self.run_tracker = run_tracker
        self.skip_detection = skip_detection

    def run(self):
        total_images = len(self.image_list)
        start_index = self.image_index
        image_count = total_images - start_index
        repository = None
        worker_database = None
        try:
            # The host repository belongs to the GUI thread.  A worker must
            # open its own SQLite connection to the same database file.
            repository, worker_database = _open_batch_repository(self.app)
            while (
                self.image_index < total_images
                and not self.app.cancel_processing
            ):
                image_file = self.image_list[self.image_index]

                if self.text_prompt:
                    result = self.app.auto_labeling_widget.model_manager.predict_shapes(
                        self.app.image,
                        image_file,
                        text_prompt=self.text_prompt,
                        batch=True,
                    )
                elif self.run_tracker:
                    result = self.app.auto_labeling_widget.model_manager.predict_shapes(
                        self.app.image,
                        image_file,
                        run_tracker=self.run_tracker,
                        batch=True,
                    )
                else:
                    existing_shapes = None
                    if (
                        self.model_type in _SKIP_DET_MODELS
                        and self.skip_detection
                    ):
                        existing_shapes = _load_existing_shapes_for(
                            self.app, image_file, repository=repository
                        )
                    result = self.app.auto_labeling_widget.model_manager.predict_shapes(
                        self.app.image,
                        image_file,
                        batch=True,
                        existing_shapes=existing_shapes,
                    )

                if repository is not None:
                    save_auto_labeling_result(
                        self.app, image_file, result, repository=repository
                    )
                else:
                    save_auto_labeling_result(self.app, image_file, result)
                self.image_index += 1
                completed = self.image_index - start_index
                self.progress_updated.emit(
                    completed,
                    f"Progress: {completed}/{image_count}",
                )

            self.app.image_index = self.image_index
            self.processing_finished.emit()
        except Exception as e:
            self.app.image_index = self.image_index
            self.error_occurred.emit(str(e))
        finally:
            if worker_database is not None:
                try:
                    worker_database.close()
                except Exception as error:  # noqa: BLE001
                    logger.warning(
                        "Failed to close batch dataset connection: %s",
                        error,
                    )
            _reset_auto_labeling_tracker(self.app)


def process_next_image(self, progress_dialog, batch=True):
    """Process images in batch mode.

    Args:
        progress_dialog: Progress dialog widget for displaying progress.
        batch: If True, results are saved directly without updating canvas.
               If False, results trigger UI updates and canvas refresh.
               Defaults to True for batch processing mode.
    """
    model_type = self.auto_labeling_widget.model_manager.loaded_model_config[
        "type"
    ]
    model = self.auto_labeling_widget.model_manager.loaded_model_config[
        "model"
    ]
    total_images = self._batch_end_index
    image_count = total_images - self._batch_start_index
    self._progress_dialog = progress_dialog

    batch_processing_mode = "default"
    if model_type == "remote_server":
        batch_processing_mode = model.get_batch_processing_mode()

    if (
        model_type not in _BATCH_PROCESSING_VIDEO_MODELS
        and batch_processing_mode != "video"
    ):
        skip_detection = (
            self.auto_labeling_widget.button_skip_detection.isChecked()
        )
        task_images = getattr(self, "_batch_image_list", None)
        self._batch_thread = BatchProcessingThread(
            self,
            (
                task_images
                if task_images is not None
                else self.image_list[:total_images]
            ),
            0 if task_images is not None else self.image_index,
            model_type,
            self.text_prompt,
            self.run_tracker,
            skip_detection,
        )

        def _on_progress(value, label):
            progress_dialog.setValue(value)
            progress_dialog.setLabelText(label)

        def _on_error(msg):
            _reset_batch_processing_state(self)
            progress_dialog.close()
            logger.error(f"Error occurred while processing images: {msg}")
            popup = Popup(
                self.tr("Error occurred while processing images!"),
                self,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self, position="center")

        self._batch_thread.progress_updated.connect(_on_progress)
        self._batch_thread.processing_finished.connect(
            lambda: finish_processing(self, progress_dialog)
        )
        self._batch_thread.error_occurred.connect(_on_error)
        self._batch_thread.start()
        return

    try:
        while (self.image_index < total_images) and (
            not self.cancel_processing
        ):
            image_file = self.image_list[self.image_index]

            batch_processing_mode = "default"
            if model_type == "remote_server":
                batch_processing_mode = model.get_batch_processing_mode()
                if batch_processing_mode == "video":
                    def _remote_progress_begin(total, text):
                        if progress_dialog is not None:
                            progress_dialog.setMaximum(max(1, int(total)))
                            progress_dialog.setValue(0)
                            progress_dialog.setLabelText(text)
                            QApplication.processEvents()

                    def _remote_progress_update(value, total, text):
                        if progress_dialog is not None:
                            progress_dialog.setMaximum(max(1, int(total)))
                            progress_dialog.setValue(int(value))
                            progress_dialog.setLabelText(text)
                            QApplication.processEvents()

                    model.set_context(
                        RemoteServerContext(
                            image_list=list(self.image_list),
                            batch_processing_active=True,
                            batch_start_index=self._batch_start_index,
                            batch_end_index=self._batch_end_index,
                            cancel_requested=lambda: bool(
                                self.cancel_processing
                            ),
                            progress_begin=_remote_progress_begin,
                            progress_update=_remote_progress_update,
                            save_result=lambda image_file, result: (
                                save_auto_labeling_result(
                                    self, image_file, result
                                )
                            ),
                        )
                    )
                    self.filename = image_file
                    self.load_file(self.filename)
                    batch = False
            elif model_type in _BATCH_PROCESSING_VIDEO_MODELS:
                self.filename = image_file
                self.load_file(self.filename)
                batch = False

            if self.text_prompt:
                auto_labeling_result = (
                    self.auto_labeling_widget.model_manager.predict_shapes(
                        self.image,
                        image_file,
                        text_prompt=self.text_prompt,
                        batch=batch,
                    )
                )
            elif self.run_tracker:
                auto_labeling_result = (
                    self.auto_labeling_widget.model_manager.predict_shapes(
                        self.image,
                        image_file,
                        run_tracker=self.run_tracker,
                        batch=batch,
                    )
                )
                if batch_processing_mode == "video":
                    logger.info("Video propagation completed, breaking loop")
                    self.image_index = total_images
                    break
            else:
                existing_shapes = None
                if (
                    model_type in _SKIP_DET_MODELS
                    and self.auto_labeling_widget.button_skip_detection.isChecked()
                ):
                    existing_shapes = _load_existing_shapes_for(
                        self, image_file
                    )

                auto_labeling_result = (
                    self.auto_labeling_widget.model_manager.predict_shapes(
                        self.image,
                        image_file,
                        batch=batch,
                        existing_shapes=existing_shapes,
                    )
                )

            if batch:
                save_auto_labeling_result(
                    self, image_file, auto_labeling_result
                )

            self.image_index += 1
            completed = self.image_index - self._batch_start_index
            progress_dialog.setValue(completed)
            progress_dialog.setLabelText(
                f"Progress: {completed}/{image_count}"
            )
            QApplication.processEvents()

        finish_processing(self, progress_dialog)

    except Exception as e:
        _reset_batch_processing_state(self)
        progress_dialog.close()

        logger.error(f"Error occurred while processing images: {e}")
        popup = Popup(
            self.tr("Error occurred while processing images!"),
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
    finally:
        _reset_auto_labeling_tracker(self)


def show_progress_dialog_and_process(self):
    self.cancel_processing = False
    task_images = getattr(self, "_batch_image_list", None)
    image_count = (
        len(task_images)
        if task_images is not None
        else self._batch_end_index - self._batch_start_index
    )

    progress_dialog = QProgressDialog(
        self.tr("Processing..."),
        self.tr("Cancel"),
        0,
        image_count,
        self,
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Batch Processing"))
    progress_dialog.setMinimumWidth(400)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setAutoClose(False)
    progress_dialog.setAutoReset(False)

    progress_dialog.setValue(0)
    progress_dialog.setLabelText(f"Progress: 0/{image_count}")
    progress_bar = progress_dialog.findChild(QtWidgets.QProgressBar)

    if progress_bar:
        model_type = (
            self.auto_labeling_widget.model_manager.loaded_model_config.get(
                "type", ""
            )
        )
        batch_processing_mode = "default"
        if model_type == "remote_server":
            model = self.auto_labeling_widget.model_manager.loaded_model_config.get(
                "model"
            )
            batch_processing_mode = model.get_batch_processing_mode()

        def update_progress(value):
            if batch_processing_mode != "video":
                progress_dialog.setLabelText(f"{value}/{image_count}")

        progress_bar.valueChanged.connect(update_progress)

    t = get_theme()
    progress_dialog.setStyleSheet(f"""
        QProgressDialog {{
            background-color: {t["background"]};
            border-radius: 12px;
            min-width: 280px;
            min-height: 120px;
            padding: 20px;
        }}
        QProgressBar {{
            border: none;
            border-radius: 4px;
            background-color: {t["surface"]};
            text-align: center;
            color: {t["text"]};
            font-size: 13px;
            min-height: 20px;
            max-height: 20px;
            margin: 16px 0;
        }}
        QProgressBar::chunk {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {t["primary"]},
                stop:0.5 {t["highlight"]},
                stop:1 {t["primary"]});
            border-radius: 3px;
        }}
        QLabel {{
            color: {t["text"]};
            font-size: 13px;
            font-weight: 500;
            margin-bottom: 8px;
        }}
        QPushButton {{
            background-color: {t["surface"]};
            border: 1px solid {t["border"]};
            border-radius: 6px;
            font-weight: 500;
            font-size: 13px;
            color: {t["primary"]};
            min-width: 82px;
            height: 36px;
            padding: 0 16px;
            margin-top: 16px;
        }}
        QPushButton:hover {{
            background-color: {t["background_hover"]};
        }}
        QPushButton:pressed {{
            background-color: {t["surface"]};
        }}
    """)
    progress_dialog.canceled.connect(lambda: cancel_operation(self))
    progress_dialog.show()

    QTimer.singleShot(200, lambda: process_next_image(self, progress_dialog))


def run_all_images(self):
    if getattr(self, "_batch_processing_active", False):
        logger.warning("Batch processing is already running.")
        return

    if len(self.image_list) < 1:
        return

    ensure_operator = getattr(self, "_ensure_operator", None)
    if ensure_operator is not None and not ensure_operator():
        return

    if self.auto_labeling_widget.model_manager.loaded_model_config is None:
        self.auto_labeling_widget.model_manager.new_model_status.emit(
            self.tr("Model is not loaded. Choose a mode to continue.")
        )
        return

    if (
        self.auto_labeling_widget.model_manager.loaded_model_config["type"]
        in _BATCH_PROCESSING_INVALID_MODELS
    ):
        logger.warning(
            f"The model `{self.auto_labeling_widget.model_manager.loaded_model_config['type']}`"
            f" is not supported for this action."
            f" Please choose a valid model to execute."
        )
        self.auto_labeling_widget.model_manager.new_model_status.emit(
            self.tr(
                "Invalid model type, please choose a valid model_type to run."
            )
        )
        return

    if not self.may_continue():
        return

    config = self.auto_labeling_widget.model_manager.loaded_model_config
    allow_skip = config["type"] not in _BATCH_PROCESSING_VIDEO_MODELS
    if config["type"] == "remote_server":
        allow_skip = config["model"].get_batch_processing_mode() != "video"
    database_mode = getattr(self, "dataset_repository", None) is not None
    if database_mode and allow_skip:
        # The dataset database has no review ("checked") state.  Reading a
        # JSON sidecar to skip images would either skip everything ("pending")
        # or ignore stale statuses, so status skipping is disabled and the
        # selected range is processed in full.
        logger.warning(
            "Status skipping is unavailable in dataset database mode; "
            "processing the full selected range."
        )
        allow_skip = False
    statuses = [
        self.file_list_widget.item(index).data(Qt.ItemDataRole.UserRole)
        for index in range(len(self.image_list))
    ]
    saved_statuses = self.settings.value("batch/skip_statuses", []) or []
    status_values = {"pending": False, "passed": True, "failed": "failed"}
    current_index = self.fn_to_index[str(self.filename)]
    response = BatchRangeDialog(
        len(self.image_list),
        current_index + 1,
        parent=self,
        statuses=statuses,
        skip_statuses=[
            status_values[key]
            for key in saved_statuses
            if key in status_values
        ],
        allow_skip=allow_skip,
    )
    if response.exec() != QDialog.DialogCode.Accepted:
        return

    skip_statuses = response.selected_skip_statuses() if allow_skip else []
    if allow_skip:
        self.settings.setValue(
            "batch/skip_statuses",
            [
                key
                for key, value in status_values.items()
                if value in skip_statuses
            ],
        )
    task_images = None
    if skip_statuses:
        task_images = []
        for image_file in self.image_list[
            response.from_input.value() - 1 : response.to_input.value()
        ]:
            label_file = osp.splitext(image_file)[0] + ".json"
            if self.output_dir:
                label_file = osp.join(
                    self.output_dir, osp.basename(label_file)
                )
            try:
                data = {}
                if osp.exists(label_file):
                    with io_open(label_file, "r") as f:
                        data = json.load(f)
                checked = data.get("checked", False)
                status = "failed" if checked == "failed" else checked is True
            except (OSError, ValueError, AttributeError) as error:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Auto Run"),
                    self.tr("Unable to read annotation status: %s")
                    % label_file,
                )
                logger.error(f"Failed to read annotation status: {error}")
                return
            if status not in skip_statuses:
                task_images.append(image_file)
        if not task_images:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Auto Run"),
                self.tr(
                    "No images to process with the selected skip statuses."
                ),
            )
            return

    self._batch_image_list = task_images
    logger.info("Start running all images...")

    self.current_index = current_index
    self._batch_start_index = response.from_input.value() - 1
    self._batch_end_index = response.to_input.value()
    self.image_index = self._batch_start_index
    self.text_prompt = ""
    self.run_tracker = False

    auto_panel = self.auto_labeling_widget
    if not getattr(auto_panel, "initial_preserve_annotations_state", True):
        selected_images = (
            self._batch_image_list
            if task_images is not None
            else self.image_list[self._batch_start_index : self._batch_end_index]
        )
        affected = _count_images_with_existing_annotations(
            self, selected_images
        )
        if affected:
            confirm = getattr(
                self, "confirm_replace_existing_annotations", None
            )
            if confirm is not None and not confirm(affected):
                return

    model_type = self.auto_labeling_widget.model_manager.loaded_model_config[
        "type"
    ]

    if model_type == "remote_server":
        batch_processing_mode = "default"
        model = self.auto_labeling_widget.model_manager.loaded_model_config[
            "model"
        ]
        if hasattr(model, "get_batch_processing_mode"):
            batch_processing_mode = model.get_batch_processing_mode()
        else:
            batch_processing_mode = "default"
        if batch_processing_mode is None:
            self.auto_labeling_widget.model_manager.new_model_status.emit(
                self.tr(
                    "Batch processing is not supported for the current task."
                )
            )
            return
        if batch_processing_mode == "video":
            self.run_tracker = True
            _start_batch_processing(self)
        elif batch_processing_mode == "text_prompt":
            text_input_dialog = TextInputDialog(parent=self)
            self.text_prompt = text_input_dialog.get_input_text()
            if self.text_prompt:
                _start_batch_processing(self)
        else:
            _start_batch_processing(self)
    elif model_type in _BATCH_PROCESSING_AUTO_GRID_MODELS:
        self.auto_labeling_widget.model_manager.set_auto_labeling_marks(
            [{"type": "auto_grid"}]
        )
        _start_batch_processing(self)
    elif model_type in _BATCH_PROCESSING_TEXT_PROMPT_MODELS:
        text_input_dialog = TextInputDialog(parent=self)
        self.text_prompt = text_input_dialog.get_input_text()
        if self.text_prompt or model_type == "yoloe":
            _start_batch_processing(self)
    elif (
        self.auto_labeling_widget.model_manager.loaded_model_config["type"]
        == "florence2"
    ):
        self.text_prompt = self.auto_labeling_widget.edit_text.text()
        _start_batch_processing(self)
    elif (
        self.auto_labeling_widget.model_manager.loaded_model_config["type"]
        in _BATCH_PROCESSING_VIDEO_MODELS
    ):
        self.run_tracker = True
        _start_batch_processing(self)
    else:
        _start_batch_processing(self)
