"""Per-dataset evaluation model list persistence (fork.140).

The Evaluation tab's imported model list belongs to one dataset, not to the
application-wide ``custom_models`` list: switching datasets must show that
dataset's own models, and reopening the dataset after closing the application
must restore them without re-importing.

Storage choice
--------------
Entries are stored inside the dataset's existing ``.xalp`` project manifest
under the top-level extension key ``evaluation_models``.  ``project_file``
explicitly preserves unknown extra keys and writes atomically via temporary
file + ``os.replace``.  This avoids a SQLite schema v5 migration, travels with
the dataset folder (including when opened via the ``.xalp`` file), and does not
require write access to a SQLite database connection.  View layers decide UI
guards (read-only dataset windows keep changes in session memory only and do
not write the manifest).

What each entry stores and how configs are resolved
---------------------------------------------------
Each entry stores ``config_file`` (the absolute YAML config path), plus
``name`` / ``display_name`` for readability.  Resolution prefers the currently
loaded ``ModelManager`` custom configs matched by normalized ``config_file``;
if a model was evicted from global ``custom_models`` (which has a size cap), the
entry falls back to reading its YAML file from disk with the same
``load_model_config`` loader and ``_custom_`` name prefix rule used by
``ModelManager``, so restoration survives global cache eviction.
"""

from __future__ import annotations

import os
import os.path as osp
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping

from anylabeling.services.dataset.project_file import (
    ProjectFileError,
    ensure_project_file,
    find_project_file,
    read_project_file,
    write_project_file,
)

EVAL_MODELS_KEY = "evaluation_models"


def _abs_config_path(path: Any) -> str:
    return osp.normpath(osp.abspath(str(path).strip()))


def _norm_key(path: Any) -> str:
    return osp.normcase(_abs_config_path(path))


def _clean_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def sanitize_entries(raw: Any) -> list[dict[str, str]]:
    """Normalize persisted raw entries, dropping invalid items and duplicates."""

    if not isinstance(raw, list):
        return []
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        config_file = item.get("config_file")
        if not isinstance(config_file, str) or not config_file.strip():
            continue
        abs_cfg = _abs_config_path(config_file)
        key = _norm_key(abs_cfg)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            {
                "config_file": abs_cfg,
                "name": _clean_text(item.get("name")),
                "display_name": _clean_text(item.get("display_name")),
            }
        )
    return result


def entry_from_config(config: Mapping[str, Any]) -> dict[str, str]:
    """Build one persisted entry dict from a model config dict."""

    config_file = _clean_text(config.get("config_file"))
    if not config_file:
        raise ValueError("model config entry requires a non-empty config_file")
    return {
        "config_file": _abs_config_path(config_file),
        "name": _clean_text(config.get("name")),
        "display_name": _clean_text(config.get("display_name")),
    }


def upsert_entry_list(
    entries: Iterable[Mapping[str, Any]], config: Mapping[str, Any]
) -> list[dict[str, str]]:
    """Pure list upsert keyed by normalized ``config_file`` (no disk I/O)."""

    cleaned = sanitize_entries(list(entries))
    new_entry = entry_from_config(config)
    key = _norm_key(new_entry["config_file"])
    for idx, item in enumerate(cleaned):
        if _norm_key(item["config_file"]) == key:
            # Merge non-empty descriptive fields; config_file stays canonical.
            cleaned[idx] = {
                "config_file": item["config_file"],
                "name": new_entry["name"] or item["name"],
                "display_name": (
                    new_entry["display_name"] or item["display_name"]
                ),
            }
            return cleaned
    cleaned.append(new_entry)
    return cleaned


def load_dataset_model_entries(root: Any) -> list[dict[str, str]]:
    """Read the evaluation model entries for ``root`` (never raises on bad JSON)."""

    if root is None or not str(root).strip():
        return []
    root_path = Path(str(root))
    try:
        if not root_path.is_dir():
            return []
    except OSError:
        return []
    project_path = find_project_file(root_path)
    if project_path is None:
        return []
    try:
        manifest = read_project_file(project_path)
    except ProjectFileError:
        return []
    return sanitize_entries(manifest.get(EVAL_MODELS_KEY))


