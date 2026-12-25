import os

from anylabeling.core.i18n import translate

from anylabeling.app_info import __preferred_device__
from anylabeling.core.shapes import Shape
from anylabeling.core.logging import logger
from anylabeling.core.image import to_rgb_array
from .model import Model
from .types import AutoLabelingResult

from .utils.sahi.predict import get_sliced_prediction
from .utils.sahi.models.yolov8_onnx import Yolov8OnnxDetectionModel
from anylabeling.core.geometry import Point


class YOLOv8_SAHI(Model):
    """Object detection model using YOLOv8 with SAHI"""

    class Meta:
        required_config_names = [
            "type",
            "name",
            "display_name",
            "model_path",
            "slice_height",
            "slice_width",
            "overlap_height_ratio",
            "overlap_width_ratio",
            "nms_threshold",
            "confidence_threshold",
            "classes",
        ]
        widgets = [
            "button_run",
            "input_conf",
            "edit_conf",
            "input_iou",
            "edit_iou",
            "toggle_preserve_existing_annotations",
            "button_classes_filter",
        ]
        output_modes = {
            "rectangle": translate("Model", "Rectangle"),
        }
        default_output_mode = "rectangle"

    def __init__(self, model_config, on_message) -> None:
        # Run the parent class's init method
        super().__init__(model_config, on_message)

        model_abs_path = self.get_model_abs_path(self.config, "model_path")
        if not model_abs_path or not os.path.isfile(model_abs_path):
            raise FileNotFoundError(
                translate(
                    "Model", "Could not download or initialize YOLOv8 model."
                )
            )
        category_mapping = {
            str(ind): category_name
            for ind, category_name in enumerate(self.config["classes"])
        }
        self.net = Yolov8OnnxDetectionModel(
            model_path=model_abs_path,
            nms_threshold=self.config["nms_threshold"],
            confidence_threshold=self.config["confidence_threshold"],
            category_mapping=category_mapping,
            device=__preferred_device__,
        )
        self.slice_height = self.config["slice_height"]
        self.slice_width = self.config["slice_width"]
        self.overlap_height_ratio = self.config["overlap_height_ratio"]
        self.overlap_width_ratio = self.config["overlap_width_ratio"]
        self.nms_threshold = self.config["nms_threshold"]
        self.classes = self.config["classes"]
        self.filter_classes = self.config.get("filter_classes", None)
        self.replace = True

    def set_auto_labeling_conf(self, value):
        """set auto labeling confidence threshold"""
        if value > 0:
            self.net.confidence_threshold = value
            self.net.model.conf_thres = value

    def set_auto_labeling_iou(self, value):
        """set auto labeling iou threshold"""
        if value > 0:
            self.nms_threshold = value
            self.net.nms_threshold = value
            self.net.model.nms_thres = value

    def set_auto_labeling_preserve_existing_annotations_state(self, state):
        """Toggle the preservation of existing annotations based on the checkbox state."""
        self.replace = not state

    def set_auto_labeling_filter_classes(self, class_names):
        """Updates the active class filter from a list of class names."""
        if not class_names or len(class_names) == len(self.classes):
            self.filter_classes = None
        else:
            self.filter_classes = class_names

    def predict_shapes(self, image, image_path=None):
        """
        Predict shapes from image
        """

        if image is None:
            return []

        try:
            image = to_rgb_array(image, image_path)
        except Exception as e:  # noqa
            logger.warning("Could not inference model")
            logger.warning(e)
            return []

        results = get_sliced_prediction(
            image,
            self.net,
            slice_height=self.slice_height,
            slice_width=self.slice_width,
            overlap_height_ratio=self.overlap_height_ratio,
            overlap_width_ratio=self.overlap_width_ratio,
            postprocess_match_threshold=self.nms_threshold,
            verbose=0,
        )
        shapes = []

        for out in results.object_prediction_list:
            if (
                self.filter_classes
                and out.category.name not in self.filter_classes
            ):
                continue
            xmin = out.bbox.minx
            ymin = out.bbox.miny
            xmax = out.bbox.maxx
            ymax = out.bbox.maxy
            shape = Shape(
                label=str(out.category.name), shape_type="rectangle", flags={}
            )
            shape.add_point(Point(xmin, ymin))
            shape.add_point(Point(xmax, ymin))
            shape.add_point(Point(xmax, ymax))
            shape.add_point(Point(xmin, ymax))
            shape.score = float(out.score.value)
            shapes.append(shape)

        result = AutoLabelingResult(shapes, replace=self.replace)
        return result

    def unload(self):
        del self.net
