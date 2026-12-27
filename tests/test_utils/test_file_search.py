"""Tests for the file-list search syntax and the in-memory query engine.

T29 Batch 3a removed every JSON sidecar read from ``utils.file_search``:
``filter_image_files`` and the ``_load_label_data``/``_read_label_json``
helpers are gone, and :meth:`SearchQuery.matches` now evaluates a query
against an in-memory annotation payload (the dataset database rows).

These tests therefore never write or open ``<image>.json`` files.  The small
``_filter`` helper below mirrors how the database file-list adapter applies a
query to a list of images (and resolves positional ``#N`` queries, which
callers handle because the engine itself only parses them).
"""

import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "anylabeling/views/labeling/utils/file_search.py"
)
SPEC = importlib.util.spec_from_file_location(
    "file_search_module", MODULE_PATH
)
FILE_SEARCH_MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FILE_SEARCH_MODULE)

parse_search_pattern = FILE_SEARCH_MODULE.parse_search_pattern
parse_search_query = FILE_SEARCH_MODULE.parse_search_query
escape_query_value = FILE_SEARCH_MODULE.escape_query_value
matches_filename = FILE_SEARCH_MODULE.matches_filename
matches_label_attribute = FILE_SEARCH_MODULE.matches_label_attribute
matches_query_label_data = FILE_SEARCH_MODULE.matches_query_label_data
SearchPattern = FILE_SEARCH_MODULE.SearchPattern
SearchQuery = FILE_SEARCH_MODULE.SearchQuery


def _query_for(search_pattern):
    """Resolve a query/pattern/text input the way the engine does."""
    if search_pattern is None:
        return parse_search_query("")
    if isinstance(search_pattern, SearchQuery):
        return search_pattern
    if isinstance(search_pattern, SearchPattern):
        query = getattr(search_pattern, "query", None)
        return query if query is not None else parse_search_query("")
    return parse_search_query(search_pattern)


def _filter(image_files, search_pattern, payloads=None):
    """Apply a query to in-memory payloads like the database adapter does.

    ``payloads`` maps an image path to its annotation mapping (``None`` for
    an image without an annotation).  No JSON sidecar is ever consulted.
    Positional ``#N`` queries are resolved here because the engine leaves
    them to the caller (they only make sense for an ordered file list).
    """
    files = list(image_files)
    query = _query_for(search_pattern)
    if query.is_index:
        target = query.index - 1
        if target < 0 or target >= len(files):
            return []
        return [files[target]]
    if query.matches_all:
        return list(files)
    payloads = payloads or {}
    return [
        path
        for path in files
        if matches_query_label_data(query, path, payloads.get(path))
    ]


