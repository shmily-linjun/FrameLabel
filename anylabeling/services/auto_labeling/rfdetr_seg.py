from anylabeling.core.i18n import translate

from .rfdetr import RFDETR


class RFDETR_Seg(RFDETR):
    class Meta:
        required_config_names = [
            "type",
            "name",
            "display_name",
            "model_path",
            "conf_threshold",
            "classes",
        ]
        widgets = [
            "button_run",
            "input_conf",
            "edit_conf",
            "toggle_preserve_existing_annotations",
            "button_classes_filter",
            "mask_fineness_slider",
            "mask_fineness_value_label",
        ]
        output_modes = {
            "polygon": translate("Model", "Polygon"),
            "rectangle": translate("Model", "Rectangle"),
        }
        default_output_mode = "polygon"
