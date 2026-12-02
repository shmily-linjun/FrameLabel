"""Typography tokens and the hardcoded font-size ratchet.

The interface scale is applied through ``scaled_px()``/``qss_font()`` so a
panel does not need hand tuning when the window size changes.  The ratchet
test stops new ``font-size: 13px`` literals from creeping back in: convert a
panel to the tokens and lower the baseline.
"""

import os
import re
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[2]
VIEWS = ROOT / "anylabeling" / "views"
LITERAL_FONT_SIZE = re.compile(r"font-size:\s*\d+px")

#: Baseline after the fork.81 token layer.  Lower it when converting files;
#: never raise it.
MAX_HARDCODED_FONT_SIZES = 136

try:
    from PyQt6 import QtWidgets

    from anylabeling.views.labeling.utils import style as style_module

    PYQT_AVAILABLE = True
except Exception:  # noqa: BLE001 - optional Qt dependency
    PYQT_AVAILABLE = False


class TestFontTokens(unittest.TestCase):
    def test_token_order(self):
        tokens = [
            style_module.FONT_CAPTION,
            style_module.FONT_SMALL,
            style_module.FONT_BODY,
            style_module.FONT_TITLE,
            style_module.FONT_LARGE,
            style_module.FONT_NAV,
            style_module.FONT_HEADING,
            style_module.FONT_DISPLAY,
        ]
        self.assertEqual(tokens, sorted(tokens))
        self.assertEqual(len(set(tokens)), len(tokens))

    def test_hardcoded_font_sizes_do_not_grow(self):
        offenders = []
        for path in VIEWS.rglob("*.py"):
            for index, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                if LITERAL_FONT_SIZE.search(line):
                    offenders.append(
                        f"{path.relative_to(ROOT)}:{index}"
                    )
        self.assertLessEqual(
            len(offenders),
            MAX_HARDCODED_FONT_SIZES,
            "New hardcoded `font-size: Npx` found; use "
            "`qss_font(FONT_*)` from utils/style.py instead:\n  "
            + "\n  ".join(offenders[:15]),
        )

    def test_training_views_have_no_hardcoded_font_sizes(self):
        """The training UI (reused by RF-DETR) must stay on the tokens."""
        offenders = []
        for path in (VIEWS / "training").rglob("*.py"):
            for index, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                if LITERAL_FONT_SIZE.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{index}")
        self.assertEqual(offenders, [], "Training views still hardcode sizes")


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for typography token tests"
)
class TestScaledFontHelpers(unittest.TestCase):
    def setUp(self):
        self.app = QtWidgets.QApplication.instance() or (
            QtWidgets.QApplication([])
        )
        self._previous = getattr(
            self.app, "_xanylabeling_ui_scale", None
        )

    def tearDown(self):
        if self._previous is None:
            try:
                del self.app._xanylabeling_ui_scale
            except AttributeError:
                pass
        else:
            self.app._xanylabeling_ui_scale = self._previous

    def test_scaled_px_follows_interface_scale(self):
        self.app._xanylabeling_ui_scale = 1.0
        self.assertEqual(style_module.scaled_px(12), 12)
        self.app._xanylabeling_ui_scale = 1.25
        self.assertEqual(style_module.scaled_px(12), 15)
        self.app._xanylabeling_ui_scale = 1.5
        self.assertEqual(style_module.scaled_px(12), 18)

    def test_scaled_px_clamps_extreme_scales(self):
        self.app._xanylabeling_ui_scale = 12.0
        self.assertEqual(style_module.scaled_px(10), 20)
        self.app._xanylabeling_ui_scale = 0.01
        self.assertEqual(style_module.scaled_px(10), 5)

    def test_qss_font_includes_weight(self):
        self.app._xanylabeling_ui_scale = 1.0
        self.assertEqual(
            style_module.qss_font(style_module.FONT_TITLE),
            "font-size: 13px;",
        )
        self.assertEqual(
            style_module.qss_font(style_module.FONT_TITLE, weight=600),
            "font-size: 13px; font-weight: 600;",
        )