class TestFileSearch(unittest.TestCase):
    def test_text_search(self):
        image_files = ["a_test.jpg", "b.jpg", "c_test.png"]
        pattern = parse_search_pattern("test")

        self.assertEqual(
            _filter(image_files, pattern), ["a_test.jpg", "c_test.png"]
        )

    def test_regex_search(self):
        image_files = ["a_test.jpg", "b.JPG", "c.png"]
        pattern = parse_search_pattern("<\\.jpg$>")

        # Regex queries are case-insensitive (``b.JPG`` matches ``\\.jpg$``).
        self.assertEqual(
            _filter(image_files, pattern), ["a_test.jpg", "b.JPG"]
        )

    def test_index_search(self):
        image_files = ["a.jpg", "b.jpg", "c.jpg"]
        pattern = parse_search_pattern("#2")

        self.assertEqual(_filter(image_files, pattern), ["b.jpg"])

    def test_index_search_out_of_range(self):
        image_files = ["a.jpg", "b.jpg", "c.jpg"]
        pattern = parse_search_pattern("#10")

        self.assertEqual(_filter(image_files, pattern), [])

    def test_invalid_index_falls_back_to_text_search(self):
        pattern = parse_search_pattern("#0")

        self.assertEqual(pattern.mode, "normal")
        self.assertEqual(pattern.pattern, "#0")

    def test_editor_search_matches_attribution(self):
        first = "a.jpg"
        second = "b.jpg"
        payloads = {
            first: {"shapes": [], "author": "张三"},
            second: {"shapes": [], "author": "李四"},
        }
        self.assertEqual(
            _filter([first, second], "editor::张三", payloads),
            [first],
        )
        self.assertEqual(
            _filter([first, second], "author::李四", payloads),
            [second],
        )

    def test_tags_search_matches_case_insensitively(self):
        first, second, third = "a.jpg", "b.jpg", "c.jpg"
        payloads = {
            first: {"shapes": [], "tags": ["Defect", "blur"]},
            second: {"shapes": [], "tags": ["blur"]},
            third: {"shapes": []},
        }
        files = [first, second, third]

        self.assertEqual(_filter(files, "tags::defect", payloads), [first])
        self.assertEqual(_filter(files, "tags::DEFECT", payloads), [first])
        self.assertEqual(
            _filter(files, "tags::blur", payloads), [first, second]
        )
        self.assertEqual(
            _filter(files, "tags::blur,tags::defect", payloads), [first]
        )
        self.assertEqual(_filter(files, "!tags::blur", payloads), [third])
        self.assertEqual(_filter(files, "tags::missing", payloads), [])

    def test_attribute_search_modes(self):
        image_files = ["a.jpg", "b.jpg", "c.jpg"]
        payloads = {
            "a.jpg": {
                "shapes": [
                    {
                        "label": "person",
                        "shape_type": "rectangle",
                        "score": 0.4,
                        "description": "front view",
                        "difficult": True,
                        "group_id": 0,
                    }
                ]
            },
            "b.jpg": {
                "shapes": [
                    {
                        "label": "car",
                        "shape_type": "polygon",
                        "score": 0.8,
                        "description": "",
                        "difficult": False,
                        "group_id": 1,
                    }
                ]
            },
            "c.jpg": {"shapes": []},
        }

        test_cases = [
            ("difficult::1", [image_files[0]]),
            ("gid::1", [image_files[1]]),
            ("shape::1", [image_files[0], image_files[1]]),
            ("label::person", [image_files[0]]),
            ("type::polygon", [image_files[1]]),
            ("score::[0,0.5]", [image_files[0]]),
            ("description::yes", [image_files[0]]),
        ]
        for query, expected in test_cases:
            with self.subTest(query=query):
                pattern = parse_search_pattern(query)
                result = _filter(image_files, pattern, payloads)
                self.assertEqual(result, expected)

    def test_object_review_search(self):
        annotations = {
            "pending": [{"review_status": "pending"}],
            "missed": [{"review_status": "missed"}],
            "false_positive": [{"review_status": "false_positive"}],
            "mixed": [
                {"review_status": "missed"},
                {"review_status": "false_positive"},
            ],
            "legacy": [{"label": "person"}],
            "empty": [],
        }
        image_files = [
            f"{name}.jpg" for name in (*annotations, "missing", "invalid")
        ]
        payloads = {
            f"{name}.jpg": {"checked": True, "shapes": shapes}
            for name, shapes in annotations.items()
        }
        # A missing annotation and a malformed payload both behave like an
        # image without objects (the old "missing / unreadable sidecar" rule).
        payloads["missing.jpg"] = None
        payloads["invalid.jpg"] = "not-an-annotation-mapping"

        for value, indices in (
            ("pending", [0, 4]),
            ("missed", [1, 3]),
            ("false_positive", [2, 3]),
            (" MISSED ", [1, 3]),
        ):
            with self.subTest(value=value):
                pattern = parse_search_pattern(f"review::{value}")
                self.assertEqual(
                    _filter(image_files, pattern, payloads),
                    [image_files[index] for index in indices],
                )

    def test_invalid_object_review_falls_back_to_text(self):
        for query in ("review::", "review::unknown"):
            with self.subTest(query=query):
                pattern = parse_search_pattern(query)
                self.assertEqual(pattern.mode, "normal")
                self.assertEqual(pattern.pattern, query)


