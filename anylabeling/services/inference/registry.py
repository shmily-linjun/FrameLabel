"""Model type registry shared by auto-labeling and evaluation.

The historical ``_get_model_class`` if-chain is kept as lazy module/class pairs
so importing this registry never imports every optional inference dependency.
Both UI auto-labeling and the Qt-free evaluation backend resolve model classes
through :func:`get_model_class`.
"""

from __future__ import annotations

from importlib import import_module
from threading import RLock

#: ``model_type -> (module suffix under auto_labeling, class name)``.
_BUILTIN_MODELS = {
    'yolov5': ('yolov5', 'YOLOv5'),
    'yolov6': ('yolov6', 'YOLOv6'),
    'yolov7': ('yolov7', 'YOLOv7'),
    'yolov5_sahi': ('yolov5_sahi', 'YOLOv5_SAHI'),
    'yolov8_sahi': ('yolov8_sahi', 'YOLOv8_SAHI'),
    'yolo26_sahi': ('yolo26_sahi', 'YOLO26_SAHI'),
    'yolo11_sahi': ('yolo11_sahi', 'YOLO11_SAHI'),
    'yolov8': ('yolov8', 'YOLOv8'),
    'yolov9': ('yolov9', 'YOLOv9'),
    'yolov10': ('yolov10', 'YOLOv10'),
    'yolo11': ('yolo11', 'YOLO11'),
    'yolow': ('yolow', 'YOLOW'),
    'yolov5_seg': ('yolov5_seg', 'YOLOv5_Seg'),
    'yolov5_ram': ('yolov5_ram', 'YOLOv5_RAM'),
    'yolow_ram': ('yolow_ram', 'YOLOW_RAM'),
    'yolov8_seg': ('yolov8_seg', 'YOLOv8_Seg'),
    'yolo11_seg': ('yolo11_seg', 'YOLO11_Seg'),
    'yolov8_obb': ('yolov8_obb', 'YOLOv8_OBB'),
    'yolo11_obb': ('yolo11_obb', 'YOLO11_OBB'),
    'yolov8_pose': ('yolov8_pose', 'YOLOv8_Pose'),
    'yolo11_pose': ('yolo11_pose', 'YOLO11_Pose'),
    'yolox': ('yolox', 'YOLOX'),
    'yolo_nas': ('yolo_nas', 'YOLO_NAS'),
    'damo_yolo': ('damo_yolo', 'DAMO_YOLO'),
    'gold_yolo': ('gold_yolo', 'Gold_YOLO'),
    'grounding_dino': ('grounding_dino', 'Grounding_DINO'),
    'grounding_dino_api': ('grounding_dino_api', 'Grounding_DINO_API'),
    'ram': ('ram', 'RAM'),
    'internimage_cls': ('internimage_cls', 'InternImage_CLS'),
    'pulc_attribute': ('pulc_attribute', 'PULC_Attribute'),
    'yolov5_sam': ('yolov5_sam', 'YOLOv5SegmentAnything'),
    'yolov8_sam2': ('yolov8_sam2', 'YOLOv8SegmentAnything2'),
    'grounding_sam': ('grounding_sam', 'GroundingSAM'),
    'grounding_sam2': ('grounding_sam2', 'GroundingSAM2'),
    'open_vision': ('open_vision', 'OpenVision'),
    'doclayout_yolo': ('doclayout_yolo', 'DocLayoutYOLO'),
    'yolov5_obb': ('yolov5_obb', 'YOLOv5OBB'),
    'segment_anything': ('segment_anything', 'SegmentAnything'),
    'segment_anything_2': ('segment_anything_2', 'SegmentAnything2'),
    'segment_anything_3': ('segment_anything_3', 'SegmentAnything3'),
    'segment_anything_2_video': ('segment_anything_2_video', 'SegmentAnything2Video'),
    'efficientvit_sam': ('efficientvit_sam', 'EfficientViT_SAM'),
    'sam_med2d': ('sam_med2d', 'SAM_Med2D'),
    'edge_sam': ('edge_sam', 'EdgeSAM'),
    'sam_hq': ('sam_hq', 'SAM_HQ'),
    'yolov5_resnet': ('yolov5_resnet', 'YOLOv5_ResNet'),
    'rtdetr': ('rtdetr', 'RTDETR'),
    'rtdetrv2': ('rtdetrv2', 'RTDETRv2'),
    'rio_detr': ('rio_detr', 'RiODETR'),
    'deimv2': ('deimv2', 'DEIMv2'),
    'yolov6_face': ('yolov6_face', 'YOLOv6Face'),
    'scrfd': ('scrfd', 'SCRFD'),
    'yolox_dwpose': ('yolox_dwpose', 'YOLOX_DWPose'),
    'rtmdet_pose': ('rtmdet_pose', 'RTMDet_Pose'),
    'clrnet': ('clrnet', 'CLRNet'),
    'ppocr_v4': ('ppocr_v4', 'PPOCRv4'),
    'ppocr_v5': ('ppocr_v5', 'PPOCRv5'),
    'ppocr_v6': ('ppocr_v6', 'PPOCRv6'),
    'yolov5_cls': ('yolov5_cls', 'YOLOv5_CLS'),
    'yolov5_car_plate': ('yolov5_car_plate', 'YOLOv5CarPlateDetRec'),
    'yolov8_cls': ('yolov8_cls', 'YOLOv8_CLS'),
    'yolo11_cls': ('yolo11_cls', 'YOLO11_CLS'),
    'yolov5_det_track': ('yolov5_det_track', 'YOLOv5_Det_Tracker'),
    'yolov8_det_track': ('yolov8_det_track', 'YOLOv8_Det_Tracker'),
    'yolo11_det_track': ('yolo11_det_track', 'YOLO11_Det_Tracker'),
    'yolov8_seg_track': ('yolov8_seg_track', 'YOLOv8_Seg_Tracker'),
    'yolo11_seg_track': ('yolo11_seg_track', 'YOLO11_Seg_Tracker'),
    'yolov8_obb_track': ('yolov8_obb_track', 'YOLOv8_Obb_Tracker'),
    'yolo11_obb_track': ('yolo11_obb_track', 'YOLO11_Obb_Tracker'),
    'yolov8_pose_track': ('yolov8_pose_track', 'YOLOv8_Pose_Tracker'),
    'yolo11_pose_track': ('yolo11_pose_track', 'YOLO11_Pose_Tracker'),
    'yolo26_det_track': ('yolo26_det_track', 'YOLO26_Det_Tracker'),
    'yolo26_seg_track': ('yolo26_seg_track', 'YOLO26_Seg_Tracker'),
    'yolo26_obb_track': ('yolo26_obb_track', 'YOLO26_Obb_Tracker'),
    'yolo26_pose_track': ('yolo26_pose_track', 'YOLO26_Pose_Tracker'),
    'rmbg': ('rmbg', 'RMBG'),
    'depth_anything': ('depth_anything', 'DepthAnything'),
    'depth_anything_v2': ('depth_anything_v2', 'DepthAnythingV2'),
    'upn': ('upn', 'UPN'),
    'remote_server': ('remote_server', 'RemoteServer'),
    'florence2': ('florence2', 'Florence2'),
    'geco': ('geco', 'GeCo'),
    'rfdetr': ('rfdetr', 'RFDETR'),
    'rfdetr_seg': ('rfdetr_seg', 'RFDETR_Seg'),
    'dfine': ('dfine', 'DFINE'),
    'dfine_seg': ('dfine_seg', 'DFINESeg'),
    'yolo12': ('yolo12', 'YOLO12'),
    'yolo26': ('yolo26', 'YOLO26'),
    'yolo26_seg': ('yolo26_seg', 'YOLO26_Seg'),
    'yolo26_obb': ('yolo26_obb', 'YOLO26_OBB'),
    'yolo26_pose': ('yolo26_pose', 'YOLO26_Pose'),
    'yoloe': ('yoloe', 'YOLOE'),
    'u_rtdetr': ('u_rtdetr', 'U_RTDETR'),
}

