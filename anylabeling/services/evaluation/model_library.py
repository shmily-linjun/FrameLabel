"""Per-dataset evaluation model list persistence in ``xanylabeling.db`` (v6).

Stores the Evaluation tab's model list in the ``evaluation_model`` table inside
the dataset's own ``xanylabeling.db`` (schema v6), alongside ``evaluation_run``.

Why inside ``xanylabeling.db`` (user decision after comparing with fork.140's
``.xalp`` storage):
* backup/restore via ``DatasetDatabase.backup_to`` automatically includes the
  model list (``.xalp`` was outside SQLite backups);
* model entries and their ``evaluation_run`` rows live in one database and can
  be written in one SQLite transaction;
* the T12 2A read-only window's ``PRAGMA data_version`` polling notices commits
  made by the writer window (JSON ``.xalp`` writes never changed ``data_version``);
* read-only SQLite connections refuse writes at the connection layer.

Each row also stores a ``config_json`` snapshot of the model YAML config (with a
lossless encoding for int-key dicts such as ``classes={0: "cat"}`` used by
classify / RF-DETR configs).  This makes restoration independent of the external
YAML file still existing in ``generated_models`` or global ``custom_models``
eviction: only the ``.onnx`` file itself is needed at inference time.

Legacy ``.xalp`` ``evaluation_models`` entries written by fork.140 are migrated
once into this table on a writable open (idempotent upsert by ``model_key``),
and the legacy key is then removed from ``.xalp`` so it never re-imports later.

Pure Qt-free module: no PyQt/PySide and no ``anylabeling.views`` imports.
"""

from __future__ import annotations

import json
import os.path as osp
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping

from anylabeling.services.dataset.errors import DatasetError
from anylabeling.services.dataset.project_file import (
    ProjectFileError,
    find_project_file,
    read_project_file,
    write_project_file,
)

TABLE_NAME = "evaluation_model"
#: Legacy fork.140 key in ``.xalp``; read only by one-time migration.
EVAL_MODELS_KEY = "evaluation_models"
_DEFAULT_PRECISION = "fp32"
_INT_KEY_MARKER = "__int_key_dict_items__"


def _abs_config_path(path: Any) -> str:
    return osp.normpath(osp.abspath(str(path).strip()))


def _norm_key(path: Any) -> str:
    return osp.normcase(_abs_config_path(path))


