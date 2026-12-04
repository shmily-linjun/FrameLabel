"""Ultralytics training window factory (T18 2b).

The window is the shared
:class:`~anylabeling.views.training.training_window.TrainingWindow`; the YOLO
config page lives in ``ultralytics_page`` and the framework wiring in
``ultralytics_controller``.  This module keeps the public ``UltralyticsDialog``
name so existing imports keep working.
"""

from ...services.auto_training.ultralytics.config import (
    DEFAULT_WINDOW_SIZE,
    get_settings_config_path,
)
from .ultralytics_controller import (
    UltralyticsController,
    UltralyticsTrainingWindow,
)


def UltralyticsDialog(parent=None):
    """Build the shell with the Ultralytics config page and controller."""

    window = UltralyticsTrainingWindow(
        UltralyticsController(),
        settings_path=get_settings_config_path(),
        parent=parent,
    )
    window.setMinimumSize(*DEFAULT_WINDOW_SIZE)
    return window


__all__ = ["UltralyticsDialog"]
