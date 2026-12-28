import os
import os.path as osp
import cv2
import json
import jsonlines
import json_repair
import math
import re
import uuid
import yaml
import pathlib
import configparser
import numpy as np
import xml.dom.minidom as minidom
import xml.etree.ElementTree as ET

from datetime import date
from PIL import Image
from typing import Any, Dict, List

from anylabeling.app_info import __version__
from anylabeling.services.formats.geometry import holes_to_slit
from anylabeling.core.geometry import (
    is_possible_rectangle,
    rectangle_from_diagonal,
)
from anylabeling.core.logging import logger
from anylabeling.core.schema import create_xlabel_template

from .adapters.yolo import (
    encode_lines,
    encode_pose_lines,
    parse_yolo_rows,
    read_label_payload,
)
from .contract import PoseSchema
from .errors import (
    FormatConfigError,
    FormatParseError,
    FormatValidationError,
)


def _decode_rle_mask(rle: Dict[str, Any]):
    """Decode a COCO RLE segmentation into a contiguous uint8 mask.

    Supports both compressed (string) and uncompressed (list) ``counts``
    fields.  Raises ``ImportError`` without pycocotools and ``ValueError``
    for an invalid RLE; both messages are part of the upload contract.
    """

    try:
        from pycocotools import mask as mask_utils
    except ImportError as e:
        raise ImportError(
            "pycocotools is required to import COCO RLE segmentations. "
            "Please run 'pip install pycocotools' first."
        ) from e

    size = rle.get("size")
    if (
        not isinstance(size, (list, tuple))
        or len(size) != 2
        or any(type(value) is not int or value <= 0 for value in size)
    ):
        raise ValueError("RLE size must contain positive height and width.")
    height, width = size
    counts = rle.get("counts")
    if isinstance(counts, list):
        if (
            any(type(value) is not int or value < 0 for value in counts)
            or sum(counts) != height * width
        ):
            raise ValueError(
                "RLE counts must cover exactly height * width pixels."
            )
        rle = mask_utils.frPyObjects(rle, height, width)
    elif isinstance(counts, str):
        rle = dict(rle, counts=rle["counts"].encode("utf-8"))
    elif not isinstance(counts, bytes):
        raise ValueError("RLE counts must be a list or an encoded string.")

    mask = mask_utils.decode(rle)
    if mask.ndim == 3:
        mask = mask.any(axis=2)
    return np.ascontiguousarray(mask.astype(np.uint8))