def _clean_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _encode_jsonable(value: Any) -> Any:
    """Make ``value`` JSON-encodable while preserving int-keyed dicts."""

    if isinstance(value, Mapping):
        if value and all(isinstance(k, int) for k in value.keys()):
            return {
                _INT_KEY_MARKER: [
                    [int(k), _encode_jsonable(v)] for k, v in value.items()
                ]
            }
        return {
            str(k): _encode_jsonable(v) for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_encode_jsonable(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    # Non-JSON objects (unlikely in model configs) become strings safely.
    return str(value)


def _decode_jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        if len(value) == 1 and _INT_KEY_MARKER in value:
            items = value.get(_INT_KEY_MARKER)
            if isinstance(items, list):
                return {
                    int(pair[0]): _decode_jsonable(pair[1])
                    for pair in items
                    if isinstance(pair, list) and len(pair) == 2
                }
        return {k: _decode_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode_jsonable(item) for item in value]
    return value


def _loads_config_json(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    decoded = _decode_jsonable(data)
    return decoded if isinstance(decoded, dict) else {}


def _default_model_key(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("model config requires a non-empty name/model_key")
    return name if name.startswith("_custom_") else f"_custom_{name}"


def _row_to_entry(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "model_key": str(row["model_key"]),
        "display_name": str(row.get("display_name") or ""),
        "model_type": str(row.get("model_type") or ""),
        "model_path": str(row.get("model_path") or ""),
        "config_file": str(row.get("config_file") or ""),
        "precision": str(row.get("precision") or _DEFAULT_PRECISION),
        "config": _loads_config_json(row.get("config_json")),
    }


def table_exists(database) -> bool:
    if database is None:
        return False
    row = database.query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
        (TABLE_NAME,),
    )
    return row is not None


def list_dataset_model_entries(database) -> list[dict[str, Any]]:
    """Return persisted model entries for this dataset (empty if table absent).

    Returns ``[]`` for a read-only viewer on an un-migrated v5 database that
    has not been opened read-write yet (never raises on missing table).
    """

    if not table_exists(database):
        return []
    rows = database.query(
        "SELECT * FROM evaluation_model "
        "ORDER BY sort_index ASC, id ASC"
    )
    return [_row_to_entry(dict(row)) for row in rows]


def save_dataset_model(
    database,
    config: Mapping[str, Any],
    *,
    model_key: str | None = None,
    precision: str = _DEFAULT_PRECISION,
) -> dict[str, Any]:
    """Upsert one model entry (and its config snapshot) into ``evaluation_model``.

    Default ``model_key`` is the given ``config['name']`` verbatim (panel resolves it
    from ModelManager's loaded name for real imports).
    Raises ``DatasetError`` on read-only connections or unmigrated schema.
    """

    if database is None:
        raise ValueError("database connection is required")
    if database.read_only:
        raise DatasetError("dataset database is read-only")
    if not table_exists(database):
        raise DatasetError("evaluation_model table missing (schema v6 required)")

    prec = _clean_text(precision) or _DEFAULT_PRECISION
    if model_key:
        key = str(model_key).strip()
        if not key:
            raise ValueError("model_key must not be empty")
    else:
        key = _clean_text(config.get("name"))
        if not key:
            raise ValueError("model config requires a non-empty name or model_key")

    snapshot = _decode_jsonable(_encode_jsonable(dict(config)))
    snapshot["name"] = key
    cfg_file = _clean_text(snapshot.get("config_file"))
    abs_cfg_file = _abs_config_path(cfg_file) if cfg_file else ""
    snapshot["config_file"] = abs_cfg_file
    payload = json.dumps(
        _encode_jsonable(snapshot), ensure_ascii=False, separators=(",", ":")
    )

    display_name = _clean_text(config.get("display_name"))
    model_type = _clean_text(config.get("type"))
    model_path = _clean_text(config.get("model_path"))

    with database.transaction():
        ds_row = database.query_one("SELECT id FROM dataset ORDER BY id LIMIT 1")
        if ds_row is None:
            raise DatasetError("dataset row is missing")
        dataset_id = int(ds_row["id"])
        existing = database.query_one(
            "SELECT id FROM evaluation_model "
            "WHERE dataset_id = ? AND model_key = ?",
            (dataset_id, key),
        )
        if existing is not None:
            database.execute(
                "UPDATE evaluation_model SET display_name = ?, model_type = ?, "
                "model_path = ?, config_file = ?, precision = ?, config_json = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
                (
                    display_name,
                    model_type,
                    model_path,
                    abs_cfg_file,
                    prec,
                    payload,
                    int(existing["id"]),
                ),
            )
        else:
            sort_row = database.query_one(
                "SELECT COALESCE(MAX(sort_index) + 1, 0) AS next_idx "
                "FROM evaluation_model WHERE dataset_id = ?",
                (dataset_id,),
            )
            next_sort = int(sort_row["next_idx"]) if sort_row else 0
            database.execute(
                "INSERT INTO evaluation_model (dataset_id, model_key, "
                "display_name, model_type, model_path, config_file, precision, "
                "config_json, sort_index) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    dataset_id,
                    key,
                    display_name,
                    model_type,
                    model_path,
                    abs_cfg_file,
                    prec,
                    payload,
                    next_sort,
                ),
            )

    return {
        "model_key": key,
        "display_name": display_name,
        "model_type": model_type,
        "model_path": model_path,
        "config_file": abs_cfg_file,
        "precision": prec,
        "config": snapshot,
    }


def _read_yaml_config(config_file: str) -> dict[str, Any] | None:
    """Read YAML with ModelManager's loader (preserves string class names)."""

    try:
        from anylabeling.services.auto_labeling.model import load_model_config

        with open(config_file, "r", encoding="utf-8") as stream:
            data = load_model_config(stream)
    except Exception:  # noqa: BLE001 - unreadable YAML simply cannot resolve
        return None
    return data if isinstance(data, dict) else None


def resolve_model_configs(
    entries: Iterable[Mapping[str, Any]],
    available_configs: Iterable[Mapping[str, Any]],
    supported_types: Collection[str],
    session_models: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Resolve DB model entries into runnable model config dicts.

    Resolution per entry:
    1. For default precision (``fp32``), prefer current ``ModelManager`` custom
       config matched by normalized ``config_file`` (shares live settings).
    2. Otherwise use the DB ``config_json`` snapshot (survives external YAML
       deletion and global ``custom_models`` eviction; only ``.onnx`` is needed
       at inference time).
    3. Legacy safety fallback: read external YAML file if present on disk.

    ``session_models`` (read-only viewer imports not written to DB) are merged
    on top.  Every returned config has ``config["name"] == model_key``.
    """

    available_by_key: dict[str, Mapping[str, Any]] = {}
    for config in available_configs or ():
        if not isinstance(config, Mapping) or not config.get("is_custom_model"):
            continue
        cfg_file = config.get("config_file")
        if cfg_file:
            available_by_key.setdefault(_norm_key(cfg_file), config)

    result: dict[str, dict[str, Any]] = {}
    for entry in entries or ():
        if not isinstance(entry, Mapping):
            continue
        model_key = _clean_text(entry.get("model_key"))
        if not model_key:
            continue
        prec = _clean_text(entry.get("precision")) or _DEFAULT_PRECISION
        snapshot = entry.get("config")
        cfg_file = _clean_text(entry.get("config_file"))

        candidate: dict[str, Any] | None = None
        if prec == _DEFAULT_PRECISION and cfg_file:
            matched = available_by_key.get(_norm_key(cfg_file))
            if matched is not None and matched.get("type") in supported_types:
                candidate = dict(matched)

        if candidate is None and isinstance(snapshot, dict) and snapshot:
            if (
                snapshot.get("type") in supported_types
                and snapshot.get("model_path")
            ):
                candidate = dict(snapshot)

        if candidate is None and cfg_file and osp.isfile(cfg_file):
            loaded = _read_yaml_config(cfg_file)
            if (
                loaded
                and loaded.get("type") in supported_types
                and loaded.get("model_path")
            ):
                candidate = dict(loaded)
                if not candidate.get("config_file"):
                    candidate["config_file"] = _abs_config_path(cfg_file)

        if candidate is None:
            continue
        candidate["name"] = model_key
        if cfg_file and not candidate.get("config_file"):
            candidate["config_file"] = cfg_file
        candidate["is_custom_model"] = True
        candidate["precision"] = prec
        result[model_key] = candidate

    for session_key, session_cfg in (session_models or {}).items():
        key = _clean_text(session_key)
        if key and isinstance(session_cfg, Mapping) and session_cfg.get("type") in supported_types:
            merged = dict(session_cfg)
            merged["name"] = key
            merged["is_custom_model"] = True
            result[key] = merged
    return result


def migrate_legacy_xalp_to_db(database, dataset_root: Any) -> int:
    """One-time import of fork.140 ``.xalp`` model entries into ``evaluation_model``.

    Only runs on a writable DB with schema v6 table present.  Items are upserted
    in one transaction, then the legacy ``evaluation_models`` key is removed
    from ``.xalp`` so entries deleted later in DB never resurrect from JSON.
    Idempotent even if the JSON cleanup fails (UNIQUE dataset_id+model_key).
    Returns number of legacy entries migrated (0 when nothing to migrate).
    """

    if (
        database is None
        or database.read_only
        or not table_exists(database)
        or dataset_root is None
        or not str(dataset_root).strip()
    ):
        return 0
    root_path = Path(str(dataset_root))
    try:
        if not root_path.is_dir():
            return 0
    except OSError:
        return 0
    project_path = find_project_file(root_path)
    if project_path is None:
        return 0
    try:
        manifest = read_project_file(project_path)
    except ProjectFileError:
        return 0
    legacy = manifest.get(EVAL_MODELS_KEY)
    if not isinstance(legacy, list) or not legacy:
        return 0

    to_save: list[tuple[dict[str, Any], str | None]] = []
    seen_keys: set[str] = set()
    for item in legacy:
        if not isinstance(item, Mapping):
            continue
        cfg_file = _clean_text(item.get("config_file"))
        if not cfg_file:
            continue
        abs_cfg = _abs_config_path(cfg_file)
        loaded = _read_yaml_config(abs_cfg) if osp.isfile(abs_cfg) else None
        if loaded is None or not loaded.get("model_path"):
            # Without a YAML config snapshot or model_path we cannot rebuild a
            # runnable config faithfully (fork.140 would also skip display).
            continue
        legacy_name = _clean_text(item.get("name"))
        if legacy_name:
            model_key = legacy_name
        else:
            model_key = _default_model_key(_clean_text(loaded.get("name")))
        if model_key in seen_keys:
            continue
        seen_keys.add(model_key)
        cfg = dict(loaded)
        cfg["config_file"] = abs_cfg
        cfg["is_custom_model"] = True
        if not _clean_text(cfg.get("display_name")):
            cfg["display_name"] = _clean_text(item.get("display_name"))
        to_save.append((cfg, model_key))

    migrated = 0
    if to_save:
        # One outer transaction (save_dataset_model nests inside it).
        with database.transaction():
            for cfg, mkey in to_save:
                save_dataset_model(database, cfg, model_key=mkey)
                migrated += 1

    # Remove legacy key so future DB edits are never overwritten by stale JSON.
    manifest.pop(EVAL_MODELS_KEY, None)
    manifest["updated_at"] = (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    try:
        write_project_file(project_path, manifest)
    except Exception:  # noqa: BLE001 - upsert is idempotent regardless
        pass
    return migrated
