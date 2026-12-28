"""Training run / image lineage service (T33, fork.121).

The training windows record *which dataset snapshot and images a run actually
consumed* and *which model it produced*, so an operator can later ask:

* did this image take part in a training run, and which one?
* which runs used this dataset / this model?

Design decisions frozen for T33:

* **Machine-scoped storage.**  The run and per-image rows live in the
  machine-level ``platform.db`` (``training_run`` / ``training_run_image``,
  app schema version 4), next to the T31 inbox ledger and the dataset registry.
  A run may be trained from a data.yaml, a classification folder or a
  materialized dataset-database view; the record stays valid when the dataset
  database is edited, moved or deleted.  The dataset database schema (v5) is
  not changed.
* **Capture the real training input.**  :func:`capture_training_snapshot` reads
  ``args["data"]`` (Ultralytics) or ``args["dataset_dir"]`` (RF-DETR) and
  enumerates it with the same ``readers.yolo`` reader the training page uses,
  so the recorded membership is exactly what training receives.  The training
  data contract and the materializer are untouched.
* **Snapshot = identity, not a copy.**  Per image we store the split, the
  content SHA-256 of the actual training file and the SHA-256 of its YOLO
  label file (empty for classification or a missing label).  Images/labels are
  never copied and full annotation bytes are not frozen: an in-place label
  edit is detected as a different ``label_sha256`` / ``snapshot_hash``, while
  the old bytes are not recoverable from this record.  ``snapshot_hash`` is
  the SHA-256 of the sorted ``(content_sha256, split, label_sha256)`` tuples;
  it is independent of paths and time.
* **Database provenance.**  In database mode we best-effort map each training
  image back to the dataset database row (``source_image_id`` /
  ``source_rel_path`` / ``source_dataset_uuid`` / ``source_path``) by matching
  the image content SHA-256 against ``image_summaries()`` (rows with an empty
  SHA have their source file hashed).  Duplicate content is disambiguated by
  basename; anything still ambiguous is left empty instead of guessing.  The
  mapping never fails the capture.
* **Training must never break on lineage.**  A missing/unreadable dataset, a
  missing image or an unwritable platform database raises :class:`LineageError`
  and the caller (``TrainingWindow``) logs and continues.  No partial rows are
  written: ``start_training_run`` writes the run and its images in a single
  transaction and a failed capture does not even create ``platform.db``.
* **Read-only queries are safe.**  ``get_run`` / ``list_runs`` /
  ``images_for_run`` / ``runs_for_image`` / ``runs_for_model`` /
  ``runs_for_dataset`` open the platform database with ``mode=ro`` and never
  create, upgrade or touch it: a missing, old or corrupt file simply yields
  ``[]`` / ``None``.  Only write APIs may upgrade an existing platform database
  (``start_training_run``; ``finish_training_run``/``record_exported_model``
  only touch an already-v4 database and return ``False`` otherwise).
* **Append-only audit.**  There is no delete/cleanup API; run rows and image
  rows stay until the operator removes ``platform.db``.  Closing the training
  window while training continues leaves the run ``running`` - a later
  ``finish_training_run`` (or a manual query) is the source of truth.

This module is Qt-free and imports no view: the training shell calls it from
its hooks and the lineage dialog reads it for display.
"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import logging
import os
import os.path as osp
import sqlite3
import uuid
from pathlib import Path

from ..app_state import APP_SCHEMA_VERSION, ensure_app_schema
from ..formats.yolo import label_path_for
from .dataset.readers.database import locate_dataset_database
from .dataset.readers.yolo import dataset_entries, inspect_dataset

logger = logging.getLogger(__name__)

__all__ = [
    "DATASET_MODES",
    "FINISH_STATUSES",
    "LineageError",
    "RUN_STATUSES",
    "STATUS_COMPLETED",
    "STATUS_FAILED",
    "STATUS_RUNNING",
    "STATUS_STOPPED",
    "capture_training_snapshot",
    "default_platform_db_path",
    "file_sha256",
    "finish_training_run",
    "get_run",
    "images_for_run",
    "list_runs",
    "record_exported_model",
    "runs_for_dataset",
    "runs_for_image",
    "runs_for_model",
    "start_training_run",
]

#: Run lifecycle status values (the DB CHECK constraint lists the same set).
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_STOPPED = "stopped"
RUN_STATUSES = (
    STATUS_RUNNING,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_STOPPED,
)
#: Statuses accepted by :func:`finish_training_run`.
FINISH_STATUSES = (STATUS_COMPLETED, STATUS_FAILED, STATUS_STOPPED)

#: Dataset mode recorded on the run (``yaml``/``imagefolder`` derived from the
#: inspected input; ``database`` when the caller declares a dataset database).
DATASET_MODES = ("database", "yaml", "imagefolder")

_SPLIT_RANK = {"train": 0, "val": 1, "test": 2, "none": 3}

#: Argument names that must never be persisted in ``args_json``.
_SENSITIVE_ARG_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "access_key",
    "private_key",
    "credential",
    "authorization",
)

_RUN_INSERT_COLUMNS = (
    "run_uuid",
    "framework",
    "model_name",
    "model_path",
    "exported_model_path",
    "model_config_path",
    "operator_name",
    "dataset_mode",
    "dataset_uuid",
    "dataset_path",
    "dataset_root",
    "data_yaml",
    "snapshot_hash",
    "source_fingerprint",
    "image_count",
    "train_count",
    "val_count",
    "test_count",
    "none_count",
    "class_count",
    "classes_json",
    "args_json",
    "status",
    "error",
    "project_path",
    "best_weights",
    "started_at",
    "finished_at",
    "app_version",
    "details_json",
)

_IMAGE_INSERT_COLUMNS = (
    "run_uuid",
    "ordinal",
    "image_path",
    "source_path",
    "image_path_key",
    "source_path_key",
    "rel_path",
    "split",
    "content_sha256",
    "label_sha256",
    "source_image_id",
    "source_rel_path",
    "source_dataset_uuid",
)

#: ``datetime`` formatting shared with the dataset repository / inbox ledger.
_UTC_ISO_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"


class LineageError(Exception):
    """Raised when a training snapshot cannot be captured or recorded."""


# ---------------------------------------------------------------------------
# platform database helpers
# ---------------------------------------------------------------------------
def default_platform_db_path() -> str:
    """Return the machine-scoped ``platform.db`` path.

    The import is lazy so tests can monkeypatch
    ``anylabeling.services.identity.session.default_database_path`` (the same
    hook the T31 ledger and ``FileSession`` use).
    """

    from ..identity.session import default_database_path

    return str(default_database_path())


def _abs_path(path) -> str:
    if path is None:
        return ""
    text = str(path).strip()
    if not text:
        return ""
    return osp.abspath(osp.expandvars(osp.expanduser(text)))


def _path_key(path) -> str:
    """Case/separator-insensitive comparison key for a filesystem path."""

    text = _abs_path(path)
    if not text:
        return ""
    return osp.normcase(text).replace("\\", "/")


def _resolve_platform_path(platform_db_path=None) -> str:
    if platform_db_path is not None:
        return _abs_path(platform_db_path)
    try:
        return _abs_path(default_platform_db_path())
    except Exception as error:  # noqa: BLE001 - queries must stay safe
        logger.warning(
            "Training lineage could not resolve the platform database path: %s",
            error,
        )
        return ""


def _read_connection(platform_db_path=None):
    """Open the platform DB read-only (``mode=ro``); ``None`` when unusable.

    A missing file is never created, an old schema is never upgraded and a
    corrupt/unreadable file is reported as ``None`` so queries can return an
    empty result instead of crashing the UI.
    """

    target = _resolve_platform_path(platform_db_path)
    if not target or not osp.isfile(target):
        return None
    connection = None
    try:
        uri = Path(target).resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=2.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        return connection
    except Exception as error:  # noqa: BLE001 - read path must not crash
        logger.warning(
            "Training lineage could not read the platform database %s: %s",
            target,
            error,
        )
        if connection is not None:
            with contextlib.suppress(Exception):
                connection.close()
        return None


def _open_existing_for_write(platform_db_path=None):
    """Open an existing v4 platform DB for the finish/export updates.

    Only a database that was already created/upgraded for training lineage is
    written.  A missing file, an old schema or a corrupt file returns ``None``
    (and stays untouched) so a stale update can never create or upgrade the
    platform database behind the operator's back.
    """

    target = _resolve_platform_path(platform_db_path)
    if not target or not osp.isfile(target):
        return None
    connection = None
    try:
        connection = sqlite3.connect(
            target, timeout=5.0, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        with contextlib.suppress(sqlite3.Error):
            connection.execute("PRAGMA busy_timeout = 5000")
        row = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        has_table = (
            connection.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'training_run'"
            ).fetchone()
            is not None
        )
        if row is None or str(row[0]) != APP_SCHEMA_VERSION or not has_table:
            with contextlib.suppress(Exception):
                connection.close()
            return None
        return connection
    except Exception as error:  # noqa: BLE001 - report through the bool API
        logger.warning(
            "Training lineage could not open the platform database %s: %s",
            target,
            error,
        )
        if connection is not None:
            with contextlib.suppress(Exception):
                connection.close()
        return None


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _utc_now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc).strftime(_UTC_ISO_FORMAT)[
            :-3
        ]
        + "Z"
    )


def _format_timestamp(value) -> str:
    if value is None:
        return _utc_now_iso()
    if isinstance(value, datetime.datetime):
        stamp = value
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=datetime.timezone.utc)
        stamp = stamp.astimezone(datetime.timezone.utc)
        return stamp.strftime(_UTC_ISO_FORMAT)[:-3] + "Z"
    return str(value)


def _json_dumps(value) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, default=str
    )


def _json_loads(value, default):
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _looks_like_path(value) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    return bool(
        osp.isabs(text)
        or "/" in text
        or "\\" in text
        or osp.exists(text)
    )


def _model_key(value) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if _looks_like_path(text):
        return _path_key(text)
    return text.lower()


def _is_sensitive_key(key) -> bool:
    lowered = str(key).lower()
    return any(
        fragment in lowered for fragment in _SENSITIVE_ARG_FRAGMENTS
    )


def _jsonable(value, depth: int = 0):
    """Convert an argument value into a JSON-safe structure."""

    if depth > 8:
        return str(value)
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        return value
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if isinstance(value, dict):
        return {
            str(key): _jsonable(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(item, depth + 1) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    if hasattr(value, "item") and callable(getattr(value, "item", None)):
        try:
            scalar = value.item()
        except Exception:  # noqa: BLE001 - best effort
            scalar = value
        if scalar is not value:
            return _jsonable(scalar, depth + 1)
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _sanitize_args(args) -> dict:
    if not isinstance(args, dict):
        return {}
    return {
        str(key): _jsonable(value)
        for key, value in args.items()
        if not _is_sensitive_key(key)
    }


def _relative_posix(path, root) -> str:
    image = _abs_path(path)
    base = _abs_path(root)
    if base:
        try:
            relative = osp.relpath(image, base)
        except ValueError:
            relative = ""
        if relative and relative != ".":
            return relative.replace("\\", "/")
    return image.replace("\\", "/")


def _data_argument(args) -> tuple:
    """Return ``(key, value)`` of the actual training dataset argument."""

    for key in ("data", "dataset_dir"):
        value = args.get(key)
        if isinstance(value, os.PathLike):
            value = os.fspath(value)
        if isinstance(value, str) and value.strip():
            return key, value.strip()
    return "", ""


def _model_fields(args) -> tuple:
    raw = args.get("model")
    if isinstance(raw, os.PathLike):
        raw = os.fspath(raw)
    if not isinstance(raw, str) or not raw.strip():
        return "", ""
    value = raw.strip()
    name = osp.basename(value.replace("\\", "/").rstrip("/")) or value
    path = _abs_path(value) if _looks_like_path(value) else value
    return name, path


def _project_path(args) -> str:
    project = args.get("project")
    name = args.get("name")
    project_text = project.strip() if isinstance(project, str) else ""
    name_text = name.strip() if isinstance(name, str) else ""
    if project_text:
        base = _abs_path(project_text)
        return osp.join(base, name_text) if name_text else base
    if name_text:
        return name_text
    # RF-DETR has no project/name pair; its output folder is the run output.
    output_dir = args.get("output_dir")
    if isinstance(output_dir, str) and output_dir.strip():
        return _abs_path(output_dir.strip())
    return ""


def _source_fingerprint(source, snapshot, data_arg) -> str:
    explicit = source.get("source_fingerprint")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    candidates = []
    if snapshot.data_yaml:
        candidates.append(osp.join(osp.dirname(snapshot.data_yaml), "source.json"))
    if snapshot.root:
        candidates.append(osp.join(snapshot.root, "source.json"))
    if data_arg:
        if osp.isdir(data_arg):
            candidates.append(osp.join(data_arg, "source.json"))
        elif osp.isfile(data_arg):
            candidates.append(
                osp.join(osp.dirname(data_arg), "source.json")
            )
    seen = set()
    for path in candidates:
        key = _path_key(path)
        if not key or key in seen:
            continue
        seen.add(key)
        if not osp.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict):
            fingerprint = str(payload.get("fingerprint") or "").strip()
            if fingerprint:
                return fingerprint
    return ""


def _resolve_dataset_metadata(data_arg, snapshot, source) -> dict:
    """Decide mode/paths/uuid for the run from ``source`` and the input."""

    source = source if isinstance(source, dict) else {}
    src_mode = str(source.get("mode") or "").strip().lower()
    inspected_mode = (
        snapshot.mode if snapshot.mode in ("yaml", "imagefolder") else ""
    )
    inferred_mode = src_mode if src_mode in DATASET_MODES else (
        inspected_mode or "yaml"
    )
    raw_database = (
        source.get("database_path") or source.get("dataset_path") or ""
    )
    database_path = _abs_path(raw_database) if raw_database else ""
    if database_path and osp.isdir(database_path):
        # Callers may pass the dataset folder instead of the .db file.
        located = locate_dataset_database(database_path)
        if located:
            database_path = _abs_path(located)
    dataset_uuid = str(source.get("dataset_uuid") or "").strip()
    raw_root = source.get("dataset_root") or ""
    dataset_root = _abs_path(raw_root) if raw_root else ""
    data_yaml = _abs_path(snapshot.data_yaml) if snapshot.data_yaml else ""

    if inferred_mode == "database" and (database_path or dataset_uuid):
        return {
            "dataset_mode": "database",
            "dataset_uuid": dataset_uuid,
            "dataset_path": database_path,
            "dataset_root": dataset_root,
            "data_yaml": data_yaml,
            "source_fingerprint": _source_fingerprint(
                source, snapshot, data_arg
            ),
            "database_path": database_path,
        }

    raw_source_yaml = source.get("source_data_yaml") or ""
    if raw_source_yaml:
        dataset_path = _abs_path(raw_source_yaml)
    elif data_yaml:
        dataset_path = data_yaml
    else:
        dataset_path = data_arg
    return {
        "dataset_mode": inspected_mode or (
            inferred_mode if inferred_mode in ("yaml", "imagefolder") else "yaml"
        ),
        "dataset_uuid": "",
        "dataset_path": dataset_path,
        "dataset_root": dataset_root or _abs_path(snapshot.root),
        "data_yaml": data_yaml,
        "source_fingerprint": str(source.get("source_fingerprint") or ""),
        "database_path": "",
    }


def _map_database_images(database_path, rows) -> dict:
    """Map training images back to the source dataset database (best effort).

    Returns ``{"uuid", "root", "path", "mapping"}`` where ``mapping`` is
    ``ordinal -> {source_path, rel_path, source_image_id, source_rel_path,
    source_dataset_uuid}``.  Any failure leaves the mapping empty; it never
    raises and never writes the dataset database (opened immutable/read-only).
    """

    info = {"uuid": "", "root": "", "path": "", "mapping": {}}
    if not database_path or not osp.isfile(database_path):
        return info
    database = None
    try:
        from ..dataset.connection import DatasetDatabase
        from ..dataset.repository import DatasetRepository
        from .dataset.readers.database import (
            dataset_root as repository_dataset_root,
        )

        database = DatasetDatabase.open_for_reading(
            database_path, immutable=True, fallback_writable=False
        )
        repository = DatasetRepository(database)
        dataset_row = repository.dataset()
        info["uuid"] = str(dataset_row.get("uuid") or "")
        info["root"] = _abs_path(repository_dataset_root(repository))
        info["path"] = _abs_path(str(repository.db.path))
        summaries = repository.image_summaries()
    except Exception as error:  # noqa: BLE001 - mapping is best effort
        logger.warning(
            "Training lineage could not map the source dataset database %s: %s",
            database_path,
            error,
        )
        return info
    finally:
        if database is not None:
            with contextlib.suppress(Exception):
                database.close()

    try:
        root = info["root"]
        by_sha: dict = {}
        for row in summaries:
            sha = str(row.get("content_sha256") or "").strip().lower()
            if not sha:
                rel = str(row.get("rel_path") or "").replace("\\", "/")
                if not rel or not root:
                    continue
                source_file = _abs_path(osp.join(root, rel))
                if not osp.isfile(source_file):
                    continue
                try:
                    sha = file_sha256(source_file).lower()
                except OSError:
                    continue
                if not sha:
                    continue
            by_sha.setdefault(sha, []).append(row)

        mapping = {}
        for row in rows:
            candidates = by_sha.get(
                str(row.get("content_sha256") or "").lower(), []
            )
            chosen = None
            if len(candidates) == 1:
                chosen = candidates[0]
            elif len(candidates) > 1:
                basename = osp.basename(str(row.get("image_path") or "")).lower()
                matches = [
                    candidate
                    for candidate in candidates
                    if _summary_basename(candidate) == basename
                ]
                if len(matches) == 1:
                    chosen = matches[0]
            if chosen is None:
                continue
            rel = str(chosen.get("rel_path") or "").replace("\\", "/")
            source_abs = _abs_path(osp.join(root, rel)) if (root and rel) else ""
            image_id = chosen.get("id")
            mapping[row["ordinal"]] = {
                "source_path": source_abs,
                "rel_path": rel,
                "source_image_id": int(image_id) if image_id is not None else None,
                "source_rel_path": rel,
                "source_dataset_uuid": info["uuid"],
            }
        info["mapping"] = mapping
    except Exception as error:  # noqa: BLE001 - mapping is best effort
        logger.warning(
            "Training lineage could not map images to the dataset database: %s",
            error,
        )
    return info


def _summary_basename(row) -> str:
    file_name = str(row.get("file_name") or "").strip()
    if file_name:
        return file_name.lower()
    rel = str(row.get("rel_path") or "").replace("\\", "/")
    return osp.basename(rel).lower()


# ---------------------------------------------------------------------------
# capture
# ---------------------------------------------------------------------------
def file_sha256(path) -> str:
    """Return the SHA-256 hex digest of ``path`` (``""`` for an empty path)."""

    text = str(path or "").strip()
    if not text:
        return ""
    digest = hashlib.sha256()
    with open(text, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def capture_training_snapshot(args, *, framework="", source=None) -> dict:
    """Capture the actual training input of one run (no writes).

    ``args`` is the training argument dict: the data path is ``args["data"]``
    (Ultralytics: data.yaml or folder) or ``args["dataset_dir"]`` (RF-DETR:
    folder).  ``source`` is the optional TrainingWindow provenance dict
    (``mode``/``database_path``/``dataset_uuid``/``dataset_root``/
    ``source_data_yaml``).

    Raises :class:`LineageError` when the dataset is missing/unreadable, has
    no image, or an image disappears/ cannot be read while hashing.  A missing
    label file is not an error (training may run with an empty label); its
    ``label_sha256`` is recorded as ``""``.
    """

    args = dict(args) if isinstance(args, dict) else {}
    source = dict(source) if isinstance(source, dict) else {}
    data_key, data_text = _data_argument(args)
    if not data_text:
        raise LineageError(
            "training arguments carry no dataset path "
            "(expected args['data'] or args['dataset_dir'])"
        )
    data_arg = _abs_path(data_text)
    try:
        snapshot = inspect_dataset(data_arg, force=True)
    except Exception as error:  # noqa: BLE001 - wrapped for the caller
        raise LineageError(
            f"cannot inspect the training dataset {data_arg}: {error}"
        ) from error
    if snapshot is None or not snapshot.ok:
        message = (
            getattr(snapshot, "error", "")
            or f"the training dataset is not readable: {data_arg}"
        )
        raise LineageError(message)
    try:
        entries = dataset_entries(snapshot)
    except Exception as error:  # noqa: BLE001 - wrapped for the caller
        raise LineageError(
            f"cannot enumerate the training dataset {data_arg}: {error}"
        ) from error
    if not entries:
        raise LineageError(
            f"the training dataset contains no image: {data_arg}"
        )

    root = _abs_path(snapshot.root)
    ordered = sorted(
        entries,
        key=lambda entry: (
            _SPLIT_RANK.get(str(getattr(entry, "split", "") or "none"), 3),
            _relative_posix(entry.image_path, root).lower(),
            _path_key(entry.image_path),
        ),
    )

    rows = []
    for ordinal, entry in enumerate(ordered):
        image_path = _abs_path(entry.image_path)
        if not osp.isfile(image_path):
            raise LineageError(f"training image is missing: {image_path}")
        try:
            content_sha = file_sha256(image_path).lower()
        except OSError as error:
            raise LineageError(
                f"cannot read the training image {image_path}: {error}"
            ) from error
        split = str(getattr(entry, "split", "") or "none")
        label_sha = ""
        if snapshot.mode != "imagefolder":
            label_path = label_path_for(image_path)
            if osp.isfile(label_path):
                try:
                    label_sha = file_sha256(label_path).lower()
                except OSError as error:
                    raise LineageError(
                        f"cannot read the training label {label_path}: {error}"
                    ) from error
        rel_path = _relative_posix(image_path, root)
        rows.append(
            {
                "ordinal": ordinal,
                "image_path": image_path,
                "source_path": image_path,
                "image_path_key": _path_key(image_path),
                "source_path_key": _path_key(image_path),
                "rel_path": rel_path,
                "split": split,
                "content_sha256": content_sha,
                "label_sha256": label_sha,
                "source_image_id": None,
                "source_rel_path": "",
                "source_dataset_uuid": "",
            }
        )

    metadata = _resolve_dataset_metadata(data_arg, snapshot, source)
    dataset_uuid = metadata["dataset_uuid"]
    dataset_root = metadata["dataset_root"]
    dataset_path = metadata["dataset_path"]
    data_yaml = metadata["data_yaml"]
    source_fingerprint = metadata["source_fingerprint"]
    if metadata["dataset_mode"] == "database":
        info = _map_database_images(metadata["database_path"], rows)
        mapped = info.get("mapping") or {}
        dataset_uuid = info["uuid"] or dataset_uuid
        dataset_root = dataset_root or info["root"]
        dataset_path = dataset_path or info["path"]
        for row in rows:
            target = mapped.get(row["ordinal"])
            if not target:
                continue
            source_path = target["source_path"] or row["image_path"]
            row["source_path"] = source_path
            row["source_path_key"] = _path_key(source_path)
            row["rel_path"] = target["rel_path"] or row["rel_path"]
            row["source_image_id"] = target["source_image_id"]
            row["source_rel_path"] = target["source_rel_path"]
            row["source_dataset_uuid"] = (
                target["source_dataset_uuid"] or dataset_uuid
            )

    counts = {"train": 0, "val": 0, "test": 0}
    for row in rows:
        if row["split"] in counts:
            counts[row["split"]] += 1
    image_count = len(rows)
    none_count = image_count - counts["train"] - counts["val"] - counts["test"]

    fingerprint_tuples = sorted(
        (row["content_sha256"], row["split"], row["label_sha256"])
        for row in rows
    )
    material = "\n".join(
        "{}|{}|{}".format(*item) for item in fingerprint_tuples
    )
    snapshot_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()

    classes = [str(name) for name in snapshot.names]
    model_name, model_path = _model_fields(args)
    return {
        "framework": str(framework or ""),
        "model_name": model_name,
        "model_path": model_path,
        "project_path": _project_path(args),
        "args": args,
        "args_json": _json_dumps(_sanitize_args(args)),
        "data_arg_key": data_key,
        "data_path": data_arg,
        "dataset_mode": metadata["dataset_mode"],
        "dataset_uuid": str(dataset_uuid or ""),
        "dataset_path": str(dataset_path or ""),
        "dataset_root": str(dataset_root or ""),
        "data_yaml": str(data_yaml or ""),
        "snapshot_hash": snapshot_hash,
        "source_fingerprint": str(source_fingerprint or ""),
        "image_count": image_count,
        "train_count": counts["train"],
        "val_count": counts["val"],
        "test_count": counts["test"],
        "none_count": none_count,
        "class_count": len(classes),
        "classes": classes,
        "classes_json": json.dumps(classes, ensure_ascii=False),
        "images": rows,
    }


# ---------------------------------------------------------------------------
# writes
# ---------------------------------------------------------------------------
def _insert_training_run(connection, run: dict, images: list) -> None:
    """Insert one run row and its image rows (caller owns the transaction)."""

    connection.execute(
        "INSERT INTO training_run ({}) VALUES ({})".format(
            ", ".join(_RUN_INSERT_COLUMNS),
            ", ".join("?" for _ in _RUN_INSERT_COLUMNS),
        ),
        tuple(run.get(column) for column in _RUN_INSERT_COLUMNS),
    )
    connection.executemany(
        "INSERT INTO training_run_image ({}) VALUES ({})".format(
            ", ".join(_IMAGE_INSERT_COLUMNS),
            ", ".join("?" for _ in _IMAGE_INSERT_COLUMNS),
        ),
        [
            tuple(image.get(column) for column in _IMAGE_INSERT_COLUMNS)
            for image in images
        ],
    )


def _run_row_dict(row) -> dict:
    item = dict(row)
    item["classes"] = _json_loads(item.get("classes_json"), [])
    item["args"] = _json_loads(item.get("args_json"), {})
    item["details"] = _json_loads(item.get("details_json"), {})
    return item


def start_training_run(
    args,
    *,
    framework="",
    source=None,
    operator_name="",
    platform_db_path=None,
    app_version="",
) -> dict:
    """Capture the training input and record a ``running`` run (one commit).

    Raises :class:`LineageError` when the snapshot cannot be captured or the
    platform database cannot be written; in both cases no run/image row is
    left behind and a failed capture does not create ``platform.db``.
    """

    snapshot = capture_training_snapshot(
        args, framework=framework, source=source
    )
    target = _resolve_platform_path(platform_db_path)
    if not target:
        raise LineageError("the platform database path is empty")
    run_uuid = uuid.uuid4().hex
    started_at = _utc_now_iso()
    run = {
        "run_uuid": run_uuid,
        "framework": str(framework or snapshot["framework"] or ""),
        "model_name": snapshot["model_name"],
        "model_path": snapshot["model_path"],
        "exported_model_path": "",
        "model_config_path": "",
        "operator_name": str(operator_name or ""),
        "dataset_mode": snapshot["dataset_mode"],
        "dataset_uuid": snapshot["dataset_uuid"],
        "dataset_path": snapshot["dataset_path"],
        "dataset_root": snapshot["dataset_root"],
        "data_yaml": snapshot["data_yaml"],
        "snapshot_hash": snapshot["snapshot_hash"],
        "source_fingerprint": snapshot["source_fingerprint"],
        "image_count": snapshot["image_count"],
        "train_count": snapshot["train_count"],
        "val_count": snapshot["val_count"],
        "test_count": snapshot["test_count"],
        "none_count": snapshot["none_count"],
        "class_count": snapshot["class_count"],
        "classes_json": snapshot["classes_json"],
        "args_json": snapshot["args_json"],
        "status": STATUS_RUNNING,
        "error": "",
        "project_path": snapshot["project_path"],
        "best_weights": "",
        "started_at": started_at,
        "finished_at": "",
        "app_version": str(app_version or ""),
        "details_json": "{}",
    }
    images = []
    for image in snapshot["images"]:
        item = {
            column: image.get(column) for column in _IMAGE_INSERT_COLUMNS
        }
        item["run_uuid"] = run_uuid
        images.append(item)

    connection = None
    try:
        directory = osp.dirname(target)
        if directory:
            os.makedirs(directory, exist_ok=True)
        connection = sqlite3.connect(
            target, timeout=5.0, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        with contextlib.suppress(sqlite3.Error):
            connection.execute("PRAGMA busy_timeout = 5000")
        ensure_app_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            _insert_training_run(connection, run, images)
            connection.execute("COMMIT")
        except Exception:
            with contextlib.suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
            raise
    except LineageError:
        raise
    except Exception as error:  # noqa: BLE001 - wrapped for TrainingWindow
        raise LineageError(
            f"cannot record the training run in {target}: {error}"
        ) from error
    finally:
        if connection is not None:
            with contextlib.suppress(Exception):
                connection.close()

    stored = get_run(run_uuid, platform_db_path=target)
    if stored is None:
        stored = _run_row_dict(run)
        stored["id"] = 0
    return stored


def finish_training_run(
    run_uuid,
    status,
    *,
    best_weights="",
    error="",
    platform_db_path=None,
    finished_at=None,
) -> bool:
    """Update a run's terminal state; ``False`` when it cannot be updated.

    Only ``status``, ``finished_at``, ``best_weights`` and ``error`` change;
    the captured membership / snapshot / model fields stay untouched.  The
    platform database is never created or upgraded by this call.
    """

    if status not in FINISH_STATUSES:
        raise ValueError(f"unsupported training run status: {status!r}")
    run_uuid = str(run_uuid or "").strip()
    if not run_uuid:
        return False
    connection = _open_existing_for_write(platform_db_path)
    if connection is None:
        return False
    try:
        stamp = _format_timestamp(finished_at)
        connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = connection.execute(
                "UPDATE training_run SET status = ?, finished_at = ?, "
                "best_weights = ?, error = ? WHERE run_uuid = ?",
                (
                    status,
                    stamp,
                    str(best_weights or ""),
                    str(error or ""),
                    run_uuid,
                ),
            )
            updated = cursor.rowcount > 0
            connection.execute("COMMIT")
        except Exception:
            with contextlib.suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
            raise
        return bool(updated)
    except Exception as error:  # noqa: BLE001 - best-effort update
        logger.warning(
            "Training lineage could not finish run %s: %s", run_uuid, error
        )
        return False
    finally:
        with contextlib.suppress(Exception):
            connection.close()


def record_exported_model(
    run_uuid, model_path, *, model_config_path="", platform_db_path=None
) -> bool:
    """Record/refresh the exported model and registration config of a run.

    Re-exporting updates the provided columns to the latest values; an empty
    ``model_path`` or ``model_config_path`` keeps the previously recorded value
    instead of clearing it.  The run's captured membership and snapshot fields
    are never touched.  Returns ``False`` when the run does not exist or the
    platform database is unavailable; it never creates or upgrades the
    platform database.
    """

    run_uuid = str(run_uuid or "").strip()
    model = str(model_path or "").strip()
    config = str(model_config_path or "").strip()
    if not run_uuid or (not model and not config):
        return False
    model = _abs_path(model) if model else ""
    config = _abs_path(config) if config else ""
    assignments = []
    parameters: list = []
    if model:
        assignments.append("exported_model_path = ?")
        parameters.append(model)
    if config:
        assignments.append("model_config_path = ?")
        parameters.append(config)
    if not assignments:
        return False
    connection = _open_existing_for_write(platform_db_path)
    if connection is None:
        return False
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = connection.execute(
                "UPDATE training_run SET {} WHERE run_uuid = ?".format(
                    ", ".join(assignments)
                ),
                (*parameters, run_uuid),
            )
            updated = cursor.rowcount > 0
            connection.execute("COMMIT")
        except Exception:
            with contextlib.suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
            raise
        return bool(updated)
    except Exception as error:  # noqa: BLE001 - best-effort update
        logger.warning(
            "Training lineage could not record the exported model for run "
            "%s: %s",
            run_uuid,
            error,
        )
        return False
    finally:
        with contextlib.suppress(Exception):
            connection.close()


# ---------------------------------------------------------------------------
# reads (never create / upgrade / modify the platform database)
# ---------------------------------------------------------------------------
def get_run(run_uuid, *, platform_db_path=None):
    """Return one run dict (with parsed classes/args/details) or ``None``."""

    run_uuid = str(run_uuid or "").strip()
    if not run_uuid:
        return None
    try:
        connection = _read_connection(platform_db_path)
        if connection is None:
            return None
        try:
            row = connection.execute(
                "SELECT * FROM training_run WHERE run_uuid = ?", (run_uuid,)
            ).fetchone()
        finally:
            with contextlib.suppress(Exception):
                connection.close()
        return _run_row_dict(row) if row is not None else None
    except Exception as error:  # noqa: BLE001 - query must not crash the UI
        logger.warning(
            "Training lineage could not read run %s: %s", run_uuid, error
        )
        return None


def _positive_limit(limit):
    if limit is None or limit == "":
        return None
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def list_runs(*, limit=50, status=None, platform_db_path=None) -> list:
    """Return runs newest first (``limit<=0``/``None`` means no limit).

    ``status`` filters on the run lifecycle; ``None``/``""``/``"all"`` mean
    no filter and an unknown value yields an empty list (never raises).
    """

    if status is not None:
        status = str(status).strip().lower()
        if status in ("", "all", "any"):
            status = None
        elif status not in RUN_STATUSES:
            return []
    count = _positive_limit(limit)
    try:
        connection = _read_connection(platform_db_path)
        if connection is None:
            return []
        try:
            sql = "SELECT * FROM training_run"
            parameters: list = []
            if status is not None:
                sql += " WHERE status = ?"
                parameters.append(status)
            sql += " ORDER BY started_at DESC, id DESC"
            if count is not None:
                sql += " LIMIT ?"
                parameters.append(count)
            rows = connection.execute(sql, tuple(parameters)).fetchall()
        finally:
            with contextlib.suppress(Exception):
                connection.close()
        return [_run_row_dict(row) for row in rows]
    except Exception as error:  # noqa: BLE001 - query must not crash the UI
        logger.warning("Training lineage could not list runs: %s", error)
        return []


def images_for_run(run_uuid, *, limit=None, platform_db_path=None) -> list:
    """Return a run's image rows in ordinal order (``limit<=0``/``None``=all)."""

    run_uuid = str(run_uuid or "").strip()
    if not run_uuid:
        return []
    count = _positive_limit(limit)
    try:
        connection = _read_connection(platform_db_path)
        if connection is None:
            return []
        try:
            sql = (
                "SELECT * FROM training_run_image WHERE run_uuid = ? "
                "ORDER BY ordinal ASC, id ASC"
            )
            parameters: list = [run_uuid]
            if count is not None:
                sql += " LIMIT ?"
                parameters.append(count)
            rows = connection.execute(sql, tuple(parameters)).fetchall()
        finally:
            with contextlib.suppress(Exception):
                connection.close()
        return [dict(row) for row in rows]
    except Exception as error:  # noqa: BLE001 - query must not crash the UI
        logger.warning(
            "Training lineage could not read images of run %s: %s",
            run_uuid,
            error,
        )
        return []


