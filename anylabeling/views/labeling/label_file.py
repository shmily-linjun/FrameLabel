import base64
import json
import os.path as osp

from PIL import ImageFile
from PyQt6.QtCore import QCoreApplication

from anylabeling.services.identity.attribution import ensure_attribution

ImageFile.LOAD_TRUNCATED_IMAGES = True

from . import utils
from .logger import logger
from .schema import (
    IMAGE_TAGS_FIELD,
    XLABEL_BASIC_FIELDS,
)
from .shape import Shape


class LabelFileError(Exception):
    pass


class LabelFile:
    """Read-only XLABEL JSON input adapter.

    T29 Batch 4 removed the legacy ``save()`` writer: annotations live in the
    dataset database and production code no longer writes XLABEL JSON.
    ``load()`` stays for legacy XLABEL input compatibility (tests and legacy
    callers) and ``load_image_file()`` reads image bytes for the
    canvas/export renderers.  An old image-level ``checked`` value is ignored
    on load (T29 Batch 3c); no review state is reconstructed from JSON.
    """

    suffix = ".json"

    def __init__(self, filename=None, image_dir=None, image_path=None):
        self.shapes = []
        self.image_path = None
        self.image_data = None
        self.image_dir = image_dir
        self._image_path_override = image_path
        self.resolved_image_path = None
        if filename is not None:
            self.load(filename)
        self.filename = filename

    @staticmethod
    def is_label_file(filename):
        return osp.splitext(filename)[1].lower() == LabelFile.suffix

    @staticmethod
    def load_image_file(filename, default=None):
        try:
            with open(filename, "rb") as f:
                return f.read()
        except Exception:
            logger.error(f"Failed opening image file: {filename}")
            return default

    def load(self, filename):
        try:
            with utils.io_open(filename, "r") as f:
                data = json.load(f)

            if data.get("version") is None:
                logger.warning(
                    f"Loading JSON file ({filename}) of unknown version"
                )

            if data["shapes"]:
                for i in range(len(data["shapes"])):
                    shape_points = data["shapes"][i]["points"]
                    if (
                        data["shapes"][i]["shape_type"] == "rectangle"
                        and len(shape_points) == 2
                    ):
                        logger.warning(
                            "UserWarning: Diagonal vertex mode is deprecated in X-AnyLabeling release v2.2.0 or later.\n"
                            "Please update your code to accommodate the new four-point mode."
                        )
                        data["shapes"][i]["points"] = (
                            utils.rectangle_from_diagonal(shape_points)
                        )

            image_path = self._image_path_override
            if image_path is None:
                if self.image_dir:
                    image_path = osp.join(
                        self.image_dir, osp.basename(data["imagePath"])
                    )
                else:
                    image_path = osp.join(
                        osp.dirname(filename), data["imagePath"]
                    )
                    if not osp.isfile(image_path):
                        local_image_path = osp.join(
                            osp.dirname(filename),
                            osp.basename(data["imagePath"]),
                        )
                        if osp.isfile(local_image_path):
                            image_path = local_image_path
            if data["imageData"] is not None:
                image_data = base64.b64decode(data["imageData"])
            else:
                # relative path from label file to relative path from cwd
                image_data = self.load_image_file(image_path)
                if image_data is None:
                    raise LabelFileError(
                        QCoreApplication.translate(
                            "LabelFile", "Failed opening image file: %s"
                        )
                        % image_path
                    )

            flags = data.get("flags", {})

            utils.get_pil_img_dim(image_data)

            shapes = [Shape().load_from_dict(s) for s in data["shapes"]]

        except Exception as e:  # noqa
            raise LabelFileError(e) from e

        other_data = {}
        for key, value in data.items():
            if key not in XLABEL_BASIC_FIELDS:
                other_data[key] = value

        if IMAGE_TAGS_FIELD in data:
            other_data[IMAGE_TAGS_FIELD] = utils.normalize_image_tags(
                data[IMAGE_TAGS_FIELD], filename
            )

        # Add new fields if not available
        other_data["description"] = other_data.get("description", "")
        # ``checked`` is an XLABEL basic field (format compatibility) and is
        # deliberately not copied: the legacy image-level status is ignored.

        # Legacy files and files produced by importers/converter paths carry
        # no author.  Mark them explicitly as "none" instead of guessing, so
        # callers can tell "unknown" from a real attribution.
        ensure_attribution(other_data, bool(shapes))

        # Only replace data after everything is loaded.
        self.flags = flags
        self.shapes = shapes
        self.image_path = data["imagePath"]
        self.resolved_image_path = image_path
        self.image_data = image_data
        self.filename = filename
        self.other_data = other_data
