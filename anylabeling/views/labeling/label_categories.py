"""Keep the object-edit class list in sync with the dataset categories.

In database mode the dataset table is authoritative: the "Classes" tab
(``LabelManagerPanel._collect_labels``) and the statistics read ``category``.
``LabelDialog.label_list``, however, is a session list: it is seeded from
``.xanylabelingrc`` at start-up and only grows as objects are created.  A
dataset whose categories come from the database therefore showed an unrelated
list in the object-edit dialog (3 categories in the tables, 1 in the dialog).

This module holds the sync logic away from the labeling window so it can be
tested with a tiny dialog stub.
"""

from __future__ import annotations


def apply_categories(dialog, names):
    """Replace ``dialog.label_list`` with ``names``; ``True`` when it changed.

    ``dialog`` only needs ``label_list`` (a ``QListWidget``), ``edit`` (the
    class text box), ``_sort_labels`` and ``sort_labels()`` — exactly what
    ``LabelDialog`` provides.
    """

    wanted = [str(name) for name in names or () if str(name).strip()]
    if not wanted:
        return False
    label_list = dialog.label_list
    existing = [
        label_list.item(row).text() for row in range(label_list.count())
    ]
    if existing == wanted:
        return False
    edit = getattr(dialog, "edit", None)
    current = edit.text() if edit is not None else ""
    label_list.blockSignals(True)
    try:
        label_list.clear()
        label_list.addItems(wanted)
        if getattr(dialog, "_sort_labels", False):
            dialog.sort_labels()
    finally:
        label_list.blockSignals(False)
    if current:
        for row in range(label_list.count()):
            item = label_list.item(row)
            if item.text() == current:
                label_list.setCurrentItem(item)
                break
    return True


def refresh_from_repository(dialog, repository, logger=None):
    """Read the dataset categories and apply them to ``dialog``.

    ``repository`` may be ``None`` (JSON mode): then nothing happens.  A broken
    repository must not stop the dialog from opening, so failures are reported
    through ``logger`` and only return ``False``.
    """

    if repository is None:
        return False
    try:
        names = [row["name"] for row in repository.category_counts()]
    except Exception as error:  # noqa: BLE001 - the dialog must still open
        if logger is not None:
            logger.warning(
                "Failed to read the dataset categories: %s", error
            )
        return False
    return apply_categories(dialog, names)
