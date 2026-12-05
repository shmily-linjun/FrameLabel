"""Lifecycle status of a dataset category (fork.85).

A category is more than a name: a defect class can be planned (``reserved``),
in use (``enabled``) or retired (``disabled``).  The status is stored per
dataset in ``category.status`` and replaces the never-used ``in_class_list``
boolean from the original T3 schema.

The module is Qt-free so the repository, the merge service, the exporters and
the training kernel can share one definition.
"""

from __future__ import annotations

STATUS_ENABLED = "enabled"
STATUS_RESERVED = "reserved"
STATUS_DISABLED = "disabled"

#: All persisted values, in display order.
STATUSES = (STATUS_ENABLED, STATUS_RESERVED, STATUS_DISABLED)

#: Value used for new categories and for rows that predate the column.
DEFAULT_STATUS = STATUS_ENABLED


def normalize_status(value: object) -> str:
    """Return a persisted status value; unknown values become ``enabled``.

    Used for read paths (a corrupt or missing value must not break a dialog).
    Write paths must validate before calling, see :func:`is_status`.
    """

    if isinstance(value, str) and value in STATUSES:
        return value
    return DEFAULT_STATUS


def is_status(value: object) -> bool:
    return isinstance(value, str) and value in STATUSES


def is_annotatable(value: object) -> bool:
    """True when an annotator may assign this category to a new object."""

    return normalize_status(value) == STATUS_ENABLED
