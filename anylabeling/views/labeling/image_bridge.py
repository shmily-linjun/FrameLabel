"""QImage → numpy bridge for the view/controller layer.

Kept outside ``utils/`` so importing the model manager does not execute the
large ``utils/__init__`` re-export surface (which imports the widgets package
and would create a model_manager ↔ auto_labeling ↔ utils cycle).
"""

from __future__ import annotations

import cv2
import numpy as np
import qimage2ndarray
from PyQt6.QtGui import QImage


def qt_image_to_rgb_array(qt_img: QImage) -> np.ndarray:
    """Convert an in-memory QImage to a uint8 RGB numpy array."""

    if qt_img.format() in (
        QImage.Format.Format_RGB32,
        QImage.Format.Format_ARGB32,
        QImage.Format.Format_ARGB32_Premultiplied,
    ):
        cv_image = qimage2ndarray.rgb_view(qt_img)
    else:
        cv_image = qimage2ndarray.raw_view(qt_img)
    if cv_image.dtype != np.uint8:
        cv2.normalize(cv_image, cv_image, 0, 255, cv2.NORM_MINMAX)
        cv_image = np.array(cv_image, dtype=np.uint8)
    if cv_image.ndim == 2 or cv_image.shape[2] == 1:
        cv_image = cv2.merge([cv_image, cv_image, cv_image])
    return cv_image


__all__ = ["qt_image_to_rgb_array"]
