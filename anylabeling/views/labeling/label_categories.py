"""Keep the object-edit class list in sync with the dataset categories.

In database mode the dataset table is authoritative: the "Classes" tab
(``LabelManagerPanel._collect_labels``) and the statistics read ``category``.
``LabelDialog.label_list``, however, is a session list: it is seeded from
``.xanylabelingrc`` at start-up and only grows as objects are created.  A
dataset whose categories come from the database therefore showed an unrelated
list in the object-edit dialog (3 categories in the tables, 1 in the dialog).

The dialog gets one item per category; the item text stays the class name (the
completer, ``findItems`` and the class-list upload all depend on it) and the
lifecycle status is stored in :data:`LABEL_STATUS_ROLE` so the delegate can
paint it (fork.85).

This module holds the sync logic away from the labeling window so it can be
tested with a tiny dialog stub.
"""

from __future__ import annotations

from collections.abc import Mapping

from .utils.label_status import LABEL_STATUS_ROLE


def _normalize(rows):
    """Return ``[(name, status_or_None)]`` from strings or category rows."""

    wanted = []
    for row in rows or ():
        if isinstance(row, str):
            name, status = row, None
        elif isinstance(row, Mapping):
            name = row.get("name")
            status = row.get("status") or None
        else:
            try:
                name, status = row[0], row[1]
            except (TypeError, IndexError):
                continue
            status = status or None
        if not isinstance(name, str) or not name.strip():
            continue
        wanted.append((name.strip(), status))
    return wanted


def _existing(dialog):
    label_list = dialog.label_list
    rows = []
    for row in range(label_list.count()):
        item = label_list.item(row)
        status = None
        if hasattr(item, "data"):
            status = item.data(LABEL_STATUS_ROLE) or None
        rows.append((item.text(), status))
    return rows


def _add_item(dialog, name, status):
    add = getattr(dialog, "add_category_item", None)
    if add is not None:
        return add(name, status)
    dialog.label_list.addItem(name)


def apply_categories(dialog, rows, *, sort=True, track_order=True):
    """Replace ``dialog.label_list`` with ``rows``; ``True`` when changed.

    ``rows`` is a list of category rows (``name``/``status``) or plain names.
    ``sort=False`` keeps the given order (the dataset ``sort_index`` order):
    the "Classes" tab is the authoritative order and the object-edit list must
    not be re-sorted by name in database mode (fork.87).
    ``track_order=False`` applies plain labels for JSON mode: no 1-based
    category ids are assigned and the dataset-order flag stays false (fork.92).
    ``dialog`` only needs ``label_list`` (a ``QListWidget``), ``edit`` (the
    class text box), ``_sort_labels`` and ``sort_labels()`` — exactly what
    ``LabelDialog`` provides.  ``add_category_item(name, status)`` is used when
    present so the dialog can apply the status flags/tooltip itself.
    """

    wanted = _normalize(rows)
    order = [name for name, _status in wanted]
    if not wanted:
        if track_order:
            clear_order = getattr(dialog, "set_category_order", None)
            if clear_order is not None:
                clear_order([])
        return False
    if _existing(dialog) == wanted:
        # The items already match, but the dataset order may still have
        # changed (for example a reorder whose name-sorted list is identical).
        if track_order:
            set_order = getattr(dialog, "set_category_order", None)
            if set_order is not None:
                set_order(order)
        return False
    label_list = dialog.label_list
    edit = getattr(dialog, "edit", None)
    current = edit.text() if edit is not None else ""
    label_list.blockSignals(True)
    try:
        label_list.clear()
        for name, status in wanted:
            _add_item(dialog, name, status)
        if sort and getattr(dialog, "_sort_labels", False):
            dialog.sort_labels()
    finally:
        label_list.blockSignals(False)
    if current:
        for row in range(label_list.count()):
            item = label_list.item(row)
            if item.text() == current:
                label_list.setCurrentItem(item)
                break
    # fork.86: 1-based numbers typed in the object-edit dialog point at this
    # order (the "Classes" tab order), not at the name-sorted list order.
    if track_order:
        set_order = getattr(dialog, "set_category_order", None)
        if set_order is not None:
            set_order(order)
    return True


def refresh_from_repository(dialog, repository, logger=None):
    """Read the dataset categories and apply them to ``dialog``.

    ``repository`` may be ``None`` (JSON mode): then nothing happens.  A broken
    repository must not stop the dialog from opening, so failures are reported
    through ``logger`` and only return ``False``.
    """

    if repository is None:
        clear_order = getattr(dialog, "set_category_order", None)
        if clear_order is not None:
            clear_order([])
        return False
    try:
        rows = repository.category_counts()
    except Exception as error:  # noqa: BLE001 - the dialog must still open
        if logger is not None:
            logger.warning(
                "Failed to read the dataset categories: %s", error
            )
        return False
    # Database mode: keep category.sort_index order, never the name sort.
    if not rows:
        dialog.label_list.clear()
        clear_order = getattr(dialog, "set_category_order", None)
        if clear_order is not None:
            clear_order([])
        return True
    return apply_categories(dialog, rows, sort=False)
