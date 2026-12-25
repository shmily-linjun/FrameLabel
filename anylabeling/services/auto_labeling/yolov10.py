from anylabeling.core.i18n import translate

from .__base__.yolo import YOLO


class YOLOv10(YOLO):
    class Meta:
        required_config_names = [
            "type",
            "name",
            "display_name",
            "model_path",
        ]
        widgets = [
            "button_run",
            "input_conf",
            "edit_conf",
            "toggle_preserve_existing_annotations",
            "button_classes_filter",
        ]
        output_modes = {
            "point": translate("Model", "Point"),
            "polygon": translate("Model", "Polygon"),
            "rectangle": translate("Model", "Rectangle"),
        }
        default_output_mode = "rectangle"
