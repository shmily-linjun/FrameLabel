"""Cross-tabulation of the dataset by split (fork.68; grid engine fork.70).

The training window used to show only marginal totals: per-category counts and
per-split counts.  Two datasets with identical marginals can have completely
different joint distributions, so the dialog needs three cross tables:

* class × split (objects / images / shares),
* tag × split (database only: tags are image-level and never exported),
* class × tag (database only: co-occurrence of a class and a tag).

This module is Qt-free and translation-free.  It turns either a
:class:`DatasetSnapshot` (YAML export on disk) or repository rows (dataset
database) into ``BreakdownRow`` lists, then renders them into a ``Grid`` of
display strings.  The dialog supplies the labels, headers and translations.

Metric vocabulary (same on every table):

* ``objects`` / ``images`` — absolute counts;
* ``share_col`` — value / column total (**within that split**);
* ``share_row`` — value / row total (**within that class or tag**).

Share denominators are always *images* (a percentage of images), never objects,
and the totals row of a share grid shows absolute image counts, because a class
row and a tag row overlap (multi-class images, multi-tag images) and cannot be
summed into a "100%" claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SPLITS = ("train", "val", "test", "none")
METRICS = ("objects", "images", "share_col", "share_row")
#: A split covering less than this share of a class is worth a warning.
TRAIN_HEAVY_THRESHOLD = 0.9
#: Row kinds used to render the background row and to skip its warnings.
ROW_CLASS = "class"
ROW_OBJECTLESS = "objectless"


@dataclass
class BreakdownRow:
    """One category (or tag) with its counters per split."""

    name: str
    images: dict = field(default_factory=dict)
    objects: dict = field(default_factory=dict)
    kind: str = ROW_CLASS

    def value(self, split: str, metric: str = "objects") -> int:
        if metric == "objects":
            return int(self.objects.get(split, 0))
        return int(self.images.get(split, 0))

    def total(self, metric: str = "objects") -> int:
        return sum(self.value(split, metric) for split in SPLITS)


@dataclass
class Grid:
    """A rendered matrix, ready for ``CustomTable.load_data``.

    ``headers`` holds column keys (split names or tag names); the dialog
    translates the ones it knows.  ``rows`` holds
    ``(label, cell texts, total text, note text)``.  ``footer`` is an optional
    ``(label, cell texts)`` row (the class image totals of a class × tag grid).
    """

    headers: tuple = ()
    rows: list = field(default_factory=list)
    footer: tuple | None = None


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


def objectless_row(snapshot, label: str) -> BreakdownRow | None:
    """Background images per split: images without any object (fork.70).

    Missing label files count as background, mirroring the right-side
    "Statistics" tab where an image without labelled objects is objectless.
    """

    images = {}
    total = 0
    for row in getattr(snapshot, "splits", ()) or ():
        background = int(row.images) - int(row.labeled_images)
        if background < 0:
            background = 0
        if background:
            images[row.split] = background
            total += background
    if not total:
        return None
    return BreakdownRow(name=label, images=images, kind=ROW_OBJECTLESS)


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

    base = "images" if metric.startswith("share") else metric
    return {
        split: sum(row.value(split, base) for row in rows)
        for split in SPLITS
    }


def row_warnings(row, metric: str = "objects") -> tuple:
    """Structured warnings for one class row (the dialog translates them).

    Kinds: ``("missing_split", split)`` when a split has no sample although the
    row has some, and ``("train_heavy", ratio)`` when ``train`` carries at
    least :data:`TRAIN_HEAVY_THRESHOLD` of the row.
    """

    if row.kind != ROW_CLASS:
        return ()
    base = "images" if metric.startswith("share") else metric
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


# -- grids -------------------------------------------------------------------
def class_split_grid(
    rows,
    totals,
    mode: str = "objects",
    total_label: str = "Total",
) -> Grid:
    """Class × split grid.

    ``totals`` maps a split to ``{"images": n, "objects": m}`` and is used for
    the totals row and for the share denominators: the totals row is the real
    total of the split, not the sum of the class rows (a multi-class image is
    counted in several rows).
    """

    if mode not in METRICS:
        mode = "objects"
    headers = tuple(SPLITS)
    rendered = []
    for row in rows:
        if mode == "objects":
            cells = [
                "-"
                if row.kind == ROW_OBJECTLESS
                else str(row.value(split, "objects"))
                for split in SPLITS
            ]
            total = (
                "-"
                if row.kind == ROW_OBJECTLESS
                else str(row.total("objects"))
            )
        elif mode == "images":
            cells = [str(row.value(split, "images")) for split in SPLITS]
            total = str(row.total("images"))
        elif mode == "share_col":
            cells = [
                _percent(
                    row.value(split, "images"),
                    int(totals.get(split, {}).get("images", 0)),
                )
                for split in SPLITS
            ]
            total = str(row.total("images"))
        else:  # share_row
            row_total = row.total("images")
            cells = [
                _percent(row.value(split, "images"), row_total)
                for split in SPLITS
            ]
            total = str(row_total)
        rendered.append(
            (
                row.name,
                tuple(cells),
                total,
                row_warnings(row, mode),
            )
        )

    def _grand(unit):
        return str(sum(int(totals.get(s, {}).get(unit, 0)) for s in SPLITS))

    if mode in ("share_col", "share_row"):
        footer_cells = [
            str(int(totals.get(split, {}).get("images", 0)))
            for split in SPLITS
        ]
        grand = _grand("images")
    elif mode == "images":
        footer_cells = [
            str(int(totals.get(split, {}).get("images", 0)))
            for split in SPLITS
        ]
        grand = _grand("images")
    else:
        footer_cells = [
            str(int(totals.get(split, {}).get("objects", 0)))
            for split in SPLITS
        ]
        grand = _grand("objects")
    return Grid(
        headers=headers,
        rows=rendered,
        footer=(total_label, tuple(footer_cells + [grand, ""])),
    )


def tag_split_grid(
    rows, totals, mode: str = "images", total_label: str = "Total"
) -> Grid:
    """Tag × split grid (database only).

    Tags overlap (an image with three tags appears in three rows), so there is
    no totals row: a column sum would be larger than the number of images.
    """

    if mode not in ("images", "share_col", "share_row"):
        mode = "images"
    headers = tuple(SPLITS)
    rendered = []
    for row in rows:
        if mode == "images":
            cells = [str(row.value(split, "images")) for split in SPLITS]
            total = str(row.total("images"))
        elif mode == "share_col":
            cells = [
                _percent(
                    row.value(split, "images"),
                    int(totals.get(split, {}).get("images", 0)),
                )
                for split in SPLITS
            ]
            total = str(row.total("images"))
        else:
            row_total = row.total("images")
            cells = [
                _percent(row.value(split, "images"), row_total)
                for split in SPLITS
            ]
            total = str(row_total)
        rendered.append((row.name, tuple(cells), total, ()))
    return Grid(headers=headers, rows=rendered)


def class_tag_grid(
    rows,
    class_images,
    tag_images,
    mode: str = "count",
    transpose: bool = False,
    total_label: str = "",
    background=None,
    background_label: str = "",
    tag_order=None,
) -> Grid:
    """Class × tag co-occurrence grid (database only, fork.70/71).

    ``rows`` are repository rows ``{"name", "tag", "image_count"}``.
    ``class_images`` / ``tag_images`` hold the denominators (and the footers).
    ``background`` maps a tag to the number of images that carry the tag but no
    object at all; it is appended as one extra line so the footer ("images of
    the tag", de-duplicated) can be accounted for instead of leaving a silent
    remainder (fork.71).

    Row and column footers are meaningful on their own (the class / tag image
    totals); their intersection is not, so it stays empty.
    """

    if mode not in ("count", "share_row", "share_col"):
        mode = "count"
    class_images = dict(class_images or {})
    tag_images = dict(tag_images or {})
    background = dict(background or {})
    classes = []
    tags = []
    cells = {}
    for row in rows or ():
        name = str(row["name"])
        tag = str(row["tag"])
        if name not in classes:
            classes.append(name)
        if tag not in tags:
            tags.append(tag)
        cells[(name, tag)] = cells.get((name, tag), 0) + int(
            row.get("image_count") or 0
        )
    if tag_order is not None:
        # A tag that only appears on background images has no co-occurrence
        # row, but it must still get a column (fork.71).
        tags = [str(tag) for tag in tag_order]
    for tag, value in background.items():
        if tag in tags and int(value or 0) > 0:
            cells[(background_label, tag)] = int(value)
    if background_label and any(
        cells.get((background_label, tag), 0) for tag in tags
    ):
        classes.append(background_label)
        class_images[background_label] = sum(
            cells.get((background_label, tag), 0) for tag in tags
        )

    if transpose:
        headers = tuple(classes)
        line_keys = tags
        line_total = {
            tag: int(tag_images.get(tag, 0)) for tag in tags
        }
        cross_total = {
            name: int(class_images.get(name, 0)) for name in classes
        }
        cell_for = lambda line, column: cells.get((column, line), 0)
    else:
        headers = tuple(tags)
        line_keys = classes
        line_total = {
            name: int(class_images.get(name, 0)) for name in classes
        }
        cross_total = {tag: int(tag_images.get(tag, 0)) for tag in tags}
        cell_for = lambda line, column: cells.get((line, column), 0)

    rendered = []
    for line in line_keys:
        row_total = line_total.get(line, 0)
        values = []
        for column in headers:
            value = cell_for(line, column)
            if mode == "count":
                values.append(str(value))
            elif mode == "share_row":
                values.append(_percent(value, row_total))
            else:
                values.append(
                    _percent(value, int(cross_total.get(column, 0)))
                )
        rendered.append(
            (str(line), tuple(values), str(row_total), ())
        )
    footer = (
        (
            total_label,
            tuple(
                str(int(cross_total.get(column, 0)))
                for column in headers
            )
            + ("",),
        )
        if total_label
        else None
    )
    return Grid(headers=headers, rows=rendered, footer=footer)


def split_bar_rows(rows, metric: str = "objects", splits=SPLITS) -> list:
    """Chart model for a split grid: ``[(label, [(split, value)])]``.

    The chart shows one horizontal stacked bar per class/tag; ``metric`` is
    ``objects`` or ``images`` (shares are a table-only view).
    """

    base = "images" if metric not in ("objects", "images") else metric
    return [
        (row.name, [(split, row.value(split, base)) for split in splits])
        for row in rows
    ]


def heatmap_model(
    rows,
    class_order,
    tag_order,
    background=None,
    background_label: str = "",
):
    """Cells of a class × tag heat map: ``(classes, tags, {(class, tag): n})``.

    ``rows`` are repository rows ``{"name", "tag", "image_count"}``; classes and
    tags keep the order the caller passes so the chart matches the table.
    ``background`` (per tag, images without any object) becomes one extra class
    row when ``background_label`` is set (fork.71/73).
    """

    classes = [str(name) for name in class_order or ()]
    tags = [str(tag) for tag in tag_order or ()]
    cells = {}
    for row in rows or ():
        key = (str(row["name"]), str(row["tag"]))
        cells[key] = cells.get(key, 0) + int(row.get("image_count") or 0)
    for tag, value in (background or {}).items():
        value = int(value or 0)
        if value > 0 and background_label:
            cells[(background_label, str(tag))] = value
    if background_label and any(
        cells.get((background_label, tag), 0) for tag in tags
    ):
        classes.append(background_label)
    return classes, tags, cells


def _percent(value: int, total: int) -> str:
    if not total:
        return "-"
    return "%.1f%%" % (value * 100.0 / total)
