"""Tests for the reusable frameless window module (M1/M2)."""

import ctypes
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6 import QtCore, QtGui, QtWidgets

    from anylabeling.widgets.frameless import (
        FramelessTheme,
        FramelessWindow,
        TitleButton,
    )
    from anylabeling.widgets.frameless import hit_test, window_state

    PYQT_AVAILABLE = True
except Exception:  # noqa: BLE001 - optional Qt dependency
    PYQT_AVAILABLE = False


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for frameless window tests"
)
class TestHitTest(unittest.TestCase):
    def test_edges(self):
        self.assertEqual(
            hit_test.edges_at(0, 0, 100, 100, 6), ("left", "top")
        )
        self.assertEqual(
            hit_test.edges_at(99, 50, 100, 100, 6), ("right",)
        )
        self.assertEqual(hit_test.edges_at(50, 99, 100, 100, 6), ("bottom",))
        self.assertEqual(hit_test.edges_at(50, 50, 100, 100, 6), ())

    def test_disabled_margin(self):
        self.assertEqual(hit_test.edges_at(0, 0, 100, 100, 0), ())

    def test_windows_codes(self):
        self.assertEqual(
            hit_test.hit_test_code(0, 0, 100, 100, 6), hit_test.HTTOPLEFT
        )
        self.assertEqual(
            hit_test.hit_test_code(99, 99, 100, 100, 6),
            hit_test.HTBOTTOMRIGHT,
        )
        self.assertEqual(
            hit_test.hit_test_code(50, 50, 100, 100, 6), hit_test.HTCLIENT
        )


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for frameless window tests"
)
class TestWindowState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or (
            QtWidgets.QApplication([])
        )
        cls.screen = QtWidgets.QApplication.primaryScreen()

    def test_clamp_keeps_visible_geometry(self):
        visible = self.screen.availableGeometry()
        rect = QtCore.QRect(visible.x() + 10, visible.y() + 10, 200, 120)
        clamped = window_state.clamp_geometry(rect, [self.screen])
        self.assertEqual(clamped, rect)

    def test_clamp_moves_offscreen_geometry(self):
        rect = QtCore.QRect(-9000, -9000, 200, 120)
        clamped = window_state.clamp_geometry(rect, [self.screen])
        self.assertTrue(self.screen.availableGeometry().intersects(clamped))

    def test_mode_helpers(self):
        restore = window_state.next_mode_after_restore
        self.assertEqual(restore("maximized"), "maximized")
        self.assertEqual(restore("normal"), "normal")


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for frameless window tests"
)
class TestFramelessTheme(unittest.TestCase):
    def test_defaults_are_complete(self):
        theme = FramelessTheme.from_mapping({})
        self.assertTrue(theme.titlebar_bg)
        self.assertTrue(theme.close_hover)
        self.assertGreater(theme.title_height, 0)

    def test_mapping_is_applied(self):
        theme = FramelessTheme.from_mapping(
            {
                "background_secondary": "#111111",
                "text": "#eeeeee",
                "surface_hover": "#222222",
                "primary": "#123456",
                "error": "#ff0000",
            }
        )
        self.assertEqual(theme.titlebar_bg, "#111111")
        self.assertEqual(theme.titlebar_text, "#eeeeee")
        self.assertEqual(theme.menubar_item_hover, "#222222")
        self.assertEqual(theme.button_primary, "#123456")
        self.assertEqual(theme.close_hover, "#ff0000")
        self.assertIn("#111111", theme.stylesheet())


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for frameless window tests"
)
class TestFramelessWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or (
            QtWidgets.QApplication([])
        )

    def tearDown(self):
        if getattr(self, "window", None) is not None:
            self.window.close()
            self.window.deleteLater()
            self.window = None

    def _make_window(self, frameless=True):
        window = FramelessWindow(frameless=frameless)
        window.setCentralWidget(QtWidgets.QLabel("content"))
        window.add_menu("File").addAction("item")
        window.add_menu("Edit").addAction("item")
        window.resize(500, 300)
        self.window = window
        return window

    def test_frameless_mode_structure(self):
        window = self._make_window(True)
        self.assertTrue(window.frameless)
        self.assertIs(window.menuBar(), window.menu_bar)
        self.assertIsNotNone(window.title_bar)
        self.assertIs(window.menu_bar.parent(), window.title_bar)
        self.assertEqual(window.menu_bar.menu_titles(), ["File", "Edit"])

    def test_native_mode_structure(self):
        window = self._make_window(False)
        self.assertFalse(window.frameless)
        self.assertIsNone(window.title_bar)
        self.assertIs(window.menuBar(), window.menu_bar)
        self.assertIs(window.menu_bar.parent(), window)

    def test_center_widget_sits_in_the_middle(self):
        window = self._make_window(True)
        window.resize(900, 300)
        window.show()
        self.app.processEvents()
        chip = QtWidgets.QPushButton("Chip", window)
        window.add_center_widget(chip, key="dataset")
        self.app.processEvents()
        bar = window.title_bar
        bar._position_center_widget()
        centre = chip.geometry().center().x()
        self.assertLessEqual(abs(centre - bar.width() // 2), bar.width() // 6)
        self.assertLess(
            chip.geometry().right(), bar.minimize_button.geometry().left()
        )

    def test_title_button_add_and_remove(self):
        window = self._make_window(True)
        clicked = []
        window.add_title_button(
            TitleButton(
                key="login",
                text="Login",
                on_clicked=lambda: clicked.append(1),
            )
        )
        button = window.title_button("login")
        self.assertIsNotNone(button)
        button.click()
        self.assertEqual(clicked, [1])
        window.remove_title_button("login")
        self.assertIsNone(window.title_button("login"))

    def test_menu_visibility_signal(self):
        window = self._make_window(True)
        seen = []
        window.menu_visibility_changed.connect(seen.append)
        window.set_menu_visible("Edit", False)
        self.assertFalse(window.menu_visibility_state()["Edit"])
        self.assertEqual(seen[-1]["Edit"], False)
        window.restore_menu_visibility({"Edit": True})
        self.assertTrue(window.menu_visibility_state()["Edit"])

    def test_title_bar_context_menu_toggles_menus(self):
        window = self._make_window(True)
        menu = window.title_bar.build_context_menu()
        texts = [action.text() for action in menu.actions()]
        self.assertIn("Menus", texts)
        submenu = next(
            action.menu()
            for action in menu.actions()
            if action.menu() is not None
        )
        self.assertEqual(
            len(submenu.actions()), len(window.menu_bar.top_level_menus())
        )
        submenu.actions()[1].trigger()
        self.assertFalse(window.menu_bar.visibility_state()["Edit"])

    def test_display_title_is_independent_from_window_title(self):
        window = self._make_window(True)
        window.set_display_title("Host App")
        window.setWindowTitle("Host App - C:/data/a.png [1/2]")
        self.assertEqual(
            window.title_bar.title_label.toolTip(), "Host App"
        )

    def test_default_application_icon_is_used(self):
        previous = self.app.windowIcon()
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtGui.QColor("#336699"))
        self.app.setWindowIcon(QtGui.QIcon(pixmap))
        try:
            window = self._make_window(True)
            self.assertFalse(window.title_bar.icon_label.isHidden())
        finally:
            self.app.setWindowIcon(previous)

    def test_native_event_never_calls_super(self):
        """Regression for fork.7: calling super() re-enters and crashes."""
        window = self._make_window(True)
        original = QtWidgets.QMainWindow.nativeEvent

        def explode(_self, *_args):
            raise AssertionError("nativeEvent must not call super()")

        QtWidgets.QMainWindow.nativeEvent = explode
        try:
            if sys.platform == "win32":
                from ctypes import wintypes

                message = wintypes.MSG()
                result = window.nativeEvent(
                    b"windows_generic_MSG", ctypes.addressof(message)
                )
            else:
                result = window.nativeEvent(b"windows_generic_MSG", 0)
        finally:
            QtWidgets.QMainWindow.nativeEvent = original
        self.assertEqual(result, (False, 0))

    def test_getminmaxinfo_is_not_overridden(self):
        """Regression for fork.21: do not touch ``WM_GETMINMAXINFO``.

        Overriding ``ptMaxSize``/``ptMaxPosition`` made a window on a 200%
        secondary monitor maximize onto the primary screen and left a wrong
        restore geometry; Qt/Windows already maximize to the work area.
        """
        if sys.platform != "win32":
            self.skipTest("Windows-only native message")
        from ctypes import wintypes

        window = self._make_window(True)
        message = wintypes.MSG()
        message.message = 0x0024  # WM_GETMINMAXINFO
        result = window.nativeEvent(
            b"windows_generic_MSG", ctypes.addressof(message)
        )
        self.assertEqual(result, (False, 0))

    def test_native_hit_test_returns_none_without_a_native_handle(self):
        """The physical-coordinate hit test must fail safe, never crash."""
        window = self._make_window(True)
        try:
            result = window._native_hit_test(0)
        except Exception as error:  # noqa: BLE001 - must not raise
            self.fail(f"_native_hit_test raised {type(error).__name__}")
        if sys.platform == "win32":
            self.assertIn(result, (None, 1, 10, 11, 12, 13, 14, 15, 16, 17))

    def test_fullscreen_toggle_restores_window(self):
        window = self._make_window(True)
        window.show()
        self.app.processEvents()
        window.toggle_fullscreen()
        self.app.processEvents()
        self.assertTrue(window.isFullScreen())
        window.toggle_fullscreen()
        self.app.processEvents()
        self.assertFalse(window.isFullScreen())

    def test_window_buttons_paint_the_hover_and_pressed_background(self):
        """fork.93: the window controls must react to hover.

        ``WindowButton.paintEvent`` used to draw only the glyph, so the QSS
        ``:hover``/``:pressed`` background was never painted and the three
        caption buttons looked dead.
        """

        window = self._make_window(True)
        window.show()
        self.app.processEvents()
        theme = window.title_bar._theme

        def pixel(button):
            return button.grab().toImage().pixelColor(3, 3)

        minimize = window.title_bar.minimize_button
        self.assertEqual(pixel(minimize).alpha(), 0)
        QtWidgets.QApplication.sendEvent(
            minimize,
            QtGui.QEnterEvent(
                QtCore.QPointF(10, 10),
                QtCore.QPointF(10, 10),
                QtCore.QPointF(10, 10),
            ),
        )
        self.app.processEvents()
        hovered = pixel(minimize)
        self.assertEqual(hovered.alpha(), 255)
        self.assertEqual(
            hovered.name().lower(), theme.button_bg_hover.lower()
        )
        minimize.setDown(True)
        self.app.processEvents()
        self.assertEqual(
            pixel(minimize).name().lower(), theme.button_bg_pressed.lower()
        )
        minimize.setDown(False)

        close = window.title_bar.close_button
        QtWidgets.QApplication.sendEvent(
            close,
            QtGui.QEnterEvent(
                QtCore.QPointF(10, 10),
                QtCore.QPointF(10, 10),
                QtCore.QPointF(10, 10),
            ),
        )
        self.app.processEvents()
        self.assertEqual(
            pixel(close).name().lower(), theme.close_hover.lower()
        )


if __name__ == "__main__":
    unittest.main()
