"""Lazily re-exported labeling widgets.

The eager re-export surface used to pull the whole widget tree (and through it
``utils`` and ``auto_labeling``) on any ``from ...widgets import X``, creating
a large view-layer import cycle.  Imports now resolve the requested name on
first access; submodule imports keep working through the fallback.
"""

# flake8: noqa

from importlib import import_module

_EXPORTS = {
    "Popup": ".popup",
    "AboutDialog": ".about_dialog",
    "AutoLabelingWidget": ".auto_labeling",
    "BrushToolbar": ".brush_toolbar",
    "Canvas": ".canvas",
    "BrightnessContrastProcessor": ".canvas_adjustment",
    "CanvasAdjustmentWidget": ".canvas_adjustment",
    "CompareViewManager": ".compare_view",
    "CompareViewSlider": ".compare_view",
    "ChatbotDialog": ".chatbot_dialog",
    "ClassifierDialog": ".classifier_dialog",
    "GroupIDFilterComboBox": ".filter_label_widget",
    "LabelFilterComboBox": ".filter_label_widget",
    "ImageTagsWidget": ".image_tags_widget",
    "TagLibraryWidget": ".tag_library",
    "ShapeModifyDialog": ".shape_dialog",
    "DigitShortcutDialog": ".label_dialog",
    "GroupIDModifyDialog": ".label_dialog",
    "LabelDialog": ".label_dialog",
    "LabelQLineEdit": ".label_dialog",
    "LabelManagerPanel": ".label_manager",
    "LabelListWidget": ".label_list_widget",
    "LabelListWidgetItem": ".label_list_widget",
    "SearchBar": ".model_dropdown_widget",
    "NavigatorDialog": ".navigator_widget",
    "AttributionLabel": ".operator_bar",
    "OperatorBar": ".operator_bar",
    "OperatorDialog": ".operator_dialog",
    "PasswordResetDialog": ".operator_dialog",
    "OverviewDialog": ".overview_dialog",
    "PolygonSidesDialog": ".polygon_sides_dialog",
    "PPOCRDialog": ".ppocr_dialog",
    "ToolBar": ".toolbar",
    "TrainingLineageDialog": ".training_lineage_dialog",
    "TriageReminderDialog": ".triage_reminder_dialog",
    "UniqueLabelQListWidget": ".unique_label_qlist_widget",
    "VQADialog": ".vqa_dialog",
    "ZoomWidget": ".zoom_widget",
}


def __getattr__(name):
    if name == "VideoClassifierDialog":
        try:
            module = import_module(f"{__name__}.video_classifier_dialog")
        except ImportError:
            value = None
        else:
            value = module.VideoClassifierDialog
        globals()[name] = value
        return value
    module_suffix = _EXPORTS.get(name)
    if module_suffix is not None:
        module = import_module(f"{__name__}{module_suffix}")
        try:
            value = getattr(module, name)
        except AttributeError as exc:
            raise AttributeError(
                f"module {__name__!r} has no attribute {name!r}"
            ) from exc
        globals()[name] = value
        return value
    # ``from ...widgets import some_submodule``
    if not name.startswith("_"):
        try:
            module = import_module(f"{__name__}.{name}")
        except ImportError:
            module = None
        if module is not None:
            globals()[name] = module
            return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_EXPORTS) | {"VideoClassifierDialog"})
