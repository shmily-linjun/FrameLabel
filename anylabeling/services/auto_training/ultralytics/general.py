"""Dataset path normalization for the Ultralytics training window.

``resolve_prepared_dataset()`` maps a ``data.yaml`` whose ``path``/split values
are WSL absolute paths or relative paths onto real Windows paths and writes the
normalized copy under the trainer root.  The training window's data page takes
it as its ``path_resolver`` (P2), so the Ultralytics-specific data directory
stays out of the reusable page.

The former work-space snapshot chain (``create_yolo_dataset()`` /
``is_prepared_dataset()`` / ``format_classes_display()``) was removed on
2026-12-02: since fork.63 training reads a disk dataset only, and T4's
training-pack export writes target-framework datasets from the database, so the
"image list + JSON -> YOLO directory" staging had no caller left.  See
``CHANGELOG-fork.md`` fork.79 §11.
"""

import hashlib
import os
import re

from ...formats.yaml_io import load_yaml_config, save_yaml_config
from .config import get_dataset_path


def _get_wsl_unc_root(data_file: str) -> str | None:
    normalized_path = data_file.replace("\\", "/")
    match = re.match(
        r"^//(wsl(?:\.localhost|\$))/([^/]+)(?:/|$)",
        normalized_path,
        re.IGNORECASE,
    )
    if not match:
        return None
    return f"//{match.group(1)}/{match.group(2)}"


def _map_wsl_absolute_path(path: str, wsl_root: str | None) -> str | None:
    if not wsl_root or not path.startswith("/") or path.startswith("//"):
        return None
    return f"{wsl_root}{path}"


def resolve_prepared_dataset(data_file: str) -> tuple[str | None, str]:
    data = load_yaml_config(data_file)
    if not isinstance(data, dict):
        return None, f"Failed to parse dataset YAML: {data_file}"

    dataset_root = data.get("path")
    if not isinstance(dataset_root, str) or not dataset_root.strip():
        return None, f"Dataset YAML must define 'path': {data_file}"
    dataset_root = os.path.expanduser(os.path.expandvars(dataset_root))
    wsl_root = _get_wsl_unc_root(data_file)
    normalized_data = dict(data)
    normalized = False
    if not os.path.isabs(dataset_root):
        dataset_root = os.path.join(
            os.path.dirname(os.path.abspath(data_file)), dataset_root
        )
    if not os.path.isdir(dataset_root):
        mapped_root = _map_wsl_absolute_path(dataset_root, wsl_root)
        if not mapped_root or not os.path.isdir(mapped_root):
            checked_path = (
                f"; also checked: {mapped_root}" if mapped_root else ""
            )
            return (
                None,
                f"Dataset path does not exist: {dataset_root}{checked_path}",
            )
        dataset_root = mapped_root
        normalized_data["path"] = mapped_root
        normalized = True

    for split in ("train", "val"):
        split_path = data.get(split)
        if not isinstance(split_path, str) or not split_path.strip():
            return None, f"Dataset YAML must define '{split}': {data_file}"
        split_path = os.path.expanduser(os.path.expandvars(split_path))
        if not os.path.isabs(split_path):
            split_path = os.path.join(dataset_root, split_path)
        if not os.path.isdir(split_path):
            mapped_split = _map_wsl_absolute_path(split_path, wsl_root)
            if not mapped_split or not os.path.isdir(mapped_split):
                checked_path = (
                    f"; also checked: {mapped_split}" if mapped_split else ""
                )
                return (
                    None,
                    f"Dataset split '{split}' does not exist: "
                    f"{split_path}{checked_path}",
                )
            split_path = mapped_split
            normalized_data[split] = mapped_split
            normalized = True

    if not normalized:
        return data_file, ""

    test_path = normalized_data.get("test")
    mapped_test = (
        _map_wsl_absolute_path(test_path, wsl_root)
        if isinstance(test_path, str)
        else None
    )
    if mapped_test:
        normalized_data["test"] = mapped_test

    source_path = data_file.replace("\\", "/")
    source_name = os.path.splitext(os.path.basename(source_path))[0]
    source_name = re.sub(r"[^A-Za-z0-9._-]+", "_", source_name)
    fingerprint = hashlib.sha256(source_path.encode("utf-8")).hexdigest()[:12]
    resolved_dir = os.path.join(get_dataset_path(), "resolved")
    resolved_path = os.path.join(
        resolved_dir,
        f"{source_name or 'dataset'}_{fingerprint}.yaml",
    )
    try:
        os.makedirs(resolved_dir, exist_ok=True)
    except OSError as error:
        return None, f"Failed to prepare resolved dataset YAML: {error}"
    if not save_yaml_config(normalized_data, resolved_path):
        return None, f"Failed to save resolved dataset YAML: {resolved_path}"
    return resolved_path, ""