_REGISTRY = dict(_BUILTIN_MODELS)
_LOCK = RLock()


def register_model_class(model_type: str, model_class, *, replace: bool = False) -> None:
    """Register a model class for an extension model type."""

    if not model_type or not isinstance(model_type, str):
        raise ValueError("model_type must be a non-empty string")
    with _LOCK:
        if not replace and model_type in _REGISTRY:
            raise ValueError(f"Model type is already registered: {model_type}")
        _REGISTRY[model_type] = model_class


def unregister_model_class(model_type: str) -> None:
    with _LOCK:
        if _REGISTRY.get(model_type) is not _BUILTIN_MODELS.get(model_type):
            _REGISTRY.pop(model_type, None)


def get_model_class(model_type):
    """Return the model class for ``model_type`` (importing it lazily)."""

    with _LOCK:
        entry = _REGISTRY.get(model_type)
    if entry is None:
        raise ValueError(f"Unknown model type: {model_type}")
    if isinstance(entry, type):
        return entry
    module_suffix, class_name = entry
    module = import_module(
        f"anylabeling.services.auto_labeling.{module_suffix}"
    )
    model_class = getattr(module, class_name)
    with _LOCK:
        if _REGISTRY.get(model_type) == entry:
            _REGISTRY[model_type] = model_class
    return model_class


def model_types() -> tuple[str, ...]:
    with _LOCK:
        return tuple(sorted(_REGISTRY))


__all__ = [
    "get_model_class",
    "model_types",
    "register_model_class",
    "unregister_model_class",
]
