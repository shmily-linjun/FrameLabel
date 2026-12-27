"""T29 Batch 4: ``LabelFile`` is a read-only XLABEL input adapter.

This file used to pin ``LabelFile.save()`` (image dimensions and the atomic
write/replace contract).  The legacy JSON writer was removed with the JSON
annotation store: production saves go to the dataset database.  The tests
keep the historical path and now pin that

* ``save()`` and its writer helpers/imports stay gone;
* legacy XLABEL input can still be prepared with ``json.dump`` (no production
  writer) and loaded through the read-only adapter.
"""

import ast
import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from anylabeling.core.schema import create_xlabel_template
from anylabeling.views.labeling import label_file


class TestLabelFileSaveRemoved(unittest.TestCase):
    def test_save_method_and_writer_helpers_are_removed(self):
        self.assertFalse(hasattr(label_file.LabelFile, "save"))
        self.assertFalse(
            hasattr(label_file.LabelFile, "_check_image_height_and_width")
        )

        source = Path(label_file.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        functions = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }
        self.assertNotIn("save", functions)

        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
                imported.update(alias.name for alias in node.names)
        # ``os.path`` stays for path math; the plain ``os`` writer module
        # (mkstemp/fdopen/replace) must not.
        self.assertNotIn("os", imported)
        for removed in (
            "tempfile",
            "LabelConverter",
            "create_xlabel_template",
        ):
            self.assertNotIn(removed, imported)

        # No JSON writer or atomic-replace helper survives in the module.
        for attribute in ast.walk(tree):
            if isinstance(attribute, ast.Attribute):
                self.assertNotIn(attribute.attr, ("dump", "dumps"))
                self.assertNotIn(
                    attribute.attr,
                    ("replace", "mkstemp", "fdopen", "fsync"),
                )

    def test_legacy_xlabel_input_is_built_without_a_production_writer(self):
        image_buffer = io.BytesIO()
        Image.new("RGB", (2, 3), "white").save(image_buffer, format="PNG")
        data = create_xlabel_template(
            version="4.3.2",
            flags={"reviewed": True},
            checked="failed",
            shapes=[
                {
                    "label": "cat",
                    "points": [[0.0, 0.0], [1.0, 1.0]],
                    "shape_type": "rectangle",
                }
            ],
            image_path="image.png",
            image_data=base64.b64encode(image_buffer.getvalue()).decode(),
        )
        data["author"] = "李四"
        data["modified_at"] = "2026-11-17T10:30:00+08:00"

        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "annotation.json")
            with open(filename, "w", encoding="utf-8") as stream:
                json.dump(data, stream)

            loaded = label_file.LabelFile(filename)

            # Legacy diagonal rectangles still normalize to four points and
            # the embedded image bytes are decoded without pixel conversion.
            self.assertEqual(len(loaded.shapes), 1)
            self.assertEqual(len(loaded.shapes[0].points), 4)
            self.assertEqual(
                label_file.utils.get_pil_img_dim(loaded.image_data), (2, 3)
            )
            self.assertEqual(loaded.flags, {"reviewed": True})
            self.assertEqual(loaded.other_data["author"], "李四")
            # T29 Batch 3c: the old image-level checked value is ignored.
            self.assertNotIn("checked", loaded.other_data)


if __name__ == "__main__":
    unittest.main()