def runs_for_image(*, image_path=None, sha256=None, platform_db_path=None):
    """Return runs that consumed this image, merged per run.

    Matching is by the current content SHA-256 of ``image_path`` (when the
    file exists), the explicit ``sha256`` value and/or the recorded image /
    source paths (absolutised, case-insensitive).  Each returned run dict
    carries:

    * ``membership`` - the matched image rows (with per-row ``matched_by``
      and ``content_matches``),
    * ``matched_by`` - ``"sha"``, ``"path"`` or ``"sha+path"``,
    * ``content_matches`` - ``True`` only when the current content is readable
      and equals the recorded ``content_sha256`` of a matched row.  A path
      match whose file was edited or deleted is therefore ``False``.

    Never creates/upgrades ``platform.db``; missing/corrupt DB -> ``[]``.
    """

    image_text = str(image_path or "").strip()
    passed_sha = str(sha256 or "").strip().lower()
    current_sha = ""
    path_keys = set()
    if image_text:
        abs_image = _abs_path(image_text)
        path_keys.add(_path_key(abs_image))
        if osp.isfile(abs_image):
            try:
                current_sha = file_sha256(abs_image).lower()
            except OSError:
                current_sha = ""
    else:
        current_sha = passed_sha
    sha_candidates = {value for value in (current_sha, passed_sha) if value}
    if not sha_candidates and not path_keys:
        return []

    try:
        connection = _read_connection(platform_db_path)
        if connection is None:
            return []
        try:
            clauses = []
            parameters: list = []
            if sha_candidates:
                clauses.append(
                    "content_sha256 IN ({})".format(
                        ", ".join("?" for _ in sha_candidates)
                    )
                )
                parameters.extend(sorted(sha_candidates))
            for key in sorted(path_keys):
                clauses.append("image_path_key = ?")
                parameters.append(key)
                clauses.append("source_path_key = ?")
                parameters.append(key)
            matched_rows = connection.execute(
                "SELECT * FROM training_run_image WHERE "
                + " OR ".join(clauses),
                tuple(parameters),
            ).fetchall()
            run_uuids = sorted({row["run_uuid"] for row in matched_rows})
            runs: dict = {}
            if run_uuids:
                for index in range(0, len(run_uuids), 500):
                    chunk = run_uuids[index : index + 500]
                    for row in connection.execute(
                        "SELECT * FROM training_run WHERE run_uuid IN ({})"
                        " ORDER BY started_at DESC, id DESC".format(
                            ", ".join("?" for _ in chunk)
                        ),
                        tuple(chunk),
                    ).fetchall():
                        runs[row["run_uuid"]] = _run_row_dict(row)
        finally:
            with contextlib.suppress(Exception):
                connection.close()
    except Exception as error:  # noqa: BLE001 - query must not crash the UI
        logger.warning(
            "Training lineage could not query image lineage: %s", error
        )
        return []

    grouped: dict = {}
    for row in matched_rows:
        entry = dict(row)
        recorded_sha = str(entry.get("content_sha256") or "").lower()
        by_sha = bool(recorded_sha and recorded_sha in sha_candidates)
        by_path = bool(
            path_keys
            and (
                entry.get("image_path_key") in path_keys
                or entry.get("source_path_key") in path_keys
            )
        )
        if by_sha and by_path:
            matched_by = "sha+path"
        elif by_sha:
            matched_by = "sha"
        else:
            matched_by = "path"
        content_matches = bool(
            current_sha and recorded_sha and current_sha == recorded_sha
        )
        entry["matched_by"] = matched_by
        entry["content_matches"] = content_matches
        grouped.setdefault(entry["run_uuid"], []).append(entry)

    ordered_runs = sorted(
        runs.values(),
        key=lambda run: (str(run.get("started_at") or ""), int(run.get("id") or 0)),
        reverse=True,
    )
    result = []
    for run in ordered_runs:
        memberships = sorted(
            grouped.get(run["run_uuid"], []),
            key=lambda item: (int(item.get("ordinal") or 0), int(item.get("id") or 0)),
        )
        if not memberships:
            continue
        any_sha = any(
            item["matched_by"] in ("sha", "sha+path")
            for item in memberships
        )
        any_path = any(
            item["matched_by"] in ("path", "sha+path")
            for item in memberships
        )
        if any_sha and any_path:
            matched_by = "sha+path"
        elif any_sha:
            matched_by = "sha"
        else:
            matched_by = "path"
        run = dict(run)
        run["membership"] = memberships
        run["matched_by"] = matched_by
        run["content_matches"] = any(
            item["content_matches"] for item in memberships
        )
        result.append(run)
    return result


