"""Framework-neutral dataset contract of the training kernel.

Every dataset source (a YOLO export on disk, a classification image folder or a
dataset database) and every training framework (Ultralytics today, RF-DETR
next) speaks these data classes and nothing else.  The classes carry no Qt, no
translation and no framework import, so they can be built and asserted in a
unit test without a window and without the training dependency installed.

This module exists because the training window must not depend on *how* a
dataset is stored: the readers in :mod:`.readers` produce a
:class:`DatasetSnapshot`, and the staging code in :mod:`.view` consumes one.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CategoryRow:
    """One class of the dataset and its counters.

    ``split_images`` / ``split_objects`` hold the same counters per split so the
    dialog can show the split × class matrix without rescanning (fork.68).
    """

    name: str
    image_count: int
    object_count: int
    split_images: dict = field(default_factory=dict)
    split_objects: dict = field(default_factory=dict)
    #: Lifecycle status from the dataset database (fork.85).  The YAML source
    #: has no status column, so it stays ``"enabled"`` there.
    status: str = "enabled"


@dataclass(frozen=True)
class SplitRow:
    """One split (train/val/test/none) and its counters."""

    split: str
    images: int
    objects: int
    labeled_images: int
    missing_labels: int


@dataclass(frozen=True)
class DatasetEntry:
    """One image plus the split (YAML) or class (folder) it came from.

    ``label_lines`` is set by the database source (fork.69): the YOLO lines are
    rendered from ``annotation_object`` rows, so the training view can be staged
    without any label file on disk.
    """

    image_path: str
    split: str = "none"
    class_index: int | None = None
    label_lines: tuple | None = None


@dataclass
class DatasetSnapshot:
    """Everything the dialog shows about the selected dataset."""

    source: str = ""
    data_yaml: str | None = None
    root: str = ""
    mode: str = "yaml"  # "yaml" | "imagefolder" | "database"
    names: tuple = ()
    splits: tuple = ()
    categories: tuple = ()
    total_images: int = 0
    total_objects: int = 0
    labeled_images: int = 0
    empty_label_images: int = 0
    missing_labels: int = 0
    unknown_class_ids: int = 0
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error

    @property
    def prepared(self) -> bool:
        """True when train **and** val already carry images."""

        counts = {row.split: row.images for row in self.splits if row.images}
        return bool(counts.get("train")) and bool(counts.get("val"))

    def split_images(self, split: str) -> int:
        for row in self.splits:
            if row.split == split:
                return row.images
        return 0


@dataclass(frozen=True)
class MappingEntry:
    """One source class and the training class it is mapped to."""

    source: str
    target: str
    enabled: bool = True


@dataclass
class ClassMappingPlan:
    """Resolved class mapping of one training run."""

    targets: tuple = ()
    source_to_target: dict = field(default_factory=dict)
    index_to_target: dict = field(default_factory=dict)
    excluded: tuple = ()
    identity: bool = True
    merges: tuple = ()


@dataclass
class TrainingView:
    """The dataset a training run actually receives."""

    data_yaml: str = ""
    view_dir: str | None = None
    names: tuple = ()
    notes: tuple = ()
    class_map_path: str = ""
    remapped_objects: int = 0
    skipped_objects: int = 0
    staged_images: int = 0
    dropped_images: int = 0
    manifest_path: str = ""
