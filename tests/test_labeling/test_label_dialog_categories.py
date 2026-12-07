"""Tests for keeping the object-edit class list in sync (fork.67).

The "Classes" tab and the statistics read the dataset database, while
``LabelDialog.label_list`` used to be a session list seeded from the config
file.  A dataset with 3 categories therefore showed 1 class in the dialog.

The sync logic is Qt-free on purpose (``label_categories``), so these tests use
small stubs instead of real widgets: importing the labeling window or creating
a ``QApplication`` in this environment crashes the pytest process at teardown
(recorded in ``CODE_STRUCTURE_REPORT.md``).
"""

from anylabeling.views.labeling.label_categories import (
    apply_categories,
    refresh_from_repository,
)


class FakeItem:
    def __init__(self, text, status=None):
        self._text = text
        self._status = status

    def text(self):
        return self._text

    def data(self, role=None):
        return self._status


class FakeList:
    """The ``QListWidget`` subset ``apply_categories`` uses."""

    def __init__(self, items=()):
        self._items = [FakeItem(text) for text in items]
        self.blocked = False
        self.current = None
        self.block_calls = 0

    def count(self):
        return len(self._items)

    def item(self, row):
        return self._items[row]

    def add(self, item):
        self._items.append(item)

    def clear(self):
        self._items = []

    def addItems(self, items):
        self._items.extend(FakeItem(text) for text in items)

    def blockSignals(self, blocked):
        self.blocked = blocked
        self.block_calls += 1

    def setCurrentItem(self, item):
        self.current = item


class FakeEdit:
    def __init__(self, text=""):
        self._text = text

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text


class FakeDialog:
    """The subset of ``LabelDialog`` the sync touches."""

    def __init__(self, labels=(), sort_labels=False):
        self.label_list = FakeList(labels)
        self.edit = FakeEdit()
        self._sort_labels = sort_labels
        self.sort_calls = 0
        self.category_order = []

    def set_category_order(self, names):
        self.category_order = list(names or ())

    def add_category_item(self, name, status=None):
        item = FakeItem(name, status)
        self.label_list.add(item)
        return item

    def sort_labels(self):
        self.sort_calls += 1
        pairs = sorted(
            (
                self.label_list.item(row).text(),
                self.label_list.item(row).data(),
            )
            for row in range(self.label_list.count())
        )
        self.label_list.clear()
        for name, status in pairs:
            self.label_list.add(FakeItem(name, status))


class FakeRepository:
    def __init__(self, names=None, error=None):
        self.names = list(names or ())
        self.error = error

    def category_counts(self):
        if self.error is not None:
            raise self.error
        return [{"name": name, "object_count": 0} for name in self.names]


class FakeLogger:
    def __init__(self):
        self.warnings = []

    def warning(self, message, *args):
        self.warnings.append(message % args if args else message)


def labels_of(dialog):
    return [
        dialog.label_list.item(row).text()
        for row in range(dialog.label_list.count())
    ]


def test_apply_categories_replaces_the_session_list():
    dialog = FakeDialog(["不确定缺陷类别"])

    changed = apply_categories(
        dialog, ["all_defect", "三伤", "不确定缺陷类别"]
    )

    assert changed is True
    assert labels_of(dialog) == [
        "all_defect",
        "三伤",
        "不确定缺陷类别",
    ]


def test_apply_categories_keeps_the_category_order_for_numeric_jump():
    dialog = FakeDialog()

    apply_categories(
        dialog,
        [
            {"name": "b", "status": "enabled"},
            {"name": "a", "status": "enabled"},
        ],
    )

    assert dialog.category_order == ["b", "a"]


def test_refresh_without_a_repository_clears_the_numeric_order():
    dialog = FakeDialog()
    dialog.set_category_order(["a"])

    assert refresh_from_repository(dialog, None) is False

    assert dialog.category_order == []


def test_refresh_from_repository_keeps_the_database_order():
    dialog = FakeDialog(["a"], sort_labels=True)

    changed = refresh_from_repository(dialog, FakeRepository(["b", "a"]))

    assert changed is True
    assert labels_of(dialog) == ["b", "a"]
    assert dialog.sort_calls == 0


def test_apply_categories_is_a_no_op_for_the_same_list_or_no_names():
    dialog = FakeDialog(["a", "b"])

    assert apply_categories(dialog, ["a", "b"]) is False
    assert apply_categories(dialog, []) is False
    assert apply_categories(dialog, None) is False
    assert apply_categories(dialog, ["", "  "]) is False
    assert labels_of(dialog) == ["a", "b"]


def test_apply_categories_carries_the_lifecycle_status():
    dialog = FakeDialog(["old"])

    changed = apply_categories(
        dialog,
        [
            {"name": "all_defect", "status": "enabled"},
            {"name": "reserved_class", "status": "reserved"},
            {"name": "old", "status": "disabled"},
        ],
    )

    assert changed is True
    assert [
        (dialog.label_list.item(row).text(), dialog.label_list.item(row).data())
        for row in range(dialog.label_list.count())
    ] == [
        ("all_defect", "enabled"),
        ("reserved_class", "reserved"),
        ("old", "disabled"),
    ]


def test_apply_categories_rebuilds_when_only_a_status_changes():
    dialog = FakeDialog()
    dialog.add_category_item("cat", "enabled")

    assert apply_categories(
        dialog, [{"name": "cat", "status": "enabled"}]
    ) is False
    assert apply_categories(
        dialog, [{"name": "cat", "status": "disabled"}]
    ) is True
    assert dialog.label_list.item(0).data() == "disabled"


def test_apply_categories_drops_blank_names():
    dialog = FakeDialog(["a", "b"])

    assert apply_categories(dialog, ["b", "", "  "]) is True
    assert labels_of(dialog) == ["b"]


def test_apply_categories_keeps_the_typed_label_selected():
    dialog = FakeDialog(["stale"])
    dialog.edit.setText("三伤")

    apply_categories(dialog, ["all_defect", "三伤"])

    assert dialog.label_list.current is not None
    assert dialog.label_list.current.text() == "三伤"


def test_apply_categories_respects_the_sort_labels_setting():
    dialog = FakeDialog(["b"], sort_labels=True)

    apply_categories(dialog, ["b", "a"])

    assert dialog.sort_calls == 1
    assert labels_of(dialog) == ["a", "b"]


def test_apply_categories_blocks_signals_while_rebuilding():
    dialog = FakeDialog(["old"])

    apply_categories(dialog, ["new"])

    assert dialog.label_list.blocked is False
    assert dialog.label_list.block_calls == 2


def test_refresh_from_repository_reads_the_dataset_categories():
    dialog = FakeDialog(["不确定缺陷类别"])

    changed = refresh_from_repository(
        dialog, FakeRepository(["all_defect", "三伤", "不确定缺陷类别"])
    )

    assert changed is True
    assert labels_of(dialog) == [
        "all_defect",
        "三伤",
        "不确定缺陷类别",
    ]


def test_refresh_from_repository_ignores_json_mode():
    dialog = FakeDialog(["json-mode"])

    assert refresh_from_repository(dialog, None) is False
    assert labels_of(dialog) == ["json-mode"]


def test_refresh_from_repository_survives_a_broken_repository():
    dialog = FakeDialog(["keep"])
    logger = FakeLogger()

    changed = refresh_from_repository(
        dialog,
        FakeRepository(error=RuntimeError("db closed")),
        logger=logger,
    )

    assert changed is False
    assert labels_of(dialog) == ["keep"]
    assert logger.warnings == [
        "Failed to read the dataset categories: db closed"
    ]
