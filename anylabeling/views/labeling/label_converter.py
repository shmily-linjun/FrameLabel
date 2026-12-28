"""Compatibility import path for the Qt-free format converter.

The implementation now lives in
:mod:`anylabeling.services.formats.label_converter` so data and training
services can use it without importing the view package.  New code should import
from the service module directly.
"""

from anylabeling.services.formats.label_converter import (
    LabelConverter,
    PoseClassError,
    PoseGroupError,
    YoloAnnotationError,
    rle_to_polygons,
    rle_to_shapes,
)
from anylabeling.core.logging import logger

__all__ = [
    "LabelConverter",
    "PoseClassError",
    "PoseGroupError",
    "YoloAnnotationError",
    "logger",
    "rle_to_polygons",
    "rle_to_shapes",
]