def extract_contours_with_holes(mask):
    """Return ``[(outer_contour, [hole_contour, ...]), ...]`` for a mask.

    OpenCV's ``RETR_CCOMP`` hierarchy identifies the material components
    (``parent == -1``) and their holes, but a hole child contour traces the
    foreground pixels *next to* the hole: it is one pixel larger than the
    hole region, so filling it would erase a ring of material.  The hole
    regions are therefore traced as external contours of the inverted mask
    (background components that do not touch the image border) and assigned
    to the smallest material component containing them.  An island inside a
    hole is itself a material component and is returned separately.  Nested
    masks are returned enclosing-first so replaying each component's outer
    then its holes keeps the islands; non-nested masks keep the historical
    contour order.

    Contours keep OpenCV's ``(N, 1, 2)`` shape so ``approxPolyDP`` can be
    applied directly.
    """

    contours, hierarchy = cv2.findContours(
        mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None:
        return []
    hierarchy = hierarchy[0]
    components = [
        (index, contour)
        for index, contour in enumerate(contours)
        if hierarchy[index][3] == -1
    ]
    if not components:
        return []
    height, width = mask.shape[:2]
    inverted = (mask == 0).astype(np.uint8)
    inverted_contours, inverted_hierarchy = cv2.findContours(
        inverted, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    hole_contours = []
    if inverted_hierarchy is not None and inverted_contours:
        inverted_hierarchy = inverted_hierarchy[0]
        for index, contour in enumerate(inverted_contours):
            if inverted_hierarchy[index][3] != -1:
                continue
            points = contour.reshape(-1, 2)
            if len(points) == 0:
                continue
            xs = points[:, 0]
            ys = points[:, 1]
            if (
                xs.min() <= 0
                or ys.min() <= 0
                or xs.max() >= width - 1
                or ys.max() >= height - 1
            ):
                # Background connected to the image border is not a hole.
                continue
            hole_contours.append(contour)

    grouped = [(contour, []) for _index, contour in components]
    for hole in hole_contours:
        first = hole.reshape(-1, 2)[0]
        point = (float(first[0]), float(first[1]))
        best = None
        for position, (outer, _holes) in enumerate(grouped):
            if len(outer.reshape(-1, 2)) < 3:
                continue
            if cv2.pointPolygonTest(outer, point, False) <= 0:
                continue
            area = cv2.contourArea(outer)
            if best is None or area < best[0]:
                best = (area, position)
        if best is not None:
            grouped[best[1]][1].append(hole)
    # An island inside another component's hole must be painted after the
    # enclosing component (whose hole would otherwise erase it), so nested
    # masks are returned enclosing-first.  Non-nested masks keep the
    # historical contour order so existing multi-component output is stable.
    nested = False
    for index, (outer, _holes) in enumerate(grouped):
        points = outer.reshape(-1, 2)
        if len(points) == 0:
            continue
        first = points[0]
        point = (float(first[0]), float(first[1]))
        for other_index, (other, _other_holes) in enumerate(grouped):
            if index == other_index or len(other.reshape(-1, 2)) < 3:
                continue
            if cv2.pointPolygonTest(other, point, False) > 0:
                nested = True
                break
        if nested:
            break
    if nested:
        grouped.sort(
            key=lambda item: (
                cv2.contourArea(item[0]),
                cv2.boundingRect(item[0])[2] * cv2.boundingRect(item[0])[3],
            ),
            reverse=True,
        )
    return grouped


def rle_to_shapes(rle: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Decode a COCO RLE segmentation into outer rings plus holes.

    Supports both compressed (string) and uncompressed (list) RLE
    ``counts`` fields.  Requires pycocotools at runtime.

    Each material component becomes one item::

        {"points": [x1, y1, x2, y2, ...], "holes": [[x1, y1, ...], ...]}

    ``points``/``holes`` are flat coordinate lists (the historical
    ``rle_to_polygons`` representation).  Multi-component masks produce
    multiple items; the caller keeps the shared ``group_id`` rule.  An
    island inside a hole is its own component and its own item.

    The reconstruction is verified pixel-for-pixel: ``fillPoly`` paints every
    outer ring with 1 and every hole ring with 0 (largest component first, so
    an island inside a hole is painted after that hole).  Only masks that
    cannot be represented losslessly at all (one-pixel lines/points, missing
    holes, contour approximation loss) raise ``ValueError``; holes are no
    longer a reason to reject an annotation.

    Args:
        rle (Dict[str, Any]): RLE segmentation dict containing
            "counts" and "size" ([height, width]) keys.

    Returns:
        List[Dict[str, Any]]: One dict per material component.

    Raises:
        ImportError: If pycocotools is not installed.
        ValueError: If the RLE is invalid or conversion would change its mask.

    """

    mask = _decode_rle_mask(rle)
    components = extract_contours_with_holes(mask)
    restored = np.zeros_like(mask)
    # ``components`` is enclosing-first for nested masks (islands in holes),
    # so replaying outer-then-holes in this order reconstructs the mask.
    for outer, holes in components:
        outer_points = outer.reshape(-1, 2)
        if len(outer_points) < 3:
            continue
        cv2.fillPoly(restored, [outer_points], 1)
        for hole in holes:
            hole_points = hole.reshape(-1, 2)
            if len(hole_points) < 3:
                continue
            cv2.fillPoly(restored, [hole_points], 0)
    if not np.array_equal(mask, restored):
        raise ValueError(
            "RLE segmentation cannot be represented losslessly as polygons "
            "(thin regions or isolated pixels). Import cancelled; no files "
            "were written."
        )

    shapes = []
    for outer, holes in components:
        outer_points = outer.reshape(-1, 2)
        if len(outer_points) < 3:
            continue
        shapes.append(
            {
                "points": [
                    float(value) for point in outer_points for value in point
                ],
                "holes": [
                    [
                        float(value)
                        for point in hole.reshape(-1, 2)
                        for value in point
                    ]
                    for hole in holes
                    if len(hole.reshape(-1, 2)) >= 3
                ],
            }
        )
    return shapes


def rle_to_polygons(rle: Dict[str, Any]) -> List[List[float]]:
    """Decode a COCO RLE segmentation into flat *outer* polygon coordinates.

    Legacy helper kept for existing callers: it returns only the outer rings
    and therefore rejects masks with holes instead of silently dropping
    them.  New code should use :func:`rle_to_shapes`, which keeps holes and
    is what COCO polygon import uses.

    Args:
        rle (Dict[str, Any]): RLE segmentation dict containing
            "counts" and "size" ([height, width]) keys.

    Returns:
        List[List[float]]: A list of polygons, each represented as a
            flat list [x1, y1, x2, y2, ...]. Returns an empty list if
            no valid contour (at least 3 points) is found.

    Raises:
        ImportError: If pycocotools is not installed.
        ValueError: If the RLE is invalid, contains holes, or conversion
            would change its mask.

    """

    shapes = rle_to_shapes(rle)
    for shape in shapes:
        if shape["holes"]:
            raise ValueError(
                "RLE segmentation contains holes; rle_to_polygons() cannot "
                "represent them losslessly as plain polygons. Use "
                "rle_to_shapes() instead. Import cancelled; no files were "
                "written."
            )
    return [shape["points"] for shape in shapes]


def _dedupe_flat_points(flat: List[float]) -> List[List[float]]:
    """Convert flat ``[x, y, ...]`` coordinates to deduped ``[[x, y], ...]``.

    Keeps the historical polygon-list behaviour: a point that appears again
    later in the ring is skipped, first occurrence wins and the coordinate
    values are preserved as given.
    """

    points = []
    seen_points = set()
    for index in range(0, len(flat) - 1, 2):
        point = (flat[index], flat[index + 1])
        if point not in seen_points:
            points.append([point[0], point[1]])
            seen_points.add(point)
    return points


class PoseGroupError(ValueError):
    pass


class PoseClassError(ValueError):
    pass


class YoloAnnotationError(ValueError):
    """A YOLO ``.txt`` file cannot be converted.

    The message always names the file, the 1-based line number and the
    reason, so the upload summary can tell the operator which line to fix
    instead of failing the whole batch with ``IndexError``.
    """


class LabelConverter:
    def __init__(
        self,
        classes_file=None,
        pose_cfg_file=None,
        classes=None,
        classes_source=None,
    ):
        self.classes = []
        self.classes_source = classes_source or ""
        if classes is not None:
            # Dataset categories are already in the user-visible order
            # (``category.sort_index``); do not re-sort or require classes.txt.
            seen = set()
            for name in classes:
                value = str(name).strip()
                if value and value not in seen:
                    seen.add(value)
                    self.classes.append(value)
            logger.info(f"Loading dataset classes: {self.classes}")
        elif classes_file:
            self.classes = self.read_lines(classes_file)
            self.classes_source = self.classes_source or str(classes_file)
            logger.info(f"Loading classes: {self.classes}")

        self.pose_classes = {}
        if pose_cfg_file:
            with open(pose_cfg_file, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
                if not isinstance(data, dict):
                    raise ValueError(
                        "Invalid pose config: root node must be a mapping."
                    )

                classes = data.get("classes")
                if not isinstance(classes, dict) or not classes:
                    raise ValueError(
                        "Invalid pose config: missing or invalid 'classes' mapping."
                    )

                self.has_visible = data.get("has_visible", True)
                for class_name, keypoint_name in classes.items():
                    self.pose_classes[class_name] = keypoint_name
                self.classes = list(self.pose_classes.keys())
            self.classes_source = self.classes_source or str(pose_cfg_file)
            logger.info(f"Loading pose classes: {self.pose_classes}")

    #################################################
    #                Helper Methods                 #
    #################################################
    def calculate_normalized_bbox(self, poly, img_w, img_h):
        """
        Calculate the minimum bounding box for a set of four points and return the YOLO format rectangle representation (normalized).

        Args:
        - poly (list): List of four points [(x1, y1), (x2, y2), (x3, y3), (x4, y4)].
        - img_w (int): Width of the corresponding image.
        - img_h (int): Height of the corresponding image.

        Returns:
        - tuple: Tuple representing the YOLO format rectangle in xywh_center form (all normalized).
        """
        xmin, ymin, xmax, ymax = self.calculate_bounding_box(poly)
        x_center = (xmin + xmax) / (2 * img_w)
        y_center = (ymin + ymax) / (2 * img_h)
        width = (xmax - xmin) / img_w
        height = (ymax - ymin) / img_h
        return x_center, y_center, width, height

    def _contour_results(self, label_map, class_name, epsilon_factor):
        """Polygon results for one label map, keeping enclosed rings as holes.

        ``extract_contours_with_holes`` returns the material components and
        the actual hole regions inside them (an island inside a hole is its
        own component).  Every ring goes through the same ``approxPolyDP``
        pass as before; outer rings that approximate to fewer than three
        points are skipped, and a hole that does so is dropped while its
        outer ring is kept.  The ``holes`` key is only present when at least
        one hole survived, so hole-free masks keep the legacy payload.
        """

        results = []
        for contour, hole_contours in extract_contours_with_holes(label_map):
            if len(contour) < 3:
                continue
            epsilon = epsilon_factor * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)
            if len(approx) < 3:
                continue
            points = [p[0].tolist() for p in approx]
            holes = []
            for hole in hole_contours:
                if len(hole) < 3:
                    continue
                hole_epsilon = epsilon_factor * cv2.arcLength(hole, True)
                hole_approx = cv2.approxPolyDP(hole, hole_epsilon, True)
                if len(hole_approx) < 3:
                    continue
                holes.append([p[0].tolist() for p in hole_approx])
            result_item = {"points": points, "label": class_name}
            if holes:
                result_item["holes"] = holes
            results.append(result_item)
        return results

    def get_contours_and_labels(
        self, mask, mapping_table, epsilon_factor=0.001
    ):
        """Extract polygon results (outer + holes) from a colour mask."""

        results = []
        input_type = mapping_table["type"]
        mapping_color_data = mapping_table[
            "colors"
        ]  # {"label_name": [R, G, B], ...}

        if input_type == "grayscale":
            color_to_label = {v: k for k, v in mapping_color_data.items()}
            binary_img = self.imread_unicode(mask, cv2.IMREAD_GRAYSCALE)[0]
            if binary_img is None:
                logger.error(f"Failed to read grayscale mask: {mask}")
                return results

            unique_colors = np.unique(binary_img)
            for color_value in unique_colors:
                if color_value == 0 and 0 not in color_to_label:
                    continue
                if color_value not in color_to_label:
                    continue

                class_name = color_to_label.get(color_value)

                # Create a binary map for the current color_value
                label_map = (binary_img == color_value).astype(np.uint8)
                results.extend(
                    self._contour_results(
                        label_map, class_name, epsilon_factor
                    )
                )

        elif input_type == "rgb":
            rgb_img_bgr = self.imread_unicode(mask)[0]
            if rgb_img_bgr is None:
                logger.error(f"Failed to read RGB mask: {mask}")
                return results

            for class_name, color_rgb in mapping_color_data.items():
                if (
                    not isinstance(color_rgb, (list, tuple, np.ndarray))
                    or len(color_rgb) != 3
                ):
                    logger.warning(
                        f"Invalid color format for label {class_name}: {color_rgb}. Skipping."
                    )
                    continue

                r, g, b = color_rgb
                lower_bound_bgr = np.array([b, g, r], dtype=np.uint8)
                upper_bound_bgr = np.array([b, g, r], dtype=np.uint8)

                specific_color_mask = cv2.inRange(
                    rgb_img_bgr, lower_bound_bgr, upper_bound_bgr
                )
                results.extend(
                    self._contour_results(
                        specific_color_mask, class_name, epsilon_factor
                    )
                )

        return results

    def reset(self):
        self.custom_data = create_xlabel_template()

    @staticmethod
    def calculate_bounding_box(poly):
        """
        Calculate the minimum bounding box for a set of four points.

        Args:
        - poly (list): List of four points [(x1, y1), (x2, y2), (x3, y3), (x4, y4)].

        Returns:
        - tuple: Tuple representing the bounding box (xmin, ymin, xmax, ymax).
        """
        x_vals, y_vals = zip(*poly)
        return min(x_vals), min(y_vals), max(x_vals), max(y_vals)

    @staticmethod
    def calculate_polygon_area(segmentations):
        """Calculates the total area of polygons by rasterizing them onto a mask
        and counting the pixels, aligning with pycocotools.mask.area.

        Args:
            segmentations: A list where each element is a list of coordinates
                        representing a polygon (e.g., [x1, y1, x2, y2, ...]).

        Returns:
            The total area (pixel count) of all polygons in the list as a float.
            Returns 0.0 if the input is empty or contains only invalid polygons.
        """
        if not segmentations:
            return 0.0

        all_points = []
        valid_segmentations = []
        for seg in segmentations:
            if isinstance(seg, list) and len(seg) >= 6 and len(seg) % 2 == 0:
                points = np.array(seg).reshape(-1, 2)
                all_points.extend(points.tolist())
                valid_segmentations.append(points)

        if not all_points:
            return 0.0

        all_points_np = np.array(all_points)
        min_x, min_y = np.min(all_points_np, axis=0)
        max_x, max_y = np.max(all_points_np, axis=0)

        # Determine mask dimensions and offset
        # Use ceil/floor to ensure the mask covers the entire
        # integer pixel grid spanned by the points
        offset_x = -math.floor(min_x)
        offset_y = -math.floor(min_y)
        height = int(math.ceil(max_y) - math.floor(min_y))
        width = int(math.ceil(max_x) - math.floor(min_x))

        # Ensure width and height are at least 1
        height = max(1, height)
        width = max(1, width)

        mask = np.zeros((height, width), dtype=np.uint8)

        for points in valid_segmentations:
            shifted_points = np.copy(points)
            shifted_points[:, 0] += offset_x
            shifted_points[:, 1] += offset_y
            # Use rounding instead of truncation for potentially better alignment
            points_int = np.round(shifted_points).astype(np.int32)

            cv2.fillPoly(mask, [points_int], 1)

        # Area is the sum of pixels in the mask
        total_area = np.sum(mask)

        return float(total_area)

    @staticmethod
    def calculate_rotation_theta(points):
        x1, y1 = points[0]
        x2, y2 = points[1]

        # Calculate one of the diagonal vectors (after rotation)
        diagonal_vector_x = x2 - x1
        diagonal_vector_y = y2 - y1

        # Calculate the rotation angle in radians
        rotation_angle = math.atan2(diagonal_vector_y, diagonal_vector_x)

        # Convert radians to degrees
        rotation_angle_degrees = math.degrees(rotation_angle)

        if rotation_angle_degrees < 0:
            rotation_angle_degrees += 360

        return rotation_angle_degrees / 360 * (2 * math.pi)

    @staticmethod
    def clamp_points(points, image_width, image_height):
        """Clamp points to ensure they are within image boundaries.

        Args:
            points (list): List of points to be clamped.
            image_width (int): Width of the image.
            image_height (int): Height of the image.

        Returns:
            list: Clamped points within the image boundaries.
        """
        return [
            [
                max(0, min(p[0], image_width - 1)),
                max(0, min(p[1], image_height - 1)),
            ]
            for p in points
        ]

    def polygon_with_holes(self, shape, points, image_width, image_height):
        """Return ``points`` as a single ring, preserving holes via bridges.

        Formats whose polygon field cannot express interior rings (YOLO TXT,
        COCO polygon, VOC polygon) receive the weakly-simple ring produced by
        :func:`holes_to_slit`; rasterizing it reproduces the hole because the
        bridges have zero width.
        """
        holes = shape.get("holes") or []
        if not holes:
            return points
        clamped_holes = []
        for ring in holes:
            if not isinstance(ring, (list, tuple)) or len(ring) < 3:
                continue
            clamped_holes.append(
                self.clamp_points(ring, image_width, image_height)
            )
        if not clamped_holes:
            return points
        return holes_to_slit(points, clamped_holes)

    @staticmethod
    def extract_bbox_answer(content):
        answer_matches = re.findall(
            r"<answer>(.*?)</answer>", content, re.DOTALL
        )
        if answer_matches:
            text = answer_matches[-1]
        else:
            text = content

        try:
            data = json_repair.loads(text)
            if isinstance(data, list) and len(data) > 0:
                return data
            else:
                return []
        except Exception as e:
            logger.error(f"Error while parsing JSON: {e}")
            return []

    @staticmethod
    def get_coco_data(mode):
        coco_data = {
            "info": {
                "year": date.today().year,
                "version": __version__,
                "description": "COCO Label Conversion",
                "contributor": "CVHub",
                "url": "https://github.com/CVHub520/X-AnyLabeling",
                "date_created": str(date.today()),
            },
            "licenses": [
                {
                    "id": 1,
                    "url": "https://www.gnu.org/licenses/gpl-3.0.html",
                    "name": "GNU GENERAL PUBLIC LICENSE Version 3",
                }
            ],
            "categories": [],
            "images": [],
            "annotations": [],
        }

        if mode == "polygon":
            coco_data["type"] = "instances"

        return coco_data

    @staticmethod
    def get_image_size(image_file):
        with Image.open(image_file) as img:
            width, height = img.size
            return width, height

    @staticmethod
    def get_min_enclosing_bbox(segmentations):
        """
        Calculates the minimum enclosing bounding box for a list of segmentations,
        matching the logic typically used by pycocotools (integer pixel grid).

        Args:
            segmentations: A list where each element is a list of coordinates
                        representing a polygon (e.g., [x1, y1, x2, y2, ...]).

        Returns:
            A list [x_min, y_min, width, height] representing the bounding box,
            or an empty list if the input is empty or contains only empty segmentations.
            Coordinates and dimensions are returned as floats for compatibility,
            but represent integer pixel boundaries.
        """
        all_polygon_points = []
        if not segmentations:
            return []

        for segmentation in segmentations:
            if not segmentation:
                continue
            polygon_points = [
                (segmentation[i], segmentation[i + 1])
                for i in range(0, len(segmentation), 2)
            ]
            all_polygon_points.extend(polygon_points)

        if not all_polygon_points:
            return []

        x_coords, y_coords = zip(*all_polygon_points)
        x_min_fp = min(x_coords)
        y_min_fp = min(y_coords)
        x_max_fp = max(x_coords)
        y_max_fp = max(y_coords)

        # Calculate bbox based on integer pixel indices covered
        x_min_int = math.floor(x_min_fp)
        y_min_int = math.floor(y_min_fp)
        x_max_int = math.floor(x_max_fp)
        y_max_int = math.floor(y_max_fp)

        bbox_width = float(x_max_int - x_min_int + 1)
        bbox_height = float(y_max_int - y_min_int + 1)

        return [float(x_min_int), float(y_min_int), bbox_width, bbox_height]

    @staticmethod
    def imread_unicode(path, flags=cv2.IMREAD_COLOR):
        """Read an image with support for Unicode paths on all platforms."""
        data = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(data, flags)
        if image is None:
            return None, None

        height, width = image.shape[:2]
        return image, (width, height)

    @staticmethod
    def gen_quad_from_poly(poly):
        """
        Generate min area quad from poly.
        """
        point_num = poly.shape[0]
        min_area_quad = np.zeros((4, 2), dtype=np.float32)
        rect = cv2.minAreaRect(poly.astype(np.int32))
        box = np.array(cv2.boxPoints(rect))

        first_point_idx = 0
        min_dist = 1e4
        for i in range(4):
            dist = (
                np.linalg.norm(box[(i + 0) % 4] - poly[0])
                + np.linalg.norm(box[(i + 1) % 4] - poly[point_num // 2 - 1])
                + np.linalg.norm(box[(i + 2) % 4] - poly[point_num // 2])
                + np.linalg.norm(box[(i + 3) % 4] - poly[-1])
            )
            if dist < min_dist:
                min_dist = dist
                first_point_idx = i
        for i in range(4):
            min_area_quad[i] = box[(first_point_idx + i) % 4]

        bbox_new = min_area_quad.tolist()
        bbox = []

        for box in bbox_new:
            box = list(map(int, box))
            bbox.append(box)

        return bbox

    @staticmethod
    def get_rotate_crop_image(img, points):
        # Use Green's theory to judge clockwise or counterclockwise
        # author: biyanhua
        d = 0.0
        for index in range(-1, 3):
            d += (
                -0.5
                * (points[index + 1][1] + points[index][1])
                * (points[index + 1][0] - points[index][0])
            )
        if d < 0:  # counterclockwise
            tmp = np.array(points)
            points[1], points[3] = tmp[3], tmp[1]

        try:
            img_crop_width = int(
                max(
                    np.linalg.norm(points[0] - points[1]),
                    np.linalg.norm(points[2] - points[3]),
                )
            )
            img_crop_height = int(
                max(
                    np.linalg.norm(points[0] - points[3]),
                    np.linalg.norm(points[1] - points[2]),
                )
            )
            pts_std = np.float32(
                [
                    [0, 0],
                    [img_crop_width, 0],
                    [img_crop_width, img_crop_height],
                    [0, img_crop_height],
                ]
            )
            M = cv2.getPerspectiveTransform(points, pts_std)
            dst_img = cv2.warpPerspective(
                img,
                M,
                (img_crop_width, img_crop_height),
                borderMode=cv2.BORDER_REPLICATE,
                flags=cv2.INTER_CUBIC,
            )
            dst_img_height, dst_img_width = dst_img.shape[0:2]
            if dst_img_height * 1.0 / dst_img_width >= 1.5:
                dst_img = np.rot90(dst_img)
            return dst_img
        except Exception as e:
            logger.error(e)

    @staticmethod
    def read_lines(file_path: str, encoding: str = "utf-8") -> List[str]:
        with open(file_path, "r", encoding=encoding) as f:
            return f.read().splitlines()

    @staticmethod
    def save_json(
        data: Dict[str, Any],
        file_path: str,
        indent: int = 2,
        ensure_ascii: bool = False,
        encoding: str = "utf-8",
    ) -> None:
        with open(file_path, "w", encoding=encoding) as f:
            json.dump(data, f, indent=indent, ensure_ascii=ensure_ascii)

    @staticmethod
    def read_json(file_path: str, encoding: str = "utf-8") -> Dict[str, Any]:
        with open(file_path, "r", encoding=encoding) as f:
            return json.load(f)

    @staticmethod
    def _annotation_for(annotations, image_file):
        """Return the XLABEL data mapped to ``image_file``.

        Database exports build ``{osp.abspath(image_file): data}`` on the GUI
        thread because the export thread cannot reuse the GUI SQLite
        connection.  ``None`` means the image has no mapped annotation and
        callers must treat it like a missing sidecar (skip the image) without
        touching the label paths.
        """
        if not annotations:
            return None
        data = annotations.get(osp.abspath(image_file))
        if data is None:
            data = annotations.get(image_file)
        return data

    @staticmethod
    def _label_name_for_image(image_file):
        """Return the historical sidecar name for an image path."""
        image_name = osp.basename(str(image_file))
        return osp.splitext(image_name)[0] + ".json"

    @staticmethod
    def _mot_label_sort_key(label_file_name):
        """Historical MOT/MOTS label ordering.

        The ordering key is the numeric suffix after the last ``-`` (0 when
        that suffix is not a number), exactly like the old directory sort.
        """
        suffix = osp.splitext(label_file_name.rsplit("-", 1)[-1])[0]
        return int(suffix) if suffix.isdigit() else 0

    @staticmethod
    def _mot_frame_id(label_file_name):
        """Historical MOT/MOTS frame id parsed from the label file name."""
        frame_id = osp.splitext(label_file_name.rsplit("_", 1)[-1])[0]
        if frame_id.isdigit():
            return int(frame_id)
        match = re.search(r"\d+", frame_id)
        return int(match.group()) if match else 0

    @staticmethod
    def _mapped_entries(annotations):
        """Return ``(label_file_name, data)`` pairs ordered like label files.

        The mapping is keyed by absolute image paths.  Label names are derived
        from the image basename (``<stem>.json``) and sorted by the historical
        MOT/MOTS label key; the label name breaks ties so the frame order is
        deterministic and independent of mapping insertion order.  Entries
        whose value is ``None`` are treated like a missing mapping and skipped.
        """
        entries = []
        for image_file, data in annotations.items():
            if data is None:
                continue
            label_file_name = LabelConverter._label_name_for_image(image_file)
            entries.append((label_file_name, data))
        entries.sort(
            key=lambda item: (
                LabelConverter._mot_label_sort_key(item[0]),
                item[0],
            )
        )
        return entries

    #################################################
    #                Upload Methods                 #
    #################################################
    @staticmethod
    def _parse_yolo_rows(path, *, minimum_values, maximum_values=None):
        """Parse a YOLO ``.txt`` file into ``(line, class_index, values)``.

        Blank lines are skipped (some exporters leave a trailing newline),
        separators are any whitespace (tabs and repeated spaces included) and
        a bad row raises :class:`YoloAnnotationError` naming the file, the
        line and the reason.
        """
        try:
            return parse_yolo_rows(
                path,
                minimum_values=minimum_values,
                maximum_values=maximum_values,
            )
        except FormatParseError as exc:
            # Keep the historical exception type for callers/tests of
            # LabelConverter; the shared codec raises FormatParseError.
            raise YoloAnnotationError(str(exc)) from exc

    def _class_name(self, class_index, path, line_number):
        source = self.classes_source or "class list"
        if class_index < 0 or class_index >= len(self.classes):
            raise YoloAnnotationError(
                f"{osp.basename(str(path))}:{line_number}: class index "
                f"{class_index} is out of range for {len(self.classes)} "
                f"class names ({source})"
            )
        return self.classes[class_index]

    def yolo_obb_to_custom(
        self, input_file, output_file, image_file, write=True
    ):
        """Convert YOLO OBB rows; ``write=False`` returns the payload only.

        The upload flow uses ``write=False`` in database mode so the payload
        can be stored in SQLite without creating a JSON sidecar.
        """

        self.reset()
        try:
            payload = read_label_payload(
                input_file,
                image_file,
                task="obb",
                classes=tuple(self.classes),
                classes_source=self.classes_source,
            )
        except (FormatConfigError, FormatParseError) as exc:
            raise YoloAnnotationError(str(exc)) from exc
        self.custom_data = payload
        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    def yolo_pose_to_custom(
        self, input_file, output_file, image_file, write=True
    ):
        """Convert YOLO pose rows; ``write=False`` returns the payload only."""

        self.reset()
        if not self.pose_classes:
            raise YoloAnnotationError(
                "YOLO pose conversion requires a pose configuration"
            )
        pose = PoseSchema(
            classes={
                name: tuple(keypoints)
                for name, keypoints in self.pose_classes.items()
            },
            has_visible=getattr(self, "has_visible", True),
        )
        try:
            payload = read_label_payload(
                input_file,
                image_file,
                task="pose",
                pose=pose,
                classes_source=self.classes_source,
            )
        except (FormatConfigError, FormatParseError) as exc:
            raise YoloAnnotationError(str(exc)) from exc
        self.custom_data = payload
        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    def yolo_to_custom(
        self, input_file, output_file, image_file, mode, write=True
    ):
        """Convert YOLO det/seg rows; ``write=False`` returns the payload."""

        self.reset()
        try:
            payload = read_label_payload(
                input_file,
                image_file,
                task=mode,
                classes=tuple(self.classes),
                classes_source=self.classes_source,
            )
        except (FormatConfigError, FormatParseError) as exc:
            raise YoloAnnotationError(str(exc)) from exc
        self.custom_data = payload
        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    def voc_to_custom(
        self, input_file, output_file, image_filename, mode, *, write=True
    ):
        """Convert a VOC XML file; ``write=False`` returns the payload only."""

        self.reset()

        tree = ET.parse(input_file)
        root = tree.getroot()

        size_width = root.find("size/width")
        size_height = root.find("size/height")
        if size_width is None or size_height is None:
            raise ValueError(
                f"Missing <size> element in VOC XML: {input_file}"
            )
        image_width = int(size_width.text)
        image_height = int(size_height.text)

        filename_elem = root.find("filename")
        if filename_elem is not None and filename_elem.text:
            xml_image_filename = filename_elem.text
            if (
                osp.splitext(osp.basename(xml_image_filename))[1]
                or not image_filename
            ):
                image_filename = xml_image_filename

        self.custom_data["imagePath"] = image_filename
        self.custom_data["imageHeight"] = image_height
        self.custom_data["imageWidth"] = image_width

        def get_coordinate(obj, path):
            element = obj.find(path)
            if element is None or element.text is None:
                raise ValueError(f"missing <{path}>")
            return float(element.text)

        for object_index, obj in enumerate(root.findall("object"), 1):
            name_elem = obj.find("name")
            if name_elem is None:
                continue
            label = name_elem.text
            difficult = "0"
            if obj.find("difficult") is not None:
                difficult = str(obj.find("difficult").text)
            points = []
            try:
                if obj.find("polygon") is not None and mode == "polygon":
                    num_points = len(obj.find("polygon")) // 2
                    for i in range(1, num_points + 1):
                        x_tag = f"polygon/x{i}"
                        y_tag = f"polygon/y{i}"
                        x = get_coordinate(obj, x_tag)
                        y = get_coordinate(obj, y_tag)
                        points.append([x, y])
                    shape_type = "polygon"
                elif obj.find("bndbox") is not None and mode in [
                    "rectangle",
                    "polygon",
                ]:
                    xmin = get_coordinate(obj, "bndbox/xmin")
                    ymin = get_coordinate(obj, "bndbox/ymin")
                    xmax = get_coordinate(obj, "bndbox/xmax")
                    ymax = get_coordinate(obj, "bndbox/ymax")
                    points = [
                        [xmin, ymin],
                        [xmax, ymin],
                        [xmax, ymax],
                        [xmin, ymax],
                    ]
                    shape_type = "rectangle"
                else:
                    raise ValueError(f"missing geometry for mode {mode!r}")
                if not points:
                    raise ValueError("geometry has no points")
                difficult_value = bool(int(difficult))
            except (AttributeError, TypeError, ValueError) as e:
                logger.warning(
                    f"Skipping VOC object {object_index} in {input_file}: {e}"
                )
                continue
            shape = {
                "label": label,
                "description": "",
                "points": points,
                "group_id": None,
                "difficult": difficult_value,
                "shape_type": shape_type,
                "flags": {},
            }

            self.custom_data["shapes"].append(shape)

        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    def coco_to_custom(
        self, input_file, output_dir_path, mode, *, write=True
    ):
        """Convert a COCO JSON file into one XLABEL payload per image.

        The payloads are returned in the source ``images`` order.  With
        ``write=True`` (and only then) each payload is still written to
        ``output_dir_path/<image stem>.json`` like the historical converter.
        """

        data = self.read_json(input_file)

        if mode in ["rectangle", "polygon"]:
            if not self.classes:
                for cat in data["categories"]:
                    self.classes.append(cat["name"])
        elif mode == "pose":
            if not self.pose_classes:
                for cat in data["categories"]:
                    self.pose_classes[cat["name"]] = cat["keypoints"]
                self.classes = list(self.pose_classes.keys())

        total_info, label_info, image_info = {}, {}, {}

        # map category_id to name
        for dic_info in data["categories"]:
            label_info[dic_info["id"]] = dic_info["name"]

        # map image_id to info
        for dic_info in data["images"]:
            total_info[dic_info["id"]] = {
                "imageWidth": dic_info["width"],
                "imageHeight": dic_info["height"],
                "imagePath": osp.basename(dic_info["file_name"]),
                "shapes": [],
            }
        image_ids = {}
        for dic_info in data["annotations"]:
            difficult = bool(int(str(dic_info.get("ignore", "0"))))
            label = label_info[dic_info["category_id"]]
            image_id = dic_info["image_id"]

            if mode == "rectangle":
                shape_type = "rectangle"
                bbox = dic_info["bbox"]
                xmin = bbox[0]
                ymin = bbox[1]
                width = bbox[2]
                height = bbox[3]
                xmax = xmin + width
                ymax = ymin + height
                points = [
                    [xmin, ymin],
                    [xmax, ymin],
                    [xmax, ymax],
                    [xmin, ymax],
                ]
                shape = {
                    "label": label,
                    "shape_type": shape_type,
                    "flags": {},
                    "points": points,
                    "group_id": None,
                    "description": None,
                    "difficult": difficult,
                    "attributes": {},
                }
                total_info[dic_info["image_id"]]["shapes"].append(shape)

            elif mode == "polygon":
                shape_type = "polygon"
                segmentation_data = dic_info["segmentation"]
                # Every item is normalised to {"points": flat, "holes": [flat,
                # ...]}: polygon lists wrap into one item, an RLE object (or
                # RLE entries inside a list) decodes into one item per
                # material component.  The group_id rule counts items, so
                # multi-component RLE and polygon lists share it.
                segmentations_list = []

                if (
                    isinstance(segmentation_data, dict)
                    and "counts" in segmentation_data
                ):
                    segmentation_entries = [segmentation_data]
                elif isinstance(segmentation_data, list):
                    segmentation_entries = segmentation_data
                else:
                    segmentation_entries = []

                try:
                    image = total_info[image_id]
                    for entry in segmentation_entries:
                        if (
                            isinstance(entry, dict)
                            and "counts" in entry
                        ):
                            if entry.get("size") != [
                                image["imageHeight"],
                                image["imageWidth"],
                            ]:
                                raise ValueError(
                                    "RLE size does not match the image."
                                )
                            segmentations_list.extend(rle_to_shapes(entry))
                            continue
                        if not isinstance(entry, list):
                            continue
                        if len(entry) < 6 or len(entry) % 2 != 0:
                            continue
                        segmentations_list.append(
                            {"points": entry, "holes": []}
                        )
                except (ImportError, ValueError, TypeError, KeyError) as e:
                    raise ValueError(
                        f"Cannot import COCO annotation {dic_info.get('id')} "
                        f"for image {image_id}: {e}"
                    ) from e

                if len(segmentations_list) == 0:
                    continue

                group_id = None
                if len(segmentations_list) > 1:
                    if image_id not in image_info:
                        image_info[image_id] = 1
                    else:
                        image_info[image_id] += 1
                    group_id = image_info[image_id]

                for segmentation in segmentations_list:
                    points = _dedupe_flat_points(segmentation["points"])
                    if not points:
                        continue
                    holes = []
                    for hole in segmentation.get("holes", []):
                        hole_points = _dedupe_flat_points(hole)
                        if len(hole_points) >= 3:
                            holes.append(hole_points)

                    shape = {
                        "label": label,
                        "shape_type": shape_type,
                        "flags": {},
                        "points": points,
                        "group_id": group_id,
                        "description": None,
                        "difficult": difficult,
                        "attributes": {},
                    }
                    if holes:
                        shape["holes"] = holes
                    total_info[dic_info["image_id"]]["shapes"].append(shape)

            elif mode == "pose":
                if image_id not in image_ids:
                    image_ids[image_id] = 0
                else:
                    image_ids[image_id] += 1
                # bbox
                shape_type = "rectangle"
                bbox = dic_info["bbox"]
                xmin = bbox[0]
                ymin = bbox[1]
                width = bbox[2]
                height = bbox[3]
                xmax = xmin + width
                ymax = ymin + height
                points = [
                    [xmin, ymin],
                    [xmax, ymin],
                    [xmax, ymax],
                    [xmin, ymax],
                ]
                shape = {
                    "label": label,
                    "shape_type": shape_type,
                    "flags": {},
                    "points": points,
                    "group_id": image_ids[image_id],
                    "description": None,
                    "difficult": difficult,
                    "attributes": {},
                }
                total_info[dic_info["image_id"]]["shapes"].append(shape)
                # keypoints
                keypoints = dic_info["keypoints"]
                kpt_names = self.pose_classes[label]
                if len(kpt_names) * 3 == len(keypoints):
                    has_visible = True
                else:
                    has_visible = False
                interval = 3 if has_visible else 2
                for i in range(0, len(keypoints), interval):
                    x = keypoints[i]
                    y = keypoints[i + 1]
                    flag = keypoints[i + 2] if has_visible else 0
                    if x == 0 and y == 0 and flag == 0:
                        continue
                    shape = {
                        "label": kpt_names[i // interval],
                        "shape_type": "point",
                        "flags": {},
                        "points": [[x, y]],
                        "group_id": image_ids[image_id],
                        "description": None,
                        "difficult": flag == 1,
                        "attributes": {},
                    }
                    total_info[dic_info["image_id"]]["shapes"].append(shape)

        payloads = []
        for dic_info in total_info.values():
            self.reset()
            self.custom_data["shapes"] = dic_info["shapes"]
            self.custom_data["imagePath"] = dic_info["imagePath"]
            self.custom_data["imageHeight"] = dic_info["imageHeight"]
            self.custom_data["imageWidth"] = dic_info["imageWidth"]

            if write:
                output_file = osp.join(
                    output_dir_path,
                    osp.splitext(dic_info["imagePath"])[0] + ".json",
                )
                self.save_json(self.custom_data, output_file)
            payloads.append(self.custom_data)
        return payloads

    def dota_to_custom(
        self, input_file, output_file, image_file, *, write=True
    ):
        """Convert a DOTA txt file; ``write=False`` returns the payload only."""

        self.reset()
        lines = self.read_lines(input_file)
        image_width, image_height = self.get_image_size(image_file)

        for line in lines:
            line = line.strip().split(" ")
            x0, y0, x1, y1, x2, y2, x3, y3 = [float(i) for i in line[:8]]
            difficult = line[-1]
            points = [[x0, y0], [x1, y1], [x2, y2], [x3, y3]]
            shape = {
                "label": line[8],
                "description": None,
                "points": points,
                "group_id": None,
                "difficult": bool(int(difficult)),
                "direction": self.calculate_rotation_theta(points),
                "shape_type": "rotation",
                "flags": {},
            }
            self.custom_data["shapes"].append(shape)

        self.custom_data["imagePath"] = osp.basename(image_file)
        self.custom_data["imageHeight"] = image_height
        self.custom_data["imageWidth"] = image_width
        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    def mask_to_custom(
        self, input_file, output_file, image_file, mapping_table, *, write=True
    ):
        """Convert a colour mask; ``write=False`` returns the payload only.

        Enclosed regions of other colours become ``holes`` rings on the
        polygon that surrounds them (T27); hole-free masks produce the same
        payload as before.
        """

        self.reset()
        results = self.get_contours_and_labels(input_file, mapping_table)
        for result in results:
            shape = {
                "label": result["label"],
                "text": "",
                "points": result["points"],
                "group_id": None,
                "shape_type": "polygon",
                "flags": {},
            }
            if result.get("holes"):
                shape["holes"] = result["holes"]
            self.custom_data["shapes"].append(shape)

        image_width, image_height = self.get_image_size(image_file)
        self.custom_data["imagePath"] = os.path.basename(image_file)
        self.custom_data["imageHeight"] = image_height
        self.custom_data["imageWidth"] = image_width
        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    def mot_to_custom(
        self,
        input_file,
        output_path,
        image_path,
        *,
        image_files=None,
        write=True,
    ):
        """Convert a MOT ground-truth file into XLABEL payloads.

        Without ``image_files`` the historical label-directory scan is kept
        (payloads are written to ``output_path`` with ``write=True``).  The
        database upload passes the target images as absolute paths via
        ``image_files``: only those images are converted, ``imagePath`` is the
        target path and a single unreadable image is skipped with a warning
        (the caller reports it because the frame is present in the ground
        truth).  With ``write=False`` no file is written.
        """

        with open(input_file, "r", encoding="utf-8") as f:
            mot_data = [line.strip().split(",") for line in f]

        data_to_shape = {}
        for data in mot_data:
            frame_id = int(data[0])
            group_id = int(data[1])
            xmin = int(data[2])
            ymin = int(data[3])
            xmax = int(data[4]) + xmin
            ymax = int(data[5]) + ymin
            label = self.classes[int(data[7])]
            info = [label, xmin, ymin, xmax, ymax, group_id]
            if frame_id not in data_to_shape:
                data_to_shape[frame_id] = [info]
            else:
                data_to_shape[frame_id].append(info)

        if image_files is not None:
            entries = [
                (osp.basename(str(image_file)), str(image_file))
                for image_file in image_files
            ]
        else:
            entries = []
            for file_name in os.listdir(image_path):
                if file_name.endswith(".json"):
                    continue
                entries.append(
                    (file_name, osp.join(image_path, file_name))
                )

        payloads = []
        for file_name, image_file in entries:
            self.reset()
            frame_id = self._mot_frame_id(file_name)
            data = data_to_shape.get(frame_id, [])
            if not data:
                logger.warning(
                    f"Frame {frame_id} ({file_name}) has no annotations, skipping..."
                )
                continue

            try:
                imageWidth, imageHeight = self.get_image_size(image_file)
            except Exception as exc:  # noqa: BLE001 - reported by the caller
                if image_files is None:
                    raise
                logger.warning(
                    f"Frame {frame_id} ({file_name}) image could not be read, "
                    f"skipping...: {exc}"
                )
                continue

            shapes = []
            for d in data:
                label, xmin, ymin, xmax, ymax, group_id = d
                points = [
                    [xmin, ymin],
                    [xmax, ymin],
                    [xmax, ymax],
                    [xmin, ymax],
                ]
                shape = {
                    "label": label,
                    "description": None,
                    "points": points,
                    "group_id": group_id,
                    "difficult": False,
                    "direction": 0,
                    "shape_type": "rectangle",
                    "flags": {},
                }
                shapes.append(shape)

            if image_files is not None:
                imagePath = image_file
            elif output_path != image_path:
                imagePath = osp.join(output_path, file_name)
            else:
                imagePath = file_name
            self.custom_data["imagePath"] = imagePath
            self.custom_data["imageWidth"] = imageWidth
            self.custom_data["imageHeight"] = imageHeight
            self.custom_data["shapes"] = shapes

            if write:
                output_file = osp.join(
                    output_path, osp.splitext(file_name)[0] + ".json"
                )
                self.save_json(self.custom_data, output_file)
            payloads.append(self.custom_data)
        return payloads

    @staticmethod
    def _read_odvg_records(input_file):
        """Read ODVG records from JSONL or from a JSON object/array."""

        with open(input_file, "r", encoding="utf-8") as f:
            text = f.read()
        if not text.strip():
            return []
        try:
            loaded = json.loads(text)
        except ValueError:
            loaded = None
            parsed = False
        else:
            parsed = True
        if parsed:
            if isinstance(loaded, dict):
                return [loaded]
            if isinstance(loaded, list):
                return loaded
            raise ValueError(
                "ODVG JSON must be an object or an array of objects"
            )
        records = []
        for line_number, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except ValueError as exc:
                raise ValueError(
                    f"invalid ODVG JSON at line {line_number}: {exc}"
                ) from exc
        return records

    def odvg_to_custom(self, input_file, output_path, *, write=True):
        """Convert ODVG records; ``write=False`` returns the payloads only."""

        od_data = self._read_odvg_records(input_file)
        payloads = []
        for data in od_data:
            self.reset()
            shapes = []
            for instances in data["detection"]["instances"]:
                xmin, ymin, xmax, ymax = instances["bbox"]
                points = [
                    [xmin, ymin],
                    [xmax, ymin],
                    [xmax, ymax],
                    [xmin, ymax],
                ]
                shape = {
                    "label": instances["category"],
                    "description": None,
                    "points": points,
                    "group_id": None,
                    "difficult": False,
                    "direction": 0,
                    "shape_type": "rectangle",
                    "flags": {},
                }
                shapes.append(shape)
            self.custom_data["imagePath"] = data["filename"]
            self.custom_data["imageHeight"] = data["height"]
            self.custom_data["imageWidth"] = data["width"]
            self.custom_data["shapes"] = shapes
            if write:
                output_file = osp.join(
                    output_path,
                    osp.splitext(data["filename"])[0] + ".json",
                )
                self.save_json(self.custom_data, output_file)
            payloads.append(self.custom_data)
        return payloads

    def mmgd_to_custom(
        self,
        input_file,
        output_file,
        image_file,
        labels,
        thresholds,
        *,
        write=True,
    ):
        """Convert an MMGD JSON file; ``write=False`` returns the payload."""

        self.reset()
        mmgd_data = self.read_json(input_file)
        required_keys = ["labels", "scores", "bboxes"]
        missing_keys = [key for key in required_keys if key not in mmgd_data]
        if missing_keys:
            logger.error(
                f"Missing required keys in uploaded file: {missing_keys}"
            )
            raise ValueError(
                f"Missing required keys in uploaded file: {missing_keys}"
            )
        indexes = mmgd_data["labels"]
        scores = mmgd_data["scores"]
        bboxes = mmgd_data["bboxes"]

        image_width, image_height = self.get_image_size(image_file)
        self.custom_data["imagePath"] = osp.basename(image_file)
        self.custom_data["imageHeight"] = image_height
        self.custom_data["imageWidth"] = image_width

        valid_label_set = set(labels)
        filtered = [
            (self.classes[index], score, bbox)
            for index, score, bbox in zip(indexes, scores, bboxes)
            if (
                index < len(self.classes)
                and self.classes[index] in valid_label_set
                and score >= thresholds[self.classes[index]]
            )
        ]

        for label, score, bbox in filtered:
            xmin, ymin, xmax, ymax = bbox
            points = [
                [xmin, ymin],
                [xmax, ymin],
                [xmax, ymax],
                [xmin, ymax],
            ]
            shape_type = "rectangle"
            shape = {
                "label": label,
                "score": round(score, 2),
                "description": "",
                "points": points,
                "group_id": None,
                "difficult": False,
                "shape_type": shape_type,
                "flags": {},
            }
            self.custom_data["shapes"].append(shape)

        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    @staticmethod
    def _ppocr_shapes(annotation_text):
        """Build the XLABEL shapes for one PPOCR Label.txt JSON value."""

        shapes = []
        annotations = json.loads(annotation_text)
        for annotation in annotations:
            points = annotation["points"]
            if len(points) == 4:
                shape_type = (
                    "rectangle"
                    if is_possible_rectangle(points)
                    else "quadrilateral"
                )
            else:
                shape_type = "polygon"
            shape = {
                "label": annotation.get("label", "text"),
                "description": annotation["transcription"],
                "points": points,
                "group_id": annotation.get("id", None),
                "difficult": annotation.get("difficult", False),
                "kie_linking": annotation.get("linking", []),
                "shape_type": shape_type,
                "flags": {},
            }
            shapes.append(shape)
        return shapes

    def ppocr_to_custom(
        self,
        input_file,
        output_path,
        image_path,
        mode,
        *,
        image_files=None,
        write=True,
    ):
        """Convert a PPOCR ``Label.txt`` (rec or kie) into XLABEL payloads.

        Without ``image_files`` the historical behaviour is kept: each line's
        image is read from ``image_path`` and a JSON sidecar is written to
        ``output_path``.  The database upload passes the target images via
        ``image_files``: lines are matched by unique case-insensitive basename,
        ``imagePath`` is the target path and an unreadable image or malformed
        annotation only skips that target so the caller can report it.
        ``mode`` accepts ``rec`` and ``kie``; both use the Label.txt line
        format (``image<TAB>json``).
        """

        if mode not in ("rec", "kie"):
            raise ValueError(f"unsupported PPOCR mode: {mode!r}")
        with open(input_file, "r", encoding="utf-8") as f:
            raw_lines = f.readlines()

        if image_files is None:
            payloads = []
            for line in raw_lines:
                data = line.strip().split("\t", 1)
                # init
                self.reset()

                # image
                filename = osp.basename(data[0])
                image_file = osp.join(image_path, filename)
                imageWidth, imageHeight = self.get_image_size(image_file)
                self.custom_data["imageHeight"] = imageHeight
                self.custom_data["imageWidth"] = imageWidth
                self.custom_data["imagePath"] = filename

                # label
                self.custom_data["shapes"] = self._ppocr_shapes(data[1])
                output_file = osp.join(
                    output_path, osp.splitext(filename)[0] + ".json"
                )
                if write:
                    self.save_json(self.custom_data, output_file)
                payloads.append(self.custom_data)
            return payloads

        by_name = {}
        for image_file in image_files:
            image_file = str(image_file)
            key = osp.basename(image_file).lower()
            by_name.setdefault(key, []).append(image_file)
        resolved = {
            key: paths[0] for key, paths in by_name.items() if len(paths) == 1
        }

        payloads_by_target = {}
        for line in raw_lines:
            stripped = line.strip()
            if not stripped:
                continue
            data = stripped.split("\t", 1)
            if len(data) != 2:
                continue
            target = resolved.get(osp.basename(data[0]).lower())
            if target is None:
                continue
            try:
                self.reset()
                imageWidth, imageHeight = self.get_image_size(target)
                self.custom_data["imageHeight"] = imageHeight
                self.custom_data["imageWidth"] = imageWidth
                self.custom_data["imagePath"] = target
                self.custom_data["shapes"] = self._ppocr_shapes(data[1])
            except Exception as exc:  # noqa: BLE001 - reported by the caller
                logger.warning(
                    f"Skipping PPOCR entry {data[0]} ({target}): {exc}"
                )
                payloads_by_target.pop(target, None)
                continue
            payloads_by_target[target] = self.custom_data
        return list(payloads_by_target.values())

    def vlm_r1_ovd_to_custom(
        self, input_data, output_file, image_file, *, write=True
    ):
        """Convert a VLM-R1 OVD answer; ``write=False`` returns the payload."""

        self.reset()
        image_width, image_height = self.get_image_size(image_file)
        bbox_data = self.extract_bbox_answer(input_data)
        for bbox in bbox_data:
            label = bbox["label"]
            xmin, ymin, xmax, ymax = bbox["bbox_2d"]
            points = [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]
            shape = {
                "label": label,
                "points": points,
                "group_id": None,
                "description": None,
                "shape_type": "rectangle",
            }
            self.custom_data["shapes"].append(shape)

        self.custom_data["imagePath"] = osp.basename(image_file)
        self.custom_data["imageHeight"] = image_height
        self.custom_data["imageWidth"] = image_width
        if write:
            self.save_json(self.custom_data, output_file)
        return self.custom_data

    #################################################
    #                Export Methods                 #
    #################################################
    def custom_to_yolo(  # noqa: C901
        self,
        input_file,
        output_file,
        mode,
        skip_empty_files=False,
        obb_boundary_policy="skip",
        data=None,
    ):
        is_empty_file = True
        if data is None:
            if osp.exists(input_file):
                data = self.read_json(input_file)
            else:
                if not skip_empty_files:
                    pathlib.Path(output_file).touch()
                return is_empty_file

        image_width = data["imageWidth"]
        image_height = data["imageHeight"]
        shapes = data["shapes"]
        if mode == "pose":
            if not self.pose_classes:
                raise PoseClassError(
                    "YOLO pose export requires a pose configuration "
                    "(classes + keypoints)"
                )
            pose = PoseSchema(
                classes={
                    name: tuple(keypoints)
                    for name, keypoints in self.pose_classes.items()
                },
                has_visible=getattr(self, "has_visible", True),
            )
            try:
                lines, _skipped = encode_pose_lines(
                    shapes,
                    image_width,
                    image_height,
                    pose,
                    source=str(input_file),
                )
            except FormatValidationError as exc:
                if exc.code == "pose_class":
                    raise PoseClassError(str(exc)) from exc
                raise PoseGroupError(str(exc)) from exc
        else:
            lines, _skipped = encode_lines(
                shapes,
                image_width,
                image_height,
                self.classes,
                mode,
                profile="export",
                obb_boundary_policy=obb_boundary_policy,
            )
        with open(output_file, "w", encoding="utf-8") as f:
            if lines:
                f.write("\n".join(lines) + "\n")
                is_empty_file = False
        return is_empty_file

    def custom_to_voc(
        self,
        image_file,
        input_file,
        output_dir,
        mode,
        skip_empty_files=False,
        data=None,
    ):
        is_emtpy_file = True
        image = self.imread_unicode(image_file, 1)[0]
        image_height, image_width, image_depth = image.shape
        if data is not None:
            # Database export: the mapping already carries the image size and
            # shapes, so the sidecar path is not touched.
            image_width = data["imageWidth"]
            image_height = data["imageHeight"]
            shapes = data["shapes"]
        elif osp.exists(input_file):
            data = self.read_json(input_file)
            shapes = data["shapes"]
        else:
            if not skip_empty_files:
                shapes = []
            else:
                return is_emtpy_file

        image_path = osp.basename(image_file)
        root = ET.Element("annotation")
        ET.SubElement(root, "folder").text = osp.dirname(output_dir)
        ET.SubElement(root, "filename").text = osp.basename(image_path)
        size = ET.SubElement(root, "size")
        ET.SubElement(size, "width").text = str(image_width)
        ET.SubElement(size, "height").text = str(image_height)
        ET.SubElement(size, "depth").text = str(image_depth)
        source = ET.SubElement(root, "source")
        ET.SubElement(source, "database").text = (
            "https://github.com/CVHub520/X-AnyLabeling"
        )
        for shape in shapes:
            label = shape["label"]
            points = self.clamp_points(
                shape["points"], image_width, image_height
            )
            difficult = shape.get("difficult", False)
            object_elem = ET.SubElement(root, "object")
            ET.SubElement(object_elem, "name").text = label
            ET.SubElement(object_elem, "pose").text = "Unspecified"
            ET.SubElement(object_elem, "truncated").text = "0"
            ET.SubElement(object_elem, "occluded").text = "0"
            ET.SubElement(object_elem, "difficult").text = str(int(difficult))
            if shape["shape_type"] == "rectangle" and mode in [
                "rectangle",
                "polygon",
            ]:
                is_emtpy_file = False
                if len(points) == 2:
                    logger.warning(
                        "UserWarning: Diagonal vertex mode is deprecated in X-AnyLabeling release v2.2.0 or later.\n"
                        "Please update your code to accommodate the new four-point mode."
                    )
                    points = rectangle_from_diagonal(points)
                xmin, ymin, xmax, ymax = self.calculate_bounding_box(points)
                bndbox = ET.SubElement(object_elem, "bndbox")
                ET.SubElement(bndbox, "xmin").text = str(int(xmin))
                ET.SubElement(bndbox, "ymin").text = str(int(ymin))
                ET.SubElement(bndbox, "xmax").text = str(int(xmax))
                ET.SubElement(bndbox, "ymax").text = str(int(ymax))
            elif shape["shape_type"] == "polygon" and mode == "polygon":
                points = self.polygon_with_holes(
                    shape, points, image_width, image_height
                )
                if len(points) < 3:
                    continue
                is_emtpy_file = False
                xmin, ymin, xmax, ymax = self.calculate_bounding_box(points)
                bndbox = ET.SubElement(object_elem, "bndbox")
                ET.SubElement(bndbox, "xmin").text = str(int(xmin))
                ET.SubElement(bndbox, "ymin").text = str(int(ymin))
                ET.SubElement(bndbox, "xmax").text = str(int(xmax))
                ET.SubElement(bndbox, "ymax").text = str(int(ymax))
                polygon = ET.SubElement(object_elem, "polygon")
                for i, point in enumerate(points):
                    x_tag = ET.SubElement(polygon, f"x{i+1}")
                    y_tag = ET.SubElement(polygon, f"y{i+1}")
                    x_tag.text = str(point[0])
                    y_tag.text = str(point[1])

        xml_string = ET.tostring(root, encoding="utf-8")
        dom = minidom.parseString(xml_string)
        formatted_xml = dom.toprettyxml(indent="  ")

        with open(output_dir, "w", encoding="utf-8") as f:
            f.write(formatted_xml)

        return is_emtpy_file

    def custom_to_coco(
        self, image_list, input_path, output_path, mode, annotations=None
    ):
        coco_data = self.get_coco_data(mode)

        if mode == "rectangle":
            for i, class_name in enumerate(self.classes):
                coco_data["categories"].append(
                    {"id": i + 1, "name": class_name, "supercategory": ""}
                )
        elif mode == "polygon":
            class_name_to_id = {}
            if self.classes[0] == "__ignore__":
                self.classes = self.classes[1:]
            if self.classes[0] != "_background_":
                self.classes = ["_background_"] + self.classes
            for i, class_name in enumerate(self.classes):
                class_name_to_id[class_name] = i
                coco_data["categories"].append(
                    {"id": i, "name": class_name, "supercategory": None}
                )
        elif mode == "pose":
            for i, (name, keypoints) in enumerate(self.pose_classes.items()):
                coco_data["categories"].append(
                    {
                        "id": i + 1,
                        "name": name,
                        "supercategory": "",
                        "keypoints": keypoints,
                        "skeleton": [],
                    }
                )

        image_id = 0
        annotation_id = 0

        for image_file in image_list:
            # Reset pose_data for each new image when in pose mode
            if mode == "pose":
                pose_data = {}
            elif mode == "polygon":
                polygon_data = {}

            image_name = osp.basename(image_file)
            if annotations is None:
                label_name = osp.splitext(image_name)[0] + ".json"
                label_file = osp.join(input_path, label_name)
                if not osp.exists(label_file):
                    label_file = osp.join(osp.dirname(image_file), label_name)
                    if not osp.exists(label_file):
                        continue

                data = self.read_json(label_file)
            else:
                data = self._annotation_for(annotations, image_file)
                if data is None:
                    continue

            image_width = data["imageWidth"]
            image_height = data["imageHeight"]
            coco_data["images"].append(
                {
                    "license": 0,
                    "url": None,
                    "file_name": image_name,
                    "height": image_height,
                    "width": image_width,
                    "date_captured": None,
                    "id": image_id,
                }
            )
            for shape in data["shapes"]:
                label = shape["label"]
                points = self.clamp_points(
                    shape["points"], image_width, image_height
                )

                group_id = shape.get("group_id", None)
                if group_id is not None:
                    group_id = int(group_id)
                else:
                    group_id = hash(uuid.uuid1())

                difficult = shape.get("difficult", False)
                bbox, area = [], 0
                shape_type = shape["shape_type"]

                if mode == "pose":
                    if shape_type in ["point", "rectangle"]:
                        group_id = int(shape["group_id"])
                        if group_id not in pose_data:
                            pose_data[group_id] = {
                                "rectangle": [],
                                "keypoints": {},
                            }
                        if shape_type == "rectangle":
                            if len(points) == 2:
                                points = rectangle_from_diagonal(points)
                            pose_data[group_id]["rectangle"] = points
                            pose_data[group_id]["box_label"] = label
                        else:
                            x, y = points[0]
                            difficult = shape.get("difficult", False)
                            visible = 1 if difficult is True else 2
                            pose_data[group_id]["keypoints"][label] = [
                                x,
                                y,
                                visible,
                            ]

                elif mode == "rectangle":
                    if shape_type != "rectangle":
                        continue

                    if len(points) == 2:
                        logger.warning(
                            "UserWarning: Diagonal vertex mode is deprecated in X-AnyLabeling release v2.2.0 or later.\n"
                            "Please update your code to accommodate the new four-point mode."
                        )
                        points = rectangle_from_diagonal(points)

                    x_min = min(points[0][0], points[2][0])
                    y_min = min(points[0][1], points[2][1])
                    x_max = max(points[0][0], points[2][0])
                    y_max = max(points[0][1], points[2][1])

                    width = x_max - x_min
                    height = y_max - y_min
                    bbox = [x_min, y_min, width, height]
                    area = width * height
                    if label not in self.classes:
                        continue
                    class_id = self.classes.index(label)

                    annotation = {
                        "id": annotation_id,
                        "image_id": image_id,
                        "category_id": class_id + 1,
                        "bbox": bbox,
                        "area": area,
                        "iscrowd": 0,
                        "ignore": int(difficult),
                        "segmentation": [],
                    }
                    coco_data["annotations"].append(annotation)
                    annotation_id += 1

                elif mode == "polygon":
                    if shape_type != "polygon":
                        continue

                    if label == "__ignore__" or label not in class_name_to_id:
                        continue

                    if shape.get("holes"):
                        points = self.polygon_with_holes(
                            shape, points, image_width, image_height
                        )

                    instance = (label, group_id)

                    if instance not in polygon_data:
                        polygon_data[instance] = {
                            "label": label,
                            "difficult": difficult,
                            "segmentation": [],
                        }
                    flattened_points = [
                        coord for point in points for coord in point
                    ]
                    polygon_data[instance]["segmentation"].append(
                        flattened_points
                    )

            if mode == "pose":
                for data in pose_data.values():
                    points = data["rectangle"]
                    box_label = data["box_label"]
                    if box_label not in self.classes:
                        continue
                    class_id = self.classes.index(box_label)
                    if len(points) == 2:
                        logger.warning(
                            "UserWarning: Diagonal vertex mode is deprecated in X-AnyLabeling release v2.2.0 or later.\n"
                            "Please update your code to accommodate the new four-point mode."
                        )
                        points = rectangle_from_diagonal(points)
                    x_min = min(points[0][0], points[2][0])
                    y_min = min(points[0][1], points[2][1])
                    x_max = max(points[0][0], points[2][0])
                    y_max = max(points[0][1], points[2][1])
                    width = x_max - x_min
                    height = y_max - y_min
                    bbox = [x_min, y_min, width, height]
                    area = width * height

                    keypoints = []
                    kpt_names = self.pose_classes[box_label]
                    num_keypoints = 0
                    for name in kpt_names:
                        # 0: Invisible, 1: Occluded, 2: Visible
                        if name not in data["keypoints"]:
                            if self.has_visible:
                                keypoints += [0, 0, 0]
                            else:
                                keypoints += [0, 0]
                        else:
                            num_keypoints += 1
                            x, y, visible = data["keypoints"][name]
                            x = int(x)
                            y = int(y)
                            if self.has_visible:
                                keypoints += [x, y, visible]
                            else:
                                keypoints += [x, y]

                    annotation = {
                        "id": annotation_id,
                        "image_id": image_id,
                        "category_id": class_id + 1,
                        "bbox": bbox,
                        "area": area,
                        "iscrowd": 0,
                        "keypoints": keypoints,
                        "num_keypoints": num_keypoints,
                        "ignore": int(difficult),
                        "segmentation": [],
                    }
                    coco_data["annotations"].append(annotation)
                    annotation_id += 1

            elif mode == "polygon":
                for _, data in polygon_data.items():
                    area = self.calculate_polygon_area(data["segmentation"])
                    bbox = self.get_min_enclosing_bbox(data["segmentation"])

                    annotation = {
                        "id": annotation_id,
                        "image_id": image_id,
                        "category_id": class_name_to_id[data["label"]],
                        "segmentation": data["segmentation"],
                        "area": area,
                        "bbox": bbox,
                        "iscrowd": 0,
                        "ignore": int(data["difficult"]),
                    }
                    coco_data["annotations"].append(annotation)

                    annotation_id += 1

            image_id += 1

        if mode == "rectangle":
            output_file = osp.join(output_path, "coco_detection.json")
        elif mode == "polygon":
            output_file = osp.join(
                output_path, "coco_instance_segmentation.json"
            )
        elif mode == "pose":
            output_file = osp.join(output_path, "coco_keypoints.json")

        self.save_json(coco_data, output_file, indent=4)

    def custom_to_dota(self, input_file, output_file, data=None):
        if data is None:
            data = self.read_json(input_file)
        w, h = data["imageWidth"], data["imageHeight"]
        with open(output_file, "w", encoding="utf-8") as f:
            for shape in data["shapes"]:
                points = shape["points"]
                shape_type = shape["shape_type"]
                if shape_type != "rotation" or len(points) != 4:
                    continue
                if any(
                    p[0] < 0 or p[0] > w or p[1] < 0 or p[1] > h
                    for p in points
                ):
                    logger.warning(
                        f"{data['imagePath']}: Skip out of bounds coordinates of {points}!"
                    )
                    continue
                label = shape["label"]
                difficult = shape.get("difficult", False)
                x0 = points[0][0]
                y0 = points[0][1]
                x1 = points[1][0]
                y1 = points[1][1]
                x2 = points[2][0]
                y2 = points[2][1]
                x3 = points[3][0]
                y3 = points[3][1]
                f.write(
                    f"{x0} {y0} {x1} {y1} {x2} {y2} {x3} {y3} {label} {int(difficult)}\n"
                )

    def write_empty_mask(
        self,
        output_file: str,
        mapping_table: Dict[str, Any],
        image_width: int,
        image_height: int,
    ) -> None:
        """
        Writes a blank mask image using the configured mask output format.

        Args:
            output_file (str): Destination path for the generated PNG mask.
            mapping_table (Dict[str, Any]): Mask color map configuration.
            image_width (int): Width of the source image in pixels.
            image_height (int): Height of the source image in pixels.
        """
        image_shape = (image_height, image_width)
        output_format = mapping_table["type"]
        if output_format == "grayscale":
            empty_mask = np.zeros(image_shape, dtype=np.uint8)
            cv2.imencode(".png", empty_mask)[1].tofile(output_file)
        elif output_format == "rgb":
            empty_mask = np.zeros(
                (image_height, image_width, 3), dtype=np.uint8
            )
            cv2.imencode(".png", empty_mask)[1].tofile(output_file)
        else:
            raise ValueError("Invalid output format specified")

    def custom_image_to_empty_mask(
        self,
        image_file: str,
        output_file: str,
        mapping_table: Dict[str, Any],
    ) -> None:
        """
        Creates a blank mask from an image file when no label JSON exists.

        Args:
            image_file (str): Source image path used to determine mask size.
            output_file (str): Destination path for the generated PNG mask.
            mapping_table (Dict[str, Any]): Mask color map configuration.
        """
        with Image.open(image_file) as image:
            image_width, image_height = image.size
        self.write_empty_mask(
            output_file, mapping_table, image_width, image_height
        )

    def custom_to_mask(
        self, input_file, output_file, mapping_table, data=None
    ):
        if data is None:
            data = self.read_json(input_file)
        image_width = data["imageWidth"]
        image_height = data["imageHeight"]
        image_shape = (image_height, image_width)

        polygons = []
        for layer_index, shape in enumerate(data["shapes"]):
            shape_type = shape["shape_type"]
            if shape_type != "polygon":
                continue
            points = self.clamp_points(
                shape["points"], image_width, image_height
            )
            polygon = []
            for point in points:
                x, y = point
                polygon.append((int(x), int(y)))
            holes = []
            for ring in shape.get("holes") or []:
                if not isinstance(ring, (list, tuple)) or len(ring) < 3:
                    continue
                clamped_ring = self.clamp_points(
                    ring, image_width, image_height
                )
                holes.append(
                    [(int(point[0]), int(point[1])) for point in clamped_ring]
                )
            polygons.append(
                {
                    "label": shape["label"],
                    "polygon": polygon,
                    "holes": holes,
                    "layer_index": layer_index,
                }
            )

        output_format = mapping_table["type"]
        if output_format not in ["grayscale", "rgb"]:
            raise ValueError("Invalid output format specified")
        mapping_color = mapping_table["colors"]
        label_priority = mapping_table.get("label_priority", {})
        if not isinstance(label_priority, dict):
            raise ValueError("label_priority must be an object")
        unknown_labels = set(label_priority) - set(mapping_color)
        if unknown_labels:
            labels = ", ".join(sorted(unknown_labels))
            raise ValueError(f"Unknown labels in label_priority: {labels}")
        if any(
            isinstance(priority, bool) or not isinstance(priority, int)
            for priority in label_priority.values()
        ):
            raise ValueError("label_priority values must be integers")
        polygons.sort(
            key=lambda item: (
                label_priority.get(item["label"], 0),
                item["layer_index"],
            )
        )

        if output_format == "grayscale":
            # Initialize binary_mask
            binary_mask = np.zeros(image_shape, dtype=np.uint8)

            for item in polygons:
                label, polygon = item["label"], item["polygon"]
                if label in mapping_color:
                    cv2.fillPoly(
                        binary_mask,
                        [np.array(polygon, dtype=np.int32)],
                        mapping_color[label],
                    )
                    for hole in item["holes"]:
                        cv2.fillPoly(
                            binary_mask,
                            [np.array(hole, dtype=np.int32)],
                            0,
                        )

            cv2.imencode(".png", binary_mask)[1].tofile(output_file)

        elif output_format == "rgb":
            # Initialize rgb_mask
            color_mask = np.zeros(
                (image_height, image_width, 3), dtype=np.uint8
            )

            for item in polygons:
                label, polygon = item["label"], item["polygon"]
                if label in mapping_color:
                    color = mapping_color[label]
                    cv2.fillPoly(
                        color_mask,
                        [np.array(polygon, dtype=np.int32)],
                        color,
                    )
                    for hole in item["holes"]:
                        cv2.fillPoly(
                            color_mask,
                            [np.array(hole, dtype=np.int32)],
                            0,
                        )

            cv2.imencode(".png", cv2.cvtColor(color_mask, cv2.COLOR_BGR2RGB))[
                1
            ].tofile(output_file)

    def custom_to_mot(self, input_path, save_path, annotations=None):
        mot_structure = {
            "sequence": dict(
                name="MOT",
                imDir=osp.basename(save_path),
                frameRate=30,
                seqLength=None,
                imWidth=None,
                imHeight=None,
                imExt=None,
            ),
            "det": [],
            "gt": [],
        }
        seg_len, im_widht, im_height, im_ext = 0, None, None, None

        if annotations is None:
            label_file_list = os.listdir(input_path)
            label_file_list.sort(key=self._mot_label_sort_key)
            entries = []
            for label_file_name in label_file_list:
                if not label_file_name.endswith("json"):
                    continue
                entries.append(
                    (
                        label_file_name,
                        self.read_json(
                            os.path.join(input_path, label_file_name)
                        ),
                    )
                )
        else:
            entries = self._mapped_entries(annotations)

        for label_file_name, data in entries:

            seg_len += 1
            if im_widht is None:
                im_widht = data["imageWidth"]
            if im_height is None:
                im_height = data["imageHeight"]
            if im_ext is None:
                im_ext = osp.splitext(osp.basename(data["imagePath"]))[-1]

            frame_id = self._mot_frame_id(label_file_name)

            for shape in data["shapes"]:
                if shape["shape_type"] != "rectangle":
                    continue
                difficult = shape.get("difficult", False)
                if shape["label"] not in self.classes:
                    continue
                class_id = int(self.classes.index(shape["label"]))
                track_id = int(shape["group_id"]) if shape["group_id"] else -1
                points = self.clamp_points(
                    shape["points"], im_widht, im_height
                )
                if len(points) == 2:
                    logger.warning(
                        "UserWarning: Diagonal vertex mode is deprecated in X-AnyLabeling release v2.2.0 or later.\n"
                        "Please update your code to accommodate the new four-point mode."
                    )
                    points = rectangle_from_diagonal(points)
                xmin = int(points[0][0])
                ymin = int(points[0][1])
                xmax = int(points[2][0])
                ymax = int(points[2][1])
                boxw = xmax - xmin
                boxh = ymax - ymin
                det = [frame_id, -1, xmin, ymin, boxw, boxh, 1, -1, -1, -1]
                gt = [
                    frame_id,
                    track_id,
                    xmin,
                    ymin,
                    boxw,
                    boxh,
                    int(not difficult),
                    class_id,
                    1,
                ]
                mot_structure["det"].append(det)
                mot_structure["gt"].append(gt)

        # Save seqinfo.ini
        mot_structure["sequence"]["seqLength"] = seg_len
        mot_structure["sequence"]["imWidth"] = im_widht
        mot_structure["sequence"]["imHeight"] = im_height
        mot_structure["sequence"]["imExt"] = im_ext
        config = configparser.ConfigParser()
        config.add_section("Sequence")
        for key, value in mot_structure["sequence"].items():
            config["Sequence"][key] = str(value)
        with open(osp.join(save_path, "seqinfo.ini"), "w") as f:
            config.write(f)
        # Save det.txt
        with open(osp.join(save_path, "det.txt"), "w", encoding="utf-8") as f:
            for row in mot_structure["det"]:
                f.write(",".join(map(str, row)) + "\n")
        # Save gt.txt
        with open(osp.join(save_path, "gt.txt"), "w", encoding="utf-8") as f:
            for row in mot_structure["gt"]:
                f.write(",".join(map(str, row)) + "\n")

    def custom_to_mots(self, input_path, save_path, annotations=None):
        mots_structure = {
            "sequence": dict(
                name="MOTS",
                imDir=osp.basename(save_path),
                frameRate=30,
                seqLength=None,
                imWidth=None,
                imHeight=None,
                imExt=None,
            ),
            "gt": [],
        }
        seg_len, im_widht, im_height, im_ext = 0, None, None, None

        if annotations is None:
            label_file_list = os.listdir(input_path)
            label_file_list.sort(key=self._mot_label_sort_key)
            entries = []
            for label_file_name in label_file_list:
                if not label_file_name.endswith("json"):
                    continue
                entries.append(
                    (
                        label_file_name,
                        self.read_json(
                            os.path.join(input_path, label_file_name)
                        ),
                    )
                )
        else:
            entries = self._mapped_entries(annotations)

        for label_file_name, data in entries:

            seg_len += 1
            if im_widht is None:
                im_widht = data["imageWidth"]
            if im_height is None:
                im_height = data["imageHeight"]
            if im_ext is None:
                im_ext = osp.splitext(osp.basename(data["imagePath"]))[-1]

            frame_id = self._mot_frame_id(label_file_name)

            for shape in data["shapes"]:
                if shape["shape_type"] != "polygon":
                    continue
                if shape["label"] not in self.classes:
                    continue
                class_id = int(self.classes.index(shape["label"]))
                track_id = int(shape["group_id"]) if shape["group_id"] else -1
                points = self.clamp_points(
                    shape["points"], im_widht, im_height
                )
                gt = [
                    frame_id,
                    track_id,
                    class_id,
                    im_height,
                    im_widht,
                    points,
                ]
                mots_structure["gt"].append(gt)

        # Save seqinfo.ini
        mots_structure["sequence"]["seqLength"] = seg_len
        mots_structure["sequence"]["imWidth"] = im_widht
        mots_structure["sequence"]["imHeight"] = im_height
        mots_structure["sequence"]["imExt"] = im_ext
        config = configparser.ConfigParser()
        config.add_section("Sequence")
        for key, value in mots_structure["sequence"].items():
            config["Sequence"][key] = str(value)
        with open(osp.join(save_path, "seqinfo.ini"), "w") as f:
            config.write(f)
        # Save gt.txt
        with open(
            osp.join(save_path, "custom_gt.txt"), "w", encoding="utf-8"
        ) as f:
            for row in mots_structure["gt"]:
                f.write(" ".join(map(str, row)) + "\n")

    def custom_to_odvg(
        self, image_list, label_path, save_path, annotations=None
    ):
        # Save label_map.json
        label_map = {}
        for i, c in enumerate(self.classes):
            label_map[i] = c
        label_map_file = osp.join(save_path, "label_map.json")
        with open(label_map_file, "w") as f:
            json.dump(label_map, f)
        # Save od.json
        od_data = []
        for image_file in image_list:
            image_name = osp.basename(image_file)
            if annotations is None:
                label_name = osp.splitext(image_name)[0] + ".json"
                label_file = osp.join(label_path, label_name)
                if not osp.exists(label_file):
                    label_file = osp.join(osp.dirname(image_file), label_name)
                width, height = self.get_image_size(image_file)
                data = self.read_json(label_file)
            else:
                data = self._annotation_for(annotations, image_file)
                if data is None:
                    continue
                width = data["imageWidth"]
                height = data["imageHeight"]
            instances = []
            for shape in data["shapes"]:
                if (
                    shape["shape_type"] != "rectangle"
                    or shape["label"] not in self.classes
                ):
                    continue
                points = self.clamp_points(shape["points"], width, height)
                xmin = float(points[0][0])
                ymin = float(points[0][1])
                xmax = float(points[2][0])
                ymax = float(points[2][1])
                bbox = [xmin, ymin, xmax, ymax]
                label = self.classes.index(shape["label"])
                category = shape["label"]
                instances.append(
                    {"bbox": bbox, "label": label, "category": category}
                )
            od_data.append(
                {
                    "filename": image_name,
                    "height": height,
                    "width": width,
                    "detection": {"instances": instances},
                }
            )
        od_file = osp.join(save_path, "od.json")
        with jsonlines.open(od_file, mode="w") as writer:
            writer.write_all(od_data)

    def custom_to_vlm_r1_ovd(
        self, image_list, label_path, save_path, prefix="", annotations=None
    ):
        with jsonlines.open(save_path, mode="w") as writer:
            for i, image_file in enumerate(image_list):
                image_name = osp.basename(image_file)
                if annotations is None:
                    label_name = osp.splitext(image_name)[0] + ".json"
                    label_file = osp.join(label_path, label_name)
                    if not osp.exists(label_file):
                        label_file = osp.join(
                            osp.dirname(image_file), label_name
                        )

                    width, height = self.get_image_size(image_file)
                    data = self.read_json(label_file)
                else:
                    data = self._annotation_for(annotations, image_file)
                    if data is None:
                        continue
                    width = data["imageWidth"]
                    height = data["imageHeight"]
                box_labels, unique_labels = [], set()
                for shape in data["shapes"]:
                    if shape["shape_type"] != "rectangle":
                        continue

                    points = self.clamp_points(shape["points"], width, height)
                    xmin = int(points[0][0])
                    ymin = int(points[0][1])
                    xmax = int(points[2][0])
                    ymax = int(points[2][1])

                    label = shape["label"]
                    if not self.classes:
                        box_labels.append(
                            {
                                "bbox_2d": [xmin, ymin, xmax, ymax],
                                "label": label,
                            }
                        )
                        unique_labels.add(label)
                    else:
                        if label in self.classes:
                            box_labels.append(
                                {
                                    "bbox_2d": [xmin, ymin, xmax, ymax],
                                    "label": label,
                                }
                            )
                            unique_labels.add(label)

                if not box_labels and not self.classes:
                    continue

                if self.classes and not box_labels:
                    answer = "None"
                else:
                    box_strings = [
                        f'{{"bbox_2d": {b["bbox_2d"]}, "label": "{b["label"]}"}}'
                        for b in box_labels
                    ]
                    boxes_str = ",\n ".join(box_strings)
                    answer = f"""```json\n[\n{boxes_str}\n]\n```"""

                if self.classes:
                    labels = self.classes
                else:
                    labels = list(unique_labels)

                question = f"Please carefully check the image and detect the following objects: {labels}. "
                question = (
                    question
                    + 'Output the bbox coordinates of detected objects in JSON format in <answer></answer>. The bbox coordinate format should be: \n```json\n[{"bbox_2d": [x1, y1, x2, y2], "label": "object name"},\n{"bbox_2d": [x1, y1, x2, y2], "label": "object name"},\n...\n]\n```\n. If no targets are detected in the image, simply respond with "None".'
                )

                item = {
                    "id": i + 1,
                    "image": prefix + image_name,
                    "conversations": [
                        {"from": "human", "value": question},
                        {"from": "assistant", "value": answer},
                    ],
                }

                writer.write(item)

    def custom_to_ppocr(
        self, image_file, label_file, save_path, mode, data=None
    ):
        if data is None:
            if label_file is None or not osp.exists(label_file):
                # KIE callers union the returned set; keep the return type
                # stable instead of returning None like the old early return.
                return set() if mode == "kie" else None
            data = self.read_json(label_file)
        image_name = osp.basename(image_file)
        prefix = osp.splitext(image_name)[0]
        dir_name = osp.basename(osp.dirname(image_file))

        avaliable_shape_types = [
            "rectangle",
            "rotation",
            "polygon",
            "quadrilateral",
        ]
        img = cv2.imdecode(np.fromfile(image_file, dtype=np.uint8), 1)
        image_width = data["imageWidth"]
        image_height = data["imageHeight"]

        if mode == "rec":
            crop_img_count, rec_gt, annotations = 0, [], []
            Label_file = osp.join(save_path, "Label.txt")
            rec_gt_file = osp.join(save_path, "rec_gt.txt")
            save_crop_img_path = osp.join(save_path, "crop_img")

            for shape in data["shapes"]:
                shape_type = shape["shape_type"]
                if shape_type not in avaliable_shape_types:
                    continue
                transcription = shape["description"]
                difficult = shape.get("difficult", False)
                points = [
                    list(map(int, p))
                    for p in self.clamp_points(
                        shape["points"], image_width, image_height
                    )
                ]
                annotations.append(
                    dict(
                        transcription=transcription,
                        points=points,
                        difficult=difficult,
                    )
                )
                if len(points) > 4:
                    points = self.gen_quad_from_poly(np.array(points))
                assert len(points) == 4
                img_crop = self.get_rotate_crop_image(
                    img, np.array(points, np.float32)
                )
                if img_crop is None:
                    logger.warning(
                        f"Can not recognise the detection box in {image_file}. Please change manually"
                    )
                    continue
                crop_img_filenmame = f"{prefix}_crop_{crop_img_count}.jpg"
                crop_img_file = osp.join(
                    save_crop_img_path, crop_img_filenmame
                )
                cv2.imencode(".jpg", img_crop)[1].tofile(crop_img_file)
                rec_gt.append(
                    f"crop_img/{crop_img_filenmame}\t{transcription}\n"
                )
                crop_img_count += 1
            if annotations:
                Label = f"{dir_name}/{image_name}\t{json.dumps(annotations, ensure_ascii=False)}\n"
                with open(Label_file, "a", encoding="utf-8") as f:
                    f.write(Label)
                with open(rec_gt_file, "a", encoding="utf-8") as f:
                    for item in rec_gt:
                        f.write(item)
        elif mode == "kie":
            annotations, class_set = [], set()
            ppocr_kie_file = osp.join(save_path, "ppocr_kie.json")
            for shape in data["shapes"]:
                shape_type = shape["shape_type"]
                if shape_type not in avaliable_shape_types:
                    continue
                label = shape["label"]
                class_set.add(label)
                transcription = shape["description"]
                group_id = shape.get("group_id", 0)
                kie_linking = shape.get("kie_linking", [])
                difficult = shape.get("difficult", False)
                points = [list(map(int, p)) for p in shape["points"]]
                annotations.append(
                    dict(
                        transcription=transcription,
                        label=label,
                        points=points,
                        difficult=difficult,
                        id=group_id,
                        linking=kie_linking,
                    )
                )
            if annotations:
                item = f"{dir_name}/{image_name}\t{json.dumps(annotations, ensure_ascii=False)}\n"
                with open(ppocr_kie_file, "a", encoding="utf-8") as f:
                    f.write(item)
            return class_set
