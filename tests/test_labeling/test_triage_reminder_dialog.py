"""T32 30-day review reminder: dialog, menu entry, startup hook and inbox guard.

The reminder is a read-only view of the default inbox: the tests check that it
shows counts/oldest/list, opens the inbox through T31 ``open_inbox``, never
materializes the inbox or changes a state, and that startup runs it exactly
once, non-modally.
"""

import copy
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset import triage
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.inbox import (
    ensure_default_inbox,
    inbox_db_path,
    inbox_root,
)
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.file_session import FileSession
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.widgets.triage_reminder_dialog import (
    MAX_REMINDER_ROWS,
    TriageReminderDialog,
)
from anylabeling.views.mainwindow import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    config_file = tmp_path / "config.yaml"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(app_config, "current_config_file", str(config_file))
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    window = MainWindow(app, config=copy.deepcopy(load_template_config()))
    window.resize(1600, 1000)
    window.show()
    app.processEvents()
    yield window
    window.labeling_widget.view.dirty = False
    window.close()
    app.removeEventFilter(window.labeling_widget.view)
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _wait_until(predicate, timeout_ms=5000):
    app = QtWidgets.QApplication.instance()
    elapsed = QtCore.QElapsedTimer()
    elapsed.start()
    while elapsed.elapsed() < timeout_ms:
        if app is not None:
            app.processEvents()
        if predicate():
            return True
        QTest.qWait(5)
    if app is not None:
        app.processEvents()
    return bool(predicate())


def _make_inbox_db(tmp_path):
    """Create the default inbox with two overdue unresolved images.

    ``review.png`` has been waiting ~50 days, ``old.png`` ~45 days.
    ``done.png`` (finalized) and ``rejected.png`` (rejected) are triage
    decisions and must not remind; ``fresh.png`` is not old enough yet.
    """

    ensure_default_inbox(work_dir=str(tmp_path))
    database = DatasetDatabase.open(inbox_db_path(str(tmp_path)))
    repository = DatasetRepository(database)
    now = datetime.now(timezone.utc)
    old50 = (
        (now - timedelta(days=50)).isoformat().replace("+00:00", "Z")
    )
    old45 = (
        (now - timedelta(days=45)).isoformat().replace("+00:00", "Z")
    )
    try:
        old_id = repository.add_image("old.png")
        repository.db.execute(
            "UPDATE image_file SET imported_at = ? WHERE id = ?",
            (old45, old_id),
        )
        review_id = repository.add_image("review.png", state="labeling")
        triage.transition_images(
            repository, [review_id], "submit", now=old50
        )
        done_id = repository.add_image("done.png", state="labeling")
        triage.transition_images(
            repository, [done_id], "submit", now=old50
        )
        triage.transition_images(
            repository, [done_id], "approve", now=old50
        )
        rejected_id = repository.add_image(
            "rejected.png", state="labeling"
        )
        triage.transition_images(
            repository, [rejected_id], "submit", now=old50
        )
        triage.transition_images(
            repository, [rejected_id], "reject", now=old50
        )
        repository.add_image("fresh.png")
        return {
            "old": int(old_id),
            "review": int(review_id),
            "done": int(done_id),
            "rejected": int(rejected_id),
        }
    finally:
        database.close()


def _inbox_snapshot(tmp_path):
    """Read-only snapshot of the inbox image states and audit count."""

    database = DatasetDatabase.open_for_reading(
        inbox_db_path(str(tmp_path))
    )
    try:
        images = [
            (row["rel_path"], row["state"])
            for row in database.query(
                "SELECT rel_path, state FROM image_file ORDER BY id"
            )
        ]
        audit = int(
            database.query(
                "SELECT COUNT(*) AS count FROM image_state_audit"
            )[0]["count"]
        )
        return images, audit
    finally:
        database.close()


def _fake_summary(total=25, days=30, oldest=60.0):
    """Fake ``inbox_reminder`` summary with 10 review/5 labeling/10 unlabeled."""

    states = (
        ["review"] * 10 + ["labeling"] * 5 + ["unlabeled"] * 10
    )
    reminders = []
    for index, state in enumerate(states[:total]):
        elapsed = float(oldest - index)
        reminders.append(
            {
                "image_id": index + 1,
                "rel_path": "inbox/item_%02d.png" % index,
                "file_name": "item_%02d.png" % index,
                "state": state,
                "days": elapsed,
                "days_unresolved": elapsed,
            }
        )
    return {
        "exists": True,
        "inbox_root": str(inbox_root()),
        "db_path": str(inbox_db_path()),
        "days": days,
        "total": total,
        "by_state": {"unlabeled": 10, "labeling": 5, "review": 10},
        "oldest_days": oldest,
        "reminders": reminders,
    }


