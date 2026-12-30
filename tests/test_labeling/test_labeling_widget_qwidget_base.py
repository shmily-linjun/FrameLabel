"""T34 regression tests: LabelingWidget inherits QWidget, not LabelDialog."""

from __future__ import annotations

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401 - register Qt icons
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.label_wrapper import LabelingWrapper
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.widgets.label_dialog import LabelDialog

# Custom methods that previously leaked from LabelDialog onto LabelingWidget.
LEAKED_METHOD_SAMPLE = (
    "pop_up",
    "validate",
    "label_double_clicked",
    "label_clicked",
    "set_category_order",
    "set_dataset_labels",
    "add_label_history",
    "get_flags",
    "set_flags",
)


@pytest.fixture
def wrapper(tmp_path, monkeypatch):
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
    # Production chain: MainWindow(menuBar) <- LabelingWrapper -> LabelingWidget;
    # LW.menu() calls self.parent.parent.menuBar() (wrapper.parent -> QMainWindow).
    outer = QtWidgets.QMainWindow()
    w = LabelingWrapper(outer, config=copy.deepcopy(load_template_config()))
    w._test_outer = outer
    w.resize(1000, 700)
    w.show()
    app.processEvents()
    yield w
    view = w.view
    view.dirty = False
    if getattr(view, "evaluation_panel", None) is not None:
        view.evaluation_panel.shutdown()
    view.closeEvent(QtGui.QCloseEvent())
    w.deleteLater()
    outer.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


def test_mro_uses_qwidget_not_labeldialog_or_qdialog():
    assert LabelingWidget.__bases__ == (QtWidgets.QWidget,)
    assert issubclass(LabelingWidget, QtWidgets.QWidget)
    assert not issubclass(LabelingWidget, LabelDialog)
    assert LabelDialog not in LabelingWidget.__mro__
    assert QtWidgets.QDialog not in LabelingWidget.__mro__


def test_instance_has_no_leaked_methods_and_child_dialog_intact(wrapper):
    lw = wrapper.view
    assert isinstance(lw, QtWidgets.QWidget)
    assert not isinstance(lw, QtWidgets.QDialog)
    for name in LEAKED_METHOD_SAMPLE:
        assert not hasattr(lw, name), f"leaked method still present: {name}"
    assert not hasattr(lw, "exec")
    assert not hasattr(lw, "accept")

    # The real label-editing child dialog composition is untouched.
    assert isinstance(lw.label_dialog, LabelDialog)
    for name in ("pop_up", "validate", "set_category_order"):
        assert hasattr(lw.label_dialog, name)
    assert lw.label_dialog.pop_up.__self__ is lw.label_dialog
    assert lw.parentWidget() is wrapper


def test_super_init_parent_sets_qt_parent_immediately(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    monkeypatch.setattr(
        app_config,
        "current_config_file",
        str(tmp_path / "config.yaml"),
    )
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    # LW expects parent to be a LabelingWrapper whose .parent has menuBar().
    outer = QtWidgets.QMainWindow()
    parent = LabelingWrapper(outer, config=copy.deepcopy(load_template_config()))
    lw = LabelingWidget(parent=parent, config=copy.deepcopy(load_template_config()))
    try:
        # Direct constructor (no addWidget/layout yet): parent must already be set
        # by super().__init__(parent).
        assert lw.parentWidget() is parent
        assert isinstance(lw, QtWidgets.QWidget)
        assert not isinstance(lw, QtWidgets.QDialog)
    finally:
        lw.dirty = False
        lw.evaluation_panel.shutdown()
        lw.closeEvent(QtGui.QCloseEvent())
        lw.deleteLater()
        parent.deleteLater()
        outer.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        app.processEvents()


def test_keypress_escape_and_super_paths_work_without_dialog_base(wrapper):
    lw = wrapper.view
    # Escape cancels edit_brush_mode via LW's own branch and accepts event.
    lw.actions.edit_brush_mode.setChecked(True)
    esc = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        Qt.Key.Key_Escape,
        Qt.KeyboardModifier.NoModifier,
    )
    lw.keyPressEvent(esc)
    assert esc.isAccepted()
    assert not lw.actions.edit_brush_mode.isChecked()

    # Non-Escape keys delegate to super().keyPressEvent (QWidget) without error.
    a_key = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        Qt.Key.Key_A,
        Qt.KeyboardModifier.NoModifier,
    )
    lw.keyPressEvent(a_key)

    # Direct Delete reaching keyPressEvent is no longer swallowed by
    # LabelDialog.keyPressEvent's linking_list branch; it forwards cleanly.
    delete_key = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        Qt.Key.Key_Delete,
        Qt.KeyboardModifier.NoModifier,
    )
    lw.keyPressEvent(delete_key)
    # QWidget.keyPressEvent ignores unhandled keys (event.isAccepted() False);
    # previously LabelDialog.keyPressEvent swallowed Delete without ignore().
    assert not delete_key.isAccepted()


def test_labeling_wrapper_close_and_qwidget_lifecycle(wrapper):
    lw = wrapper.view
    lw.dirty = False
    # wrapper.close() triggers QCloseEvent -> LabelingWrapper.closeEvent ->
    # LabelingWidget.closeEvent and returns True when accepted.
    assert wrapper.close() is True
    app = QtWidgets.QApplication.instance()
    app.processEvents()

# -- T37: fixed FileSession instance + host Protocol contracts ----------------

