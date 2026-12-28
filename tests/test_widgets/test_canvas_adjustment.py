import os
import unittest

import numpy as np
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6 import QtCore, QtGui, QtTest, QtWidgets

    from anylabeling.resources import resources  # noqa: F401
    from anylabeling.views.labeling.widgets.canvas_adjustment import (
        BrightnessContrastProcessor,
        CanvasAdjustmentWidget,
    )

    PYQT_AVAILABLE = True
except Exception:
    PYQT_AVAILABLE = False


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for canvas adjustment tests"
)
class TestCanvasAdjustmentWidget(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
            []
        )

    def setUp(self):
        self.widget = CanvasAdjustmentWidget()
        self.widget.show()
        self.app.processEvents()

    def tearDown(self):
        self.widget.close()
        self.widget.deleteLater()
        self.app.processEvents()

    def test_defaults_and_tooltips_describe_adjustment_targets(self):
        self.assertEqual(self.widget.opacity_slider.value(), 100)
        self.assertIn("fills", self.widget.opacity_slider.toolTip())
        self.assertIn("Outlines", self.widget.opacity_slider.toolTip())
        self.assertEqual(self.widget.opacity_value_label.text(), "100%")
        self.assertIn("image", self.widget.brightness_slider.toolTip())
        self.assertIn("image", self.widget.contrast_slider.toolTip())

    def test_checked_review_controls_are_removed(self):
        """T29 Batch 3c: the adjustment panel no longer hosts review status."""

        self.assertFalse(hasattr(self.widget, "status_changed"))
        self.assertFalse(hasattr(self.widget, "status_buttons"))
        self.assertFalse(hasattr(self.widget, "set_status"))

    def test_toggle_collapses_to_button_and_restores_content(self):
        geometry_spy = QtTest.QSignalSpy(self.widget.geometry_changed)
        expanded_size = self.widget.sizeHint()

        self.widget.toggle_button.click()
        self.app.processEvents()

        self.assertTrue(self.widget.content_widget.isHidden())
        self.assertTrue(self.widget.toggle_button.isVisible())
        self.assertTrue(self.widget.property("collapsed"))
        margins = self.widget.layout().contentsMargins()
        self.assertEqual(
            self.widget.sizeHint().width(),
            self.widget.toggle_button.width()
            + margins.left()
            + margins.right(),
        )
        self.assertEqual(
            self.widget.sizeHint().height(),
            self.widget.toggle_button.height()
            + margins.top()
            + margins.bottom(),
        )
        self.assertEqual(len(geometry_spy), 1)
        self.assertIn("Expand", self.widget.toggle_button.toolTip())

        self.widget.toggle_button.click()
        self.app.processEvents()

        self.assertTrue(self.widget.content_widget.isVisible())
        self.assertFalse(self.widget.property("collapsed"))
        self.assertEqual(self.widget.sizeHint(), expanded_size)
        self.assertIn("Collapse", self.widget.toggle_button.toolTip())

    def test_brightness_contrast_updates_are_throttled(self):
        signal_spy = QtTest.QSignalSpy(self.widget.brightness_contrast_changed)

        self.widget.brightness_slider.setValue(51)
        self.widget.brightness_slider.setValue(52)
        self.widget.brightness_slider.setValue(53)

        self.assertEqual(len(signal_spy), 0)
        # The single-shot timer is 33 ms; leave enough headroom for the event
        # loop to deliver it on a loaded CI machine (43 ms was flaky).
        QtTest.QTest.qWait(self.widget.BC_UPDATE_INTERVAL_MS + 40)
        self.assertEqual(len(signal_spy), 1)
        self.assertEqual(list(signal_spy[0]), [53, 50])

    def test_programmatic_update_cancels_pending_adjustment(self):
        signal_spy = QtTest.QSignalSpy(self.widget.brightness_contrast_changed)

        self.widget.brightness_slider.setValue(51)
        self.widget.set_brightness_contrast(60, 70)
        QtTest.QTest.qWait(self.widget.BC_UPDATE_INTERVAL_MS + 10)

        self.assertEqual(len(signal_spy), 0)
        self.assertEqual(self.widget.brightness_value_label.text(), "1.20")
        self.assertEqual(self.widget.contrast_value_label.text(), "1.40")

    def test_review_radios_are_exclusive_horizontal_and_follow_state(self):
        radios = self.widget.review_radios
        self.assertEqual(
            [
                radios[key].text()
                for key in ("approve", "reject", "submit", "reopen")
            ],
            ["Approve", "Reject", "Submit", "Labeling"],
        )
        self.assertTrue(self.widget.review_group.exclusive())
        # All four buttons share one horizontal row.
        ys = {
            radio.mapTo(self.widget, QtCore.QPoint(0, 0)).y()
            for radio in radios.values()
        }
        self.assertEqual(len(ys), 1)
        xs = [
            radio.mapTo(self.widget, QtCore.QPoint(0, 0)).x()
            for radio in radios.values()
        ]
        self.assertEqual(xs, sorted(xs))

        # fork.128: all four radios are direct status choices and stay enabled
        # for every state; the checked one only reflects the current state.
        for state, checked in (
            ("labeling", "reopen"),
            ("review", "submit"),
            ("finalized", "approve"),
            ("rejected", "reject"),
        ):
            self.widget.set_review_state(state)
            self.assertEqual(self._checked_review_action(), checked, state)
            self.assertTrue(
                all(radio.isEnabled() for radio in radios.values()), state
            )

        # Optional explicit gating is still honoured when a caller passes
        # allowed actions (kept for tests/backward compatibility).
        self.widget.set_review_state("labeling", ("submit",))
        self.assertEqual(self._checked_review_action(), "reopen")
        self.assertTrue(radios["submit"].isEnabled())
        self.assertFalse(radios["approve"].isEnabled())
        self.assertFalse(radios["reject"].isEnabled())

        # unlabeled has no checked radio, but every choice is enabled so an
        # image without annotations can still be reviewed directly.
        self.widget.set_review_state("unlabeled")
        self.assertEqual(self._checked_review_action(), "")
        self.assertFalse(any(radio.isChecked() for radio in radios.values()))
        self.assertTrue(all(radio.isEnabled() for radio in radios.values()))

    def test_review_radio_click_emits_for_a_new_choice(self):
        radios = self.widget.review_radios
        spy = QtTest.QSignalSpy(self.widget.review_action_requested)
        self.widget.set_review_state("review")

        # Clicking the already-checked radio does nothing.
        radios["submit"].click()
        self.assertEqual(len(spy), 0)
        self.assertTrue(radios["submit"].isChecked())

        radios["reject"].click()
        self.assertEqual(len(spy), 1)
        self.assertEqual(spy[0][0], "reject")

        # In a real window the host resyncs after the transition; emulate the
        # resulting state and verify the next choice is emitted (direct
        # selection: Approve is enabled from rejected too).
        self.widget.set_review_state("rejected")
        radios["submit"].click()
        self.assertEqual(len(spy), 2)
        self.assertEqual(spy[1][0], "submit")
        radios["approve"].click()
        self.assertEqual(len(spy), 3)
        self.assertEqual(spy[2][0], "approve")

    def _checked_review_action(self):
        for action, radio in self.widget.review_radios.items():
            if radio.isChecked():
                return action
        return ""


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for brightness/contrast tests"
)
class TestBrightnessContrastProcessor(unittest.TestCase):

    def test_adjusts_16_bit_grayscale_image(self):
        for brightness, contrast in ((60, 50), (50, 60)):
            with self.subTest(brightness=brightness, contrast=contrast):
                processor = BrightnessContrastProcessor()
                image = Image.fromarray(
                    np.array([[0, 1024], [32768, 65535]], dtype=np.uint16)
                )

                processor.update_image(image)
                adjusted = processor.adjust(brightness, contrast)

                self.assertFalse(adjusted.isNull())
                self.assertEqual(
                    adjusted.format(), QtGui.QImage.Format.Format_Grayscale16
                )
                self.assertIsNotNone(processor._grayscale16_data)
                self.assertIsNotNone(processor._grayscale16_mean)

    def test_clear_image_releases_image_resources(self):
        processor = BrightnessContrastProcessor()
        image = Image.fromarray(
            np.array([[0, 1024], [32768, 65535]], dtype=np.uint16)
        )
        processor.update_image(image)

        processor.clear_image()

        self.assertIsNone(processor.img)
        self.assertIsNone(processor._grayscale16_data)
        self.assertIsNone(processor._grayscale16_mean)
        self.assertIsNone(processor._grayscale16_qimage_data)


if __name__ == "__main__":
    unittest.main()