def _dialog_texts(dialog):
    return [
        dialog.cell_text(row, column)
        for row in range(dialog.row_count())
        for column in range(3)
    ]


# ---------------------------------------------------------------------------
# Dialog rendering
# ---------------------------------------------------------------------------
def test_reminder_dialog_shows_counts_oldest_and_oldest_rows(window):
    view = window.labeling_widget.view
    summary = _fake_summary()
    dialog = TriageReminderDialog(
        summary,
        view,
        state_text=view.files.state_text,
        inbox_exists=True,
    )
    try:
        dialog.show()
        QtWidgets.QApplication.instance().processEvents()
        assert dialog.windowTitle() == "Review Reminder"
        assert dialog.isModal() is False
        assert dialog.header_label.text() == (
            "25 images have been waiting more than 30 days."
        )
        assert dialog.summary_label.text() == (
            "Unlabeled: 10 · Labeling: 5 · Pending Review: 10"
        )
        assert dialog.oldest_label.text() == (
            "Oldest waiting time: 60 days"
        )
        assert dialog.empty_label.isVisible() is False
        assert dialog.showing_label.text() == (
            "Showing the 20 oldest images."
        )
        assert dialog.row_count() == MAX_REMINDER_ROWS == 20
        # Oldest first; state labels reuse the LabelingWidget translations.
        assert _dialog_texts(dialog)[:9] == [
            "inbox/item_00.png",
            "Pending Review",
            "60",
            "inbox/item_01.png",
            "Pending Review",
            "59",
            "inbox/item_02.png",
            "Pending Review",
            "58",
        ]
        assert _dialog_texts(dialog)[18:21] == [
            "inbox/item_06.png",
            "Pending Review",
            "54",
        ]
        assert dialog.open_inbox_button.isEnabled()
        assert dialog.open_inbox_button.text() == "Open Inbox"
        assert dialog.close_button.text() == "Close"
        # Headers and the "showing" cap are visible to the operator.
        headers = [
            dialog.table.horizontalHeaderItem(column).text()
            for column in range(dialog.table.columnCount())
        ]
        assert headers == ["Image", "State", "Days"]
    finally:
        dialog.close()
        dialog.deleteLater()


def test_reminder_dialog_empty_state_disables_open_inbox(window):
    view = window.labeling_widget.view
    summary = {
        "exists": False,
        "inbox_root": str(inbox_root()),
        "db_path": str(inbox_db_path()),
        "days": 30,
        "total": 0,
        "by_state": {},
        "oldest_days": None,
        "reminders": [],
    }
    dialog = TriageReminderDialog(
        summary, view, state_text=view.files.state_text, inbox_exists=False
    )
    try:
        dialog.show()
        QtWidgets.QApplication.instance().processEvents()
        assert dialog.header_label.text() == (
            "No images have been waiting more than 30 days."
        )
        assert dialog.empty_label.text() == (
            "No images have been waiting more than 30 days."
        )
        assert dialog.empty_label.isVisible()
        assert dialog.row_count() == 0
        assert dialog.table.isVisible() is False
        assert dialog.summary_label.isVisible() is False
        assert dialog.oldest_label.isVisible() is False
        assert dialog.showing_label.isVisible() is False
        assert not dialog.open_inbox_button.isEnabled()
        assert dialog.open_inbox_button.toolTip() == (
            "The inbox has not been created yet."
        )
        assert dialog.close_button.isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_reminder_dialog_open_inbox_emits_and_closes(window):
    view = window.labeling_widget.view
    dialog = TriageReminderDialog(
        _fake_summary(),
        view,
        state_text=view.files.state_text,
        inbox_exists=True,
    )
    opened = []
    dialog.open_inbox_requested.connect(lambda: opened.append(True))
    try:
        dialog.show()
        QtWidgets.QApplication.instance().processEvents()
        dialog.open_inbox_button.click()
        QtWidgets.QApplication.instance().processEvents()
        assert opened == [True]
        assert dialog.isVisible() is False
    finally:
        dialog.close()
        dialog.deleteLater()


