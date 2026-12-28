import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np
import yaml
from PIL import Image

from anylabeling.views.labeling.label_converter import (
    LabelConverter,
    PoseClassError,
    PoseGroupError,
    YoloAnnotationError,
)
from anylabeling.services.formats.geometry import holes_to_slit, ring_area
from anylabeling.services.formats.label_converter import (
    rle_to_polygons,
    rle_to_shapes,
)


class TestLabelConverterClasses(unittest.TestCase):
    def test_explicit_classes_keep_dataset_order_and_dedupe(self):
        converter = LabelConverter(classes=["dog", "cat", "dog", " "])
        self.assertEqual(converter.classes, ["dog", "cat"])

    def test_export_reads_database_category_order(self):
        from types import SimpleNamespace

        from anylabeling.views.labeling.utils.export import (
            _dataset_category_names,
        )

        class Repository:
            def category_counts(self):
                return [
                    {"name": "zebra", "object_count": 2},
                    {"name": "cat", "object_count": 1},
                    {"name": "unused", "object_count": 0},
                ]

        host = SimpleNamespace(dataset_repository=Repository())
        self.assertEqual(
            _dataset_category_names(host), ["zebra", "cat", "unused"]
        )


class TestLabelConverterPoseConfig(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil

        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def _write_pose_cfg(self, data):
        cfg_path = os.path.join(self.temp_dir, "pose.yaml")
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False)
        return cfg_path

    def test_missing_has_visible_defaults_to_true(self):
        cfg_path = self._write_pose_cfg(
            {"classes": {"person": ["nose", "left_eye"]}}
        )

        converter = LabelConverter(pose_cfg_file=cfg_path)

        self.assertTrue(converter.has_visible)
        self.assertEqual(converter.classes, ["person"])

    def test_explicit_has_visible_false_is_respected(self):
        cfg_path = self._write_pose_cfg(
            {
                "has_visible": False,
                "classes": {"person": ["nose", "left_eye"]},
            }
        )

        converter = LabelConverter(pose_cfg_file=cfg_path)

        self.assertFalse(converter.has_visible)

    def test_missing_classes_raises_value_error(self):
        cfg_path = self._write_pose_cfg({"has_visible": True})

        with self.assertRaises(ValueError):
            LabelConverter(pose_cfg_file=cfg_path)


class TestLabelConverterPoseExport(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        cfg_path = os.path.join(self.temp_dir.name, "pose.yaml")
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(
                {"classes": {"person": ["nose", "left_eye"]}},
                f,
                sort_keys=False,
            )
        self.converter = LabelConverter(pose_cfg_file=cfg_path)

    def _export(self, shapes):
        label_file = os.path.join(self.temp_dir.name, "label.json")
        output_file = os.path.join(self.temp_dir.name, "label.txt")
        with open(label_file, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "imagePath": "image.jpg",
                    "imageWidth": 100,
                    "imageHeight": 50,
                    "shapes": shapes,
                },
                f,
            )
        self.converter.custom_to_yolo(label_file, output_file, "pose")
        return label_file, output_file

    def test_missing_rectangle_reports_group_and_label_file(self):
        shapes = [
            {
                "label": "nose",
                "shape_type": "point",
                "points": [[10, 20]],
                "group_id": 7,
            }
        ]

        with self.assertRaisesRegex(
            PoseGroupError,
            r"Missing rectangle/box_label.*group_id=7.*label\.json",
        ):
            self._export(shapes)

    def test_unknown_box_label_reports_expected_classes(self):
        shapes = [
            {
                "label": "animal",
                "shape_type": "rectangle",
                "points": [[0, 0], [50, 0], [50, 40], [0, 40]],
                "group_id": 9,
            }
        ]

        with self.assertRaisesRegex(
            PoseClassError,
            r"Unknown box_label 'animal'.*group_id=9.*\['person'\]",
        ):
            self._export(shapes)

    def test_missing_group_id_raises_pose_group_error(self):
        shapes = [
            {
                "label": "nose",
                "shape_type": "point",
                "points": [[10, 20]],
                "group_id": None,
            }
        ]

        with self.assertRaisesRegex(PoseGroupError, "group_id is None"):
            self._export(shapes)

    def test_invalid_group_id_raises_pose_group_error(self):
        shapes = [
            {
                "label": "nose",
                "shape_type": "point",
                "points": [[10, 20]],
                "group_id": "invalid",
            }
        ]

        with self.assertRaisesRegex(PoseGroupError, "Invalid group_id"):
            self._export(shapes)

    def test_valid_pose_export_is_unchanged(self):
        shapes = [
            {
                "label": "person",
                "shape_type": "rectangle",
                "points": [[0, 0], [50, 0], [50, 40], [0, 40]],
                "group_id": 1,
            },
            {
                "label": "nose",
                "shape_type": "point",
                "points": [[25, 20]],
                "group_id": 1,
            },
        ]

        _, output_file = self._export(shapes)

        with open(output_file, "r", encoding="utf-8") as f:
            self.assertEqual(
                f.read(),
                "0 0.25 0.4 0.5 0.8 0.25 0.4 2 0 0 0\n",
            )