class TestSearchQueryEngine(unittest.TestCase):
    """Tests for the split keyword and the boolean query syntax."""

    ORDER = (
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "g",
        "h",
        "i",
        "j",
        "k",
        "l",
        "m",
        "n",
        "invalid",
    )

    def _specs(self):
        return {
            "a": {
                "split": "train",
                "checked": True,
                "shapes": [
                    {
                        "label": "person",
                        "shape_type": "rectangle",
                        "score": 0.4,
                        "description": "front view",
                        "difficult": True,
                        "group_id": 0,
                        "review_status": "pending",
                    },
                    {
                        "label": "car",
                        "shape_type": "polygon",
                        "score": 0.8,
                        "description": "",
                        "difficult": False,
                        "group_id": 1,
                        "review_status": "missed",
                    },
                ],
            },
            "b": {
                "split": "val",
                "checked": "failed",
                "shapes": [
                    {
                        "label": "car",
                        "shape_type": "polygon",
                        "score": 0.8,
                        "description": "",
                        "difficult": False,
                        "group_id": 1,
                        "review_status": "missed",
                    }
                ],
            },
            "c": {"split": "test", "checked": False, "shapes": []},
            "d": {
                "split": "none",
                "checked": True,
                "shapes": [{"label": "person"}, {"label": "dog"}],
            },
            "e": None,
            "f": {
                "split": "none",
                "checked": False,
                "shapes": [{"label": "cat"}],
            },
            "g": {
                "split": "train",
                "checked": True,
                "shapes": [{"label": "cat"}, {"label": "dog"}],
            },
            "h": {
                "split": "test",
                "checked": False,
                "shapes": [{"label": "a,b"}],
            },
            "i": {
                "split": "none",
                "checked": False,
                "shapes": [{"label": "x|y"}],
            },
            "j": {
                "split": "none",
                "checked": False,
                "shapes": [{"label": "back\\slash"}],
            },
            "k": {
                "split": "val",
                "checked": True,
                "shapes": [{"label": "front view"}],
            },
            "l": {
                "split": "none",
                "checked": False,
                "shapes": [{"label": " padded "}],
            },
            "m": {
                "split": "none",
                "checked": False,
                "shapes": [{"label": "(paren)"}],
            },
            "n": {
                "split": "none",
                "checked": False,
                "shapes": [{"label": "!bang"}],
            },
            "invalid": "broken",
        }

    def setUp(self):
        # The engine only needs the image path string and the payload; no real
        # file or sidecar exists on disk for any case.
        self.image_files = []
        self.files = {}
        self.payloads = {}
        specs = self._specs()
        for name in self.ORDER:
            image = f"images/img_{name}.jpg"
            self.image_files.append(image)
            self.files[name] = image
            self.payloads[image] = specs[name]

    def _expected(self, *names):
        return [self.files[name] for name in names]

    def _run(self, query):
        return _filter(
            self.image_files, parse_search_query(query), self.payloads
        )

    def _assert_query(self, query, *names):
        with self.subTest(query=query):
            self.assertEqual(self._run(query), self._expected(*names))

    def test_split_conditions(self):
        self._assert_query("split::train", "a", "g")
        self._assert_query("split::TRAIN", "a", "g")
        self._assert_query("split::训练", "a", "g")
        self._assert_query("split::val", "b", "k")
        self._assert_query("split::验证", "b", "k")
        self._assert_query("split::test", "c", "h")
        self._assert_query("split::测试", "c", "h")
        self._assert_query(
            "split::none", "d", "e", "f", "i", "j", "l", "m", "n", "invalid"
        )
        self._assert_query(
            "split::未划分", "d", "e", "f", "i", "j", "l", "m", "n", "invalid"
        )

    def test_label_multi_value_shorthand(self):
        self._assert_query("label::person", "a", "d")
        self._assert_query("label::PERSON", "a", "d")
        self._assert_query("label::cat|dog", "d", "f", "g")
        self._assert_query("label::cat,dog", "g")
        self._assert_query("label::dog|person", "a", "d", "g")
        self._assert_query("label::dog|cat", "d", "f", "g")
        self._assert_query("label::front view", "k")
        self._assert_query("label::missing-label", )

    def test_escaped_values(self):
        self._assert_query("label::a\\,b", "h")
        self._assert_query("label::x\\|y", "i")
        self._assert_query(
            "label::{}".format(escape_query_value("a,b")), "h"
        )
        self._assert_query(
            "label::{}".format(escape_query_value("x|y")), "i"
        )
        self._assert_query(
            "label::{}".format(escape_query_value("back\\slash")), "j"
        )
        self._assert_query(
            "label::{}".format(escape_query_value(" padded ")), "l"
        )
        self._assert_query(
            "label::{}".format(escape_query_value("(paren)")), "m"
        )
        self._assert_query(
            "label::{}".format(escape_query_value("!bang")), "n"
        )

    def test_escape_query_value(self):
        cases = [
            ("a,b", "a\\,b"),
            ("x|y", "x\\|y"),
            ("(paren)", "\\(paren\\)"),
            ("back\\slash", "back\\\\slash"),
            (" padded ", "\\ padded\\ "),
            ("!bang", "\\!bang"),
            ("front view", "front view"),
            ("plain", "plain"),
            ("", ""),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(escape_query_value(value), expected)

    def test_cross_field_boolean(self):
        self._assert_query("label::person,split::train", "a")
        self._assert_query("label::person|split::test", "a", "c", "d", "h")
        self._assert_query(
            "(label::person|label::cat),split::train", "a", "g"
        )
        self._assert_query("label::cat|label::dog,split::train", "f", "g")
        self._assert_query("label::cat,dog|split::val", "b", "g", "k")
        self._assert_query("shape::0,split::test", "c")
        self._assert_query("score::[0,0.5],split::train", "a", "g")
        self._assert_query("type::rectangle|type::polygon", "a", "b")
        self._assert_query("shape::1,label::cat", "f", "g")
        self._assert_query(
            "label::{}|split::val".format(escape_query_value("a,b")),
            "b",
            "h",
            "k",
        )

    def test_negation(self):
        self._assert_query(
            "!label::car",
            "c",
            "d",
            "e",
            "f",
            "g",
            "h",
            "i",
            "j",
            "k",
            "l",
            "m",
            "n",
            "invalid",
        )
        self._assert_query(
            "!(label::car|split::train)",
            "c",
            "d",
            "e",
            "f",
            "h",
            "i",
            "j",
            "k",
            "l",
            "m",
            "n",
            "invalid",
        )
        self._assert_query(
            "!split::train",
            "b",
            "c",
            "d",
            "e",
            "f",
            "h",
            "i",
            "j",
            "k",
            "l",
            "m",
            "n",
            "invalid",
        )
        self._assert_query("!!label::car", "a", "b")
        self._assert_query("!shape::1", "c", "e", "invalid")
        self._assert_query(
            "!label::cat,split::none", "d", "e", "i", "j", "l", "m", "n",
            "invalid",
        )
        self._assert_query("!review::pending", "b", "c", "e", "invalid")

    def test_no_object_graphs(self):
        self._assert_query("shape::0", "c", "e", "invalid")
        self._assert_query(
            "shape::1", "a", "b", "d", "f", "g", "h", "i", "j", "k", "l",
            "m", "n",
        )
        self._assert_query("shape::0|label::cat", "c", "e", "f", "g", "invalid")

    def test_precedence(self):
        # comma binds tighter than pipe: cat OR (dog AND train)
        self._assert_query("label::cat|label::dog,split::train", "f", "g")
        # (cat AND dog) OR val
        self._assert_query("label::cat,dog|split::val", "b", "g", "k")
        # parentheses override the precedence
        self._assert_query(
            "(label::cat|label::dog),split::train", "g"
        )

    def test_missing_and_malformed_payload(self):
        image = "images/missing.jpg"
        cases = [
            ("split::none", True),
            ("split::train", False),
            ("shape::0", True),
            ("shape::1", False),
            ("label::person", False),
            ("review::pending", False),
            ("description::0", False),
        ]
        for query_text, expected in cases:
            query = parse_search_query(query_text)
            for payload in (
                None,
                "not-a-mapping",
                "{broken",
                ["not", "a", "mapping"],
                42,
            ):
                with self.subTest(query=query_text, payload=payload):
                    self.assertEqual(
                        query.matches(image, payload), expected
                    )
                    self.assertEqual(
                        matches_query_label_data(query, image, payload),
                        expected,
                    )

    def test_matches_uses_in_memory_payload_only(self):
        query = parse_search_query("split::val")
        self.assertTrue(
            query.matches(self.files["b"], self.payloads[self.files["b"]])
        )
        self.assertFalse(
            query.matches(self.files["a"], self.payloads[self.files["a"]])
        )
        # Omitting the payload means "no annotation": the engine must not
        # derive or read a sidecar path from the image file name.
        self.assertFalse(query.matches(self.files["b"]))
        self.assertFalse(
            parse_search_query("label::person").matches(self.files["a"])
        )
        self.assertTrue(parse_search_query("shape::0").matches(self.files["c"]))

    def test_legacy_syntax_through_new_api(self):
        self._assert_query("#3", "c")
        self._assert_query("", *self.ORDER)
        self._assert_query("img_a|split::val", "a", "b", "k")
        self._assert_query(
            "!img_a",
            "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m",
            "n", "invalid",
        )
        self._assert_query(
            "<img_a\\.jpg$>", "a"
        )
        self._assert_query(
            "<img_a\\.jpg$>|split::val", "a", "b", "k"
        )
        self._assert_query("difficult::1", "a")
        self._assert_query("gid::1", "a", "b")
        self._assert_query("gid::0", "a")
        self._assert_query("review::missed", "a", "b")
        self._assert_query(
            "review::pending", "a", "d", "f", "g", "h", "i", "j", "k", "l",
            "m", "n",
        )
        self._assert_query("description::1", "a")
        self._assert_query("score::(0,0.8]", "a", "b")
        self._assert_query("type::rectangle", "a")
        self._assert_query("<[>", )  # invalid regex -> literal text

    def test_index_query_object(self):
        query = parse_search_query("#2")
        self.assertTrue(query.is_index)
        self.assertEqual(query.index, 2)
        self.assertEqual(
            _filter(self.image_files, query, self.payloads),
            [self.files["b"]],
        )
        self.assertEqual(parse_search_query("#0").is_index, False)

    def test_matches_query_label_data_wrapper(self):
        # The database adapter calls this helper with raw text, a parsed query
        # or a legacy pattern plus the in-memory payload.
        payload_b = self.payloads[self.files["b"]]
        self.assertTrue(
            matches_query_label_data("split::val", self.files["b"], payload_b)
        )
        self.assertFalse(
            matches_query_label_data("split::train", self.files["b"], payload_b)
        )
        pattern = parse_search_pattern("label::car")
        self.assertTrue(
            matches_query_label_data(pattern, self.files["b"], payload_b)
        )
        self.assertFalse(
            matches_query_label_data(pattern, self.files["e"], None)
        )
        # Positional index queries and the empty query are resolved by the
        # caller (they only make sense for an ordered file list).
        self.assertTrue(
            matches_query_label_data("#2", self.files["b"], payload_b)
        )
        self.assertTrue(
            matches_query_label_data("", self.files["a"], None)
        )

    def test_legacy_parse_search_pattern(self):
        pattern = parse_search_pattern("label::cat|dog")
        self.assertEqual(pattern.mode, "query")
        self.assertEqual(
            _filter(self.image_files, pattern, self.payloads),
            self._expected("d", "f", "g"),
        )

        pattern = parse_search_pattern("split::train")
        self.assertEqual(pattern.mode, "attribute")
        self.assertEqual(
            pattern.attribute_filter,
            {"type": "split", "value": "train"},
        )
        self.assertTrue(
            matches_label_attribute(
                self.files["a"], self.payloads[self.files["a"]], pattern
            )
        )
        self.assertFalse(
            matches_label_attribute(
                self.files["b"], self.payloads[self.files["b"]], pattern
            )
        )

        pattern = parse_search_pattern("label::person")
        self.assertEqual(pattern.mode, "attribute")
        self.assertTrue(
            matches_label_attribute(
                self.files["a"], self.payloads[self.files["a"]], pattern
            )
        )
        self.assertFalse(
            matches_label_attribute(self.files["e"], None, pattern)
        )
        self.assertTrue(matches_filename(self.files["a"], pattern))

        pattern = parse_search_pattern("img_a")
        self.assertEqual(pattern.mode, "normal")
        self.assertEqual(pattern.pattern, "img_a")
        self.assertTrue(matches_filename(self.files["a"], pattern))
        self.assertFalse(matches_filename(self.files["b"], pattern))

        pattern = parse_search_pattern("<img_a\\.jpg$>")
        self.assertEqual(pattern.mode, "regex")
        self.assertTrue(matches_filename(self.files["a"], pattern))
        self.assertFalse(matches_filename(self.files["b"], pattern))

        pattern = parse_search_pattern("#3")
        self.assertEqual(pattern.mode, "index")
        self.assertEqual(pattern.index, 3)

        self.assertIsNone(parse_search_pattern("").pattern)
        self.assertEqual(
            parse_search_pattern("review::").mode, "normal"
        )
        self.assertEqual(
            parse_search_pattern("review::").pattern, "review::"
        )

    def test_filter_accepts_query_pattern_and_text(self):
        pattern = parse_search_pattern("gid::1")
        self.assertEqual(
            _filter(self.image_files, pattern, self.payloads),
            self._expected("a", "b"),
        )
        self.assertEqual(
            _filter(self.image_files, "split::val", self.payloads),
            self._expected("b", "k"),
        )
        self.assertEqual(
            _filter(self.image_files, None, self.payloads),
            self._expected(*self.ORDER),
        )

    def test_empty_query_matches_everything(self):
        query = parse_search_query("   ")
        self.assertTrue(query.matches_all)
        self.assertEqual(
            _filter(self.image_files, query, self.payloads),
            self._expected(*self.ORDER),
        )

    def test_removed_json_sidecar_helpers(self):
        """T29 Batch 3a: the module no longer opens annotation JSON files."""
        for name in (
            "filter_image_files",
            "_read_label_json",
            "_load_label_data",
            "_default_label_file",
            "_label_file_for",
        ):
            with self.subTest(name=name):
                self.assertFalse(hasattr(FILE_SEARCH_MODULE, name))
        self.assertFalse(hasattr(SearchQuery(), "_cache"))
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("import json", source)
        self.assertNotIn("json.load", source)


if __name__ == "__main__":
    unittest.main()
