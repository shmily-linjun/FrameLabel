"""Opening, navigating, saving and deleting label files.

The labeling window works on one image at a time, but most of its commands are
file operations: open a file/folder, move to the next or previous image, save,
close, delete and import extra files.  These rules used to live on
``LabelingWidget`` next to the annotation editing code; keeping them here makes
the file lifecycle readable on its own.

The host (``LabelingWidget``) owns the state (``filename``, ``image_path``,
``label_file``, ``dirty``, the file table controller and the action registry);
this class is stateless and only reads/mutates the host.
"""

import os
import os.path as osp
import re
import shutil
from datetime import datetime
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from ...app_info import __appname__, __version__
from . import utils
from .label_file import LabelFile, LabelFileError
from .logger import logger
from .schema import CHECKED_FIELD, IMAGE_TAGS_FIELD
from .shape import Shape
from .utils.file_meta import FileMeta, SPLIT_KEYS
from .utils.file_search import (
    filter_image_files,
    matches_query_label_data,
    parse_search_query,
)
from anylabeling.views.file_dialogs import choose_directory, choose_open_file, choose_open_files, choose_save_file

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"


def _unescape_filter_value(value):
    """Remove one level of backslash escaping from a raw filter value."""
    result = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            result.append(value[index + 1])
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)



class DatabaseLabelFile:
    """Minimal LabelFile-shaped holder for an annotation loaded from SQLite.

    ``FileSession.load_file`` and the rest of the view expect a label file
    object with ``shapes``/``flags``/``other_data``/``image_data``.  In database
    mode there is no JSON file, so this object carries the same fields and uses
    the image path as its save identity.
    """

    suffix = ".db"

    def __init__(
        self,
        filename,
        image_data,
        resolved_image_path,
        shapes,
        flags,
        other_data,
    ):
        self.filename = filename
        self.image_path = resolved_image_path
        self.resolved_image_path = resolved_image_path
        self.image_data = image_data
        self.shapes = shapes
        self.flags = flags
        self.other_data = other_data