# ---------------------------------------------------------------------------
# No inbox: menu shows the empty result, nothing is materialized
# ---------------------------------------------------------------------------
def test_reminder_without_inbox_reports_and_never_materializes(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    assert not Path(inbox_root()).exists()

    # Startup-style check: silent, nothing shown, nothing created.
    assert view.check_triage_reminder(show_if_none=False) is None
    app.processEvents()
    assert getattr(view, "triage_reminder_dialog", None) is None
    assert not Path(inbox_root()).exists()
    assert not Path(inbox_db_path(str(tmp_path))).exists()

    # Menu action: always answers, including "no images ...", with Open Inbox
    # disabled while the inbox does not exist.
    view.actions.triage_reminder.trigger()
    app.processEvents()
    dialog = view.triage_reminder_dialog
    assert dialog is not None
    assert dialog.isVisible()
    assert dialog.isModal() is False
    assert dialog.header_label.text() == (
        "No images have been waiting more than 30 days."
    )
    assert dialog.empty_label.isVisible()
    assert dialog.row_count() == 0
    assert not dialog.open_inbox_button.isEnabled()
    assert not Path(inbox_root()).exists()
    assert not Path(inbox_db_path(str(tmp_path))).exists()
    assert view.dataset_repository is None
    assert view.dataset_root is None
    dialog.close()
    app.processEvents()
    assert view.triage_reminder_dialog is None


# ---------------------------------------------------------------------------
# Existing inbox: startup/menu dialog, real reminder summary, no side effects
# ---------------------------------------------------------------------------
def test_reminder_reads_existing_inbox_without_changing_states(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    ids = _make_inbox_db(tmp_path)
    before = _inbox_snapshot(tmp_path)
    assert before[0] == [
        ("old.png", "unlabeled"),
        ("review.png", "review"),
        ("done.png", "finalized"),
        ("rejected.png", "rejected"),
        ("fresh.png", "unlabeled"),
    ]

    # ``inbox_reminder`` only looks at unresolved states and ignores finalized
    # / rejected / fresh rows; the reminder cache is not a state store.
    summary = triage.inbox_reminder(str(tmp_path))
    assert summary["exists"] is True
    assert summary["total"] == 2
    assert summary["by_state"] == {"unlabeled": 1, "review": 1}
    assert [item["rel_path"] for item in summary["reminders"]] == [
        "review.png",
        "old.png",
    ]
    assert 49 <= summary["oldest_days"] <= 51

    # Startup-style check with an existing overdue inbox shows a non-modal
    # dialog; the open dataset is untouched (the inbox is not opened).
    dialog = view.check_triage_reminder(show_if_none=False)
    app.processEvents()
    assert dialog is not None
    assert view.triage_reminder_dialog is dialog
    assert dialog.isVisible()
    assert dialog.isModal() is False
    assert app.activeModalWidget() is None
    assert dialog.header_label.text() == (
        "2 images have been waiting more than 30 days."
    )
    assert dialog.summary_label.text() == (
        "Unlabeled: 1 · Pending Review: 1"
    )
    assert dialog.oldest_label.text() == "Oldest waiting time: 50 days"
    assert dialog.row_count() == 2
    assert _dialog_texts(dialog) == [
        "review.png",
        "Pending Review",
        "50",
        "old.png",
        "Unlabeled",
        "45",
    ]
    assert dialog.open_inbox_button.isEnabled()
    assert view.dataset_repository is None
    assert view.dataset_root is None
    assert view.filename is None
    # Showing again replaces the old dialog instead of stacking a second one.
    second = view.check_triage_reminder(show_if_none=False)
    app.processEvents()
    assert second is not None and second is not dialog
    assert second.isVisible()
    assert view.triage_reminder_dialog is second
    # Closing the dialog does not prune, delete or re-state anything.
    second.close()
    app.processEvents()
    assert view.triage_reminder_dialog is None
    assert _inbox_snapshot(tmp_path) == before
    assert view.dataset_root is None


def test_menu_reminder_opens_inbox_through_existing_flow(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    _make_inbox_db(tmp_path)
    before = _inbox_snapshot(tmp_path)
    opened = []
    # T31's ``open_inbox`` owns materialization/opening; the reminder only
    # asks it to run and closes itself.  Patching it keeps the test away from
    # the machine-level registry while proving the call goes through it.
    monkeypatch.setattr(
        FileSession, "open_inbox", lambda self: opened.append(True)
    )
    view.actions.triage_reminder.trigger()
    app.processEvents()
    dialog = view.triage_reminder_dialog
    assert dialog is not None and dialog.isVisible()
    dialog.open_inbox_button.click()
    app.processEvents()
    assert opened == [True]
    assert view.triage_reminder_dialog is None
    assert _inbox_snapshot(tmp_path) == before
    assert view.dataset_repository is None


def test_menu_reminder_with_inbox_but_nothing_overdue(
    window, tmp_path
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    ensure_default_inbox(work_dir=str(tmp_path))
    database = DatasetDatabase.open(inbox_db_path(str(tmp_path)))
    try:
        DatasetRepository(database).add_image("fresh.png")
    finally:
        database.close()
    before = _inbox_snapshot(tmp_path)

    view.actions.triage_reminder.trigger()
    app.processEvents()
    dialog = view.triage_reminder_dialog
    assert dialog is not None and dialog.isVisible()
    assert dialog.header_label.text() == (
        "No images have been waiting more than 30 days."
    )
    assert dialog.empty_label.isVisible()
    assert dialog.row_count() == 0
    # The inbox exists, so the operator can open it from the empty dialog.
    assert dialog.open_inbox_button.isEnabled()
    dialog.close()
    app.processEvents()
    assert _inbox_snapshot(tmp_path) == before


# ---------------------------------------------------------------------------
# Startup hook
# ---------------------------------------------------------------------------
def test_startup_reminder_runs_once_non_modally(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    _make_inbox_db(tmp_path)
    calls = []
    original = LabelingWidget.check_triage_reminder

    def spy(self, show_if_none=False):
        calls.append(show_if_none)
        return original(self, show_if_none=show_if_none)

    monkeypatch.setattr(LabelingWidget, "check_triage_reminder", spy)
    second = MainWindow(app, config=copy.deepcopy(load_template_config()))
    view = second.labeling_widget.view
    try:
        second.resize(1200, 800)
        second.show()
        assert _wait_until(
            lambda: calls == [False]
            and getattr(view, "triage_reminder_dialog", None) is not None
        )
        app.processEvents()
        assert calls == [False]
        dialog = view.triage_reminder_dialog
        assert dialog is not None
        assert dialog.isVisible()
        # Non-modal: startup returns and no modal dialog blocks the window.
        assert dialog.isModal() is False
        assert app.activeModalWidget() is None
        assert second.isVisible()
        assert dialog.header_label.text() == (
            "2 images have been waiting more than 30 days."
        )
        # A second show does not trigger a second startup check.
        second.hide()
        second.show()
        app.processEvents()
        QTest.qWait(30)
        app.processEvents()
        assert calls == [False]
        assert view.triage_reminder_dialog is dialog
        dialog.close()
        app.processEvents()
    finally:
        view.dirty = False
        second.close()
        app.removeEventFilter(view)
        second.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_startup_reminder_is_silent_without_inbox(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    calls = []
    original = LabelingWidget.check_triage_reminder

    def spy(self, show_if_none=False):
        calls.append(show_if_none)
        return original(self, show_if_none=show_if_none)

    monkeypatch.setattr(LabelingWidget, "check_triage_reminder", spy)
    second = MainWindow(app, config=copy.deepcopy(load_template_config()))
    view = second.labeling_widget.view
    try:
        second.show()
        assert _wait_until(lambda: calls == [False])
        app.processEvents()
        assert calls == [False]
        assert getattr(view, "triage_reminder_dialog", None) is None
        assert not Path(inbox_root()).exists()
        assert not Path(inbox_db_path(str(tmp_path))).exists()
        assert app.activeModalWidget() is None
    finally:
        view.dirty = False
        second.close()
        app.removeEventFilter(view)
        second.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_reminder_read_failure_is_silent_at_startup_and_reported_from_menu(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    statuses = []
    monkeypatch.setattr(
        view,
        "status",
        lambda message, delay=5000: statuses.append(message),
    )

    def broken(*args, **kwargs):
        raise RuntimeError("inbox unreadable")

    monkeypatch.setattr(triage, "inbox_reminder", broken)
    # Startup never raises or shows anything.
    assert view.check_triage_reminder(show_if_none=False) is None
    app.processEvents()
    assert statuses == []
    assert getattr(view, "triage_reminder_dialog", None) is None
    # The menu action explains the failure instead of opening an empty dialog.
    view.actions.triage_reminder.trigger()
    app.processEvents()
    assert getattr(view, "triage_reminder_dialog", None) is None
    assert statuses == [
        "Could not read review reminders: inbox unreadable"
    ]

    # An existing but unreadable / pre-v5 inbox comes back as an ``error``
    # summary: startup stays silent, the menu entry explains it and no empty
    # "nothing overdue" dialog is shown.
    statuses.clear()
    monkeypatch.setattr(
        triage,
        "inbox_reminder",
        lambda *args, **kwargs: {
            "exists": True,
            "error": "schema v4 has no image_file.state",
            "days": 30,
            "total": 0,
            "by_state": {},
            "oldest_days": None,
            "reminders": [],
        },
    )
    assert view.check_triage_reminder(show_if_none=False) is None
    app.processEvents()
    assert statuses == []
    assert getattr(view, "triage_reminder_dialog", None) is None
    view.actions.triage_reminder.trigger()
    app.processEvents()
    assert getattr(view, "triage_reminder_dialog", None) is None
    assert statuses == [
        "Could not read review reminders: schema v4 has no "
        "image_file.state"
    ]
