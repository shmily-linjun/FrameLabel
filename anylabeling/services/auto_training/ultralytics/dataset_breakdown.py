"""Cross-tabulation of the dataset by split (fork.68).

The training window used to show only marginal totals: per-category counts and
per-split counts.  Two datasets with identical marginals can have completely
different joint distributions (for example every "三伤" object in ``train`` and
none in ``val``), so the dialog needs the split × category and split × tag
matrices.

This module is Qt-free and translation-free: it turns either a
:class:`DatasetSnapshot` (YAML export on disk) or repository rows (dataset
database) into the same ``BreakdownRow`` list, and builds the numeric matrix.
The dialog adds headers, translations and the metric selector.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SPLITS = ("train", "val", "test", "none")
METRICS = ("objects", "images", "share")
#: A split covering less than this share of a category is worth a warning.
TRAIN_HEAVY_THRESHOLD = 0.9


@dataclass
class BreakdownRow:
    """One category (or tag) with its counters per split."""

    name: str
    images: dict = field(default_factory=dict)
    objects: dict = field(default_factory=dict)

    def value(self, split: str, metric: str = "objects") -> int:
        if metric == "objects":
            return int(self.objects.get(split, 0))
        return int(self.images.get(split, 0))

    def total(self, metric: str = "objects") -> int:
        return sum(self.value(split, metric) for split in SPLITS)


def rows_from_snapshot(snapshot) -> list[BreakdownRow]:
    """Build the rows of a YAML dataset snapshot (classes only)."""

    rows = []
    for category in getattr(snapshot, "categories", ()) or ():
        rows.append(
            BreakdownRow(
                name=category.name,
                images=dict(getattr(category, "split_images", {}) or {}),
                objects=dict(getattr(category, "split_objects", {}) or {}),
            )
        )
    return rows


def rows_from_category_split(
    rows, extra_names=()
) -> list[BreakdownRow]:
    """Merge ``category_split_counts()`` rows, keeping zero-object classes."""

    by_name: dict[str, BreakdownRow] = {}
    for name in extra_names:
        by_name[str(name)] = BreakdownRow(name=str(name))
    for row in rows or ():
        name = str(row["name"])
        item = by_name.setdefault(name, BreakdownRow(name=name))
        split = str(row["split"])
        item.images[split] = item.images.get(split, 0) + int(
            row.get("image_count") or 0
        )
        item.objects[split] = item.objects.get(split, 0) + int(
            row.get("object_count") or 0
        )
    return list(by_name.values())


def rows_from_tag_split(rows) -> list[BreakdownRow]:
    """Build tag rows from ``tag_split_counts()`` (images only)."""

    by_name: dict[str, BreakdownRow] = {}
    for row in rows or ():
        name = str(row["tag"])
        item = by_name.setdefault(name, BreakdownRow(name=name))
        split = str(row["split"])
        item.images[split] = item.images.get(split, 0) + int(
            row.get("image_count") or 0
        )
    return list(by_name.values())


def column_totals(rows, metric: str = "objects") -> dict:
    """Sum of every split column (``share`` uses the ``images`` base)."""

    base = "images" if metric == "share" else metric
    return {
        split: sum(row.value(split, base) for row in rows)
        for split in SPLITS
    }


def build_matrix(rows, metric: str = "objects") -> list[tuple]:
    """Return ``(name, values, total, warnings)`` per row.

    ``values`` holds one display string per split.  For ``share`` each value is
    the percentage *inside that split*, i.e. "how much of this split this
    category covers"; the total is the percentage of the whole dataset.
    """

    if metric not in METRICS:
        metric = "objects"
    totals = column_totals(rows, metric)
    grand_total = sum(totals.values())
    matrix = []
    for row in rows:
        if metric == "share":
            values = [
                _percent(row.value(split, "images"), totals[split])
                for split in SPLITS
            ]
            total = _percent(row.total("images"), grand_total)
        else:
            values = [
                str(row.value(split, metric)) for split in SPLITS
            ]
            total = str(row.total(metric))
        matrix.append(
            (row.name, values, total, row_warnings(row, metric))
        )
    return matrix


def row_warnings(row, metric: str = "objects") -> tuple:
    """Structured warnings for one row (the dialog translates them).

    Kinds: ``("missing_split", split)`` when a split has no sample although the
    row has some, and ``("train_heavy", ratio)`` when ``train`` carries at
    least :data:`TRAIN_HEAVY_THRESHOLD` of the row.
    """

    base = "images" if metric == "share" else metric
    total = row.total(base)
    if total <= 0:
        return ()
    warnings = []
    for split in ("val", "test"):
        if row.value(split, base) == 0:
            warnings.append(("missing_split", split))
    train_share = row.value("train", base) / total
    if train_share >= TRAIN_HEAVY_THRESHOLD:
        warnings.append(("train_heavy", train_share))
    return tuple(warnings)


def _percent(value: int, total: int) -> str:
    if not total:
        return "-"
    return "%.1f%%" % (value * 100.0 / total)
