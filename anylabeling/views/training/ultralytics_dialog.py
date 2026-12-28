"""Ultralytics training window factory (T18 2b).

The window is the shared
:class:`~anylabeling.views.training.training_window.TrainingWindow`; the YOLO
config page lives in ``ultralytics_page`` and the framework wiring in
``ultralytics_controller``.  This module keeps the public ``UltralyticsDialog``
name so existing imports keep working.
"""

from ...services.auto_training.ultralytics.config import DEFAULT_WINDOW_SIZE
from .ultralytics_controller import (
    UltralyticsController,
    UltralyticsTrainingWindow,
)


def UltralyticsDialog(parent=None, session=None):
    """Build the shell with the Ultralytics config page and controller.

    ``session`` (T23) selects the window's settings/materialization/run root;
    omitting it keeps the historical primary (base) paths.  Every call builds
    a fresh window so several training sessions can run side by side.
    """

    controller = UltralyticsController(session=session)
    settings_path = (
        session.settings_path
        if session is not None
        else controller.settings_path
    )
    window = UltralyticsTrainingWindow(
        controller,
        settings_path=settings_path,
        parent=parent,
    )
    window.training_session = session or controller.session
    window.setMinimumSize(*DEFAULT_WINDOW_SIZE)
    return window


__all__ = ["UltralyticsDialog"]