class FileSession:
    """File lifecycle commands of the labeling window."""

    def __init__(self, host):
        self.host = host
        self._import_runner = None

    def _register_dataset(self, directory):
        """Record an opened/created dataset in platform.db (best effort).

        The registry provider is installed by ``MainWindow`` on the real
        labeling widget; unit-test hosts leave it unset, so tests never write
        into the machine-level database.  Registration failures must not stop
        opening the dataset.

        Re-opening a known dataset refreshes ``last_opened_at`` so the
        title-bar chip can list the most recently opened datasets, no matter
        whether the folder was opened from the chip, the menu or a dialog
        (fork.93).
        """

        provider = getattr(self.host, "dataset_registry", None)
        if provider is None:
            return
        try:
            registry = provider() if callable(provider) else provider
            root = str(Path(directory).resolve())
            db_path = str(Path(root) / "xanylabeling.db")
            entry = registry.get_by_path(db_path)
            if entry is None:
                registry.add_from_folder(
                    root, display_name=Path(root).name
                )
            else:
                registry.touch(entry.uuid)
        except Exception:  # noqa: BLE001 - opening must still work
            logger.exception("failed to register dataset: %s", directory)

    def _ensure_dataset_for_folder(self, directory):
        """Create ``xanylabeling.db`` for a JSON-only folder on first open.

        The source JSON files are imported read-only, so opening a legacy
        project once migrates it into the database and later opens use the DB.
        A folder with no images becomes an empty dataset (fork.101).  Returns
        ``True`` when a database is available and ``False`` on a hard failure.
        """

        database_path = Path(directory) / "xanylabeling.db"
        if database_path.is_file():
            return True
        if not osp.isdir(directory):
            self.host.error_message(
                self.host.tr("Error creating dataset"),
                self.host.tr("<b>%s</b> is not a folder.") % directory,
            )
            return False
        try:
            with os.scandir(directory) as entries:
                for _entry in entries:
                    pass
        except OSError as exc:
            self.host.error_message(
                self.host.tr("Error creating dataset"),
                self.host.tr("<b>%s</b><br/>%s") % (directory, exc),
            )
            return False
        images = [
            path
            for path in utils.scan_all_images(directory)
            if ".trash" not in Path(path).parts
            and "_delete_" not in Path(path).parts
        ]
        if not images:
            scan_errors = []
            for _root, _directories, _files in os.walk(
                directory, onerror=scan_errors.append
            ):
                pass
            if scan_errors:
                self.host.error_message(
                    self.host.tr("Error creating dataset"),
                    self.host.tr("<b>%s</b><br/>%s")
                    % (directory, scan_errors[0]),
                )
                return False
            from ...services.dataset.creation import (
                DatasetCreationError,
                create_empty_dataset,
            )

            try:
                create_empty_dataset(
                    directory,
                    app_version=__version__,
                    require_empty=False,
                )
            except DatasetCreationError as exc:
                self.host.error_message(
                    self.host.tr("Error creating dataset"),
                    self._dataset_creation_error_text(exc),
                )
                return False
            self._created_empty_dataset = True
            return True
        from ...services.dataset.duplicates import actions_from_choices
        from ...services.dataset.importer import (
            import_xlabel_folder,
            scan_duplicates,
        )
        from ..duplicate_review import DuplicateReviewDialog

        duplicate_actions = {}
        groups = scan_duplicates(directory)
        if groups:
            review = DuplicateReviewDialog(groups, self.host)
            if not review.exec():
                self.host.status(self.host.tr("Dataset creation cancelled."))
                return False
            duplicate_actions = actions_from_choices(
                groups, review.choices()
            )

        QtWidgets.QApplication.setOverrideCursor(
            QtCore.Qt.CursorShape.WaitCursor
        )
        try:
            self.host.status(
                self.host.tr("Creating dataset database…")
            )
            QtWidgets.QApplication.processEvents()
            report = import_xlabel_folder(
                directory, duplicate_actions=duplicate_actions
            )
        except Exception as exc:  # noqa: BLE001 - fall back to JSON mode
            self.host.error_message(
                self.host.tr("Dataset database"),
                self.host.tr(
                    "Could not create a dataset database in <b>%s</b>:<br/>%s"
                )
                % (directory, exc),
            )
            return False
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.host.status(
            self.host.tr(
                "Dataset database created: %s (duplicates skipped: %d, "
                "merged: %d)"
            )
            % (
                database_path,
                report.duplicates_skipped,
                report.annotations_merged,
            )
        )
        if report.errors:
            self.host.status(
                self.host.tr(
                    "Dataset database created with %d file errors; see logs."
                )
                % len(report.errors)
            )
        self._register_dataset(directory)
        return True

    def _open_dataset_for_folder(self, directory):
        """Open ``<directory>/xanylabeling.db``; False means a hard error."""

        database_path = Path(directory) / "xanylabeling.db"
        if not database_path.is_file():
            return None
        from ...services.dataset import DatasetDatabase, DatasetRepository
        try:
            database = DatasetDatabase.open(database_path)
            repository = DatasetRepository(database)
        except Exception as exc:  # noqa: BLE001 - reported to the operator
            if "database" in locals():
                try:
                    database.close()
                except Exception:  # noqa: BLE001 - preserve original error
                    pass
            self.host.error_message(
                self.host.tr("Error opening dataset"),
                self.host.tr("<b>%s</b><br/>%s") % (database_path, exc),
            )
            return False
        self._close_dataset()
        self.host.dataset_database = database
        self.host.dataset_repository = repository
        self.host.dataset_root = str(Path(directory).resolve())
        self.host.dataset_image_id = None
        self.host.output_dir = None
        self._emit_dataset_changed()
        self._register_dataset(directory)
        # The DB's imported_at is authoritative; a legacy JSON-mode sidecar
        # would only confuse users and is no longer read in DB mode.
        legacy_sidecar = Path(directory) / ".xanylabeling_import_time.json"
        if legacy_sidecar.is_file():
            try:
                legacy_sidecar.unlink()
                logger.info("Removed legacy import-time sidecar: %s", legacy_sidecar)
            except OSError:
                logger.warning(
                    "Could not remove legacy import-time sidecar: %s",
                    legacy_sidecar,
                )
        return repository

    def _close_dataset(self):
        database = getattr(self.host, "dataset_database", None)
        if database is not None:
            try:
                database.close()
            except Exception:  # noqa: BLE001 - best effort on switch/close
                logger.exception("failed to close dataset database")
        self.host.dataset_database = None
        self.host.dataset_repository = None
        self.host.dataset_root = None
        self.host.dataset_image_id = None
        self._emit_dataset_changed()
        # A widget from the previous dataset must not stay visible in the
        # "Classes" tab or the object-edit dialog (fork.92).
        panel = getattr(self.host, "label_manager_widget", None)
        if panel is not None:
            panel.invalidate()
        refresh_categories = getattr(
            self.host, "refresh_label_dialog_categories", None
        )
        if refresh_categories is not None:
            refresh_categories()

    def import_project_dialog(self):
        """Import X-AnyLabeling JSON files into a dataset DB, then open it."""

        directory = choose_directory(
            self.host,
            self.host.tr("Import Project (X-AnyLabeling)"),
            self.host.current_path(),
        )
        if not directory:
            return
        database_path = Path(directory) / "xanylabeling.db"
        overwrite = "skip"
        if database_path.exists():
            box = QtWidgets.QMessageBox(self.host)
            box.setWindowTitle(self.host.tr("Import Project"))
            box.setText(
                self.host.tr(
                    "A dataset database already exists in this directory."
                )
            )
            box.setInformativeText(
                self.host.tr(
                    "Skip existing images or replace their annotations?"
                )
            )
            skip_button = box.addButton(
                self.host.tr("Skip Existing"),
                QtWidgets.QMessageBox.ButtonRole.AcceptRole,
            )
            replace_button = box.addButton(
                self.host.tr("Replace Existing"),
                QtWidgets.QMessageBox.ButtonRole.DestructiveRole,
            )
            box.addButton(
                self.host.tr("Cancel"), QtWidgets.QMessageBox.ButtonRole.RejectRole
            )
            box.exec()
            if box.clickedButton() is skip_button:
                overwrite = "skip"
            elif box.clickedButton() is replace_button:
                overwrite = "replace"
            else:
                return
        from ...services.dataset.importer import import_xlabel_folder

        try:
            report = import_xlabel_folder(directory, overwrite=overwrite)
        except Exception as exc:  # noqa: BLE001 - surfaced to the operator
            self.host.error_message(
                self.host.tr("Import failed"), self.host.tr("<b>%s</b>") % exc
            )
            return
        details = [
            self.host.tr("Images: %d") % report.images,
            self.host.tr("Labeled: %d") % report.labeled_images,
            self.host.tr("Objects: %d") % report.objects,
            self.host.tr("Skipped: %d") % report.skipped,
            self.host.tr("Errors: %d") % len(report.errors),
        ]
        if report.backup_path:
            details.append(
                self.host.tr("Backup: %s") % str(report.backup_path)
            )
        if report.errors:
            details.append("")
            details.extend(report.errors[:5])
        QtWidgets.QMessageBox.information(
            self.host,
            self.host.tr("Import Project"),
            "\n".join(details),
        )
        self.host.import_image_folder(directory, load=True)

    def show_trash_dialog(self):
        if getattr(self.host, "dataset_repository", None) is None:
            self.host.status(
                self.host.tr("Recycle bin is available in dataset mode only.")
            )
            return
        from .widgets.trash_dialog import TrashDialog

        dialog = TrashDialog(self.host, parent=self.host)
        dialog.exec()
        if getattr(self.host, "dataset_repository", None) is not None:
            self.host.import_image_folder(self.host.dataset_root, load=True)

    def move_images_to_trash(self, paths):
        """Move several dataset images to ``.trash`` and soft-delete them.

        Returns ``(moved, errors)``.  The file move and the database update are
        performed per image and rolled back together; a failure on one image
        does not stop the rest.  This is the batch counterpart of
        :meth:`_trash_current_image` used by the file-list context menu.
        """

        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            return 0, []
        root_path = Path(root)
        current = (
            osp.normcase(osp.abspath(str(self.host.filename)))
            if getattr(self.host, "filename", None)
            else None
        )
        moved = 0
        errors = []
        seen = set()
        for raw_path in paths:
            image_path = Path(str(raw_path))
            key = osp.normcase(osp.abspath(str(image_path)))
            if key in seen:
                continue
            seen.add(key)
            try:
                relative = osp.relpath(
                    image_path, root_path
                ).replace(os.sep, "/")
            except ValueError:
                errors.append(f"{image_path.name}: outside the dataset")
                continue
            image = repository.find_image(relative)
            if image is None:
                errors.append(f"{image_path.name}: not in the dataset")
                continue
            source = root_path / image["rel_path"]
            target = (
                root_path
                / ".trash"
                / str(image["id"])
                / source.name
            )
            if not source.is_file():
                errors.append(f"{source.name}: file is missing")
                continue
            if target.exists():
                errors.append(f"{source.name}: already in the recycle bin")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(source), str(target))
                repository.delete_image(image["id"])
            except Exception as exc:  # noqa: BLE001 - roll back this image
                if target.exists() and not source.exists():
                    shutil.move(str(target), str(source))
                errors.append(f"{source.name}: {exc}")
                continue
            moved += 1

        if moved:
            self.host.dataset_image_id = None
            # The cursor must stay where the operator left it: rows removed
            # above it shift it up, and when the open image itself goes to the
            # bin the file that took its place (or the previous one) is opened
            # instead of jumping back to the first row (fork.93).
            old_row = self.host.file_list_widget.currentRow()
            removed_before = 0
            for row in range(max(old_row, 0)):
                candidate = self.host._file_path_at(row)
                if candidate and osp.normcase(
                    osp.abspath(str(candidate))
                ) in seen:
                    removed_before += 1
            self._load_database_folder(
                root,
                repository,
                load=False,
                select_first=False,
            )
            if self.host.file_list_widget.count() > 0:
                target_row = None
                if current is not None:
                    for row in range(self.host.file_list_widget.count()):
                        candidate = self.host._file_path_at(row)
                        if candidate and osp.normcase(
                            osp.abspath(candidate)
                        ) == current:
                            target_row = row
                            break
                if target_row is None:
                    target_row = max(
                        0,
                        min(
                            old_row - removed_before,
                            self.host.file_list_widget.count() - 1,
                        ),
                    )
                self.host.filename = None
                self.host.file_list_widget.setCurrentRow(target_row)
                selected = self.host._file_path_at(target_row)
                if selected:
                    self.host.load_file(selected)
            else:
                self.host.reset_state()
            self.host.status(
                self.host.tr("Moved %d image(s) to the recycle bin.")
                % moved
            )
        return moved, errors

    def _trash_current_image(self):
        repository = getattr(self.host, "dataset_repository", None)
        image_id = getattr(self.host, "dataset_image_id", None)
        if repository is None or image_id is None:
            self.host.status(self.host.tr("No dataset image is open."))
            return False
        image = repository.get_image(image_id)
        if image is None:
            return False
        root = Path(self.host.dataset_root)
        source = root / image["rel_path"]
        trash_dir = root / ".trash" / str(image_id)
        target = trash_dir / source.name
        if not source.is_file():
            self.host.error_message(
                self.host.tr("Error deleting image"),
                self.host.tr("<b>%s</b> does not exist.") % source,
            )
            return False
        if target.exists():
            self.host.error_message(
                self.host.tr("Error deleting image"),
                self.host.tr("<b>%s</b> already exists.") % target,
            )
            return False
        trash_dir.mkdir(parents=True, exist_ok=True)
        # Remember the cursor before the list is rebuilt: the trashed image is
        # the current one, so the list must open its neighbour (the file that
        # slid into this slot, else the previous one) instead of row 0
        # (fork.93).
        old_row = self.host.file_list_widget.currentRow()
        try:
            shutil.move(str(source), str(target))
            repository.delete_image(image_id)
        except Exception as exc:  # noqa: BLE001 - restore the file on failure
            if target.exists() and not source.exists():
                shutil.move(str(target), str(source))
            self.host.error_message(
                self.host.tr("Error deleting image"),
                self.host.tr("<b>%s</b>") % exc,
            )
            return False
        self.host.dataset_image_id = None
        self._load_database_folder(
            root, repository, load=False, select_first=False
        )
        if self.host.file_list_widget.count() == 0:
            self.host.reset_state()
        else:
            target_row = max(
                0,
                min(old_row, self.host.file_list_widget.count() - 1),
            )
            self.host.filename = None
            self.host.file_list_widget.setCurrentRow(target_row)
            selected = self.host._file_path_at(target_row)
            if selected:
                self.host.load_file(selected)
        self.host.status(self.host.tr("Image moved to the recycle bin."))
        return True

    @staticmethod
    def _import_timestamp(value):
        if not isinstance(value, str) or not value:
            return 0.0
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return 0.0
        return moment.timestamp()

    def _apply_dataset_ui_state(self, dataset_mode):
        """Disable JSON-only review actions while a dataset is open."""

        for name in (
            "toggle_annotation_checked",
            "clear_annotation_checked",
            "fail_annotation_checked",
            "open_next_unchecked_image",
            "open_prev_unchecked_image",
        ):
            action = getattr(self.host.actions, name, None)
            if action is not None:
                action.setEnabled(not dataset_mode)

    @staticmethod
    def _simple_database_filters(pattern):
        """Return SQL-friendly filters or ``None``.

        Only flat forms are optimized: ``label::x`` / ``tags::x`` /
        ``editor::x`` / ``split::train`` / ``shape::0`` and plain filename
        text, joined by commas.  Boolean groups, attributes and regex keep
        using the full in-Python evaluator.
        """

        text = str(pattern or "").strip()
        if not text:
            return [], [], None, False, None
        if any(char in text for char in "()|!"):
            return None
        parts = []
        buffer = []
        escaped = False
        for char in text:
            if escaped:
                buffer.append("\\")
                buffer.append(char)
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == ",":
                parts.append("".join(buffer).strip())
                buffer = []
            else:
                buffer.append(char)
        parts.append("".join(buffer).strip())
        labels = []
        tags = []
        split = None
        objectless = False
        filename = None
        editor = None
        for part in parts:
            if "::" not in part:
                if not part or filename is not None:
                    return None
                filename = _unescape_filter_value(part)
                continue
            if part.count("::") != 1:
                return None
            field, value = part.split("::", 1)
            field = field.strip().lower()
            value = value.strip()
            if field == "label" and value:
                labels.append(_unescape_filter_value(value))
            elif field == "tags" and value:
                tags.append(_unescape_filter_value(value))
            elif field in ("editor", "author") and value:
                editor = _unescape_filter_value(value)
            elif field == "split" and value:
                normalized = value.lower()
                if normalized == "unassigned":
                    normalized = "none"
                if normalized not in SPLIT_KEYS:
                    return None
                split = normalized
            elif field == "shape" and value == "0":
                objectless = True
            else:
                return None
        return labels, tags, split, objectless, filename, editor

    def _load_database_folder(
        self, directory, repository, load=True, pattern=None, select_first=True
    ):
        self.host.last_open_dir = str(directory)
        self.host.filename = None
        self.host._tag_library_all_paths = None
        self.host.update_browse_actions()
        self.host._clear_file_list()

        root = Path(directory)
        rows = repository.image_summaries()
        if pattern:
            query = parse_search_query(pattern)
            if query.is_index:
                index = query.index - 1
                rows = [rows[index]] if 0 <= index < len(rows) else []
            elif not query.matches_all:
                filters = self._simple_database_filters(pattern)
                if filters is not None:
                    labels, tags, split, objectless, filename, editor = filters
                    rows = repository.image_summaries(
                        labels=labels,
                        tags=tags,
                        split=split,
                        objectless=objectless,
                        filename=filename,
                        editor=editor,
                    )
                else:
                    filtered = []
                    for row in rows:
                        file_path = str(root / row["rel_path"])
                        annotation = repository.load_annotation(row["id"])
                        data = {
                            "shapes": annotation.shapes,
                            "flags": annotation.flags,
                            "split": annotation.split,
                            "checked": False,
                            "description": annotation.description,
                            "tags": annotation.tags,
                        }
                        if matches_query_label_data(query, file_path, data):
                            filtered.append(row)
                    rows = filtered
        for row in rows:
            file_path = str(root / row["rel_path"])
            meta = FileMeta(
                True,
                False,
                int(row["object_count"]),
                row["split"],
                self._import_timestamp(row["imported_at"]),
                tuple(row["tags"]),
                str(row.get("editor") or ""),
            )
            self.host.files.append_db_row(file_path, meta)
        self.host.file_list_widget.fill_name_column()
        evaluation = getattr(self.host, "evaluation_panel", None)
        if evaluation is not None:
            evaluation.on_dataset_ready()
        request_thumbnails = getattr(
            self.host.files, "request_visible_thumbnails", None
        )
        if request_thumbnails is not None:
            request_thumbnails()

        self.host.actions.open_next_image.setEnabled(True)
        self.host.actions.open_prev_image.setEnabled(True)
        self.host.actions.open_next_unchecked_image.setEnabled(True)
        self.host.actions.open_prev_unchecked_image.setEnabled(True)
        self.host.toggle_actions(select_first)
        self._apply_dataset_ui_state(True)
        sync_categories = getattr(
            self.host, "refresh_label_dialog_categories", None
        )
        if sync_categories is not None:
            # The object-edit dialog must list the dataset categories, not the
            # config file's leftover labels (fork.67).
            sync_categories()
        self.host.status(self.host.tr("Dataset database: %s") % str(root))
        self.host._refresh_statistics_if_visible()
        invalidate_tags = getattr(
            self.host, "_invalidate_tag_library", None
        )
        if invalidate_tags is not None:
            invalidate_tags()
        if self.host.file_list_widget.count() > 0 and select_first:
            self.host._no_selection_slot = True
            try:
                self.host.file_list_widget.setCurrentRow(0)
            finally:
                self.host._no_selection_slot = False
            self.host.filename = self.host._file_path_at(0)
            if load:
                self.host.load_file(self.host.filename)

    def _prepare_database_file(self, filename, repository):
        root = Path(self.host.dataset_root)
        try:
            relative = Path(filename).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            self.host.error_message(
                self.host.tr("Error opening file"),
                self.host.tr("<b>%s</b> is outside the dataset root.") % filename,
            )
            return False
        image = repository.find_image(relative)
        if image is None:
            self.host.error_message(
                self.host.tr("Error opening file"),
                self.host.tr("Image is not registered in the dataset: <b>%s</b>")
                % relative,
            )
            return False
        image_data = LabelFile.load_image_file(filename)
        if not image_data:
            self.host.error_message(
                self.host.tr("Error opening file"),
                self.host.tr("Failed opening image file: <b>%s</b>") % filename,
            )
            return False
        try:
            annotation = repository.load_annotation(image["id"])
            shapes = [Shape().load_from_dict(shape) for shape in annotation.shapes]
        except Exception as exc:  # noqa: BLE001 - invalid stored payload
            self.host.error_message(
                self.host.tr("Error opening file"),
                self.host.tr("<b>%s</b><br/>%s") % (relative, exc),
            )
            return False

        other_data = dict(annotation.extra)
        other_data.update(
            {
                IMAGE_TAGS_FIELD: list(annotation.tags),
                "description": annotation.description,
                "split": annotation.split,
                "relations": annotation.relations,
                CHECKED_FIELD: False,
            }
        )
        if annotation.editor:
            other_data["author"] = annotation.editor
        if annotation.modified_at:
            other_data["modified_at"] = annotation.modified_at

        self.host.dataset_image_id = image["id"]
        self.host.label_file = DatabaseLabelFile(
            filename,
            image_data,
            filename,
            shapes,
            annotation.flags,
            other_data,
        )
        self.host.image_data = image_data
        self.host.image_path = filename
        self.host.other_data = other_data
        with QtCore.QSignalBlocker(self.host.shape_text_edit):
            self.host.shape_text_edit.setPlainText(annotation.description)
        return True

    def load_file(self, filename=None):  # noqa: C901
        """Load the specified file, or the last opened file if None."""

        canvas = getattr(self.host, "canvas", None)
        if canvas is not None and getattr(canvas, "is_brush_mode", False):
            # Direct load_file callers (menus, programmatic switches) must
            # also finish the brush edit before the current image is replaced.
            canvas.set_brush_mode(False)

        self.host._cursor_position = None

        # NOTE(jack): Does we need to save the config here?
        # save_config(self._config)

        # For auto labeling, clear the previous marks
        # and inform the next files to be annotated
        # NOTE(jack): this is not needed for now
        # self.clear_auto_labeling_marks()
        # self.inform_next_files(filename)

        # Changing file_list_widget loads file
        if str(filename) in self.host.fn_to_index and (
            self.host.file_list_widget.currentRow()
            != self.host.fn_to_index[str(filename)]
        ):
            # Clear ``filename`` first so the selection handler (which ignores
            # a click on the already-open file) performs the actual load.
            self.host.filename = None
            self.host.file_list_widget.setCurrentRow(
                self.host.fn_to_index[str(filename)]
            )
            self.host.file_list_widget.update()
            return False

        self.host.reset_state()
        self.host.canvas.setEnabled(False)

        if filename is None:
            filename = self.host.settings.value("filename", "")
        filename = str(filename)
        if not QtCore.QFile.exists(filename):
            if self._handle_missing_file(filename):
                return False
            self.host.error_message(
                self.host.tr("Error opening file"),
                self.host.tr("No such file: <b>%s</b>") % filename,
            )
            return False

        repository = getattr(self.host, "dataset_repository", None)
        if repository is not None:
            if not self._prepare_database_file(filename, repository):
                return False
            return self._load_image_common(filename)

        # assumes same name, but json extension
        label_file = osp.splitext(filename)[0] + ".json"
        image_dir = None
        if self.host.output_dir:
            image_dir = osp.dirname(filename)
            label_file_without_path = osp.basename(label_file)
            label_file = self.host.output_dir + "/" + label_file_without_path

        if QtCore.QFile.exists(label_file) and LabelFile.is_label_file(
            label_file
        ):
            try:
                self.host.label_file = LabelFile(
                    label_file,
                    image_dir,
                    image_path=(
                        None if LabelFile.is_label_file(filename) else filename
                    ),
                )
            except LabelFileError as e:
                self.host.error_message(
                    self.host.tr("Error opening file"),
                    self.host.tr(
                        "<p><b>%s</b></p>"
                        "<p>Make sure <i>%s</i> is a valid label file."
                    )
                    % (e, label_file),
                )
                self.host.status(self.host.tr("Error reading %s") % label_file)
                return False
            self.host.image_data = self.host.label_file.image_data
            self.host.image_path = self.host.label_file.resolved_image_path
            self.host.other_data = self.host.label_file.other_data
            self.host.other_data[CHECKED_FIELD] = self.host._annotation_checked()
            with QtCore.QSignalBlocker(self.host.shape_text_edit):
                self.host.shape_text_edit.setPlainText(
                    self.host.other_data.get("description", "")
                )
        else:
            self.host.image_data = LabelFile.load_image_file(filename)
            if self.host.image_data:
                self.host.image_path = filename
            self.host.label_file = None
            self.host.other_data = {CHECKED_FIELD: False}
            with QtCore.QSignalBlocker(self.host.shape_text_edit):
                self.host.shape_text_edit.setPlainText("")
        return self._load_image_common(filename)

    def _handle_missing_file(self, filename):
        """Offer remove/skip when a file-list entry no longer exists."""
        files = getattr(self.host, "files", None)
        if files is None or str(filename) not in self.host.fn_to_index:
            return False
        box = QtWidgets.QMessageBox(self.host)
        box.setWindowTitle(self.host.tr("File Not Found"))
        box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        box.setText(
            self.host.tr("<b>%s</b> is missing.")
            % osp.basename(filename)
        )
        box.setInformativeText(
            self.host.tr(
                "Remove it from the file list, or skip it for now?"
            )
        )
        remove_button = box.addButton(
            self.host.tr("Remove from List"),
            QtWidgets.QMessageBox.ButtonRole.DestructiveRole,
        )
        skip_button = box.addButton(
            self.host.tr("Skip"), QtWidgets.QMessageBox.ButtonRole.RejectRole
        )
        box.exec()
        if box.clickedButton() is remove_button:
            files.remove_missing_path(filename)
            return True
        if box.clickedButton() is skip_button:
            files.skip_missing_path(filename)
            return True
        return False

    #: Widgets that own the standard editing keys while they have the focus.
    #: Loading an image must not take the keyboard away from them: after
    #: clicking a file row the table keeps the focus, so ``Ctrl+A`` selects all
    #: files instead of opening the auto-labeling panel (fork.94).
    _KEYBOARD_WIDGETS = (
        QtWidgets.QAbstractItemView,
        QtWidgets.QLineEdit,
        QtWidgets.QAbstractSpinBox,
        QtWidgets.QComboBox,
        QtWidgets.QTextEdit,
        QtWidgets.QPlainTextEdit,
    )

    def _focus_canvas_after_load(self):
        """Give the canvas the keyboard only when no input widget owns it.

        The canvas used to grab the focus on every load, which silently moved
        the keyboard away from the file list the operator had just clicked
        (fork.94).  Drawing/annotation actions themselves are window-level
        shortcuts, so they keep working without the canvas focus.
        """

        focus = QtWidgets.QApplication.focusWidget()
        if isinstance(focus, self._KEYBOARD_WIDGETS):
            return
        self.host.canvas.setFocus()

    def _load_image_common(self, filename):
        """Load image data already prepared by the JSON/DB branch."""

        self.host.shape_text_label.setText(self.host.tr("Image Description"))
        self.host.shape_text_edit.setDisabled(False)
        self.host.canvas.relations = self.host.other_data.get("relations", [])
        self.host.operator_gate.baseline = None

        # TODO(jack): icc profile issue warning
        # - qt.gui.icc: fromIccProfile: failed minimal tag size sanity
        # - qt.gui.icc: fromIccProfile: invalid tag offset alignment
        image = utils.img_data_to_qimage(self.host.image_data, filename)

        if image.isNull():
            formats = [
                f"*{ext}" for ext in utils.get_supported_image_extensions()
            ]
            self.host.error_message(
                self.host.tr("Error opening file"),
                self.host.tr(
                    "<p>Make sure <i>{0}</i> is a valid image file.<br/>"
                    "Supported image formats: {1}</p>"
                ).format(filename, ",".join(formats)),
            )
            self.host.status(self.host.tr("Error reading %s") % filename)
            return False
        self.host.image = image
        self.host.filename = filename
        self.host.image_tags_widget.set_tags(
            self.host.other_data.get(IMAGE_TAGS_FIELD, [])
        )
        self.host.image_tags_widget.set_interactions_enabled(
            self.host._operator_edit_allowed()
        )
        refresh_tags = getattr(
            self.host, "_refresh_tag_library_if_visible", None
        )
        if refresh_tags is not None:
            refresh_tags()

        if (
            hasattr(self.host, "navigator_dialog")
            and self.host.navigator_dialog.isVisible()
        ):
            self.host.navigator_dialog.set_image(QtGui.QPixmap.fromImage(image))
            self.host.update_navigator_shapes()
        if (
            hasattr(self.host, "_should_restore_navigator")
            and self.host._should_restore_navigator
        ):
            self.host._should_restore_navigator = False
            if self.host.navigator_dialog.isVisible():
                self.host.update_navigator_viewport()
        if self.host._config["keep_prev"]:
            prev_shapes = self.host.canvas.shapes
        self.host.canvas.load_pixmap(QtGui.QPixmap.fromImage(image))

        # load label flags
        flags = {k: False for k in self.host.image_flags or []}
        if self.host.label_file:
            for shape in self.host.label_file.shapes:
                default_flags = {}
                if self.host._config["label_flags"]:
                    for pattern, keys in self.host._config["label_flags"].items():
                        if re.match(pattern, shape.label):
                            for key in keys:
                                default_flags[key] = False
                    shape.flags = {
                        **default_flags,
                        **shape.flags,
                    }
            self.host.load_shapes(self.host.label_file.shapes, update_last_label=False)
            self.host._restore_shape_locks()
            self.host.image_tags_widget.refresh_colors()
            if self.host.label_file.flags is not None:
                flags.update(self.host.label_file.flags)
        self.host.load_flags(flags)

        # load shapes
        if self.host._config["keep_prev"] and self.host.no_shape():
            # Carrying shapes over from the previous image is not an operator
            # edit: keep the attribution of the loaded file untouched.
            self.host.operator_gate.suppress = True
            try:
                self.host.load_shapes(
                    prev_shapes, replace=False, update_last_label=False
                )
                self.host.set_dirty()
            finally:
                self.host.operator_gate.suppress = False
        else:
            self.host.set_clean()
        self.host.operator_gate.baseline = self.host._content_signature_now()
        self.host._refresh_attribution_display()
        self.host.canvas.setEnabled(True)

        saved_pan = QtCore.QPointF(
            self.host.pan_values.get(self.host.filename, QtCore.QPointF())
        )
        saved_scroll = {
            orientation: values[self.host.filename]
            for orientation, values in self.host.scroll_values.items()
            if self.host.filename in values
        }
        # set zoom values
        is_initial_load = not self.host.zoom_values
        if self.host.filename in self.host.zoom_values:
            self.host.zoom_mode = self.host.zoom_values[self.host.filename][0]
            self.host.set_zoom(self.host.zoom_values[self.host.filename][1])
        elif is_initial_load or not self.host._config["keep_prev_scale"]:
            self.host.adjust_scale(initial=True)
        # set scroll values
        for orientation, value in saved_scroll.items():
            self.host.set_scroll(orientation, value)
        self.host.canvas.pan_offset = saved_pan
        self.host.pan_values[self.host.filename] = QtCore.QPointF(saved_pan)
        self.host.constrain_canvas_pan()

        if (
            not self.host.canvas_adjustment.opacity_pin.isChecked()
            and self.host.recent_files
            and self.host.recent_files[0] != self.host.filename
        ):
            self.host.canvas_adjustment.opacity_slider.setValue(
                self.host.canvas_adjustment.OPACITY_DEFAULT
            )

        # set brightness contrast values
        brightness, contrast = self.host.brightness_contrast_values.get(
            self.host.filename, (None, None)
        )
        if self.host._config["keep_prev_brightness"] and self.host.recent_files:
            brightness, _ = self.host.brightness_contrast_values.get(
                self.host.recent_files[0], (None, None)
            )
        if self.host._config["keep_prev_contrast"] and self.host.recent_files:
            _, contrast = self.host.brightness_contrast_values.get(
                self.host.recent_files[0], (None, None)
            )
        self.host.brightness_contrast_values[self.host.filename] = (brightness, contrast)
        # Always refresh the source image used by the inline adjustment panel.
        self.host.brightness_contrast_processor.update_image(
            utils.img_data_to_pil(self.host.image_data)
        )
        if brightness is not None or contrast is not None:
            qimage = self.host.brightness_contrast_processor.adjust(
                brightness if brightness is not None else 50,
                contrast if contrast is not None else 50,
            )
            self.host.canvas.load_pixmap(
                QtGui.QPixmap.fromImage(qimage), clear_shapes=False
            )
        # Sync the inline adjustment sliders (50 is the neutral value).
        self.host.canvas_adjustment.set_brightness_contrast(
            brightness if brightness is not None else 50,
            contrast if contrast is not None else 50,
        )

        self.host.paint_canvas()
        evaluation = getattr(self.host, "evaluation_panel", None)
        if evaluation is not None:
            evaluation.on_image_loaded()
        self.host.add_recent_file(self.host.filename)
        self.host.toggle_actions(True)
        self._focus_canvas_after_load()
        self.host._sync_annotation_checked_state()
        self.host.update_thumbnail_display()

        # Reveal the adjustment panel now that an image is loaded.
        self.host.canvas_adjustment.show()
        self.host._position_canvas_adjustment()

        if self.host.compare_view_manager.is_active():
            self.host.compare_view_manager.load_compare_for_file(self.host.filename)

        self._apply_dataset_ui_state(
            getattr(self.host, "dataset_repository", None) is not None
        )
        return True

    def load_recent(self, filename):
        if self.host.may_continue():
            self.host.load_file(filename)

    def load_recent_dir(self, dirpath):
        self.host.import_image_folder(dirpath)

    def open_prev_unchecked_image(self):
        if (
            not self.host.may_continue()
            or len(self.host.image_list) <= 0
            or self.host.filename is None
        ):
            return

        current_index = self.host.fn_to_index[str(self.host.filename)]
        for i in range(current_index - 1, -1, -1):
            if not self.host._file_item_annotation_checked(
                self.host.file_list_widget.item(i)
            ):
                filename = self.host.image_list[i]
                if filename:
                    self.host.load_file(filename)
                break

    def open_next_unchecked_image(self, _value=False):
        if (
            not self.host.may_continue()
            or len(self.host.image_list) <= 0
            or self.host.filename is None
        ):
            return

        current_index = self.host.fn_to_index[str(self.host.filename)]
        for i in range(current_index + 1, len(self.host.image_list)):
            if not self.host._file_item_annotation_checked(
                self.host.file_list_widget.item(i)
            ):
                filename = self.host.image_list[i]
                if filename:
                    self.host.load_file(filename)
                break

    def open_prev_image(self, _value=False):
        if not self.host.may_continue():
            return
        if self.host.file_list_widget.count() <= 0:
            return
        if self.host.filename is None:
            return
        current_index = self.host.fn_to_index[str(self.host.filename)]
        if current_index - 1 >= 0:
            filename = self.host._file_path_at(current_index - 1)
            if filename:
                self.host.load_file(filename)

    def open_next_image(self, _value=False, load=True):
        if not self.host.may_continue():
            return
        count = self.host.file_list_widget.count()
        if count <= 0:
            return
        filename = None
        if self.host.filename is None:
            filename = self.host._file_path_at(0)
        else:
            current_index = self.host.fn_to_index[str(self.host.filename)]
            if current_index + 1 < count:
                filename = self.host._file_path_at(current_index + 1)
            else:
                filename = self.host._file_path_at(count - 1)
        self.host.filename = filename
        if self.host.filename and load:
            self.host.load_file(self.host.filename)

    def open_file(self, _value=False):
        if not self.host.may_continue():
            return
        path = osp.dirname(str(self.host.filename)) if self.host.filename else "."
        formats = [f"*{ext}" for ext in utils.get_supported_image_extensions()]
        filters = self.host.tr("Image & Label files (%s)") % " ".join(
            formats + [f"*{LabelFile.suffix}"]
        )
        filename = choose_open_file(
            self.host,
            self.host.tr("%s - Choose Image or Label file") % __appname__,
            path,
            filters,
        )
        if filename:
            self.host._clear_file_list()
            self.host.load_file(filename)

    def change_output_dir_dialog(self, _value=False):
        if getattr(self.host, "dataset_repository", None) is not None:
            self.host.status(
                self.host.tr(
                    "Changing the output directory is not available in dataset mode."
                )
            )
            return
        default_output_dir = self.host.output_dir
        if default_output_dir is None and self.host.filename:
            default_output_dir = osp.dirname(self.host.filename)
        if default_output_dir is None:
            default_output_dir = self.host.current_path()

        output_dir = choose_directory(
            self.host,
            self.host.tr("%s - Save/Load Annotations in Directory") % __appname__,
            default_output_dir,
            QtWidgets.QFileDialog.Option.ShowDirsOnly
            | QtWidgets.QFileDialog.Option.DontResolveSymlinks,
        )
        output_dir = str(output_dir)

        if not output_dir:
            return

        self.host.output_dir = output_dir

        self.host.statusBar().showMessage(
            self.host.tr("%s . Annotations will be saved/loaded in %s")
            % ("Change Annotations Dir", self.host.output_dir)
        )
        self.host.statusBar().show()

        current_filename = self.host.filename
        self.host.import_image_folder(self.host.last_open_dir, load=False)

        if current_filename in self.host.image_list:
            # retain currently selected file
            self.host.file_list_widget.setCurrentRow(
                self.host.fn_to_index[str(current_filename)]
            )
            self.host.file_list_widget.repaint()

    def save_file(self, _value=False):
        assert not self.host.image.isNull(), "cannot save empty image"
        if self.host.label_file:
            # DL20180323 - overwrite when in directory
            self.host._save_file(self.host.label_file.filename)
        elif self.host.output_file:
            self.host._save_file(self.host.output_file)
            self.host.close()
        else:
            self.host._save_file(self.host.save_file_dialog())

    def save_file_as(self, _value=False):
        assert not self.host.image.isNull(), "cannot save empty image"
        if getattr(self.host, "dataset_repository", None) is not None:
            self.host.status(
                self.host.tr(
                    "Save As is not available in dataset mode yet; "
                    "the annotation is stored in the dataset database."
                )
            )
            return
        self.host._save_file(self.host.save_file_dialog())

    def save_file_dialog(self):
        if getattr(self.host, "dataset_repository", None) is not None:
            self.host.status(
                self.host.tr(
                    "Save As is not available in dataset mode yet."
                )
            )
            return ""
        filters = self.host.tr("Label files (*%s)") % LabelFile.suffix
        basename = osp.basename(osp.splitext(self.host.filename)[0])
        if self.host.output_dir:
            default_labelfile_name = osp.join(
                self.host.output_dir, basename + LabelFile.suffix
            )
        else:
            default_labelfile_name = osp.join(
                self.host.current_path(), basename + LabelFile.suffix
            )
        return choose_save_file(
            self.host,
            self.host.tr("Choose File"),
            default_labelfile_name,
            filters,
        )

    def _save_file(self, filename):
        if filename and self.host.save_labels(filename):
            self.host.add_recent_file(filename)
            self.host.set_clean()
            return True
        return False

    def _emit_dataset_changed(self):
        """Notify the window chrome; fake hosts in tests may not have it."""

        signal = getattr(self.host, "dataset_changed", None)
        if signal is not None:
            signal.emit()

    def close_dataset(self):
        """Close the dataset database and clear the file table."""

        if getattr(self.host, "dataset_repository", None) is None:
            return
        if not self.host.may_continue():
            return
        self.host.reset_state()
        self.host.set_clean()
        self.host.toggle_actions(False)
        self.host.canvas.setEnabled(False)
        self.host._clear_file_list()
        self._close_dataset()
        self.host.status(self.host.tr("Dataset closed"))

    def close_file(self, _value=False):
        if not self.host.may_continue():
            return
        self.host.reset_state()
        self.host.set_clean()
        self.host.toggle_actions(False)
        self.host.canvas.setEnabled(False)
        self.host.actions.save_as.setEnabled(False)

    def get_label_file(self):
        if self.host.label_file:
            return self.host.label_file.filename
        base = self.host.image_path if self.host.image_path else self.host.filename
        if base.lower().endswith(".json"):
            return base
        lf = osp.splitext(base)[0] + ".json"
        if self.host.output_dir:
            lf = osp.join(self.host.output_dir, osp.basename(lf))
        return lf

    def get_image_file(self):
        if not self.host.filename.lower().endswith(".json"):
            image_file = self.host.filename
        else:
            image_file = self.host.image_path

        return image_file

    def delete_file(self):
        if getattr(self.host, "dataset_repository", None) is not None:
            answer = QtWidgets.QMessageBox.question(
                self.host,
                self.host.tr("Attention"),
                self.host.tr(
                    "Move this image and its annotation to the recycle bin?"
                ),
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer == QtWidgets.QMessageBox.StandardButton.Yes:
                self._trash_current_image()
            return
        mb = QtWidgets.QMessageBox
        if self.host._config.get("keep_prev", False):
            mb.warning(
                self.host,
                self.host.tr("Attention"),
                self.host.tr(
                    "Please disable 'Keep Previous Annotation' before deleting the label file."
                ),
                mb.StandardButton.Ok,
            )
            return

        msg = self.host.tr(
            "You are about to permanently delete this label file, "
            "proceed anyway?"
        )
        answer = mb.warning(
            self.host,
            self.host.tr("Attention"),
            msg,
            mb.StandardButton.Yes | mb.StandardButton.No,
        )
        if answer != mb.StandardButton.Yes:
            return

        label_file = self.host.get_label_file()
        if osp.exists(label_file):
            os.remove(label_file)
            logger.info(f"Label file is removed: {label_file}")

            item = self.host.file_list_widget.currentItem()
            item.setCheckState(Qt.CheckState.Unchecked)
            self.host._set_file_item_checked(item, False)

            filename = self.host.filename
            self.host.reset_state()
            self.host.filename = filename
            if self.host.filename:
                self.host.load_file(self.host.filename)

    def delete_image_file(self):
        if getattr(self.host, "dataset_repository", None) is not None:
            answer = QtWidgets.QMessageBox.question(
                self.host,
                self.host.tr("Attention"),
                self.host.tr(
                    "Move this image and its annotation to the recycle bin?"
                ),
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer == QtWidgets.QMessageBox.StandardButton.Yes:
                self._trash_current_image()
            return
        if len(self.host.image_list) < 2:
            return

        mb = QtWidgets.QMessageBox
        if self.host._config.get("keep_prev", False):
            mb.warning(
                self.host,
                self.host.tr("Attention"),
                self.host.tr(
                    "Please disable 'Keep Previous Annotation' before deleting the image file."
                ),
                mb.StandardButton.Ok,
            )
            return

        msg = self.host.tr(
            "You are about to permanently delete this image file, "
            "proceed anyway?"
        )
        answer = mb.warning(
            self.host,
            self.host.tr("Attention"),
            msg,
            mb.StandardButton.Yes | mb.StandardButton.No,
        )
        if answer != mb.StandardButton.Yes:
            return

        image_file = self.host.get_image_file()
        if osp.exists(image_file):
            image_path, image_name = osp.split(image_file)
            save_path = osp.join(image_path, "..", "_delete_")
            os.makedirs(save_path, exist_ok=True)
            save_file = osp.join(save_path, image_name)
            shutil.move(image_file, save_file)
            logger.info(f"Image file is moved to: {osp.realpath(save_file)}")

            label_dir_path = osp.dirname(self.host.filename)
            if self.host.output_dir:
                label_dir_path = self.host.output_dir
            label_name = osp.splitext(image_name)[0] + ".json"
            label_file = osp.join(label_dir_path, label_name)
            if not osp.exists(label_file):
                label_file = osp.join(osp.dirname(image_file), label_name)
            if osp.exists(label_file):
                os.remove(label_file)
                logger.info(f"Label file is removed: {image_file}")

            filename = None
            if self.host.filename is None:
                filename = self.host.image_list[0]
            else:
                current_index = self.host.fn_to_index[str(self.host.filename)]
                if current_index + 1 < len(self.host.image_list):
                    filename = self.host.image_list[current_index + 1]
                else:
                    filename = self.host.image_list[0]

            self.host.reset_state()
            if osp.isfile(image_path):
                image_path = osp.dirname(image_path)
            self.host.import_image_folder(image_path)

            self.host.filename = filename
            if self.host.filename:
                self.host.load_file(self.host.filename)

    def has_labels(self):
        if self.host.no_shape():
            self.host.error_message(
                "No objects labeled",
                "You must label at least one object to save the file.",
            )
            return False
        return True

    def has_label_file(self):
        if self.host.filename is None:
            return False

        label_file = self.host.get_label_file()
        return osp.exists(label_file)

    def may_continue(self):
        self.host.image_tags_widget.finish_for_image_change()
        canvas = getattr(self.host, "canvas", None)
        if canvas is not None and getattr(canvas, "is_brush_mode", False):
            # Leaving the image (or closing the window) finishes the brush
            # edit; Esc remains the explicit discard path.
            canvas.set_brush_mode(False)
        if not self.host.dirty:
            return True
        mb = QtWidgets.QMessageBox
        msg = self.host.tr(
            f'Save annotations to "{self.host.filename!r}" before closing?'
        )
        answer = mb.question(
            self.host,
            self.host.tr("Save annotations?"),
            msg,
            mb.StandardButton.Save
            | mb.StandardButton.Discard
            | mb.StandardButton.Cancel,
            mb.StandardButton.Save,
        )
        if answer == mb.StandardButton.Discard:
            return True
        if answer == mb.StandardButton.Save:
            self.host.save_file()
            return not self.host.dirty
        # answer == mb.Cancel
        return False

    def error_message(self, title, message):
        return QtWidgets.QMessageBox.critical(
            self.host, title, f"<p><b>{title}</b></p>{message}"
        )

    def current_path(self):
        return osp.dirname(str(self.host.filename)) if self.host.filename else "."

    def import_files_dialog(self):
        if not self.host.may_continue():
            return
        default_dir = self.host.last_open_dir
        if not default_dir:
            default_dir = (
                osp.dirname(str(self.host.filename)) if self.host.filename else "."
            )
        formats = [
            f"*{ext}" for ext in utils.get_supported_image_extensions()
        ]
        files = choose_open_files(
            self.host,
            self.host.tr("%s - Import Files") % __appname__,
            default_dir,
            self.host.tr("Image files (%s)") % " ".join(formats),
        )
        files = [str(file) for file in files if file]
        if files:
            self.host.import_dropped_image_files(files)

    def import_images_dialog(self):
        """Import selected image files into the currently open dataset."""

        if not self._require_import_dataset():
            return
        default_dir = self.host.last_open_dir
        if not default_dir:
            default_dir = (
                osp.dirname(str(self.host.filename))
                if self.host.filename
                else "."
            )
        formats = [
            f"*{ext}" for ext in utils.get_supported_image_extensions()
        ]
        files = choose_open_files(
            self.host,
            self.host.tr("%s - Import Images into Current Dataset")
            % __appname__,
            default_dir,
            self.host.tr("Image files (%s)") % " ".join(formats),
        )
        files = [str(file) for file in files if file]
        if files:
            self._import_images_into_dataset(files)

    def import_folder_to_dataset_dialog(self):
        """Import all images of a folder into the currently open dataset."""

        if not self._require_import_dataset():
            return
        default_dir = self.host.last_open_dir
        if not default_dir:
            default_dir = (
                osp.dirname(str(self.host.filename))
                if self.host.filename
                else "."
            )
        target_dir_path = str(
            choose_directory(
                self.host,
                self.host.tr("%s - Import Folder into Current Dataset")
                % __appname__,
                default_dir,
                QtWidgets.QFileDialog.Option.ShowDirsOnly
                | QtWidgets.QFileDialog.Option.DontResolveSymlinks,
            )
        )
        if target_dir_path:
            self._import_images_into_dataset(
                [target_dir_path], offer_batch_tags=True
            )

    def new_empty_dataset_dialog(self):
        """Create an empty dataset in an empty folder and open it."""

        if not self.host.may_continue():
            return
        default_dir = self.host.last_open_dir
        if not default_dir:
            default_dir = (
                osp.dirname(str(self.host.filename))
                if self.host.filename
                else "."
            )
        folder = str(
            choose_directory(
                self.host,
                self.host.tr("New Empty Dataset"),
                default_dir,
                QtWidgets.QFileDialog.Option.ShowDirsOnly
                | QtWidgets.QFileDialog.Option.DontResolveSymlinks,
            )
        )
        if not folder:
            return
        from ...services.dataset.creation import (
            DatasetCreationError,
            create_empty_dataset,
        )

        try:
            created = create_empty_dataset(
                folder,
                app_version=__version__,
                require_empty=True,
            )
        except DatasetCreationError as error:
            self.host.error_message(
                self.host.tr("New Empty Dataset"),
                self._dataset_creation_error_text(error),
            )
            return
        if self.host.compare_view_manager.is_active():
            self.host.close_compare_view(confirm=False)
        repository = self._open_dataset_for_folder(created)
        if repository is False or repository is None:
            return
        self._load_database_folder(
            Path(created), repository, load=False, select_first=False
        )
        self.host.status(
            self.host.tr("Empty dataset created: %s") % created
        )

    def _dataset_creation_error_text(self, error):
        code = getattr(error, "code", "")
        if code == "dataset_exists":
            return self.host.tr(
                "This folder is already a dataset. Use "
                "\"Open New Folder (Switch Dataset)\" or the dataset center."
            )
        if code == "not_empty":
            return self.host.tr(
                "Choose an empty folder for the new dataset."
            )
        if code == "unreadable":
            return self.host.tr("The selected folder cannot be read: %s") % error
        if code == "not_folder":
            return self.host.tr("The selected path is not a folder.")
        if code == "missing":
            return self.host.tr("The selected folder does not exist.")
        return self.host.tr("Could not create the dataset: %s") % error

    def _require_import_dataset(self):
        if (
            getattr(self.host, "dataset_repository", None) is not None
            and getattr(self.host, "dataset_root", None)
        ):
            return True
        self.host.status(
            self.host.tr("Open a dataset before importing images.")
        )
        return False

    def _import_images_into_dataset(
        self, source_paths, offer_batch_tags=False
    ):
        from ...services.dataset.image_import import ImageImportOptions
        from ...services.dataset.import_job import (
            create_image_import_scan_job,
        )

        repository = getattr(self.host, "dataset_repository", None)
        dataset_root = getattr(self.host, "dataset_root", None)
        if repository is None or not dataset_root:
            self.host.status(
                self.host.tr("Open a dataset before importing images.")
            )
            return

        options = ImageImportOptions(
            app_version=__version__,
            extensions=set(utils.get_supported_image_extensions()),
        )
        progress = self._image_import_progress(
            self.host.tr("Scanning source images…"),
            self.host.tr("Import Images"),
        )
        job = create_image_import_scan_job(
            str(repository.db.path),
            source_paths,
            options=options,
        )
        self._start_import_job(
            job,
            progress,
            on_finished=lambda plan: (
                self._continue_image_import_after_scan(
                    plan, options, offer_batch_tags
                )
            ),
            on_failed=self._on_image_import_scan_failed,
            on_cancelled=self._on_image_import_scan_cancelled,
        )

    def _start_import_job(
        self,
        job,
        progress,
        *,
        on_finished=None,
        on_failed=None,
        on_cancelled=None,
    ):
        """Run ``job`` on a worker thread and poll it from the GUI thread.

        The progress dialog's Cancel button forwards to
        :meth:`ImportJobRunner.cancel`; terminal signals close the dialog,
        deliver the outcome on the GUI thread, and release the runner.
        """

        from .import_job_runner import ImportJobRunner

        runner = ImportJobRunner(self.host)
        self._import_runner = runner
        cancel_slot = runner.cancel
        progress.canceled.connect(cancel_slot)

        def close_progress():
            try:
                progress.canceled.disconnect(cancel_slot)
            except (TypeError, RuntimeError):
                pass
            try:
                progress.close()
            except RuntimeError:
                pass
            if self._import_runner is runner:
                self._import_runner = None

        def deliver(callback, payload):
            if callback is None:
                return
            try:
                callback(payload)
            except Exception as error:  # noqa: BLE001 - never raise in a slot
                logger.error(
                    "Image import continuation failed", exc_info=error
                )
                self.host.error_message(
                    self.host.tr("Import Images"), str(error)
                )

        def finish(callback, payload):
            try:
                close_progress()
                deliver(callback, payload)
            finally:
                runner.deleteLater()

        def handle_progress(done, total):
            # The Cancel button (and Escape/close) emits ``canceled``; guard
            # programmatic ``cancel()`` calls as well, like the old polling.
            if progress.wasCanceled():
                runner.cancel()
                return
            self._set_import_progress(progress, done, total)

        runner.progress_changed.connect(handle_progress)
        runner.finished.connect(
            lambda result: finish(on_finished, result)
        )
        runner.failed.connect(lambda error: finish(on_failed, error))
        runner.cancelled.connect(
            lambda payload: finish(on_cancelled, payload)
        )
        try:
            runner.start(job)
        except Exception:
            close_progress()
            runner.deleteLater()
            raise
        return runner

    def _continue_image_import_after_scan(
        self, plan, options, offer_batch_tags
    ):
        """Confirm, review duplicates and start the background execution."""

        from ...services.dataset.import_job import (
            create_image_import_execute_job,
        )

        for warning in plan.warnings:
            logger.warning("Image import: %s", warning)
        for issue in plan.issues:
            logger.warning(
                "Image import: %s: %s (%s)",
                issue.source,
                issue.path,
                issue.reason,
            )
        if plan.image_count == 0:
            self.host.status(
                self.host.tr("No images to import.")
            )
            return

        if not self._confirm_image_import(plan):
            return
        if plan.conflicts:
            plan = self._resolve_image_import_conflicts(plan)
            if plan is None:
                return
        if plan.duplicate_groups:
            from ...services.dataset.duplicates import (
                actions_from_choices,
            )
            from ..duplicate_review import DuplicateReviewDialog

            review = DuplicateReviewDialog(plan.duplicate_groups, self.host)
            if not review.exec():
                self.host.status(self.host.tr("Import cancelled."))
                return
            options.duplicate_actions = actions_from_choices(
                plan.duplicate_groups, review.choices()
            )

        progress = self._image_import_progress(
            self.host.tr("Importing images…"),
            self.host.tr("Import Images"),
            maximum=plan.image_count,
        )
        job = create_image_import_execute_job(plan, options=options)
        self._start_import_job(
            job,
            progress,
            on_finished=lambda report: self._finish_image_import(
                report, offer_batch_tags
            ),
            on_cancelled=lambda report: self._finish_image_import(
                report, offer_batch_tags
            ),
            on_failed=self._on_image_import_execute_failed,
        )

    def _finish_image_import(self, report, offer_batch_tags=False):
        for error in report.errors:
            logger.warning("Image import failed: %s", error)
        if report.backup_path:
            logger.info("Image import backup: %s", report.backup_path)

        if report.imported_images:
            self._refresh_after_image_import()
        self.host.status(
            self.host.tr(
                "Imported %(imported)d images into the current dataset "
                "(copied: %(copied)d, registered in place: %(registered)d, "
                "duplicates skipped: %(duplicates)d, existing skipped: "
                "%(existing)d, failed: %(failed)d)."
            )
            % {
                "imported": report.imported_images,
                "copied": report.copied,
                "registered": report.registered,
                "duplicates": report.skipped_duplicates,
                "existing": report.skipped_existing,
                "failed": len(report.errors),
            }
        )
        if report.cancelled:
            self.host.status(self.host.tr("Import cancelled."))
        elif offer_batch_tags and report.imported_images:
            self._offer_batch_tags_after_import(report)

    def _on_image_import_scan_cancelled(self, _payload):
        self.host.status(self.host.tr("Import cancelled."))

    def _on_image_import_scan_failed(self, error):
        from ...services.dataset.image_import import ImageImportError

        if isinstance(error, ImageImportError):
            self.host.error_message(
                self.host.tr("Import Images"),
                self._image_import_error_text(error),
            )
            return
        logger.error("Image import scan failed", exc_info=error)
        self.host.error_message(
            self.host.tr("Import Images"), str(error)
        )

    def _on_image_import_execute_failed(self, error):
        logger.error("Image import failed", exc_info=error)
        self.host.error_message(
            self.host.tr("Import Images"),
            self._image_import_error_text(error),
        )

    def _offer_batch_tags_after_import(self, report):
        """Open the batch tag dialog for the images just imported."""

        controller = getattr(self.host, "files", None)
        setter = getattr(controller, "set_tags_paths", None)
        dataset_root = getattr(self.host, "dataset_root", None)
        if setter is None or not dataset_root:
            return
        paths = [
            str(Path(dataset_root) / rel_path)
            for rel_path in report.imported_rel_paths
        ]
        if not paths:
            return
        heading = self.host.tr(
            "Apply tags to the newly imported images (%d):"
        ) % len(paths)
        setter(paths, heading=heading)

    def _image_import_error_text(self, error):
        if getattr(error, "code", "") == "source_overlap":
            return self.host.tr(
                "The source folder is the current dataset or contains the "
                "current dataset. Choose another folder or a subfolder."
            )
        return self.host.tr("Import failed: %s") % error

    def _image_import_progress(self, label, title, maximum=0):
        progress = QtWidgets.QProgressDialog(
            label,
            self.host.tr("Cancel"),
            0,
            maximum,
            self.host,
        )
        progress.setWindowTitle(title)
        progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.show()
        return progress

    def _set_import_progress(self, progress, done, total):
        # Called by ImportJobRunner's QTimer on the GUI thread; the event loop
        # already repaints the dialog, so do not re-enter processEvents().
        if total > 0:
            progress.setMaximum(total)
            progress.setValue(done)

    def _confirm_image_import(self, plan):
        box = QtWidgets.QMessageBox(self.host)
        box.setWindowTitle(
            self.host.tr("Import Images into Current Dataset")
        )
        box.setIcon(
            QtWidgets.QMessageBox.Icon.Warning
            if plan.source_is_dataset
            else QtWidgets.QMessageBox.Icon.Question
        )
        box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        box.setText(
            self.host.tr(
                "Destination dataset root:\n%(root)s\n\n"
                "Images to copy: %(copy)d\n"
                "Images to register in place: %(register)d\n"
                "Total size: %(mb).1f MB"
            )
            % {
                "root": plan.target_root,
                "copy": plan.copy_count,
                "register": plan.register_count,
                "mb": plan.total_bytes / (1024 * 1024),
            }
        )
        box.setInformativeText(
            self.host.tr(
                "Only image files are imported. Source annotation files are "
                "not imported, and existing files are never overwritten."
            )
            if not plan.source_is_dataset
            else self.host.tr(
                "The source folder is another dataset. Only its active "
                "images are imported; annotations, categories, splits and "
                "tags are not imported. Use Dataset Center → Merge for a "
                "full dataset migration."
            )
        )
        box.setStandardButtons(
            QtWidgets.QMessageBox.StandardButton.Ok
            | QtWidgets.QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        return (
            box.exec()
            == QtWidgets.QMessageBox.StandardButton.Ok
        )

    def _resolve_image_import_conflicts(self, plan):
        from ...services.dataset.image_import import (
            apply_image_import_conflicts,
        )

        actions = {}
        skip_all = False
        rename_all = False
        for conflict in plan.conflicts:
            if skip_all:
                actions[conflict.key] = "skip"
                continue
            if rename_all:
                actions[conflict.key] = "rename"
                continue
            box = QtWidgets.QMessageBox(self.host)
            box.setWindowTitle(
                self.host.tr("Import Images into Current Dataset")
            )
            box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            box.setText(
                self.host.tr(
                    "Destination already exists:\n%(dest)s\n\n"
                    "Source: %(source)s\n\n"
                    "Keeping both renames the new file to:\n%(renamed)s"
                )
                % {
                    "dest": conflict.dest_rel_path,
                    "source": conflict.rel_path,
                    "renamed": conflict.renamed_dest_rel_path,
                }
            )
            skip_button = box.addButton(
                self.host.tr("Skip"),
                QtWidgets.QMessageBox.ButtonRole.ActionRole,
            )
            keep_button = box.addButton(
                self.host.tr("Keep Both (Rename)"),
                QtWidgets.QMessageBox.ButtonRole.AcceptRole,
            )
            skip_all_button = box.addButton(
                self.host.tr("Skip All Remaining"),
                QtWidgets.QMessageBox.ButtonRole.ActionRole,
            )
            keep_all_button = box.addButton(
                self.host.tr("Keep Both for All Remaining"),
                QtWidgets.QMessageBox.ButtonRole.ActionRole,
            )
            cancel_button = box.addButton(
                QtWidgets.QMessageBox.StandardButton.Cancel
            )
            box.setDefaultButton(cancel_button)
            box.exec()
            clicked = box.clickedButton()
            if clicked is None or clicked is cancel_button:
                self.host.status(self.host.tr("Import cancelled."))
                return None
            if clicked is skip_button:
                actions[conflict.key] = "skip"
            elif clicked is keep_button:
                actions[conflict.key] = "rename"
            elif clicked is skip_all_button:
                skip_all = True
                actions[conflict.key] = "skip"
            elif clicked is keep_all_button:
                rename_all = True
                actions[conflict.key] = "rename"
            else:
                self.host.status(self.host.tr("Import cancelled."))
                return None
        return apply_image_import_conflicts(plan, actions)

    def _refresh_after_image_import(self):
        repository = getattr(self.host, "dataset_repository", None)
        dataset_root = getattr(self.host, "dataset_root", None)
        if repository is None or not dataset_root:
            return
        current = self.host.filename
        search_widget = getattr(self.host, "file_search", None)
        search_text = search_widget.text() if search_widget is not None else ""
        self._load_database_folder(
            Path(dataset_root),
            repository,
            load=False,
            pattern=search_text or None,
            select_first=False,
        )
        if current and str(current) in self.host.fn_to_index:
            self.host._no_selection_slot = True
            try:
                self.host.file_list_widget.setCurrentRow(
                    self.host.fn_to_index[str(current)]
                )
            finally:
                self.host._no_selection_slot = False
            self.host.filename = current
            self.host.toggle_actions(True)
            self.host.update_browse_actions()

    def open_folder_dialog(self, _value=False, dirpath=None):
        if not self.host.may_continue():
            return

        default_open_dir_path = dirpath if dirpath else "."
        if self.host.last_open_dir and osp.exists(self.host.last_open_dir):
            default_open_dir_path = self.host.last_open_dir
        else:
            default_open_dir_path = (
                osp.dirname(self.host.filename) if self.host.filename else "."
            )

        target_dir_path = str(
            choose_directory(
                self.host,
                self.host.tr("%s - Open Directory") % __appname__,
                default_open_dir_path,
                QtWidgets.QFileDialog.Option.ShowDirsOnly
                | QtWidgets.QFileDialog.Option.DontResolveSymlinks,
            )
        )
        self.host.import_image_folder(target_dir_path)

    def open_yolo_dataset(self):
        """Import a YOLO dataset (``data.yaml``) in place and open it.

        The YOLO export contract writes ``images/<split>`` + ``labels/<split>``
        + ``data.yaml``; without this entry the only way back was "open the
        images folder, then upload the labels folder", which lost the split and
        the class source (fork.66).
        """

        from ...services.dataset.yolo_dataset import (
            import_yolo_dataset,
            read_yolo_dataset,
        )

        if not self.host.may_continue():
            return
        from .widgets.upload_dialogs import UploadProgressDialog

        default_dir = (
            self.host.last_open_dir
            if self.host.last_open_dir and osp.exists(self.host.last_open_dir)
            else ""
        )
        file_path = choose_open_file(
            self.host,
            self.host.tr("Open YOLO Dataset…"),
            default_dir,
            self.host.tr("YAML Files (*.yaml *.yml);;All Files (*)"),
        )
        if not file_path:
            return
        info = read_yolo_dataset(file_path)
        if not info.ok:
            self.host.error_message(
                self.host.tr("Open YOLO Dataset…"), info.error
            )
            return

        task = self.ask_yolo_task()
        if task is None:
            return

        progress = UploadProgressDialog(
            self.host,
            maximum=0,
            label_text=self.host.tr("Importing the YOLO dataset…"),
        )
        progress.setWindowTitle(self.host.tr("Open YOLO Dataset…"))

        def update(index, total):
            if total:
                progress.setMaximum(total)
                progress.setValue(index)
            if not progress.isVisible():
                progress.show()
            QtWidgets.QApplication.processEvents()
            return progress.wasCanceled()

        try:
            report = import_yolo_dataset(
                file_path,
                task=task,
                app_version=__version__,
                progress=update,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the operator
            logger.exception("YOLO dataset import failed")
            self.host.error_message(
                self.host.tr("Open YOLO Dataset…"),
                self.host.tr("Failed to import the YOLO dataset: %s") % exc,
            )
            return
        finally:
            progress.close()

        for message in report.errors[:20]:
            logger.warning("YOLO dataset import: %s", message)
        self.host.status(
            self.host.tr(
                "YOLO dataset imported: %d images, %d objects, %d classes "
                "(skipped %d already in the dataset)."
            )
            % (
                report.images,
                report.objects,
                report.categories,
                report.skipped,
            )
        )
        if report.errors:
            self.host.status(
                self.host.tr(
                    "%d files could not be imported; see the log."
                )
                % len(report.errors)
            )
        self.host.last_open_dir = str(info.root)
        self.import_image_folder(str(info.root))

    def ask_yolo_task(self):
        """Ask which YOLO task the dataset holds; ``None`` means cancelled."""

        task_names = ["Detect", "Segment", "OBB"]
        task_labels = [
            self.host.tr("Detect"),
            self.host.tr("Segment"),
            self.host.tr("OBB"),
        ]
        choice, accepted = QtWidgets.QInputDialog.getItem(
            self.host,
            self.host.tr("Open YOLO Dataset…"),
            self.host.tr("Task type:"),
            task_labels,
            0,
            False,
        )
        if not accepted:
            return None
        return task_names[task_labels.index(choice)]

    def open_dataset_center(self):
        """Show the dataset center window (one instance per labeling window)."""

        from ..dataset_center import DatasetCenterWindow

        window = getattr(self.host, "_dataset_center_window", None)
        if window is not None:
            window.refresh()
            window.show()
            window.raise_()
            window.activateWindow()
            return
        window = DatasetCenterWindow(
            operator_service=getattr(self.host, "operator_service", None),
            current_dataset_provider=lambda: getattr(
                self.host, "dataset_root", None
            ),
            parent=self.host,
        )
        window.open_requested.connect(self.import_image_folder)
        window.finished.connect(
            lambda *_: setattr(self.host, "_dataset_center_window", None)
        )
        self.host._dataset_center_window = window
        window.show()

    @property
    def image_list(self):
        return [
            self.host._file_path_at(row)
            for row in range(self.host.file_list_widget.rowCount())
        ]

    def import_dropped_image_files(self, image_files):
        if getattr(self.host, "dataset_repository", None) is not None:
            self.host.status(
                self.host.tr(
                    "Adding files is not available in dataset mode yet; "
                    "use the dataset import/sync entry."
                )
            )
            return
        extensions = utils.get_supported_image_extensions()

        self.host.filename = None
        valid_files = []
        rows = []
        for file in image_files:
            if file in self.host.image_list or not file.lower().endswith(
                tuple(extensions)
            ):
                continue
            valid_files.append(file)
            label_file = osp.splitext(file)[0] + ".json"
            if self.host.output_dir:
                label_file_without_path = osp.basename(label_file)
                label_file = self.host.output_dir + "/" + label_file_without_path
            rows.append((file, label_file))

        self.host.files.update_import_times(valid_files)
        for file, label_file in rows:
            self.host.files.append_row(file, label_file)
        self.host.file_list_widget.fill_name_column()

        if len(self.host.image_list) > 1:
            self.host.actions.open_next_image.setEnabled(True)
            self.host.actions.open_prev_image.setEnabled(True)
            self.host.actions.open_next_unchecked_image.setEnabled(True)
            self.host.actions.open_prev_unchecked_image.setEnabled(True)

        self.host.toggle_actions(True)
        self.host.open_next_image()

        if valid_files and self.host._config.get("exif_scan_enabled", True):
            self.host.async_exif_scanner.start_scan(valid_files)

    def import_image_folder(
        self, dirpath, pattern=None, load=True, auto_db=True, select_first=True
    ):
        if not self.host.may_continue() or not dirpath:
            return

        if self.host.compare_view_manager.is_active():
            self.host.close_compare_view(confirm=False)

        self._created_empty_dataset = False
        if auto_db:
            ensured = self._ensure_dataset_for_folder(dirpath)
            if ensured is False:
                # A folder with images must become a dataset; do not silently
                # fall back to the legacy JSON read/write path.
                return

        repository = self._open_dataset_for_folder(dirpath)
        if repository is False:
            return
        if repository is not None:
            self._load_database_folder(
                dirpath,
                repository,
                load=load,
                pattern=pattern,
                select_first=select_first,
            )
            if getattr(self, "_created_empty_dataset", False):
                self.host.status(
                    self.host.tr("Empty dataset created: %s") % dirpath
                )
            return
        self._close_dataset()
        if self.host.output_dir is None:
            self.host.output_dir = getattr(self.host, "_cli_output_dir", None)

        self.host.last_open_dir = dirpath
        self.host.filename = None
        self.host.update_browse_actions()
        self.host._clear_file_list()

        files_on_disk = list(utils.scan_all_images(dirpath))
        if not pattern:
            # Keep the folder-wide tag vocabulary independent of the current
            # search filter.  A search re-import keeps the previous list.
            self.host._tag_library_all_paths = [
                str(path) for path in files_on_disk
            ]
        if pattern:
            query = parse_search_query(pattern)
            image_files = filter_image_files(
                files_on_disk, query, self.host.output_dir
            )
        else:
            image_files = files_on_disk

        self.host.files.update_import_times(image_files)
        for filename in image_files:
            label_file = osp.splitext(filename)[0] + ".json"
            if self.host.output_dir:
                label_file_without_path = osp.basename(label_file)
                label_file = self.host.output_dir + "/" + label_file_without_path
            self.host.files.append_row(filename, label_file)
        self.host.file_list_widget.fill_name_column()
        request_thumbnails = getattr(
            self.host.files, "request_visible_thumbnails", None
        )
        if request_thumbnails is not None:
            request_thumbnails()

        self.host.actions.open_next_image.setEnabled(True)
        self.host.actions.open_prev_image.setEnabled(True)
        self.host.actions.open_next_unchecked_image.setEnabled(True)
        self.host.actions.open_prev_unchecked_image.setEnabled(True)
        self.host.toggle_actions(True)
        self._apply_dataset_ui_state(False)
        self.host.open_next_image(load=load)

        if image_files and self.host._config.get("exif_scan_enabled", True):
            self.host.async_exif_scanner.start_scan(image_files)
        self.host._refresh_statistics_if_visible()
        invalidate_tags = getattr(
            self.host, "_invalidate_tag_library", None
        )
        if invalidate_tags is not None:
            invalidate_tags()