def _all_runs(platform_db_path=None) -> list:
    try:
        connection = _read_connection(platform_db_path)
        if connection is None:
            return []
        try:
            rows = connection.execute(
                "SELECT * FROM training_run ORDER BY started_at DESC, id DESC"
            ).fetchall()
        finally:
            with contextlib.suppress(Exception):
                connection.close()
        return [_run_row_dict(row) for row in rows]
    except Exception as error:  # noqa: BLE001 - query must not crash the UI
        logger.warning("Training lineage could not list runs: %s", error)
        return []


def runs_for_model(*, model_path=None, model_config_path=None, platform_db_path=None):
    """Return runs that used/exported the given model (and registration).

    ``model_path`` matches the run's initial ``model_path`` or its
    ``exported_model_path``; ``model_config_path`` matches the exported
    registration config.  When both are given both must match (AND).  Path
    comparisons are absolute/case-insensitive; a bare model name (for example
    ``yolo11n.pt``) is compared verbatim.  Read-only; never creates the DB.
    """

    model_keys = {_model_key(model_path)} - {""}
    config_keys = {_model_key(model_config_path)} - {""}
    if not model_keys and not config_keys:
        return []
    result = []
    for run in _all_runs(platform_db_path):
        if model_keys:
            run_keys = {
                _model_key(run.get("model_path")),
                _model_key(run.get("exported_model_path")),
            } - {""}
            if not (run_keys & model_keys):
                continue
        if config_keys:
            run_keys = {_model_key(run.get("model_config_path"))} - {""}
            if not (run_keys & config_keys):
                continue
        result.append(run)
    return result


