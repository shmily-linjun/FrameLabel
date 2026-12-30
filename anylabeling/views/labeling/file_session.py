"""Opening, navigating, saving and deleting label files.

The labeling window works on one image at a time, but most of its commands are
file operations: open a file/folder, move to the next or previous image, save,
close, delete and import extra files.  These rules used to live on
``LabelingWidget`` next to the annotation editing code; keeping them here makes
the file lifecycle readable on its own.

The host (``LabelingWidget``) owns the state (``filename``, ``image_path``,
``label_file``, ``dirty``, the file table controller and the action registry);
the labeling window owns a single `FileSession` instance (`LabelingWidget.file_session`) so instance-level import runner state (`_import_runner`) persists across delegates; other operations read/mutate the host.
"""

import os
import os.path as osp
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from ...app_info import __appname__, __version__
from ...services.dataset import maintenance
from ...services.dataset.maintenance import MaintenanceError, MaintenanceGuard
from ...services.dataset.project_file import (
    ensure_project_file,
    is_project_file,
    resolve_project_directory,
)
from . import utils
from .label_file import LabelFile
from .logger import logger
from .schema import IMAGE_TAGS_FIELD
from .shape import Shape
from .utils.file_meta import FileMeta, SPLIT_KEYS, normalize_state
from .utils.file_search import (
    matches_query_label_data,
    parse_search_query,
)
from ..window_manager import get_window_manager
from anylabeling.views.file_dialogs import choose_directory, choose_open_file, choose_open_files

