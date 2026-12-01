"""Import a YOLO dataset directory (``data.yaml``) as a dataset (fork.66).

The YOLO export contract writes ``images/<split>``, ``labels/<split>`` and a
``data.yaml`` with ``path``/``train``/``val``/``test``/``names``.  Until now
the only way back into the editor was "open the images folder, then upload the
labels folder", which lost the split and the class source; this module imports
the dataset in one step.

Rules:

* the import is **in place**: ``xanylabeling.db`` is created next to
  ``data.yaml`` and no image or label file is moved or rewritten;
* existing image rows are skipped (the same ``skip`` default as the XLABEL
  folder import), so a repeated import is idempotent;
* the split comes from the image directory (``images/train`` -> ``train``,
  ``images/none`` -> ``none``), the class list and its order from ``names``;
* only the export-contract tasks (detect/segment/OBB) are supported; a pose
  dataset uses a different layout and is rejected instead of guessing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from PIL import Image

from .annotation_import import build_annotation
from .codec import ImageAnnotation
from .connection import DATABASE_FILENAME, DatasetDatabase
from .errors import DatasetFormatError
from .importer import SKIPPED_DIRECTORIES, SUPPORTED_IMAGE_EXTENSIONS
from .repository import DatasetRepository

#: Training task -> ``LabelConverter`` mode.
TASK_MODES = {"Detect": "hbb", "Segment": "seg", "OBB": "obb"}
TASK_FROM_DB = {"detect": "Detect", "segment": "Segment", "obb": "OBB"}
SPLITS = ("train", "val", "test")
YAML_NAMES = ("data.yaml", "data.yml")


@dataclass
class YoloDatasetInfo:
    data_yaml: Path
    root: Path
    names: tuple = ()
    split_dirs: dict = field(default_factory=dict)
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


@dataclass
class YoloDatasetImportReport:
    database_path: Path
    root: Path
    task: str = "Detect"
    images: int = 0
    labeled_images: int = 0
    objects: int = 0
    missing_labels: int = 0
    skipped: int = 0
    categories: int = 0
    splits: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    def as_stats(self) -> dict:
        return {
            "task": self.task,
            "images": self.images,
            "labeled_images": self.labeled_images,
            "objects": self.objects,
            "missing_labels": self.missing_labels,
            "skipped": self.skipped,
            "categories": self.categories,
            "splits": dict(self.splits),
            "errors": len(self.errors),
        }


def _load_yaml(path: Path):
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise DatasetFormatError(f"cannot read {path}: {exc}") from exc
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return yaml.safe_load(content.decode(encoding))
        except UnicodeDecodeError:
            continue
        except yaml.YAMLError as exc:
            raise DatasetFormatError(f"invalid YAML {path}: {exc}") from exc
    raise DatasetFormatError(f"unsupported encoding: {path}")


def _names(data: dict) -> list:
    names = data.get("names")
    if isinstance(names, dict):
        def sort_key(item):
            try:
                return (0, int(item[0]), "")
            except (TypeError, ValueError):
                return (1, 0, str(item[0]))

        return [str(value) for _, value in sorted(names.items(), key=sort_key)]
    if isinstance(names, (list, tuple)):
        return [str(value) for value in names]
    return []


def _resolve_dir(root: Path, value: str) -> Path:
    value = os.path.expanduser(os.path.expandvars(value))
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    return candidate.resolve()


def read_yolo_dataset(path) -> YoloDatasetInfo:
    """Return the root, class names and split directories of a YOLO dataset."""

    data_yaml = Path(path)
    if data_yaml.is_dir():
        for name in YAML_NAMES:
            candidate = data_yaml / name
            if candidate.is_file():
                data_yaml = candidate
                break
        else:
            return YoloDatasetInfo(
                data_yaml=data_yaml,
                root=data_yaml,
                error=f"no data.yaml in {data_yaml}",
            )
    data_yaml = data_yaml.resolve()
    if not data_yaml.is_file():
        return YoloDatasetInfo(
            data_yaml=data_yaml,
            root=data_yaml.parent,
            error=f"file does not exist: {data_yaml}",
        )
    try:
        data = _load_yaml(data_yaml)
    except DatasetFormatError as exc:
        return YoloDatasetInfo(
            data_yaml=data_yaml, root=data_yaml.parent, error=str(exc)
        )
    if not isinstance(data, dict):
        return YoloDatasetInfo(
            data_yaml=data_yaml,
            root=data_yaml.parent,
            error=f"not a YOLO dataset YAML: {data_yaml}",
        )
    if data.get("kpt_shape"):
        return YoloDatasetInfo(
            data_yaml=data_yaml,
            root=data_yaml.parent,
            error=(
                "Pose datasets use a different export layout and are not "
                "supported by this import yet"
            ),
        )

    root_value = data.get("path")
    root = (
        _resolve_dir(data_yaml.parent, root_value)
        if isinstance(root_value, str) and root_value.strip()
        else data_yaml.parent
    )
    if not root.is_dir():
        return YoloDatasetInfo(
            data_yaml=data_yaml,
            root=root,
            error=f"dataset root does not exist: {root}",
        )
    names = _names(data)
    if not names:
        return YoloDatasetInfo(
            data_yaml=data_yaml,
            root=root,
            error=f"dataset YAML has no 'names': {data_yaml}",
        )

    split_dirs: dict[str, Path] = {}
    for split in SPLITS:
        value = data.get(split)
        if isinstance(value, str) and value.strip():
            directory = _resolve_dir(root, value)
            if directory.is_dir():
                split_dirs[split] = directory
    images_root = root / "images"
    if images_root.is_dir():
        for entry in sorted(os.listdir(images_root)):
            directory = images_root / entry
            if directory.is_dir() and entry not in split_dirs:
                split_dirs[entry] = directory
    if not split_dirs:
        return YoloDatasetInfo(
            data_yaml=data_yaml,
            root=root,
            names=tuple(names),
            error=(
                "dataset has no image folder: expected images/<split> or "
                f"train/val keys pointing at existing folders under {root}"
            ),
        )
    return YoloDatasetInfo(
        data_yaml=data_yaml,
        root=root,
        names=tuple(names),
        split_dirs=split_dirs,
    )


def _image_files(directory: Path):
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return
    for name in names:
        path = directory / name
        suffix = path.suffix.lower()
        if path.is_file() and suffix in SUPPORTED_IMAGE_EXTENSIONS:
            yield path


def _label_file(root: Path, image: Path) -> Path:
    relative = image.relative_to(root)
    parts = list(relative.parts)
    if parts and parts[0] == "images":
        parts[0] = "labels"
    else:
        parts = ["labels", *parts]
    label = root.joinpath(*parts).with_suffix(".txt")
    return label


def _image_size(path: Path) -> tuple:
    try:
        with Image.open(path) as image:
            return image.width, image.height
    except Exception:  # noqa: BLE001 - a broken image is reported per file
        return None, None


def import_yolo_dataset(
    path,
    *,
    task: str = "Detect",
    app_version: str = "",
    database_path=None,
    backup: bool = True,
    progress=None,
) -> YoloDatasetImportReport:
    """Import the dataset described by ``data.yaml`` into ``xanylabeling.db``.

    ``progress`` is an optional callable ``(index, total) -> None`` used by the
    caller to update a progress dialog; it may return ``True`` to stop.
    """

    from ...views.labeling.label_converter import LabelConverter

    if task not in TASK_MODES:
        raise ValueError(f"unsupported task: {task}")
    info = read_yolo_dataset(path)
    if not info.ok:
        raise DatasetFormatError(info.error)

    target = (
        Path(database_path)
        if database_path is not None
        else info.root / DATABASE_FILENAME
    )
    report = YoloDatasetImportReport(
        database_path=target, root=info.root, task=task
    )
    if target.exists():
        database = DatasetDatabase.open(target)
        if backup:
            database.backup_to(_backup_path(target))
    else:
        database = DatasetDatabase.create(
            target,
            name=info.root.name,
            task=task.lower(),
            app_version=app_version,
        )

    mode = TASK_MODES[task]
    converter = LabelConverter(
        classes=list(info.names), classes_source=str(info.data_yaml)
    )
    repository = DatasetRepository(database)
    split_dirs = {
        name: str(value) for name, value in info.split_dirs.items()
    }
    session_options = {"task": task, "splits": split_dirs}
    session_id = repository.create_import_session(
        "yolo-dataset",
        source_path=str(info.data_yaml),
        class_source=str(info.data_yaml),
        options=session_options,
        app_version=app_version,
    )
    try:
        for name in info.names:
            repository.ensure_category(name)
        repository.set_category_order(list(info.names))
        report.categories = len(info.names)

        total = sum(
            1 for split_dir in info.split_dirs.values()
            for _image in _image_files(split_dir)
        )
        index = 0
        for split, directory in info.split_dirs.items():
            row_split = split if split in SPLITS else "none"
            count = 0
            for image in _image_files(directory):
                index += 1
                if progress is not None and progress(index, total):
                    return report
                count += 1
                try:
                    relative = image.relative_to(info.root).as_posix()
                except ValueError:
                    report.errors.append(f"{image}: outside the dataset root")
                    continue
                if repository.find_image(relative) is not None:
                    report.skipped += 1
                    continue
                width, height = _image_size(image)
                stat = image.stat()
                label = _label_file(info.root, image)
                annotation = ImageAnnotation(split=row_split)
                if label.is_file():
                    try:
                        payload = _convert(converter, mode, label, image)
                        annotation = build_annotation(payload)
                        annotation.split = row_split
                        report.labeled_images += 1
                        report.objects += len(annotation.shapes)
                    except Exception as exc:  # noqa: BLE001 - per file report
                        report.errors.append(f"{relative}: {exc}")
                        annotation = ImageAnnotation(split=row_split)
                else:
                    report.missing_labels += 1
                image_id = repository.add_image(
                    relative,
                    width=width,
                    height=height,
                    size_bytes=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    split=row_split,
                    import_session_id=session_id,
                )
                repository.save_annotation(image_id, annotation)
                report.images += 1
            report.splits[split] = count
    finally:
        repository.finish_import_session(session_id, report.as_stats())
        database.close()
        # No cache invalidation call is needed here (P1a): the training kernel's
        # snapshot signature includes the mtime of this database, so the next
        # open of the folder re-reads it.  That keeps the storage layer from
        # importing the training layer.
    return report


def _convert(converter, mode: str, label: Path, image: Path):
    if mode == "obb":
        return converter.yolo_obb_to_custom(
            input_file=str(label),
            output_file=None,
            image_file=str(image),
            write=False,
        )
    return converter.yolo_to_custom(
        input_file=str(label),
        output_file=None,
        image_file=str(image),
        mode=mode,
        write=False,
    )


def _backup_path(database_path: Path) -> Path:
    from datetime import datetime

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    candidate = database_path.with_name(
        f"{database_path.stem}.backup-{stamp}.db"
    )
    counter = 1
    while candidate.exists():
        candidate = database_path.with_name(
            f"{database_path.stem}.backup-{stamp}-{counter}.db"
        )
        counter += 1
    return candidate


def find_dataset_yaml(folder) -> Path | None:
    """Return ``<folder>/data.yaml`` (or ``.yml``) when present."""

    root = Path(folder)
    for name in YAML_NAMES:
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None