def _dataset_query_keys(dataset_path) -> set:
    text = str(dataset_path or "").strip()
    if not text:
        return set()
    abs_path = _abs_path(text)
    keys = {_path_key(abs_path)}
    try:
        if osp.isdir(abs_path):
            keys.add(_path_key(osp.join(abs_path, "xanylabeling.db")))
            keys.add(_path_key(osp.join(abs_path, "images")))
            for name in ("data.yaml", "data.yml", "dataset.yaml", "dataset.yml"):
                keys.add(_path_key(osp.join(abs_path, name)))
        elif osp.isfile(abs_path):
            base = osp.basename(abs_path).lower()
            if base.endswith((".yaml", ".yml", ".db")):
                keys.add(_path_key(osp.dirname(abs_path)))
    except OSError:
        pass
    return keys - {""}


def runs_for_dataset(*, dataset_uuid=None, dataset_path=None, platform_db_path=None):
    """Return runs related to a dataset (uuid and/or path).

    ``dataset_uuid`` matches the run's ``dataset_uuid`` (database mode);
    ``dataset_path`` matches the run's ``dataset_path``, ``data_yaml`` or
    ``dataset_root`` after path normalisation, plus the common companions of
    the passed path (a folder maps to its ``xanylabeling.db``/``data.yaml``; a
    data.yaml or dataset ``.db`` maps to its folder).  When both are given the
    match is OR: runs recorded by uuid or by path are returned.  Read-only.
    """

    uuid_query = str(dataset_uuid or "").strip().lower()
    path_keys = _dataset_query_keys(dataset_path)
    if not uuid_query and not path_keys:
        return []
    result = []
    for run in _all_runs(platform_db_path):
        matched = bool(
            uuid_query
            and str(run.get("dataset_uuid") or "").strip().lower()
            == uuid_query
        )
        if not matched and path_keys:
            run_keys = set()
            for column in ("dataset_path", "data_yaml", "dataset_root"):
                value = str(run.get(column) or "").strip()
                if value:
                    run_keys.add(_path_key(value))
            matched = bool(run_keys & path_keys)
        if matched:
            result.append(run)
    return result