def upsert_dataset_model_entry(
    root: Any, config: Mapping[str, Any]
) -> list[dict[str, str]]:
    """Persist a model entry into ``root``'s ``.xalp`` and return full list.

    Preserves all other manifest keys and ``project_file`` owned fields.
    Raises ``ValueError`` for invalid config or ``ProjectFileError``/``OSError``
    on filesystem write failure; callers decide how to surface the error.
    """

    new_entries = upsert_entry_list([], config)
    if not new_entries:
        return []
    root_path = Path(str(root)).resolve()
    existing_manifest: dict[str, Any] = {}
    existing_path = find_project_file(root_path)
    if existing_path is not None:
        try:
            existing_manifest = read_project_file(existing_path)
        except ProjectFileError:
            existing_manifest = {}
    app_version = _clean_text(existing_manifest.get("app_version"))
    if not app_version:
        from anylabeling.app_info import __version__

        app_version = __version__

    project_path, manifest = ensure_project_file(
        root_path, app_version=app_version
    )
    current = sanitize_entries(manifest.get(EVAL_MODELS_KEY))
    updated = upsert_entry_list(current, config)
    manifest[EVAL_MODELS_KEY] = updated
    manifest["updated_at"] = (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    write_project_file(project_path, manifest)
    return updated


def _read_yaml_config(config_file: str) -> dict[str, Any] | None:
    """Read YAML with ModelManager's loader (preserves string class names)."""

    try:
        from anylabeling.services.auto_labeling.model import load_model_config

        with open(config_file, "r", encoding="utf-8") as stream:
            data = load_model_config(stream)
    except Exception:  # noqa: BLE001 - unreadable YAML simply cannot display
        return None
    return data if isinstance(data, dict) else None


def resolve_model_configs(
    entries: Iterable[Mapping[str, Any]],
    available_configs: Iterable[Mapping[str, Any]],
    supported_types: Collection[str],
) -> dict[str, dict[str, Any]]:
    """Resolve persisted entries into runnable model config dicts.

    Order of resolution per entry:
    1. Match by normalized ``config_file`` in ``available_configs`` where
       ``is_custom_model`` is True and ``type`` is in ``supported_types``.
    2. Otherwise, if the ``config_file`` YAML still exists on disk, load it and
       normalize like ``ModelManager.load_model_configs`` (``_custom_`` name
       prefix, ``config_file``, ``is_custom_model=True``).

    Missing files / unsupported task types are skipped (never raise).
    """

    available_by_key: dict[str, Mapping[str, Any]] = {}
    for config in available_configs or ():
        if not isinstance(config, Mapping):
            continue
        if not config.get("is_custom_model"):
            continue
        cfg_file = config.get("config_file")
        if not cfg_file:
            continue
        available_by_key.setdefault(_norm_key(cfg_file), config)

    result: dict[str, dict[str, Any]] = {}
    for entry in sanitize_entries(list(entries)):
        entry_key = _norm_key(entry["config_file"])
        matched = available_by_key.get(entry_key)
        if matched is not None and matched.get("type") in supported_types:
            name = matched.get("name")
            if name:
                result[str(name)] = dict(matched)
            continue

        if not osp.isfile(entry["config_file"]):
            continue
        loaded = _read_yaml_config(entry["config_file"])
        if not loaded:
            continue
        if loaded.get("type") not in supported_types:
            continue
        name = loaded.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        if not loaded.get("model_path"):
            continue
        name = name.strip()
        if not name.startswith("_custom_"):
            name = f"_custom_{name}"
        resolved = dict(loaded)
        resolved["name"] = name
        resolved["config_file"] = _abs_config_path(entry["config_file"])
        resolved["is_custom_model"] = True
        result[name] = resolved
    return result