FS_PRIVATE_WHITELIST = frozenset({'_should_restore_navigator', '_refresh_statistics_if_visible', '_ensure_operator', '_no_selection_slot', '_invalidate_tag_library', '_restore_shape_locks', '_apply_dataset_access_mode', '_refresh_attribution_display', '_operator_edit_allowed', '_refresh_tag_library_if_visible', '_file_path_at', '_config', '_content_signature_now', '_clear_file_list', '_position_canvas_adjustment', '_cursor_position', '_dataset_center_window'})
FLC_PRIVATE_WHITELIST = frozenset({'_refresh_statistics_if_visible', '_tag_library_entries', '_no_selection_slot', '_ensure_operator', '_invalidate_tag_library', '_refresh_tag_library', '_on_batch_tags_persisted', '_ui_scale', '_config'})
AE_PRIVATE_WHITELIST = frozenset({'_refresh_shape_filters', '_relation_data_for_shapes', '_refresh_statistics_if_visible', '_no_selection_slot', '_on_tags_persisted', '_get_rgb_by_label', '_config', '_runtime_shape_color_shift', '_update_file_row_after_save', '_prepare_attribution', '_update_shape_color'})


def test_file_session_is_single_stable_instance_and_delegates_reuse_it(
    wrapper, monkeypatch
):
    from anylabeling.views.labeling.file_session import FileSession

    view = wrapper.view
    session = view.file_session
    assert isinstance(session, FileSession)
    assert session.host is view
    assert view.file_session is session

    # Instance-level patch on the shared session object proves delegates use
    # this exact instance rather than constructing temporary FileSession(self).
    calls = []
    sentinel = object()

    def fake_load_file(filename):
        calls.append(("load_file", filename))
        return sentinel

    def fake_register(directory):
        calls.append(("register", directory))
        return sentinel

    monkeypatch.setattr(session, "load_file", fake_load_file)
    monkeypatch.setattr(session, "_register_dataset", fake_register)
    assert view.load_file("some/image.png") is sentinel
    assert view.register_dataset("some/dir") is sentinel
    assert calls == [
        ("load_file", "some/image.png"),
        ("register", "some/dir"),
    ]

    # Property delegate (`image_list`) must also read from the same instance.
    property_owners = []

    def fake_image_list(self):
        property_owners.append(self)
        return ["img1", "img2"]

    monkeypatch.setattr(
        FileSession, "image_list", property(fake_image_list)
    )
    assert view.image_list == ["img1", "img2"]
    assert property_owners == [session]

    # Persistent session field state stays on the same object across accesses.
    marker = object()
    view.file_session._import_runner = marker
    assert session._import_runner is marker
    view.file_session._import_runner = None


def test_host_protocols_public_and_internal_contracts_match_real_host(wrapper):
    import inspect
    from typing import Protocol, get_type_hints

    from anylabeling.views.labeling import host_protocols as hp
    from anylabeling.views.labeling.annotation_editor import AnnotationEditor
    from anylabeling.views.labeling.file_session import FileSession
    from anylabeling.views.labeling.file_list.controller import FileListController

    lw = wrapper.view
    dir_names = set(dir(lw))
    triples = [
        (
            hp.FileSessionHostProtocol,
            hp.FileSessionInternalHostProtocol,
            FS_PRIVATE_WHITELIST,
            76,
            FileSession,
            "FileSessionInternalHostProtocol",
        ),
        (
            hp.FileListControllerHostProtocol,
            hp.FileListControllerInternalHostProtocol,
            FLC_PRIVATE_WHITELIST,
            29,
            FileListController,
            "FileListControllerInternalHostProtocol",
        ),
        (
            hp.AnnotationEditorHostProtocol,
            hp.AnnotationEditorInternalHostProtocol,
            AE_PRIVATE_WHITELIST,
            23,
            AnnotationEditor,
            "AnnotationEditorInternalHostProtocol",
        ),
    ]
    for pub_p, int_p, whitelist, min_pub, ctrl_cls, expected_ann in triples:
        pub_keys = set(get_type_hints(pub_p))
        int_keys = set(get_type_hints(int_p))
        priv_keys = int_keys - pub_keys

        # Public protocols expose zero private members.
        assert all(not k.startswith("_") for k in pub_keys)
        assert len(pub_keys) >= min_pub
        assert pub_keys.issubset(int_keys)
        assert priv_keys and all(k.startswith("_") for k in priv_keys)
        # Ratchet: private whitelist may only shrink, never grow.
        assert priv_keys <= whitelist, (
            f"new private host dependency not allowed: {priv_keys - whitelist}"
        )
        # Every non-lazy protocol member exists on a fresh LabelingWidget;
        # only documented lazy/injected attributes may be absent before use.
        missing = {k for k in int_keys if k not in dir_names}
        lazy_injected = {
            "_dataset_center_window",
            "_should_restore_navigator",
            "dataset_registry",
            "training_lineage_dialog",
            "triage_reminder_dialog",
        }
        assert missing <= lazy_injected, (
            f"host protocol members missing on LW: {sorted(missing)}"
        )

        param = inspect.signature(ctrl_cls.__init__).parameters["host"]
        assert param.annotation == expected_ann

    # LabelingWidget itself is still a QWidget (not a Protocol subclass).
    assert LabelingWidget.__bases__ == (QtWidgets.QWidget,)
    assert Protocol not in LabelingWidget.__mro__