if TYPE_CHECKING:
    from .host_protocols import FileSessionInternalHostProtocol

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

    def __init__(self, host: "FileSessionInternalHostProtocol"):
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
        """Create ``xanylabeling.db`` for a legacy folder on first open.

        The source X-AnyLabeling JSON files are imported read-only, so opening
        a legacy project once migrates it into the database and later opens
        use the DB.  A folder with no images becomes an empty dataset
        (fork.101).  Returns ``True`` when a database is available and
        ``False`` on a hard failure.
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
        except Exception as exc:  # noqa: BLE001 - reported to the operator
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

    def _window_ownership(self):
        """Return ``(manager, main_window)`` when this host belongs to a window."""

        manager = get_window_manager(QtWidgets.QApplication.instance())
        window = self.host.window() if hasattr(self.host, "window") else None
        if manager is None or not manager.is_registered(window):
            return None, None
        return manager, window

    def _open_dataset_for_folder(self, directory):
        """Open ``<directory>/xanylabeling.db``; False means a hard error."""

        # T12 phase 2A: the first window is the dataset's single writer;
        # another main window opening the same dataset becomes a read-only
        # viewer (``read_only=True``).  Only explicit takeover changes the
        # writer; conflict handling for two writers is the next phase (2B).
        manager, window = self._window_ownership()
        resolved_directory = str(Path(directory).resolve())
        read_only = False
        if manager is not None:
            owner = manager.dataset_owner(resolved_directory)
            read_only = owner is not None and owner is not window

        database_path = Path(directory) / "xanylabeling.db"
        if not database_path.is_file():
            return None
        from ...services.dataset import DatasetDatabase, DatasetRepository
        try:
            database = DatasetDatabase.open(
                database_path, read_only=read_only
            )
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
        self.host.dataset_read_only = read_only
        tg_controller = getattr(self.host, "tag_groups_controller", None)
        if tg_controller is not None and hasattr(
            tg_controller, "reset_for_dataset_change"
        ):
            tg_controller.reset_for_dataset_change()
        if manager is not None:
            if read_only:
                manager.add_reader(window, self.host.dataset_root)
            else:
                existing = manager.claim_dataset(
                    window, self.host.dataset_root
                )
                if existing is not None and existing is not window:
                    # Defensive fallback: a writer appeared after the
                    # ownership check; view the dataset read-only instead of
                    # creating a second writer connection.
                    database.close()
                    database = DatasetDatabase.open(
                        database_path, read_only=True
                    )
                    repository = DatasetRepository(database)
                    self.host.dataset_database = database
                    self.host.dataset_repository = repository
                    self.host.dataset_read_only = True
                    read_only = True
                    manager.add_reader(window, self.host.dataset_root)
        self._emit_dataset_changed()
        self._register_dataset(directory)
        # The DB's imported_at is authoritative; a legacy JSON-mode sidecar
        # would only confuse users and is no longer read in DB mode.
        legacy_sidecar = Path(directory) / ".xanylabeling_import_time.json"
        if not read_only and legacy_sidecar.is_file():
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
        manager, window = self._window_ownership()
        if manager is not None and getattr(self.host, "dataset_root", None):
            manager.release_dataset(window, self.host.dataset_root)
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
        self.host.dataset_read_only = False
        tg_controller = getattr(self.host, "tag_groups_controller", None)
        if tg_controller is not None and hasattr(
            tg_controller, "reset_for_dataset_change"
        ):
            tg_controller.reset_for_dataset_change()
            tg_controller.refresh()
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

    # -- T12 phase 2A: read-only viewer / refresh / takeover ---------------
    def _read_only_blocked(self):
        """Return True (with a status hint) when this window is read-only."""

        if getattr(self.host, "dataset_read_only", False):
            self.host.status(
                self.host.tr("Read-only window: take over editing first.")
            )
            return True
        return False

    def refresh_dataset(self, automatic=False):
        """Re-read the current dataset from SQLite and refresh this window.

        Used by read-only viewers when the writer commits (``automatic``
        polling) and by the File -> Refresh Dataset action.  The current image
        and search filter are preserved; if the current image disappeared
        (moved/trashed in the writer) the first matching row is opened, or
        the view is cleared when no rows remain.
        """

        host = self.host
        repository = getattr(host, "dataset_repository", None)
        root = getattr(host, "dataset_root", None)
        if repository is None or not root:
            return False
        read_only = bool(getattr(host, "dataset_read_only", False))
        if getattr(host, "dirty", False):
            if read_only or automatic:
                return False
            if not host.may_continue():
                return False
        current = getattr(host, "filename", None)
        search_widget = getattr(host, "file_search", None)
        search_text = (
            search_widget.text() if search_widget is not None else ""
        )
        self._load_database_folder(
            Path(root),
            repository,
            load=False,
            pattern=search_text or None,
            select_first=False,
        )
        target_row = None
        if current and str(current) in host.fn_to_index:
            target_row = host.fn_to_index[str(current)]
        elif host.file_list_widget.count() > 0:
            target_row = 0
        if target_row is not None:
            self._select_and_load_row(target_row)
            host.toggle_actions(True)
            host.update_browse_actions()
        else:
            host.reset_state()
            host.toggle_actions(False)
        self._emit_dataset_changed()
        if read_only:
            host.status(
                host.tr("Dataset refreshed from another window.")
            )
        elif not automatic:
            host.status(host.tr("Dataset refreshed."))
        return True

    def _reopen_dataset(self, read_only):
        """Reopen the current dataset connection in the requested mode."""

        host = self.host
        root = getattr(host, "dataset_root", None)
        if not root:
            return False
        if getattr(host, "dirty", False):
            # Never silently drop or write unsaved edits during a mode switch.
            return False
        database_path = Path(root) / "xanylabeling.db"
        if not database_path.is_file():
            return False
        from ...services.dataset import DatasetDatabase, DatasetRepository

        try:
            database = DatasetDatabase.open(
                database_path, read_only=bool(read_only)
            )
            repository = DatasetRepository(database)
        except Exception as exc:  # noqa: BLE001 - keep the old connection
            host.error_message(
                host.tr("Error opening dataset"),
                host.tr("<b>%s</b><br/>%s") % (database_path, exc),
            )
            return False
        old_database = getattr(host, "dataset_database", None)
        host.dataset_database = database
        host.dataset_repository = repository
        host.dataset_read_only = bool(read_only)
        if old_database is not None and old_database is not database:
            try:
                old_database.close()
            except Exception:  # noqa: BLE001 - best effort on mode switch
                logger.exception("failed to close dataset database")
        # Reload rows/annotations from the new connection while keeping the
        # current image when it still exists.
        self.refresh_dataset(automatic=True)
        apply_mode = getattr(host, "_apply_dataset_access_mode", None)
        if callable(apply_mode):
            apply_mode()
        return True

    @staticmethod
    def _view_busy(view):
        """True when another window has training/evaluation in flight."""

        try:
            active_training = getattr(view, "has_active_training", None)
            if callable(active_training) and active_training():
                return True
        except Exception:  # noqa: BLE001 - a busy check must not break takeover
            pass
        panel = getattr(view, "evaluation_panel", None)
        busy = getattr(panel, "_is_busy", None)
        if callable(busy):
            try:
                if busy():
                    return True
            except Exception:  # noqa: BLE001
                pass
        return False

    def take_over_editing(self):
        """Promote this read-only viewer to writer and demote the old writer.

        Only allowed while the old writer has no training/evaluation in
        flight and accepts saving/discarding its unsaved edits.  If the
        connection swap fails, the previous writer keeps the role.
        """

        host = self.host
        manager, window = self._window_ownership()
        root = getattr(host, "dataset_root", None)
        if manager is None or window is None or not root:
            return False
        if not getattr(host, "dataset_read_only", False):
            return False
        writer = manager.dataset_owner(root)
        if writer is window:
            return False
        old_view = None
        if writer is not None and manager.is_registered(writer):
            old_view = getattr(
                getattr(writer, "labeling_widget", None), "view", None
            )
            if old_view is not None:
                if self._view_busy(old_view):
                    host.status(
                        host.tr(
                            "Another window is training or evaluating; "
                            "finish it before taking over editing."
                        )
                    )
                    return False
                if not old_view.may_continue():
                    host.status(
                        host.tr("Take over editing cancelled.")
                    )
                    return False
                if getattr(old_view, "dirty", False):
                    # ``may_continue`` returns True for "Discard" without
                    # clearing the flag (the old image is about to be
                    # replaced).  The demotion reloads from the DB, so treat
                    # that choice as discarded here.
                    old_view.dirty = False
        # Promote the viewer first; until the ownership transfer below the
        # old writer keeps its role, so an open failure leaves it intact.
        if not self._reopen_dataset(read_only=False):
            return False
        if old_view is not None:
            manager.set_writer(root, window)
            if not old_view._reopen_dataset_access(read_only=True):
                # Roll back to the old writer; this window returns to viewer.
                manager.set_writer(root, writer)
                self._reopen_dataset(read_only=True)
                host.status(
                    host.tr(
                        "Could not switch the other window to read-only; "
                        "takeover cancelled."
                    )
                )
                apply_mode = getattr(
                    old_view, "_apply_dataset_access_mode", None
                )
                if callable(apply_mode):
                    apply_mode()
                host._apply_dataset_access_mode()
                return False
        else:
            manager.set_writer(root, window)
        host._apply_dataset_access_mode()
        if old_view is not None:
            old_view._apply_dataset_access_mode()
        host.status(host.tr("Editing taken over."))
        return True

    # -- T31 import destination / inbox helpers ---------------------------
    @staticmethod
    def _path_key(path):
        """Comparable absolute path key (case-insensitive on Windows)."""

        if not path:
            return ""
        try:
            return osp.normcase(osp.abspath(str(path)))
        except (OSError, TypeError, ValueError):
            return str(path)

    def _is_image_path(self, filename):
        if not filename:
            return False
        return str(filename).lower().endswith(
            tuple(utils.get_supported_image_extensions())
        )

    def _show_input_only_hint(self, filename):
        """Explain that only images open directly; JSON is input-only."""

        name = osp.basename(str(filename or ""))
        self.host.status(
            self.host.tr(
                "Only image files can be opened directly; %s is not an image. "
                "X-AnyLabeling JSON files are input-only: import them with "
                "File → Import Project (X-AnyLabeling), a folder import, or "
                "an upload entry."
            )
            % name
        )
        return False

    def _registry(self):
        """Return the injected dataset registry, or ``None``."""

        provider = getattr(self.host, "dataset_registry", None)
        if provider is None:
            return None
        try:
            return provider() if callable(provider) else provider
        except Exception:  # noqa: BLE001 - imports must still work
            logger.exception("failed to access the dataset registry")
            return None

    def _platform_db_path(self):
        """Platform database path for the ledger: registry first, then default."""

        registry = self._registry()
        try:
            path = (
                getattr(registry, "db_path", None)
                if registry is not None
                else None
            )
        except Exception:  # noqa: BLE001 - fall back to the default path
            path = None
        if path:
            return str(path)
        try:
            from ...services.identity.session import default_database_path

            return str(default_database_path())
        except Exception:  # noqa: BLE001 - lookup must not break the dialog
            logger.exception("failed to resolve the platform database path")
            return None

    def _operator_identity(self):
        """Return ``(operator_id, operator_name)`` for the current session."""

        service = getattr(self.host, "operator_service", None)
        if service is None:
            return None, ""
        session = getattr(service, "session", None)
        operator = (
            getattr(session, "operator", None)
            if session is not None
            else None
        )
        if operator is None:
            current = getattr(service, "current_operator_name", None)
            name = ""
            if callable(current):
                try:
                    name = str(current() or "")
                except Exception:  # noqa: BLE001 - optional identity
                    name = ""
            return None, name
        return (
            getattr(operator, "id", None),
            str(getattr(operator, "name", "") or ""),
        )

    def _current_dataset(self):
        """Describe the open dataset, or ``None`` when no dataset is open."""

        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            return None
        root = str(Path(root).resolve())
        name = ""
        try:
            row = repository.db.query_one(
                "SELECT name FROM dataset ORDER BY id LIMIT 1"
            )
            if row is not None:
                name = str(row["name"] or "")
        except Exception:  # noqa: BLE001 - the folder name is a fine fallback
            name = ""
        return {
            "kind": "current",
            "name": name or Path(root).name,
            "root": root,
            "db_path": str(Path(root) / "xanylabeling.db"),
        }

    def _inbox_target(self):
        """Read-only description of the default inbox (never materializes it)."""

        from ...services.dataset.inbox import (
            INBOX_DISPLAY_NAME,
            inbox_db_path,
            inbox_root,
        )

        try:
            root = str(inbox_root())
            db_path = str(inbox_db_path())
        except Exception:  # noqa: BLE001 - reported when a target is chosen
            logger.exception("failed to resolve the default inbox path")
            root = db_path = ""
        return {
            "kind": "inbox",
            "name": INBOX_DISPLAY_NAME,
            "root": root,
            "db_path": db_path,
        }

    def _project_targets(self, limit=10):
        """Recent project datasets for the destination picker/transfer dialog."""

        from ...services.dataset.inbox import list_project_datasets

        registry = self._registry()
        if registry is None:
            return []
        requested_limit = None
        if limit is not None:
            try:
                requested_limit = int(limit)
            except (TypeError, ValueError):
                return []
            if requested_limit <= 0:
                return []
        # ``list_project_datasets`` applies ``limit`` before the current
        # dataset is excluded here; fetch one extra row so the picker still
        # offers the requested number of *other* projects.
        fetch_limit = (
            requested_limit + 1
            if requested_limit is not None
            else None
        )
        try:
            entries = list_project_datasets(registry, limit=fetch_limit)
        except Exception:  # noqa: BLE001 - the picker degrades to current/inbox
            logger.exception("failed to list project datasets")
            return []
        excluded = set()
        for target in (self._current_dataset(), self._inbox_target()):
            if not target:
                continue
            for key in (target.get("root"), target.get("db_path")):
                value = self._path_key(key)
                if value:
                    excluded.add(value)
        targets = []
        seen = set()
        for entry in entries or ():
            root = str(entry.get("root_path") or "")
            db_path = str(entry.get("db_path") or "")
            if not root:
                continue
            keys = {
                self._path_key(root),
                self._path_key(db_path),
            }
            keys.discard("")
            if keys & excluded:
                continue
            key = self._path_key(db_path or root)
            if key in seen:
                continue
            seen.add(key)
            targets.append(
                {
                    "kind": "project",
                    "uuid": str(entry.get("uuid") or ""),
                    "name": str(
                        entry.get("display_name") or Path(root).name
                    ),
                    "root": root,
                    "db_path": db_path,
                    "last_opened_at": str(
                        entry.get("last_opened_at") or ""
                    ),
                }
            )
            if requested_limit is not None and len(targets) >= requested_limit:
                break
        return targets

    def _ask_import_destination(self, files):
        """Show the unified destination picker; ``None`` means cancelled."""

        from .widgets.import_destination_dialog import (
            ImportDestinationDialog,
        )

        dialog = ImportDestinationDialog(
            self.host,
            files=files,
            project_datasets=self._project_targets(limit=10),
            current_dataset=self._current_dataset(),
            inbox_target=self._inbox_target(),
        )
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        target = dialog.selected_target()
        return target or None

    def _row_for_path(self, path):
        target = self._path_key(path)
        if not target:
            return None
        for candidate, row in getattr(
            self.host, "fn_to_index", {}
        ).items():
            if self._path_key(candidate) == target:
                return row
        return None

    def _select_and_load_row(self, row):
        """Select a file-table row without triggering the load twice."""

        filename = self.host._file_path_at(row)
        if not filename:
            return False
        self.host._no_selection_slot = True
        try:
            self.host.file_list_widget.setCurrentRow(row)
        finally:
            self.host._no_selection_slot = False
        return self.host.load_file(filename)

    def _current_dataset_image(self, filename):
        """Return the registered image row when ``filename`` is in the open dataset."""

        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            return None
        try:
            relative = (
                Path(str(filename))
                .resolve()
                .relative_to(Path(root).resolve())
                .as_posix()
            )
        except (OSError, ValueError):
            return None
        try:
            return repository.find_image(relative)
        except Exception:  # noqa: BLE001 - treat as an external file
            logger.exception("failed to look up image in the current dataset")
            return None

    def _open_current_dataset_image(self, image):
        """Locate and load an image that is already registered in the open dataset."""

        root = getattr(self.host, "dataset_root", None)
        repository = getattr(self.host, "dataset_repository", None)
        if not root or repository is None:
            return False
        canonical = str(Path(root) / str(image["rel_path"]))
        row = self._row_for_path(canonical)
        if row is None:
            self._refresh_after_image_import()
            row = self._row_for_path(canonical)
        if row is None:
            # The active search filter may hide the row; show the whole
            # dataset instead of failing to locate an image that is open.
            search_widget = getattr(self.host, "file_search", None)
            if search_widget is not None and search_widget.text():
                with QtCore.QSignalBlocker(search_widget):
                    search_widget.clear()
            self._load_database_folder(
                Path(root),
                repository,
                load=False,
                select_first=False,
            )
            row = self._row_for_path(canonical)
        if row is None:
            self.host.status(
                self.host.tr(
                    "The image is not in the current dataset list."
                )
            )
            return False
        return self._select_and_load_row(row)

    def _open_image_with_destination(self, filename):
        """Open one image: locate it in the current dataset or ask where to import it."""

        if self._current_dataset() is not None:
            image = self._current_dataset_image(filename)
            if image is not None:
                return self._open_current_dataset_image(image)
        target = self._ask_import_destination([filename])
        if target is None:
            self.host.status(self.host.tr("Import cancelled."))
            return False
        if target.get("kind") == "current":
            return self._import_into_current_dataset(
                [filename], open_after=True
            )
        return self._import_into_target(
            target, [filename], open_after=True
        )

    def open_external_file(self, filename):
        """Route one opened file through the T31 rules.

        Images go to the current dataset (when registered) or through the
        destination dialog; folders keep the input-compatible folder import.
        Non-image files are never opened as annotation documents: X-AnyLabeling
        JSON is input-only (T29 Batch 2), so they are rejected with a status
        hint.  Callers are responsible for answering :meth:`may_continue`
        first.
        """

        if self._read_only_blocked():
            return False
        if not filename:
            return False
        filename = str(filename)
        if is_project_file(filename):
            # T5: a dropped/opened .xalp project opens its dataset folder;
            # the manifest is repaired when the folder loads.
            return self.host.import_image_folder(
                str(resolve_project_directory(filename))
            )
        if osp.isdir(filename):
            return self.host.import_image_folder(filename)
        if not self._is_image_path(filename):
            return self._show_input_only_hint(filename)
        return self._open_image_with_destination(filename)

    def _import_into_current_dataset(
        self, files, *, open_after=True, offer_batch_tags=False
    ):
        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            self.host.status(
                self.host.tr("Open a dataset before importing images.")
            )
            return False
        self._import_images_into_dataset(
            list(files),
            offer_batch_tags=offer_batch_tags,
            open_after=open_after,
            confirm=False,
        )
        return True

    def _open_dataset_target(
        self, target_root, *, load=False, select_first=False
    ):
        """Open a dataset chosen in the destination dialog.

        The entry point already answered the unsaved-changes question; the
        dirty flag is cleared only around the switch so "Discard" does not
        trigger a second prompt inside ``import_image_folder``.
        """

        root = str(target_root or "")
        if not root:
            return False
        target_key = self._path_key(root)
        current = getattr(self.host, "dataset_root", None)
        if current and self._path_key(current) == target_key:
            if not load:
                return True
            saved_dirty = bool(getattr(self.host, "dirty", False))
            self.host.dirty = False
            try:
                self.host.import_image_folder(root, load=True)
            except Exception:
                if saved_dirty:
                    self.host.dirty = True
                raise
            return True
        saved_dirty = bool(getattr(self.host, "dirty", False))
        self.host.dirty = False
        try:
            self.host.import_image_folder(
                root, load=load, select_first=select_first
            )
        except Exception:
            if saved_dirty:
                self.host.dirty = True
            raise
        after = getattr(self.host, "dataset_root", None)
        if after and self._path_key(after) == target_key:
            return True
        if saved_dirty:
            self.host.dirty = True
        return False

    def _import_into_target(
        self, target, files, *, open_after=True, offer_batch_tags=False
    ):
        """Switch to (or materialize) the chosen target and import there."""

        kind = str(target.get("kind") or "")
        root = str(target.get("root") or "")
        if kind == "current":
            return self._import_into_current_dataset(
                files,
                open_after=open_after,
                offer_batch_tags=offer_batch_tags,
            )
        if kind == "inbox":
            from ...services.dataset.inbox import ensure_default_inbox

            try:
                info = ensure_default_inbox(
                    registry=self._registry(), app_version=__version__
                )
            except Exception as exc:  # noqa: BLE001 - surfaced to the operator
                logger.exception("failed to prepare the default inbox")
                self.host.error_message(
                    self.host.tr("Import Images"),
                    self.host.tr("Could not prepare the inbox: %s") % exc,
                )
                return False
            root = str(getattr(info, "root", "") or root)
        elif kind == "project":
            target_db = str(target.get("db_path") or "")
            if target_db and not osp.isfile(target_db):
                self.host.error_message(
                    self.host.tr("Import Images"),
                    self.host.tr(
                        "The destination dataset is no longer available: %s"
                    )
                    % root,
                )
                return False
        else:
            self.host.error_message(
                self.host.tr("Import Images"),
                self.host.tr("Unknown import destination."),
            )
            return False
        if not osp.isdir(root):
            self.host.error_message(
                self.host.tr("Import Images"),
                self.host.tr(
                    "The destination folder does not exist: %s"
                )
                % root,
            )
            return False
        if not self._open_dataset_target(
            root, load=False, select_first=False
        ):
            self.host.status(
                self.host.tr(
                    "Could not open the destination dataset: %s"
                )
                % root
            )
            return False
        return self._import_into_current_dataset(
            files,
            open_after=open_after,
            offer_batch_tags=offer_batch_tags,
        )

    def import_external_files(self, files, *, check_continue=True):
        """Unified entry for drag & drop and ``Import Files…``."""

        if self._read_only_blocked():
            return
        supported = []
        seen = set()
        for raw in files or ():
            if not raw:
                continue
            path = str(raw)
            if not self._is_image_path(path):
                continue
            key = self._path_key(path)
            if key in seen:
                continue
            seen.add(key)
            supported.append(path)
        if not supported:
            self.host.status(
                self.host.tr("No supported image files were selected.")
            )
            return False
        if check_continue and not self.host.may_continue():
            return False
        registered = []
        remaining = []
        if self._current_dataset() is not None:
            for path in supported:
                image = self._current_dataset_image(path)
                if image is not None:
                    registered.append(image)
                else:
                    remaining.append(path)
        else:
            remaining = supported
        if not remaining:
            # Every dropped/selected file is already in the open dataset:
            # locate the first one instead of asking for a destination.
            return self._open_current_dataset_image(registered[0])
        target = self._ask_import_destination(remaining)
        if target is None:
            self.host.status(self.host.tr("Import cancelled."))
            return False
        if target.get("kind") == "current":
            return self._import_into_current_dataset(
                remaining, open_after=True
            )
        return self._import_into_target(
            target, remaining, open_after=True
        )

    # -- T32 image-level triage / 30-day reminder -------------------------
    #: Days without a triage decision before the reminder lists an image.
    TRIAGE_REMINDER_DAYS = 30

    #: State each triage action moves an image to (T32 state machine).
    _TRIAGE_TARGET_STATES = {
        "submit": "review",
        "approve": "finalized",
        "reject": "rejected",
        "reopen": "labeling",
    }

    def _triage_target_paths(self, paths=None):
        """Resolve the images a triage action applies to.

        An explicit path list (file-list context menu) wins; otherwise the
        selected file-table rows are used (multi-select), and finally the
        open image.  Duplicate paths keep their first position.
        """

        host = self.host
        if paths:
            candidates = [str(path) for path in paths if path]
        else:
            files = getattr(host, "files", None)
            table = getattr(files, "table", None)
            rows = table.selected_rows() if table is not None else []
            candidates = [files.path_at(row) for row in rows]
            candidates = [path for path in candidates if path]
            if not candidates:
                current = getattr(host, "image_path", None) or getattr(
                    host, "filename", None
                )
                if current:
                    candidates = [str(current)]
        return list(dict.fromkeys(candidates))

    @staticmethod
    def _triage_relative_path(path, root_path):
        try:
            return (
                Path(str(path))
                .resolve()
                .relative_to(root_path)
                .as_posix()
            )
        except (OSError, TypeError, ValueError):
            return None

    def _triage_action_verb(self, action):
        """Display verb used in the "Cannot <verb>: ..." status message."""

        host = self.host
        return {
            "submit": host.tr("submit for review"),
            "approve": host.tr("approve"),
            "reject": host.tr("reject"),
            "reopen": host.tr("return to labeling"),
        }.get(action, str(action))

    def current_triage_state(self):
        """Return the open image's T32 review state (``unlabeled`` fallback)."""

        host = self.host
        repository = getattr(host, "dataset_repository", None)
        root = getattr(host, "dataset_root", None)
        current = getattr(host, "image_path", None) or getattr(
            host, "filename", None
        )
        if repository is None or not root or not current:
            return "unlabeled"
        try:
            relative = self._triage_relative_path(
                current, Path(str(root)).resolve()
            )
            image = repository.find_image(relative) if relative else None
        except (OSError, TypeError, ValueError):
            image = None
        if image and image.get("state"):
            return normalize_state(image.get("state"))
        # Fallback for non-canonical paths (for example an image opened via
        # Open File with different casing): the file-table row is cached from
        # the database and is the next best source.
        files = getattr(host, "files", None)
        row_of = getattr(files, "row_of", None)
        row_state = getattr(files, "_row_state", None)
        if callable(row_of) and callable(row_state):
            row = row_of(str(current))
            if row is not None:
                state = row_state(row)
                if state:
                    return normalize_state(state)
        return "unlabeled"

    def sync_review_controls(self):
        """Sync the bottom-left review radios with the open image's state.

        The four radios are direct status choices (fork.128): every radio is
        enabled for every state, including ``unlabeled``; only the checked
        one reflects the current state.
        """

        widget = getattr(self.host, "canvas_adjustment", None)
        if widget is None:
            return
        state = self.current_triage_state()
        widget.set_review_state(state)
        if getattr(self.host, "dataset_read_only", False):
            # The radios are direct triage writes; a read-only viewer shows
            # the current state but cannot submit/approve/reject/reopen.
            radios = getattr(widget, "review_radios", {}) or {}
            for radio in radios.values():
                radio.setEnabled(False)

    def apply_current_review_action(self, action):
        """Apply one review radio action to the open image only.

        Explicitly targets the current image (not the multi-selected file-list
        rows) and always resyncs the radios afterwards so a cancelled login or
        a rejected transition never leaves a stale checked radio behind.
        """

        host = self.host
        if action not in self._TRIAGE_TARGET_STATES:
            raise ValueError(f"unknown triage action: {action!r}")
        current = getattr(host, "image_path", None) or getattr(
            host, "filename", None
        )
        if not current:
            host.status(host.tr("No dataset image is open."))
            self.sync_review_controls()
            return None
        changes = self.apply_triage_action(action, [str(current)])
        self.sync_review_controls()
        return changes

    def _refresh_triage_rows(self, paths):
        """Re-read the state column of every affected file-table row."""

        files = getattr(self.host, "files", None)
        if files is None:
            return
        for path in paths:
            row = files.row_of(str(path))
            if row is not None:
                files.refresh_row(row)

    def apply_triage_action(self, action, paths=None):
        """Directly set the review state for selected rows or the open image.

        Targets: an explicit path list (file-list context menu), else the
        selected file-table rows (multi-select), else the current image.  The
        review radios and Triage menu choose the result state directly
        (fork.128): ``approve``/``reject``/``submit``/``reopen`` set
        ``finalized``/``rejected``/``review``/``labeling`` from any current
        state, including ``unlabeled``.  Images already in the target state
        and paths outside the dataset are skipped (with a status message).
        Only ``asset.state`` and the audit row are written (through
        ``triage.set_images_state``): annotation content, JSON sidecars, the
        dirty flag and the open document are untouched.  Returns the list of
        change dicts (possibly empty), or ``None`` when nothing was written.
        """

        host = self.host
        if self._read_only_blocked():
            self.sync_review_controls()
            return None
        if action not in self._TRIAGE_TARGET_STATES:
            raise ValueError(f"unknown triage action: {action!r}")
        ensure_operator = getattr(host, "_ensure_operator", None)
        if ensure_operator is not None and not ensure_operator():
            return None
        repository = getattr(host, "dataset_repository", None)
        root = getattr(host, "dataset_root", None)
        if repository is None or not root:
            host.status(
                host.tr("Open a dataset before changing review states.")
            )
            return None
        target_paths = self._triage_target_paths(paths)
        if not target_paths:
            host.status(
                host.tr(
                    "Select one or more images to change their review state."
                )
            )
            return None
        from ...services.dataset import triage

        root_path = Path(root).resolve()
        target_state = self._TRIAGE_TARGET_STATES[action]
        allowed_ids = []
        allowed_paths = []
        foreign = []
        unchanged = []
        for path in target_paths:
            relative = self._triage_relative_path(path, root_path)
            image = (
                repository.find_image(relative) if relative else None
            )
            if image is None or image.get("id") is None:
                foreign.append(path)
                continue
            state = normalize_state(image.get("state"))
            if state == target_state:
                unchanged.append(path)
                continue
            allowed_ids.append(int(image["id"]))
            allowed_paths.append(path)
        if not allowed_ids:
            files = getattr(host, "files", None)
            state_label = (
                files.state_text(target_state)
                if files is not None
                else target_state
            )
            if unchanged:
                message = host.tr("Review state is already %s.") % state_label
                if foreign:
                    message += " " + (
                        host.tr("%d selected image(s) were skipped.")
                        % len(foreign)
                    )
                host.status(message)
            elif foreign:
                host.status(
                    host.tr(
                        "None of the selected images are part of the "
                        "current dataset."
                    )
                )
            else:
                host.status(host.tr("No review state was changed."))
            return []

        session = getattr(
            getattr(host, "operator_service", None), "session", None
        )
        editor = ""
        if session is not None and getattr(session, "is_logged_in", False):
            editor = str(getattr(session, "operator_name", "") or "")
        try:
            changes = triage.set_images_state(
                repository,
                allowed_ids,
                target_state,
                action=action,
                editor=editor,
                source="ui",
            )
        except triage.TriageTransitionError as error:
            self._refresh_triage_rows(target_paths)
            host.status(
                host.tr("Could not update review state: %s") % error
            )
            return None
        except Exception as error:  # noqa: BLE001 - surfaced to the operator
            logger.exception("triage transition failed")
            self._refresh_triage_rows(target_paths)
            host.status(
                host.tr("Could not update review state: %s") % error
            )
            return None
        changes = list(changes or [])
        self._refresh_triage_rows(target_paths)
        if hasattr(self.host, "sync_review_controls"):
            self.host.sync_review_controls()
        if not changes:
            return changes

        files = getattr(host, "files", None)
        state_label = (
            files.state_text(target_state)
            if files is not None
            else target_state
        )
        if len(changes) == 1:
            name = osp.basename(allowed_paths[0])
            message = host.tr("Review state of %s set to %s") % (
                name,
                state_label,
            )
        else:
            message = host.tr(
                "Review states of %d images set to %s"
            ) % (len(changes), state_label)
        skipped = len(foreign) + len(unchanged)
        if skipped:
            message += " " + (
                host.tr("%d selected image(s) were skipped.") % skipped
            )
        host.status(message)
        return changes

    def _forget_reminder_dialog(self, dialog):
        if getattr(self.host, "triage_reminder_dialog", None) is dialog:
            self.host.triage_reminder_dialog = None

    def check_triage_reminder(self, show_if_none=False, *, now=None):
        """Show the T32 30-day unresolved reminder as a non-modal dialog.

        Startup calls this with ``show_if_none=False``: nothing is shown when
        the inbox database does not exist yet or nothing is overdue.  The
        Review menu entry calls it with ``show_if_none=True`` so the dialog
        always answers, including "no images ..." and a disabled Open Inbox
        button when the inbox has not been created.  The reminder only reads
        the inbox database: it never materializes or opens the inbox, never
        changes a state and never deletes or prunes anything.  Returns the
        dialog, or ``None`` when nothing was shown.
        """

        host = self.host
        from ...services.dataset import triage

        try:
            from ...config import get_work_directory

            summary = triage.inbox_reminder(
                get_work_directory(),
                days=self.TRIAGE_REMINDER_DAYS,
                now=now,
            )
        except Exception as error:  # noqa: BLE001 - never break startup
            logger.exception("failed to read the review reminder")
            if show_if_none:
                host.status(
                    host.tr("Could not read review reminders: %s") % error
                )
            return None
        if not isinstance(summary, dict):
            return None
        error = summary.get("error")
        if error:
            # An existing but unreadable (or pre-v5) inbox cannot answer the
            # reminder.  Startup stays silent; the menu entry explains it
            # instead of claiming that nothing is overdue.
            if show_if_none:
                host.status(
                    host.tr("Could not read review reminders: %s") % error
                )
            return None
        exists = bool(summary.get("exists"))
        try:
            total = int(summary.get("total", 0) or 0)
        except (TypeError, ValueError):
            total = 0
        if not show_if_none and (not exists or total <= 0):
            return None

        from .widgets.triage_reminder_dialog import TriageReminderDialog

        previous = getattr(host, "triage_reminder_dialog", None)
        if previous is not None:
            try:
                previous.close()
                previous.deleteLater()
            except (RuntimeError, AttributeError):
                pass
            host.triage_reminder_dialog = None
        files = getattr(host, "files", None)
        dialog = TriageReminderDialog(
            summary,
            host,
            state_text=getattr(files, "state_text", None),
            inbox_exists=exists,
        )
        dialog.open_inbox_requested.connect(self.open_inbox)
        dialog.setAttribute(
            Qt.WidgetAttribute.WA_DeleteOnClose, True
        )
        dialog.finished.connect(
            lambda _result, d=dialog: self._forget_reminder_dialog(d)
        )
        host.triage_reminder_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def open_inbox(self):
        """Materialize (on first use) and open the default inbox dataset."""

        if self._read_only_blocked():
            return
        if not self.host.may_continue():
            return
        from ...services.dataset.inbox import ensure_default_inbox

        try:
            info = ensure_default_inbox(
                registry=self._registry(), app_version=__version__
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the operator
            logger.exception("failed to prepare the default inbox")
            self.host.error_message(
                self.host.tr("Open Inbox"),
                self.host.tr("Could not open the inbox: %s") % exc,
            )
            return
        root = str(getattr(info, "root", "") or "")
        if not root:
            self.host.error_message(
                self.host.tr("Open Inbox"),
                self.host.tr("Could not locate the inbox folder."),
            )
            return
        try:
            opened = self._open_dataset_target(
                root, load=True, select_first=True
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the operator
            logger.exception("failed to open the inbox")
            self.host.error_message(
                self.host.tr("Open Inbox"),
                self.host.tr("Could not open the inbox: %s") % exc,
            )
            return
        if not opened:
            self.host.status(
                self.host.tr(
                    "Could not open the inbox dataset: %s"
                )
                % root
            )

    def _load_inbox_transfers(self, source_db_path=None):
        platform_db_path = self._platform_db_path()
        if not platform_db_path:
            return []
        from ...services.dataset.inbox_transfer import list_transfers

        return list_transfers(
            platform_db_path=platform_db_path,
            source_db_path=source_db_path,
            limit=200,
        )

    def open_inbox_ledger(self):
        """Show the inbox transfer ledger (filtered when the inbox is open)."""

        if self._read_only_blocked():
            return
        from .widgets.inbox_ledger_dialog import InboxLedgerDialog

        root = getattr(self.host, "dataset_root", None)
        inbox_active = False
        if root:
            try:
                from ...services.dataset.inbox import is_inbox_path

                inbox_active = bool(is_inbox_path(root))
            except Exception:  # noqa: BLE001 - show the unfiltered ledger
                logger.exception("failed to check the inbox path")
        source_db_path = None
        filter_label = ""
        if inbox_active and root:
            source_db_path = str(Path(root) / "xanylabeling.db")
            current = self._current_dataset()
            filter_label = current["name"] if current else ""
        dialog = InboxLedgerDialog(
            self.host,
            loader=lambda: self._load_inbox_transfers(
                source_db_path=source_db_path
            ),
            filter_source_db_path=source_db_path,
            filter_label=filter_label,
        )
        dialog.exec()

    # -- T33 read-only training lineage ------------------------------------
    def _forget_training_lineage_dialog(self, dialog):
        if getattr(self.host, "training_lineage_dialog", None) is dialog:
            self.host.training_lineage_dialog = None

    def show_training_lineage(self, image_path=""):
        """Show the read-only training lineage dialog as a non-modal window.

        ``image_path`` defaults to the image currently open in the labeling
        view; an explicit path wins even when it is not part of the current
        dataset, and when no image is open the dialog still opens on its
        "Recent Runs" tab.  The dialog only reads the platform database
        through the read-only lineage queries: it never creates or migrates
        the database, never writes annotations/JSON and never asks for a
        logged-in operator.  Returns the dialog.
        """

        host = self.host
        from .widgets.training_lineage_dialog import TrainingLineageDialog

        path = str(image_path or "").strip()
        if not path:
            path = str(
                getattr(host, "image_path", None)
                or getattr(host, "filename", None)
                or ""
            ).strip()
        platform_db_path = self._platform_db_path()

        previous = getattr(host, "training_lineage_dialog", None)
        if previous is not None:
            try:
                previous.close()
                previous.deleteLater()
            except (RuntimeError, AttributeError):
                pass
            host.training_lineage_dialog = None

        dialog = TrainingLineageDialog(
            host,
            image_path=path,
            platform_db_path=platform_db_path,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.finished.connect(
            lambda _result, d=dialog: self._forget_training_lineage_dialog(d)
        )
        host.training_lineage_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _inbox_rows_for_paths(self, paths, repository, root):
        """Map selected image paths to active inbox image rows."""

        root_path = Path(root).resolve()
        rows = []
        seen = set()
        for raw in paths or ():
            if not raw:
                continue
            try:
                resolved = Path(str(raw)).resolve()
            except OSError:
                resolved = Path(str(raw))
            relative = None
            try:
                relative = resolved.relative_to(root_path).as_posix()
            except ValueError:
                text = str(raw).replace("\\", "/").lstrip("./")
                relative = text or None
            if not relative:
                continue
            image = repository.find_image(relative)
            if image is None:
                continue
            image_id = int(image["id"])
            if image_id in seen:
                continue
            seen.add(image_id)
            rows.append(image)
        return rows

    def _ask_transfer_conflict_resolution(self, conflicts):
        """Ask how to resolve target conflicts; returns skip/keep_source/cancel."""

        count = len(conflicts)
        box = QtWidgets.QMessageBox(self.host)
        box.setWindowTitle(self.host.tr("Transfer to Project Dataset"))
        box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        box.setText(
            self.host.tr(
                "%d selected image(s) already exist in the target dataset."
            )
            % count
        )
        details = []
        for conflict in conflicts[:5]:
            detail = getattr(conflict, "conflict_detail", "") or ""
            if detail:
                details.append(str(detail))
        informative = self.host.tr(
            "Skipping conflicts keeps the existing target images and leaves "
            "those inbox images in place. Keeping the source as a new copy "
            "adds the inbox images under unique names (moved in Move mode, "
            "copied in Copy mode); existing target images are never "
            "overwritten."
        )
        if details:
            informative = informative + "\n\n" + "\n".join(details)
        box.setInformativeText(informative)
        skip_button = box.addButton(
            self.host.tr("Skip Conflicts"),
            QtWidgets.QMessageBox.ButtonRole.AcceptRole,
        )
        keep_button = box.addButton(
            self.host.tr("Keep Source as New Copy"),
            QtWidgets.QMessageBox.ButtonRole.ActionRole,
        )
        cancel_button = box.addButton(
            self.host.tr("Cancel"),
            QtWidgets.QMessageBox.ButtonRole.RejectRole,
        )
        box.setDefaultButton(cancel_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is skip_button:
            return "skip"
        if clicked is keep_button:
            return "keep_source"
        return "cancel"

    def _show_transfer_summary(self, report):
        """Report the outcome of an inbox transfer to the operator."""

        moved = int(getattr(report, "moved", 0) or 0)
        copied = int(getattr(report, "copied", 0) or 0)
        skipped = int(getattr(report, "skipped", 0) or 0)
        failed = int(getattr(report, "failed", 0) or 0)
        ledger = int(getattr(report, "ledger_count", 0) or 0)
        target_name = str(getattr(report, "target_name", "") or "")
        lines = []
        if target_name:
            lines.append(
                self.host.tr("Target dataset: %s") % target_name
            )
        lines.extend(
            [
                self.host.tr("Moved: %d") % moved,
                self.host.tr("Copied: %d") % copied,
                self.host.tr("Skipped conflicts: %d") % skipped,
                self.host.tr("Failed: %d") % failed,
                self.host.tr("Ledger entries: %d") % ledger,
            ]
        )
        errors = []
        for result in getattr(report, "results", None) or ():
            if str(getattr(result, "status", "")) != "error":
                continue
            source = (
                getattr(result, "source_rel_path", "")
                or getattr(result, "target_rel_path", "")
                or getattr(result, "source", "")
            )
            message = str(getattr(result, "error", "") or "")
            errors.append(
                "%s: %s" % (source, message) if message else str(source)
            )
        if errors:
            lines.append("")
            lines.append(self.host.tr("Errors:"))
            lines.extend(errors[:8])
            if len(errors) > 8:
                lines.append(
                    self.host.tr("… and %d more") % (len(errors) - 8)
                )
        text = "\n".join(lines)
        title = self.host.tr("Transfer to Project Dataset")
        if failed:
            QtWidgets.QMessageBox.warning(self.host, title, text)
        else:
            QtWidgets.QMessageBox.information(self.host, title, text)
        summary = self.host.tr(
            "Transfer finished: moved %(moved)d, copied %(copied)d, "
            "skipped %(skipped)d, failed %(failed)d, ledger %(ledger)d."
        ) % {
            "moved": moved,
            "copied": copied,
            "skipped": skipped,
            "failed": failed,
            "ledger": ledger,
        }
        self.host.status(summary)
        return report

    def _refresh_inbox_after_transfer(self):
        """Refresh the inbox list, keeping the current image or its neighbour."""

        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            return
        old_list = list(self.image_list)
        current = self.host.filename
        search_widget = getattr(self.host, "file_search", None)
        search_text = (
            search_widget.text() if search_widget is not None else ""
        )
        self._load_database_folder(
            Path(root),
            repository,
            load=False,
            pattern=search_text or None,
            select_first=False,
        )
        if self.host.file_list_widget.count() == 0:
            self.host.reset_state()
            self.host.set_clean()
            self.host.toggle_actions(False)
            self.host.update_browse_actions()
            self.host.status(self.host.tr("The inbox is empty."))
            return
        desired = None
        if current is not None and self._row_for_path(current) is not None:
            desired = str(current)
        else:
            try:
                index = old_list.index(current) if current else -1
            except ValueError:
                index = -1
            if index >= 0:
                candidates = list(range(index + 1, len(old_list))) + list(
                    range(index - 1, -1, -1)
                )
                for candidate in candidates:
                    path = old_list[candidate]
                    if self._row_for_path(path) is not None:
                        desired = path
                        break
        if desired is None:
            desired = self.host._file_path_at(0)
        row = self._row_for_path(desired)
        if row is not None:
            self._select_and_load_row(row)

    def transfer_inbox_images(self, paths):
        """Move/copy selected inbox images into a project dataset (T31)."""

        if self._read_only_blocked():
            return
        root = getattr(self.host, "dataset_root", None)
        repository = getattr(self.host, "dataset_repository", None)
        if repository is None or not root:
            self.host.status(
                self.host.tr("Open the inbox before transferring images.")
            )
            return
        from ...services.dataset.inbox import (
            is_inbox_path,
            list_project_datasets,
        )

        if not is_inbox_path(root):
            self.host.status(
                self.host.tr(
                    "Transferring images is available in the inbox only."
                )
            )
            return
        if not self.host.may_continue():
            return
        rows = self._inbox_rows_for_paths(paths, repository, root)
        if not rows:
            self.host.status(
                self.host.tr("Select inbox images to transfer.")
            )
            return
        try:
            entries = list_project_datasets(
                self._registry(), limit=None
            )
        except Exception:  # noqa: BLE001 - reported as "no target"
            logger.exception("failed to list project datasets")
            entries = []
        projects = []
        seen = set()
        for entry in entries or ():
            db_path = str(entry.get("db_path") or "")
            root_path = str(entry.get("root_path") or "")
            key = self._path_key(db_path or root_path)
            if not key or key in seen:
                continue
            seen.add(key)
            projects.append(
                {
                    "uuid": str(entry.get("uuid") or ""),
                    "db_path": db_path,
                    "root_path": root_path,
                    "display_name": str(
                        entry.get("display_name") or ""
                    ),
                    "last_opened_at": str(
                        entry.get("last_opened_at") or ""
                    ),
                }
            )
        if not projects:
            QtWidgets.QMessageBox.information(
                self.host,
                self.host.tr("Transfer to Project Dataset"),
                self.host.tr(
                    "No project dataset is available yet. Create or open a "
                    "project dataset, then try the transfer again."
                ),
            )
            return

        from .widgets.inbox_transfer_dialog import InboxTransferDialog

        dialog = InboxTransferDialog(
            self.host,
            targets=projects,
            selected_count=len(rows),
            selected_names=[
                str(row.get("rel_path") or "") for row in rows
            ],
        )
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            self.host.status(self.host.tr("Transfer cancelled."))
            return
        target = dialog.selected_target()
        mode = dialog.selected_mode()
        if not target:
            return
        target_db_path = str(target.get("db_path") or "")
        if not target_db_path:
            root_path = str(target.get("root_path") or "")
            target_db_path = str(
                Path(root_path) / "xanylabeling.db"
            ) if root_path else ""
        source_db_path = str(Path(root) / "xanylabeling.db")
        image_ids = [int(row["id"]) for row in rows]

        from ...services.dataset.inbox_transfer import (
            execute_inbox_transfer,
            plan_inbox_transfer,
        )

        def build_plan(policy):
            return plan_inbox_transfer(
                source_db_path=source_db_path,
                target_db_path=target_db_path,
                image_ids=image_ids,
                mode=mode,
                conflict_policy=policy,
            )

        try:
            plan = build_plan("skip")
        except Exception as exc:  # noqa: BLE001 - surfaced to the operator
            logger.exception("failed to plan the inbox transfer")
            self.host.error_message(
                self.host.tr("Transfer to Project Dataset"),
                self.host.tr(
                    "Could not plan the transfer: %s"
                )
                % exc,
            )
            return
        if plan.conflicts:
            choice = self._ask_transfer_conflict_resolution(
                plan.conflicts
            )
            if choice == "keep_source":
                try:
                    plan = build_plan("keep_source")
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "failed to plan the inbox transfer with keep_source"
                    )
                    self.host.error_message(
                        self.host.tr("Transfer to Project Dataset"),
                        self.host.tr(
                            "Could not plan the transfer: %s"
                        )
                        % exc,
                    )
                    return
            elif choice != "skip":
                self.host.status(self.host.tr("Transfer cancelled."))
                return

        operator_id, operator_name = self._operator_identity()
        platform_db_path = self._platform_db_path()
        self.host.status(
            self.host.tr("Transferring images to the project dataset…")
        )
        QtWidgets.QApplication.setOverrideCursor(
            Qt.CursorShape.WaitCursor
        )
        try:
            report = execute_inbox_transfer(
                plan,
                operator_id=operator_id,
                operator_name=operator_name,
                platform_db_path=platform_db_path,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the operator
            logger.exception("inbox transfer failed")
            self.host.error_message(
                self.host.tr("Transfer to Project Dataset"),
                self.host.tr("The transfer failed: %s") % exc,
            )
            self._refresh_inbox_after_transfer()
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._refresh_inbox_after_transfer()
        self._show_transfer_summary(report)
        return report

    def import_project_dialog(self):
        """Import X-AnyLabeling JSON files into a dataset DB, then open it."""

        if self._read_only_blocked():
            return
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
        if self._read_only_blocked():
            return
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

        if self._read_only_blocked():
            return 0, []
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
        guard = MaintenanceGuard(
            read_only=bool(getattr(self.host, "dataset_read_only", False))
        )
        try:
            batch = maintenance.move_images_to_trash_fs(
                repository, root_path, paths, guard=guard
            )
        except MaintenanceError:
            return 0, []
        moved = batch.moved_count
        errors = []
        for item in batch.failed:
            name = Path(item.source_path or str(item.key)).name
            if item.code == "outside_dataset":
                errors.append(f"{name}: outside the dataset")
            elif item.code == "not_in_dataset":
                errors.append(f"{name}: not in the dataset")
            elif item.code == "file_missing":
                errors.append(f"{name}: file is missing")
            elif item.code == "already_in_trash":
                errors.append(f"{name}: already in the recycle bin")
            else:
                errors.append(f"{name}: {item.detail}")

        if moved:
            self.host.dataset_image_id = None
            # The cursor must stay where the operator left it: rows removed
            # above it shift it up, and when the open image itself goes to the
            # bin the file that took its place (or the previous one) is opened
            # instead of jumping back to the first row (fork.93).
            moved_keys = {
                osp.normcase(osp.abspath(p)) for p in batch.moved_paths
            }
            old_row = self.host.file_list_widget.currentRow()
            removed_before = 0
            for row in range(max(old_row, 0)):
                candidate = self.host._file_path_at(row)
                if candidate and osp.normcase(
                    osp.abspath(str(candidate))
                ) in moved_keys:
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
        if self._read_only_blocked():
            return False
        repository = getattr(self.host, "dataset_repository", None)
        image_id = getattr(self.host, "dataset_image_id", None)
        if repository is None or image_id is None:
            self.host.status(self.host.tr("No dataset image is open."))
            return False
        image = repository.get_image(image_id)
        if image is None:
            return False
        # Remember the cursor before the list is rebuilt: the trashed image is
        # the current one, so the list must open its neighbour (the file that
        # slid into this slot, else the previous one) instead of row 0
        # (fork.93).
        old_row = self.host.file_list_widget.currentRow()
        root = Path(self.host.dataset_root)
        guard = MaintenanceGuard(
            read_only=bool(getattr(self.host, "dataset_read_only", False))
        )
        try:
            item = maintenance.move_one_image_to_trash_fs(
                repository, root, int(image_id), guard=guard
            )
        except MaintenanceError as exc:
            self.host.error_message(
                self.host.tr("Error deleting image"),
                self.host.tr("<b>%s</b>") % str(exc),
            )
            return False
        if not item.ok:
            if item.code == "file_missing":
                message = self.host.tr("<b>%s</b> does not exist.") % (
                    item.source_path
                )
            elif item.code == "already_in_trash":
                message = self.host.tr("<b>%s</b> already exists.") % (
                    item.target_path
                )
            elif item.code == "not_found":
                return False
            else:
                message = self.host.tr("<b>%s</b>") % item.detail
            self.host.error_message(
                self.host.tr("Error deleting image"), message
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

    def _ensure_project_file(self, directory, repository):
        """Create/repair the folder's ``.xalp`` manifest (T5/fork.129).

        A project file is a convenience/identity artefact: failures (for
        example a read-only dataset folder) are logged and never block
        opening the dataset.
        """

        try:
            dataset = (
                repository.dataset()
                if hasattr(repository, "dataset")
                else {}
            )
            database = getattr(repository, "db", None)
            project_path, manifest = ensure_project_file(
                directory,
                db_path=getattr(database, "path", None),
                name=(dataset or {}).get("name")
                if isinstance(dataset, dict)
                else None,
                uuid_value=(dataset or {}).get("uuid")
                if isinstance(dataset, dict)
                else None,
                app_version=__version__,
            )
            logger.debug(
                "Project file ready: %s (uuid=%s)",
                project_path,
                manifest.get("project_uuid"),
            )
        except Exception as error:  # noqa: BLE001 - never block dataset open
            logger.warning(
                "Could not create/repair project file in %s: %s",
                directory,
                error,
            )

    def _load_database_folder(
        self, directory, repository, load=True, pattern=None, select_first=True
    ):
        # A read-only viewer must not create the project sidecar; the writer
        # already did so when it opened/created the dataset.
        if not getattr(self.host, "dataset_read_only", False):
            self._ensure_project_file(directory, repository)
        self.host.last_open_dir = str(directory)
        self.host.filename = None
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
                            "description": annotation.description,
                            "tags": annotation.tags,
                            "author": annotation.editor or "",
                        }
                        if matches_query_label_data(query, file_path, data):
                            filtered.append(row)
                    rows = filtered
        for row in rows:
            file_path = str(root / row["rel_path"])
            meta = FileMeta(
                True,
                int(row["object_count"]),
                row["split"],
                self._import_timestamp(row["imported_at"]),
                tuple(row["tags"]),
                str(row.get("editor") or ""),
                normalize_state(row.get("state")),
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
        self.host.toggle_actions(select_first)
        sync_categories = getattr(
            self.host, "refresh_label_dialog_categories", None
        )
        if sync_categories is not None:
            # The object-edit dialog must list the dataset categories, not the
            # config file's leftover labels (fork.67).
            sync_categories()
        self.host.status(self.host.tr("Dataset database: %s") % str(root))
        tg_controller = getattr(self.host, "tag_groups_controller", None)
        if tg_controller is not None and hasattr(tg_controller, "refresh"):
            tg_controller.refresh()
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

    def load_file(self, filename=None):
        """Load a registered image of the current dataset, or the last one.

        The dataset database is the only annotation store (T29 Batch 2): there
        is no JSON fallback, so a missing dataset or an unregistered image
        fails explicitly instead of reading or creating a label file.
        """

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

        repository = getattr(self.host, "dataset_repository", None)
        if repository is None:
            self.host.status(
                self.host.tr("Open a dataset before opening images.")
            )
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

        if not self._prepare_database_file(filename, repository):
            return False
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
        """Load image data already prepared from the dataset database."""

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
        tg_controller = getattr(self.host, "tag_groups_controller", None)
        if tg_controller is not None and hasattr(tg_controller, "refresh"):
            tg_controller.refresh()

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
        self.host.update_thumbnail_display()

        # Reveal the adjustment panel now that an image is loaded.
        self.host.canvas_adjustment.show()
        self.host._position_canvas_adjustment()
        if hasattr(self.host, "sync_review_controls"):
            self.host.sync_review_controls()

        if self.host.compare_view_manager.is_active():
            self.host.compare_view_manager.load_compare_for_file(self.host.filename)

        return True

    def load_recent(self, filename):
        if not self.host.may_continue():
            return False
        if self._is_image_path(filename):
            return self._open_image_with_destination(filename)
        return self._show_input_only_hint(filename)

    def load_recent_dir(self, dirpath):
        self.host.import_image_folder(dirpath)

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
        filters = (
            self.host.tr("Image files (%s)") % " ".join(formats)
            + ";;"
            + self.host.tr("Project files (*.xalp)")
        )
        filename = choose_open_file(
            self.host,
            self.host.tr("%s - Choose Image File") % __appname__,
            path,
            filters,
        )
        if filename:
            # Images go through the T31 destination flow; anything else is
            # rejected there with the input-only hint (no JSON fallback).
            return self.host.open_external_file(filename)

    def save_file(self, _value=False):
        """Save the open annotation to the dataset database (DB-only)."""

        if self._read_only_blocked():
            return False
        if getattr(self.host, "dataset_repository", None) is None:
            self.host.status(
                self.host.tr("Open a dataset before saving annotations.")
            )
            return False
        if getattr(self.host, "dataset_image_id", None) is None:
            self.host.status(self.host.tr("No dataset image is open."))
            return False
        image = getattr(self.host, "image", None)
        if image is not None and image.isNull():
            self.host.status(self.host.tr("No dataset image is open."))
            return False
        return self._save_file(getattr(self.host, "filename", None))

    def _save_file(self, filename):
        """Save the current dataset annotation; ``filename`` is ignored.

        Kept for callers that still pass a label path (for example the tag
        library click): the dataset row is the only save target.
        """

        if self._read_only_blocked():
            return False
        if getattr(self.host, "dataset_repository", None) is None:
            self.host.status(
                self.host.tr("Open a dataset before saving annotations.")
            )
            return False
        if getattr(self.host, "dataset_image_id", None) is None:
            self.host.status(self.host.tr("No dataset image is open."))
            return False
        target = getattr(self.host, "filename", None) or getattr(
            self.host, "image_path", None
        )
        if not target:
            self.host.status(self.host.tr("No dataset image is open."))
            return False
        if self.host.save_labels(target):
            self.host.add_recent_file(target)
            self.host.set_clean()
            if hasattr(self.host, "sync_review_controls"):
                self.host.sync_review_controls()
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
        if hasattr(self.host, "sync_review_controls"):
            self.host.sync_review_controls()
        self.host.status(self.host.tr("Dataset closed"))

    def close_file(self, _value=False):
        if not self.host.may_continue():
            return
        self.host.reset_state()
        self.host.set_clean()
        self.host.toggle_actions(False)
        self.host.canvas.setEnabled(False)
        if hasattr(self.host, "sync_review_controls"):
            self.host.sync_review_controls()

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
        return self._trash_current_dataset_image()

    def delete_image_file(self):
        return self._trash_current_dataset_image()

    def _trash_current_dataset_image(self):
        """Confirm and recycle-bin the open image (DB-only delete entry)."""

        if self._read_only_blocked():
            return False
        repository = getattr(self.host, "dataset_repository", None)
        if repository is None or getattr(
            self.host, "dataset_image_id", None
        ) is None:
            self.host.status(self.host.tr("No dataset image is open."))
            return False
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
            return self._trash_current_image()
        return False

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
        if self._read_only_blocked():
            return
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
            # ``may_continue`` was already answered before the file picker;
            # do not ask twice when the operator chose "Discard".
            self.host.import_external_files(files, check_continue=False)

    def import_images_dialog(self):
        """Import selected image files into the currently open dataset."""

        if self._read_only_blocked():
            return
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

        if self._read_only_blocked():
            return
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

        if self._read_only_blocked():
            return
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
        self,
        source_paths,
        offer_batch_tags=False,
        open_after=False,
        confirm=True,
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
                    plan,
                    options,
                    offer_batch_tags,
                    open_after=open_after,
                    confirm=confirm,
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
        self, plan, options, offer_batch_tags, open_after=False, confirm=True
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

        if confirm and not self._confirm_image_import(plan):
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
                report, offer_batch_tags, open_after=open_after
            ),
            on_cancelled=lambda report: self._finish_image_import(
                report, offer_batch_tags, open_after=open_after
            ),
            on_failed=self._on_image_import_execute_failed,
        )

    def _finish_image_import(
        self, report, offer_batch_tags=False, open_after=False
    ):
        for error in report.errors:
            logger.warning("Image import failed: %s", error)
        if report.backup_path:
            logger.info("Image import backup: %s", report.backup_path)

        if report.imported_images:
            self._refresh_after_image_import()
        if open_after and report.imported_rel_paths:
            self._open_imported_image(report.imported_rel_paths[0])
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

    def _open_imported_image(self, rel_path):
        """Open the first image imported into the current dataset (T31)."""

        repository = getattr(self.host, "dataset_repository", None)
        dataset_root = getattr(self.host, "dataset_root", None)
        if repository is None or not dataset_root or not rel_path:
            return False
        absolute = str(Path(dataset_root) / str(rel_path))
        row = self._row_for_path(absolute)
        if row is None:
            # A search filter may hide the newly imported image; show the
            # whole dataset instead of leaving the operator on a stale view.
            search_widget = getattr(self.host, "file_search", None)
            if search_widget is not None and search_widget.text():
                with QtCore.QSignalBlocker(search_widget):
                    search_widget.clear()
            self._load_database_folder(
                Path(dataset_root),
                repository,
                load=False,
                select_first=False,
            )
            row = self._row_for_path(absolute)
        if row is None:
            return False
        return self._select_and_load_row(row)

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

        if self._read_only_blocked():
            return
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

        if self._read_only_blocked():
            return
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
        """Drag & drop entry: route to the unified external-file import."""

        return self.import_external_files(image_files)

    def import_image_folder(
        self, dirpath, pattern=None, load=True, select_first=True
    ):
        """Open/create the dataset for ``dirpath`` and show its image rows.

        Every folder is a dataset (T29 Batch 2): a folder without
        ``xanylabeling.db`` is imported read-only from legacy X-AnyLabeling
        JSON or created as an empty dataset, never opened in a JSON mode.
        """

        if not dirpath:
            return
        if is_project_file(dirpath):
            dirpath = str(resolve_project_directory(dirpath))
        if not self.host.may_continue():
            return

        if self.host.compare_view_manager.is_active():
            self.host.close_compare_view(confirm=False)

        self._created_empty_dataset = False
        if self._ensure_dataset_for_folder(dirpath) is False:
            # A folder must become a dataset; there is no JSON fallback.
            return

        repository = self._open_dataset_for_folder(dirpath)
        if repository is False:
            return
        if repository is None:
            self.host.error_message(
                self.host.tr("Error opening dataset"),
                self.host.tr(
                    "Could not open the dataset database in <b>%s</b>."
                )
                % dirpath,
            )
            return
        self._load_database_folder(
            dirpath,
            repository,
            load=load,
            pattern=pattern,
            select_first=select_first,
        )
        if getattr(self.host, "dataset_read_only", False):
            self.host.status(
                self.host.tr(
                    "Read-only mode: another window is editing this dataset."
                )
            )
        elif getattr(self, "_created_empty_dataset", False):
            self.host.status(
                self.host.tr("Empty dataset created: %s") % dirpath
            )
        return