class TestLabelConverterObbBounds(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.classes_file = os.path.join(self.temp_dir, "classes.txt")
        with open(self.classes_file, "w", encoding="utf-8") as f:
            f.write("plane\n")
        self.converter = LabelConverter(classes_file=self.classes_file)

    def tearDown(self):
        import shutil

        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def _write_label_file(self, points):
        label_file = os.path.join(self.temp_dir, "label.json")
        data = {
            "imagePath": "image.jpg",
            "imageWidth": 100,
            "imageHeight": 50,
            "shapes": [
                {
                    "label": "plane",
                    "shape_type": "rotation",
                    "points": points,
                }
            ],
        }
        with open(label_file, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return label_file

    def test_dota_skips_rotation_shape_with_any_out_of_bounds_point(self):
        label_file = self._write_label_file(
            [[-1, 10], [20, 10], [20, 20], [10, 20]]
        )
        output_file = os.path.join(self.temp_dir, "label.txt")

        self.converter.custom_to_dota(label_file, output_file)

        with open(output_file, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "")

    def test_yolo_obb_skips_rotation_shape_with_any_out_of_bounds_point(self):
        label_file = self._write_label_file(
            [[-1, 10], [20, 10], [20, 20], [10, 20]]
        )
        output_file = os.path.join(self.temp_dir, "label.txt")

        self.converter.custom_to_yolo(label_file, output_file, "obb")

        with open(output_file, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "")


class TestLabelConverterYoloExport(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        classes_file = os.path.join(self.temp_dir.name, "classes.txt")
        with open(classes_file, "w", encoding="utf-8") as f:
            f.write("person\n")
        self.converter = LabelConverter(classes_file=classes_file)

    def _export(self, mode, shape):
        label_file = os.path.join(self.temp_dir.name, f"{mode}.json")
        output_file = os.path.join(self.temp_dir.name, f"{mode}.txt")
        with open(label_file, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "imagePath": "image.jpg",
                    "imageWidth": 100,
                    "imageHeight": 50,
                    "shapes": [shape],
                },
                f,
            )
        self.converter.custom_to_yolo(label_file, output_file, mode)
        with open(output_file, "r", encoding="utf-8") as f:
            return f.read()

    def test_hbb_export(self):
        output = self._export(
            "hbb",
            {
                "label": "person",
                "shape_type": "rectangle",
                "points": [[10, 10], [90, 10], [90, 40], [10, 40]],
            },
        )

        self.assertEqual(output, "0 0.500000 0.500000 0.800000 0.600000\n")

    def test_seg_export(self):
        output = self._export(
            "seg",
            {
                "label": "person",
                "shape_type": "polygon",
                "points": [[0, 0], [100, 0], [100, 50]],
            },
        )

        self.assertEqual(output, "0 0.0 0.0 0.99 0.0 0.99 0.98\n")


class TestLabelConverterMaskExport(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.converter = LabelConverter()
        self.mapping_table = {"type": "grayscale", "colors": {"cat": 1}}

    def _write_label_file(self, shapes):
        label_file = os.path.join(self.temp_dir.name, "label.json")
        data = {
            "imagePath": "image.jpg",
            "imageWidth": 4,
            "imageHeight": 3,
            "shapes": shapes,
        }
        with open(label_file, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return label_file

    def _overlapping_shapes(self, car_first=False):
        road = {
            "label": "road",
            "shape_type": "polygon",
            "points": [[0, 0], [3, 0], [3, 2], [0, 2]],
        }
        car = {
            "label": "car",
            "shape_type": "polygon",
            "points": [[1, 1], [2, 1], [2, 2], [1, 2]],
        }
        return [car, road] if car_first else [road, car]

    def _export_mask(self, shapes, mapping_table):
        label_file = self._write_label_file(shapes)
        output_file = os.path.join(self.temp_dir.name, "mask.png")
        self.converter.custom_to_mask(label_file, output_file, mapping_table)
        return output_file

    def test_custom_to_mask_writes_blank_mask_for_empty_labels(self):
        label_file = self._write_label_file([])
        output_file = os.path.join(self.temp_dir.name, "mask.png")

        self.converter.custom_to_mask(
            label_file, output_file, self.mapping_table
        )

        mask = cv2.imread(output_file, cv2.IMREAD_UNCHANGED)
        self.assertIsNotNone(mask)
        self.assertEqual(mask.shape, (3, 4))
        self.assertTrue(np.all(mask == 0))

    def test_custom_to_mask_uses_annotation_layer_order(self):
        mapping_table = {
            "type": "grayscale",
            "colors": {"road": 1, "car": 2},
        }

        output_file = self._export_mask(
            self._overlapping_shapes(), mapping_table
        )

        mask = cv2.imread(output_file, cv2.IMREAD_UNCHANGED)
        self.assertEqual(mask[0, 0], 1)
        self.assertEqual(mask[1, 1], 2)

    def test_custom_to_mask_uses_label_priority_before_layer_order(self):
        mapping_table = {
            "type": "grayscale",
            "colors": {"road": 1, "car": 2},
            "label_priority": {"road": 0, "car": 10},
        }

        output_file = self._export_mask(
            self._overlapping_shapes(car_first=True), mapping_table
        )

        mask = cv2.imread(output_file, cv2.IMREAD_UNCHANGED)
        self.assertEqual(mask[0, 0], 1)
        self.assertEqual(mask[1, 1], 2)

    def test_custom_to_mask_uses_layer_order_for_equal_priorities(self):
        mapping_table = {
            "type": "grayscale",
            "colors": {"road": 1, "car": 2},
            "label_priority": {"road": 5, "car": 5},
        }

        output_file = self._export_mask(
            self._overlapping_shapes(car_first=True), mapping_table
        )

        mask = cv2.imread(output_file, cv2.IMREAD_UNCHANGED)
        self.assertEqual(mask[1, 1], 1)

    def test_custom_to_mask_applies_priority_to_rgb_output(self):
        mapping_table = {
            "type": "rgb",
            "colors": {"road": [10, 20, 30], "car": [40, 50, 60]},
            "label_priority": {"car": 10},
        }

        output_file = self._export_mask(
            self._overlapping_shapes(car_first=True), mapping_table
        )

        mask = np.asarray(Image.open(output_file))
        np.testing.assert_array_equal(mask[0, 0], [10, 20, 30])
        np.testing.assert_array_equal(mask[1, 1], [40, 50, 60])

    def test_custom_to_mask_rejects_invalid_label_priority(self):
        label_file = self._write_label_file([])
        output_file = os.path.join(self.temp_dir.name, "mask.png")

        with self.assertRaisesRegex(
            ValueError, "label_priority must be an object"
        ):
            self.converter.custom_to_mask(
                label_file,
                output_file,
                {
                    "type": "grayscale",
                    "colors": {"cat": 1},
                    "label_priority": ["cat"],
                },
            )

        with self.assertRaisesRegex(
            ValueError, "Unknown labels in label_priority: dog"
        ):
            self.converter.custom_to_mask(
                label_file,
                output_file,
                {
                    "type": "grayscale",
                    "colors": {"cat": 1},
                    "label_priority": {"dog": 1},
                },
            )

        with self.assertRaisesRegex(
            ValueError, "label_priority values must be integers"
        ):
            self.converter.custom_to_mask(
                label_file,
                output_file,
                {
                    "type": "grayscale",
                    "colors": {"cat": 1},
                    "label_priority": {"cat": True},
                },
            )

    def test_custom_image_to_empty_mask_uses_source_image_size(self):
        image_file = os.path.join(self.temp_dir.name, "image.png")
        output_file = os.path.join(self.temp_dir.name, "mask.png")
        Image.new("RGB", (5, 2), color=(255, 255, 255)).save(image_file)

        self.converter.custom_image_to_empty_mask(
            image_file, output_file, self.mapping_table
        )

        mask = cv2.imread(output_file, cv2.IMREAD_UNCHANGED)
        self.assertIsNotNone(mask)
        self.assertEqual(mask.shape, (2, 5))
        self.assertTrue(np.all(mask == 0))

    def test_custom_image_to_empty_mask_supports_rgb_output(self):
        image_file = os.path.join(self.temp_dir.name, "image.png")
        output_file = os.path.join(self.temp_dir.name, "mask.png")
        mapping_table = {"type": "rgb", "colors": {"cat": [1, 2, 3]}}
        Image.new("RGB", (5, 2), color=(255, 255, 255)).save(image_file)

        self.converter.custom_image_to_empty_mask(
            image_file, output_file, mapping_table
        )

        mask = cv2.imread(output_file, cv2.IMREAD_UNCHANGED)
        self.assertIsNotNone(mask)
        self.assertEqual(mask.shape, (2, 5, 3))
        self.assertTrue(np.all(mask == 0))


class TestLabelConverterVocValidation(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.converter = LabelConverter()
        self.input_file = os.path.join(self.temp_dir.name, "input.xml")
        self.output_file = os.path.join(self.temp_dir.name, "output.json")

    def _convert(self, objects, mode="rectangle"):
        xml = (
            "<annotation><filename>image.jpg</filename>"
            "<size><width>100</width><height>50</height></size>"
            f"{objects}</annotation>"
        )
        with open(self.input_file, "w", encoding="utf-8") as f:
            f.write(xml)
        self.converter.voc_to_custom(
            self.input_file, self.output_file, "image.jpg", mode
        )
        with open(self.output_file, "r", encoding="utf-8") as f:
            return json.load(f)

    def test_missing_geometry_is_skipped(self):
        objects = (
            "<object><name>missing</name></object>"
            "<object><name>valid</name><bndbox>"
            "<xmin>1</xmin><ymin>2</ymin><xmax>3</xmax><ymax>4</ymax>"
            "</bndbox></object>"
        )

        with mock.patch(
            "anylabeling.views.labeling.label_converter.logger.warning"
        ) as warning:
            data = self._convert(objects)

        self.assertEqual(
            [shape["label"] for shape in data["shapes"]], ["valid"]
        )
        warning.assert_called_once()
        self.assertIn("VOC object 1", warning.call_args.args[0])
        self.assertIn(self.input_file, warning.call_args.args[0])

    def test_incomplete_geometry_is_skipped(self):
        objects = (
            "<object><name>incomplete</name><bndbox>"
            "<xmin>1</xmin><ymin>2</ymin><xmax>3</xmax>"
            "</bndbox></object>"
        )

        with mock.patch(
            "anylabeling.views.labeling.label_converter.logger.warning"
        ) as warning:
            data = self._convert(objects)

        self.assertEqual(data["shapes"], [])
        warning.assert_called_once()
        self.assertIn("bndbox/ymax", warning.call_args.args[0])


try:
    from pycocotools import mask as mask_utils

    HAS_PYCOCOTOOLS = True
except ImportError:
    HAS_PYCOCOTOOLS = False


def _uncompressed_rle(mask):
    pixels = mask.flatten(order="F")
    counts = []
    run = 0
    last = 0
    for pixel in pixels:
        if pixel == last:
            run += 1
        else:
            counts.append(run)
            run = 1
            last = pixel
    counts.append(run)
    return {"counts": counts, "size": list(mask.shape)}


@unittest.skipUnless(HAS_PYCOCOTOOLS, "pycocotools is not installed")
class TestLabelConverterCocoRleImport(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.input_file = os.path.join(self.temp_dir, "coco.json")
        self.converter = LabelConverter()

    def tearDown(self):
        import shutil

        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def _import(self, segmentation):
        return self._import_annotations(
            [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "segmentation": segmentation,
                    "bbox": [3, 2, 4, 4],
                    "area": 16,
                    "iscrowd": 1,
                }
            ]
        )

    def _import_annotations(self, annotations):
        data = {
            "images": [
                {"id": 1, "file_name": "image.jpg", "width": 10, "height": 10}
            ],
            "categories": [{"id": 1, "name": "cat"}],
            "annotations": annotations,
        }
        with open(self.input_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

        self.converter.coco_to_custom(
            self.input_file, self.temp_dir, "polygon"
        )
        output_file = os.path.join(self.temp_dir, "image.json")
        with open(output_file, "r", encoding="utf-8") as f:
            return json.load(f)["shapes"]

    @staticmethod
    def _restore_pixels(shapes, size):
        """Rasterize shapes (outer plus holes) back to a mask."""

        restored = np.zeros(size, dtype=np.uint8)
        for shape in shapes:
            cv2.fillPoly(
                restored, [np.array(shape["points"], dtype=np.int32)], 1
            )
            for hole in shape.get("holes", []):
                cv2.fillPoly(
                    restored, [np.array(hole, dtype=np.int32)], 0
                )
        return restored

    @staticmethod
    def _rectangle_mask():
        mask = np.zeros((10, 10), dtype=np.uint8)
        mask[2:6, 3:7] = 1
        return mask

    def test_uncompressed_rle_counts_imported_as_polygon(self):
        shapes = self._import(_uncompressed_rle(self._rectangle_mask()))

        self.assertEqual(len(shapes), 1)
        shape = shapes[0]
        self.assertEqual(shape["label"], "cat")
        self.assertEqual(shape["shape_type"], "polygon")
        xs = [p[0] for p in shape["points"]]
        ys = [p[1] for p in shape["points"]]
        self.assertGreaterEqual(min(xs), 2)
        self.assertLessEqual(max(xs), 7)
        self.assertGreaterEqual(min(ys), 1)
        self.assertLessEqual(max(ys), 6)

    def test_compressed_rle_counts_imported_as_polygon(self):
        mask = self._rectangle_mask()
        rle = mask_utils.encode(np.asfortranarray(mask))
        rle["counts"] = rle["counts"].decode("utf-8")

        shapes = self._import(rle)

        self.assertEqual(len(shapes), 1)
        self.assertEqual(shapes[0]["shape_type"], "polygon")
        self.assertEqual(shapes[0]["label"], "cat")

    def test_disconnected_rle_regions_share_group_id(self):
        mask = self._rectangle_mask()
        mask[7:9, 7:9] = 1

        shapes = self._import(_uncompressed_rle(mask))

        self.assertEqual(len(shapes), 2)
        self.assertIsNotNone(shapes[0]["group_id"])
        self.assertEqual(shapes[0]["group_id"], shapes[1]["group_id"])

    def test_polygon_list_segmentation_still_works(self):
        shapes = self._import([[1.0, 1.0, 5.0, 1.0, 5.0, 5.0, 1.0, 5.0]])

        self.assertEqual(len(shapes), 1)
        self.assertEqual(shapes[0]["shape_type"], "polygon")
        self.assertEqual(
            shapes[0]["points"],
            [[1.0, 1.0], [5.0, 1.0], [5.0, 5.0], [1.0, 5.0]],
        )

    def test_lossy_regions_fail_before_writing(self):
        for region in ("pixel", "line"):
            with self.subTest(region=region):
                mask = np.zeros((10, 10), dtype=np.uint8)
                if region == "pixel":
                    mask[4, 4] = 1
                else:
                    mask[2:7, 4] = 1
                output = os.path.join(self.temp_dir, "image.json")
                with open(output, "w", encoding="utf-8") as f:
                    f.write("existing annotation")
                with self.assertRaisesRegex(ValueError, "losslessly"):
                    self._import(_uncompressed_rle(mask))
                with open(output, encoding="utf-8") as f:
                    self.assertEqual(f.read(), "existing annotation")

    def test_hole_is_imported_as_a_hole_instead_of_failing(self):
        mask = np.zeros((10, 10), dtype=np.uint8)
        mask[1:9, 1:9] = 1
        mask[3:7, 3:7] = 0

        shapes = self._import(_uncompressed_rle(mask))

        self.assertEqual(len(shapes), 1)
        shape = shapes[0]
        self.assertEqual(shape["shape_type"], "polygon")
        self.assertIsNone(shape["group_id"])
        self.assertEqual(len(shape["holes"]), 1)
        self.assertEqual(shape["points"][0], [1.0, 1.0])
        np.testing.assert_array_equal(
            self._restore_pixels(shapes, mask.shape), mask
        )
        hole = shape["holes"][0]
        self.assertEqual(
            (min(p[0] for p in hole), max(p[0] for p in hole)), (3.0, 6.0)
        )
        self.assertEqual(
            (min(p[1] for p in hole), max(p[1] for p in hole)), (3.0, 6.0)
        )

    def test_multiple_holes_are_imported(self):
        mask = np.zeros((10, 10), dtype=np.uint8)
        mask[1:9, 1:9] = 1
        mask[2:4, 2:4] = 0
        mask[5:7, 5:7] = 0

        shapes = self._import(_uncompressed_rle(mask))

        self.assertEqual(len(shapes), 1)
        self.assertEqual(len(shapes[0]["holes"]), 2)
        np.testing.assert_array_equal(
            self._restore_pixels(shapes, mask.shape), mask
        )

    def test_island_inside_a_hole_keeps_both_rings(self):
        mask = np.zeros((10, 10), dtype=np.uint8)
        mask[0:10, 0:10] = 1
        mask[2:8, 2:8] = 0
        mask[3:7, 3:7] = 1
        mask[4:6, 4:6] = 0

        shapes = self._import(_uncompressed_rle(mask))

        self.assertEqual(len(shapes), 2)
        self.assertEqual(
            [len(shape["holes"]) for shape in shapes], [1, 1]
        )
        self.assertIsNotNone(shapes[0]["group_id"])
        self.assertEqual(shapes[0]["group_id"], shapes[1]["group_id"])
        # Enclosing components are emitted first, so an outer-then-holes
        # replay in shape order keeps the island.
        np.testing.assert_array_equal(
            self._restore_pixels(shapes, mask.shape), mask
        )

    def test_disconnected_regions_with_holes_share_group_id(self):
        mask = np.zeros((10, 10), dtype=np.uint8)
        mask[0:4, 0:4] = 1
        mask[1:3, 1:3] = 0
        mask[5:9, 5:9] = 1
        mask[6:8, 6:8] = 0

        shapes = self._import(_uncompressed_rle(mask))

        self.assertEqual(len(shapes), 2)
        self.assertIsNotNone(shapes[0]["group_id"])
        self.assertEqual(shapes[0]["group_id"], shapes[1]["group_id"])
        self.assertTrue(all(len(shape["holes"]) == 1 for shape in shapes))
        np.testing.assert_array_equal(
            self._restore_pixels(shapes, mask.shape), mask
        )

    def test_rle_and_polygon_annotations_keep_group_id_rules(self):
        ring = np.zeros((10, 10), dtype=np.uint8)
        ring[1:9, 1:9] = 1
        ring[3:7, 3:7] = 0
        separate = np.zeros((10, 10), dtype=np.uint8)
        separate[0:3, 0:3] = 1
        separate[6:9, 6:9] = 1
        shapes = self._import_annotations(
            [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "segmentation": _uncompressed_rle(separate),
                    "bbox": [0, 0, 9, 9],
                    "area": 18,
                    "iscrowd": 1,
                },
                {
                    "id": 2,
                    "image_id": 1,
                    "category_id": 1,
                    "segmentation": [
                        [1, 1, 5, 1, 5, 5, 1, 5],
                        [6, 6, 9, 6, 9, 9, 6, 9],
                    ],
                    "bbox": [1, 1, 8, 8],
                    "area": 25,
                    "iscrowd": 0,
                },
                {
                    "id": 3,
                    "image_id": 1,
                    "category_id": 1,
                    "segmentation": _uncompressed_rle(ring),
                    "bbox": [1, 1, 8, 8],
                    "area": 48,
                    "iscrowd": 1,
                },
            ]
        )

        # The multi-component RLE annotation gets group 1, the polygon-list
        # annotation group 2 and the single RLE-with-hole keeps None.
        self.assertEqual(len(shapes), 5)
        self.assertEqual(
            [shape["group_id"] for shape in shapes], [1, 1, 2, 2, None]
        )
        self.assertEqual(
            [len(shape.get("holes", [])) for shape in shapes],
            [0, 0, 0, 0, 1],
        )
        self.assertTrue(all(shape["label"] == "cat" for shape in shapes))

    def test_mixed_rle_and_polygon_entries_in_one_segmentation(self):
        ring = np.zeros((10, 10), dtype=np.uint8)
        ring[1:9, 1:9] = 1
        ring[3:7, 3:7] = 0

        shapes = self._import(
            [
                _uncompressed_rle(ring),
                [1.0, 1.0, 5.0, 1.0, 5.0, 5.0, 1.0, 5.0],
            ]
        )

        self.assertEqual(len(shapes), 2)
        self.assertIsNotNone(shapes[0]["group_id"])
        self.assertEqual(shapes[0]["group_id"], shapes[1]["group_id"])
        self.assertEqual(len(shapes[0]["holes"]), 1)
        self.assertEqual(
            shapes[1]["points"],
            [[1.0, 1.0], [5.0, 1.0], [5.0, 5.0], [1.0, 5.0]],
        )

    def test_legacy_rle_to_polygons_does_not_silently_drop_holes(self):
        ring = np.zeros((10, 10), dtype=np.uint8)
        ring[1:9, 1:9] = 1
        ring[3:7, 3:7] = 0
        with self.assertRaisesRegex(ValueError, "losslessly"):
            rle_to_polygons(_uncompressed_rle(ring))

        plain = np.zeros((10, 10), dtype=np.uint8)
        plain[2:6, 3:7] = 1
        shapes = rle_to_shapes(_uncompressed_rle(plain))
        self.assertEqual(shapes[0]["holes"], [])
        self.assertEqual(
            rle_to_polygons(_uncompressed_rle(plain)),
            [shapes[0]["points"]],
        )

    def test_missing_dependency_fails_before_writing(self):
        with mock.patch.dict("sys.modules", {"pycocotools": None}):
            with self.assertRaisesRegex(ValueError, "pip install pycocotools"):
                self._import(_uncompressed_rle(self._rectangle_mask()))
        self.assertFalse(
            os.path.exists(os.path.join(self.temp_dir, "image.json"))
        )

    def test_rectangle_preserves_pixels(self):
        mask = self._rectangle_mask()
        shapes = self._import(_uncompressed_rle(mask))
        np.testing.assert_array_equal(
            self._restore_pixels(shapes, mask.shape), mask
        )

    def test_invalid_rle_fails_before_writing(self):
        for segmentation in (
            {"size": [10, 10], "counts": [22, 4, 6, 4, 6, 4, 6, 4, 36]},
            {"size": [10, 10], "counts": [101]},
            {"size": [10, 10], "counts": [-1, 101]},
            {"size": [9, 10], "counts": [90]},
        ):
            with self.subTest(segmentation=segmentation):
                with self.assertRaisesRegex(ValueError, "Cannot import COCO"):
                    self._import(segmentation)
                self.assertFalse(
                    os.path.exists(os.path.join(self.temp_dir, "image.json"))
                )


class TestLabelConverterYoloImport(unittest.TestCase):
    """fork.49: tolerate real-world .txt files and report bad rows."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = pathlib.Path(self.temp_dir.name)
        self.image = self.root / "a.png"
        Image.fromarray(np.zeros((100, 200, 3), np.uint8)).save(self.image)
        self.classes = self.root / "classes.txt"
        self.classes.write_text("face\nperson\n", encoding="utf-8")
        self.label = self.root / "a.txt"
        self.output = self.root / "a.json"

    def convert(self, text, mode="seg", converter=None, **kwargs):
        self.label.write_text(text, encoding="utf-8")
        converter = converter or LabelConverter(
            classes_file=str(self.classes)
        )
        return converter.yolo_to_custom(
            input_file=str(self.label),
            output_file=str(self.output),
            image_file=str(self.image),
            mode=mode,
            **kwargs,
        )

    def test_accepts_tabs_double_spaces_and_blank_lines(self):
        payload = self.convert(
            "0\t0.1 0.1\t0.2 0.1  0.2 0.2\n\n0 0.5 0.5 0.6 0.5 0.6 0.6\n"
        )
        self.assertEqual(len(payload["shapes"]), 2)
        self.assertEqual(payload["shapes"][0]["label"], "face")
        self.assertTrue(self.output.is_file())

    def test_accepts_float_class_index(self):
        payload = self.convert("0.0 0.1 0.1 0.2 0.1 0.2 0.2\n")
        self.assertEqual(payload["shapes"][0]["label"], "face")

    def test_class_index_out_of_range_names_file_and_line(self):
        with self.assertRaises(YoloAnnotationError) as context:
            self.convert("0 0.1 0.1 0.2 0.1 0.2 0.2\n3 0.1 0.1 0.2 0.1 0.2 0.2\n")
        message = str(context.exception)
        self.assertIn("a.txt:2", message)
        self.assertIn("class index 3", message)
        self.assertIn("classes.txt", message)

    def test_seg_rejects_odd_coordinate_count(self):
        with self.assertRaises(YoloAnnotationError) as context:
            self.convert("0 0.1 0.1 0.2 0.1 0.2 0.2 0.1\n")
        self.assertIn("even number of coordinates", str(context.exception))

    def test_hbb_rejects_extra_columns(self):
        with self.assertRaises(YoloAnnotationError) as context:
            self.convert("0 0.5 0.5 0.2 0.2 0.9\n", mode="hbb")
        self.assertIn("expected 4 values", str(context.exception))

    def test_obb_requires_eight_values(self):
        self.label.write_text("0 0.1 0.1 0.2 0.1\n", encoding="utf-8")
        converter = LabelConverter(classes_file=str(self.classes))
        with self.assertRaises(YoloAnnotationError) as context:
            converter.yolo_obb_to_custom(
                input_file=str(self.label),
                output_file=str(self.output),
                image_file=str(self.image),
            )
        self.assertIn("at least 8 values", str(context.exception))

    def test_write_false_returns_payload_without_creating_json(self):
        payload = self.convert("0 0.1 0.1 0.2 0.1 0.2 0.2\n", write=False)
        self.assertEqual(len(payload["shapes"]), 1)
        self.assertFalse(self.output.exists())

    def test_polygon_points_use_pixel_coordinates(self):
        payload = self.convert("0 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n")
        points = payload["shapes"][0]["points"]
        self.assertEqual(points[0], [20.0, 10.0])
        self.assertEqual(points[2], [40.0, 20.0])

    def test_plain_seg_polygon_has_no_holes_key(self):
        payload = self.convert("0 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n")
        self.assertNotIn("holes", payload["shapes"][0])

    def test_seg_slit_row_is_imported_as_outer_and_holes(self):
        outer = [(20, 10), (180, 10), (180, 90), (20, 90)]
        hole = [(80, 40), (80, 60), (120, 60), (120, 40)]
        slit = holes_to_slit(outer, [hole])
        text = "0 " + " ".join(
            f"{x / 200} {y / 100}" for x, y in slit
        )

        payload = self.convert(text)

        shape = payload["shapes"][0]
        self.assertEqual(shape["shape_type"], "polygon")
        self.assertEqual(
            sorted(
                (round(p[0], 6), round(p[1], 6)) for p in shape["points"]
            ),
            [(20.0, 10.0), (20.0, 90.0), (180.0, 10.0), (180.0, 90.0)],
        )
        self.assertEqual(len(shape["holes"]), 1)
        self.assertEqual(
            sorted(
                (round(p[0], 6), round(p[1], 6))
                for p in shape["holes"][0]
            ),
            [(80.0, 40.0), (80.0, 60.0), (120.0, 40.0), (120.0, 60.0)],
        )
        # Material area of the recovered outer minus the hole.
        material = ring_area(shape["points"]) - sum(
            ring_area(ring) for ring in shape["holes"]
        )
        self.assertAlmostEqual(material, 160 * 80 - 40 * 20)

    def test_dataset_classes_do_not_require_classes_file(self):
        converter = LabelConverter(
            classes=["face", "person"], classes_source="dataset categories"
        )
        payload = self.convert("1 0.1 0.1 0.2 0.1 0.2 0.2\n", converter=converter)
        self.assertEqual(payload["shapes"][0]["label"], "person")
