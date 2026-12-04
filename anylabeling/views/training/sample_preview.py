"""Training artifact preview shared by every framework (T18/2a).

The Ultralytics window used to show six thumbnails of the run folder (batch
mosaics, PR/F1 curves, results.png).  That is a generic "look at what this run
produced" need, not a YOLO feature, so it lives in the shell and each framework
only lists candidate images.

Clicking a thumbnail asks the labeling window to open it.
"""

import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from anylabeling.views.labeling.utils.style import FONT_SMALL, qss_font

_THUMBNAIL_SIZE = 150
_DEFAULT_SLOTS = 6


class _Thumbnail(QLabel):
    clicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._path = ""
        self.setFixedSize(_THUMBNAIL_SIZE, _THUMBNAIL_SIZE)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self.setStyleSheet(qss_font(FONT_SMALL))
        self.setText(self.tr("No image"))

    def set_path(self, path):
        self._path = path
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if path
            else Qt.CursorShape.ArrowCursor
        )

    def mousePressEvent(self, event):  # noqa: N802 - Qt naming
        if self._path:
            self.clicked.emit(self._path)
        super().mousePressEvent(event)


class TrainingPreview(QWidget):
    """Horizontal strip of run-artifact thumbnails."""

    image_activated = pyqtSignal(str)

    def __init__(self, parent=None, slots=_DEFAULT_SLOTS):
        super().__init__(parent)
        self._slots = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel(self.tr("Sample preview"))
        title.setStyleSheet(qss_font(FONT_SMALL))
        layout.addWidget(title)

        self._row = QWidget()
        self._row_layout = QHBoxLayout(self._row)
        self._row_layout.setSpacing(10)
        self._row_layout.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._scroll.setWidget(self._row)
        layout.addWidget(self._scroll)
        self._labels = []
        self._ensure_slots(slots)
        self.setVisible(False)

    def _ensure_slots(self, count):
        while self._slots < count:
            label = _Thumbnail()
            label.clicked.connect(self.image_activated)
            self._labels.append(label)
            self._row_layout.addWidget(label)
            self._slots += 1

    def set_images(self, paths):
        """Show ``paths``; empty slots keep a "No image" placeholder."""

        paths = [
            path
            for path in (paths or [])
            if path and os.path.isfile(path)
        ]
        self._ensure_slots(max(_DEFAULT_SLOTS, len(paths)))
        for index, label in enumerate(self._labels):
            path = paths[index] if index < len(paths) else ""
            label.set_path(path)
            if not path:
                label.clear()
                label.setText(self.tr("No image"))
                label.setToolTip("")
                continue
            pixmap = QPixmap(path)
            if pixmap.isNull():
                label.clear()
                label.setText(self.tr("No image"))
                label.setToolTip("")
                label.set_path("")
                continue
            label.setPixmap(
                pixmap.scaled(
                    _THUMBNAIL_SIZE,
                    _THUMBNAIL_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            label.setText("")
            label.setToolTip(os.path.basename(path))
        self.setVisible(bool(paths))

    def clear(self):
        self.set_images([])
        self.setVisible(False)
