"""GUI export reads the dataset database only (T29 Batch 4).

These cases pin the DB-only contract for every GUI export entry:

* annotations come from the real dataset repository, even when a stale JSON
  sidecar next to the image says something else;
* the sidecar's bytes and the dataset directory stay untouched (no annotation
  JSON is written and no sidecar is read);
* without an open dataset every entry refuses to run and writes nothing;
* the removed "checked status" export filters no longer exist.
"""

import configparser
import hashlib
import inspect
import json
import os
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import pytest
from PIL import Image
from PyQt6 import QtWidgets

from anylabeling.services.dataset import DatasetDatabase, DatasetRepository
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.views.labeling.utils import export as export_module
from anylabeling.views.labeling.utils.export import (
    ExportThread,
    _collect_dataset_annotations,
    _dataset_annotation_data,
    _ordered_unique_images,
    export_coco_annotation,
    export_dota_annotation,
    export_mask_annotation,
    export_mot_annotation,
    export_odvg_annotation,
    export_pporc_annotation,
    export_tlabel_annotation,
    export_vlm_r1_ovd_annotation,
    export_voc_annotation,
    export_yolo_annotation,
)


@pytest.fixture(autouse=True)
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _dataset_files(root):
    """Non-database files under a dataset root (images, sidecars, outputs)."""
    return sorted(
        path.relative_to(root).as_posix()
        for path in Path(root).rglob("*")
        if path.is_file() and not path.name.startswith("xanylabeling.db")
    )


def rectangle(label, points=None, group_id=None):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": points or [[10, 10], [100, 10], [100, 80], [10, 80]],
        "group_id": group_id,
    }


def polygon(label, points=None, group_id=None):
    return {
        "label": label,
        "shape_type": "polygon",
        "points": points or [[10, 20], [60, 20], [60, 50], [10, 50]],
        "group_id": group_id,
    }


def make_db_dataset(root, specs):
    """Create a real dataset database at ``root/xanylabeling.db``.

    Each spec carries ``rel``, ``size``, ``shapes`` and optional
    ``split``/``tags``/``extra``/``editor``/``modified_at``.  Image files are
    written so VOC/crop/imageHash code paths have real pixels.
    """

    root = Path(root)
    database = DatasetDatabase.create(root / "xanylabeling.db", name="Export")
    repository = DatasetRepository(database)
    for spec in specs:
        rel_path = spec["rel"]
        width, height = spec.get("size", (200, 100))
        image_path = root / rel_path
        image_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (width, height), (20, 40, 60)).save(image_path)
        image_id = repository.add_image(
            rel_path,
            width=width,
            height=height,
            split=spec.get("split", "none"),
        )
        annotation = ImageAnnotation(
            shapes=[dict(shape) for shape in spec.get("shapes", [])],
            tags=list(spec.get("tags", [])),
            extra=dict(spec.get("extra", {})),
            editor=spec.get("editor", ""),
            modified_at=spec.get("modified_at", ""),
        )
        repository.save_annotation(
            image_id,
            annotation,
            editor=spec.get("editor") or None,
            modified_at=spec.get("modified_at") or None,
        )
    return repository, database


@pytest.fixture
def dataset(tmp_path):
    databases = []

    def build(specs, root=None):
        root = Path(root or tmp_path / "dataset")
        repository, database = make_db_dataset(root, specs)
        databases.append(database)
        return root, repository

    yield build
    for database in databases:
        database.close()


def make_export_host(root, repository, images, *, filename=None):
    host = QtWidgets.QWidget()
    host.filename = str(filename or images[0])
    host.image_list = [str(image) for image in images]
    host.dataset_repository = repository
    host.dataset_root = str(root)
    host.may_continue = mock.Mock(return_value=True)
    return host


@contextmanager
def destination(save_path, *, save_images=False, skip_empty=False):
    """Replace the destination dialog with a scripted choice."""

    dialog = SimpleNamespace(
        export_options=[
            SimpleNamespace(isChecked=lambda: save_images),
            SimpleNamespace(isChecked=lambda: skip_empty),
        ],
        tlabel_hash_checkbox=SimpleNamespace(isChecked=lambda: False),
    )
    with (
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_export_destination",
            return_value=(str(save_path), dialog),
        ),
        mock.patch("anylabeling.views.labeling.utils.export.Popup") as popup,
    ):
        yield popup


def finish_export_thread(widget):
    app = QtWidgets.QApplication.instance()
    thread = widget.export_thread
    assert thread.wait(5000), "export thread did not finish"
    app.processEvents()
    return thread


def _stale_sidecar(image_path, shapes, *, checked=False):
    sidecar = Path(image_path).with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "version": "4.2.1",
                "imageWidth": 999,
                "imageHeight": 999,
                "checked": checked,
                "shapes": shapes,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return sidecar


def test_dataset_annotation_data_uses_db_and_ignores_stale_sidecar(
    tmp_path, dataset
):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [rectangle("database")],
            }
        ]
    )
    image = root / "images" / "a.png"
    sidecar = _stale_sidecar(
        image, [rectangle("stale", [[1, 1], [2, 1], [2, 2], [1, 2]])]
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])

    data = _dataset_annotation_data(host, str(image))

    assert data["imagePath"] == "a.png"
    assert (data["imageWidth"], data["imageHeight"]) == (200, 100)
    assert [shape["label"] for shape in data["shapes"]] == ["database"]
    assert _sha256(sidecar) == sidecar_hash
    # Unregistered images yield None; callers must never fall back to JSON.
    missing = root / "images" / "missing.png"
    missing.touch()
    assert _dataset_annotation_data(host, str(missing)) is None


def test_collect_dataset_annotations_dedups_and_preserves_order(
    tmp_path, dataset
):
    root, repository = dataset(
        [
            {"rel": "images/a.png", "shapes": []},
            {"rel": "images/b.png", "shapes": []},
        ]
    )
    images = [root / "images" / "a.png", root / "images" / "b.png"]
    unregistered = root / "images" / "c.png"
    unregistered.touch()
    host = make_export_host(root, repository, images)
    host.image_list = [str(images[0]), str(images[1]), str(images[0]), str(unregistered)]

    ordered = _ordered_unique_images(host)
    annotations = _collect_dataset_annotations(host, ordered)

    assert [Path(path).name for path in ordered] == ["a.png", "b.png", "c.png"]
    assert list(annotations) == [
        os.path.abspath(images[0]),
        os.path.abspath(images[1]),
    ]


@pytest.mark.parametrize("skip_empty", [False, True])
def test_voc_export_reads_db_and_ignores_stale_sidecar(
    tmp_path, dataset, skip_empty
):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [rectangle("database")],
            }
        ]
    )
    image = root / "images" / "a.png"
    sidecar = _stale_sidecar(image, [rectangle("stale")])
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])
    out = tmp_path / "voc_out"

    with destination(out, skip_empty=skip_empty) as popup:
        export_voc_annotation(host, "rectangle")

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    xml = ET.parse(out / "a.xml").getroot()
    assert xml.findtext("filename") == "a.png"
    assert xml.findtext("size/width") == "200"
    assert xml.findtext("size/height") == "100"
    assert [node.text for node in xml.findall("object/name")] == ["database"]
    bndbox = xml.find("object/bndbox")
    assert [bndbox.findtext(tag) for tag in ("xmin", "ymin", "xmax", "ymax")] == [
        "10",
        "10",
        "100",
        "80",
    ]
    assert _sha256(sidecar) == sidecar_hash
    assert _dataset_files(root) == ["images/a.json", "images/a.png"]
    assert not (out / "a.png").exists()
    host.close()


def test_voc_export_skips_or_empties_unregistered_image(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [rectangle("database")],
            }
        ]
    )
    registered = root / "images" / "a.png"
    unregistered = root / "images" / "b.png"
    Image.new("RGB", (200, 100), (0, 0, 0)).save(unregistered)
    sidecar = _stale_sidecar(unregistered, [rectangle("stale")])
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [registered, unregistered])

    out_keep = tmp_path / "voc_keep"
    with destination(out_keep, skip_empty=False):
        export_voc_annotation(host, "rectangle")
    empty_xml = ET.parse(out_keep / "b.xml").getroot()
    assert empty_xml.findall("object") == []
    assert empty_xml.findtext("size/width") == "200"

    out_skip = tmp_path / "voc_skip"
    with destination(out_skip, skip_empty=True):
        export_voc_annotation(host, "rectangle")
    assert (out_skip / "a.xml").is_file()
    assert not (out_skip / "b.xml").exists()
    assert _sha256(sidecar) == sidecar_hash
    host.close()


def test_yolo_export_reads_db_split_data_and_ignores_sidecar(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "split": "val",
                "shapes": [rectangle("cat")],
            }
        ]
    )
    image = root / "images" / "a.png"
    sidecar = root / "images" / "a.json"
    sidecar.write_text(
        json.dumps(
            {
                "split": "test",
                "checked": False,
                "imageWidth": 999,
                "imageHeight": 999,
                "shapes": [
                    rectangle("stale", [[0, 0], [50, 0], [50, 50], [0, 50]])
                ],
            }
        ),
        encoding="utf-8",
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])
    out = tmp_path / "yolo_out"

    with destination(out, save_images=True) as popup:
        export_yolo_annotation(host, "hbb")

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    label = out / "labels" / "val" / "a.txt"
    assert label.read_text(encoding="utf-8") == (
        "0 0.275000 0.450000 0.450000 0.700000\n"
    )
    assert (out / "images" / "val" / "a.png").is_file()
    assert (out / "data.yaml").is_file()
    assert _sha256(sidecar) == sidecar_hash
    assert _dataset_files(root) == ["images/a.json", "images/a.png"]
    host.close()


def test_yolo_obb_preflight_and_export_both_use_db_rows(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "split": "none",
                "shapes": [
                    {
                        "label": "obb",
                        "shape_type": "rotation",
                        "points": [[190, 10], [210, 10], [210, 50], [190, 50]],
                        "group_id": None,
                    }
                ],
            }
        ]
    )
    image = root / "images" / "a.png"
    # The stale sidecar is in-bounds; only the DB row is out of bounds, so the
    # preflight warning proves the JSON sidecar is not read.
    sidecar = _stale_sidecar(
        image,
        [
            {
                "label": "obb",
                "shape_type": "rotation",
                "points": [[10, 10], [50, 10], [50, 50], [10, 50]],
                "group_id": None,
            }
        ],
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])
    out = tmp_path / "obb_out"

    message_box = mock.Mock()
    with (
        destination(out) as popup,
        mock.patch(
            "anylabeling.views.labeling.utils.export.QtWidgets.QMessageBox",
            return_value=message_box,
        ),
    ):
        export_yolo_annotation(host, "obb")

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    warning = message_box.setText.call_args.args[0]
    assert "Detected 1 oriented bounding boxes" in warning
    label = (out / "labels" / "none" / "a.txt").read_text(encoding="utf-8")
    assert label == "0 0.95 0.1 1.05 0.1 1.05 0.5 0.95 0.5\n"
    assert _sha256(sidecar) == sidecar_hash
    host.close()


def test_coco_export_uses_db_and_skips_unregistered_images(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [rectangle("cat")],
            }
        ]
    )
    registered = root / "images" / "a.png"
    unregistered = root / "images" / "b.png"
    Image.new("RGB", (200, 100), (0, 0, 0)).save(unregistered)
    sidecar = _stale_sidecar(unregistered, [rectangle("stale")])
    sidecar_hash = _sha256(sidecar)
    stale_registered = _stale_sidecar(registered, [rectangle("stale")])
    registered_hash = _sha256(stale_registered)
    host = make_export_host(root, repository, [registered, unregistered])
    out = tmp_path / "coco_out"

    with destination(out) as popup:
        export_coco_annotation(host, "rectangle")
        finish_export_thread(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    coco = json.loads((out / "coco_detection.json").read_text(encoding="utf-8"))
    assert coco["categories"] == [
        {"id": 1, "name": "cat", "supercategory": ""}
    ]
    assert [image["file_name"] for image in coco["images"]] == ["a.png"]
    assert coco["images"][0]["width"] == 200
    assert coco["images"][0]["height"] == 100
    annotation = coco["annotations"][0]
    assert annotation["category_id"] == 1
    assert annotation["bbox"] == [10.0, 10.0, 90.0, 70.0]
    assert annotation["area"] == 6300.0
    assert _sha256(stale_registered) == registered_hash
    assert _sha256(sidecar) == sidecar_hash
    assert _dataset_files(root) == [
        "images/a.json",
        "images/a.png",
        "images/b.json",
        "images/b.png",
    ]
    host.close()


def test_mot_export_uses_db_annotations(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/seq_0001.png",
                "size": (200, 100),
                "shapes": [rectangle("cat", group_id=1)],
            },
            {
                "rel": "images/seq_0002.png",
                "size": (200, 100),
                "shapes": [
                    rectangle(
                        "cat",
                        [[20, 10], [110, 10], [110, 80], [20, 80]],
                        group_id=1,
                    )
                ],
            },
        ]
    )
    images = [root / "images" / "seq_0001.png", root / "images" / "seq_0002.png"]
    sidecars = [
        _stale_sidecar(
            image,
            [
                rectangle(
                    "cat",
                    [[150, 10], [190, 10], [190, 80], [150, 80]],
                    group_id=9,
                )
            ],
        )
        for image in images
    ]
    sidecar_hashes = [_sha256(sidecar) for sidecar in sidecars]
    host = make_export_host(root, repository, images)
    out = tmp_path / "mot_out"

    with destination(out) as popup:
        export_mot_annotation(host, "mot")
        finish_export_thread(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    assert (out / "det.txt").read_text(encoding="utf-8").splitlines() == [
        "1,-1,10,10,90,70,1,-1,-1,-1",
        "2,-1,20,10,90,70,1,-1,-1,-1",
    ]
    assert (out / "gt.txt").read_text(encoding="utf-8").splitlines() == [
        "1,1,10,10,90,70,1,0,1",
        "2,1,20,10,90,70,1,0,1",
    ]
    config = configparser.ConfigParser()
    config.read(out / "seqinfo.ini", encoding="utf-8")
    assert config["Sequence"]["seqLength"] == "2"
    assert config["Sequence"]["imWidth"] == "200"
    assert config["Sequence"]["imHeight"] == "100"
    assert config["Sequence"]["imExt"] == ".png"
    assert [_sha256(sidecar) for sidecar in sidecars] == sidecar_hashes
    host.close()


def test_mots_export_uses_db_annotations(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/seq_0001.png",
                "size": (200, 100),
                "shapes": [polygon("cat", group_id=1)],
            },
            {
                "rel": "images/seq_0002.png",
                "size": (200, 100),
                "shapes": [
                    polygon(
                        "cat",
                        [[20, 20], [70, 20], [70, 50], [20, 50]],
                        group_id=1,
                    )
                ],
            },
        ]
    )
    images = [root / "images" / "seq_0001.png", root / "images" / "seq_0002.png"]
    sidecar = _stale_sidecar(
        images[0],
        [polygon("cat", [[120, 20], [170, 20], [170, 50], [120, 50]], group_id=7)],
    )
    host = make_export_host(root, repository, images)
    out = tmp_path / "mots_out"

    with destination(out) as popup:
        export_mot_annotation(host, "mots")
        finish_export_thread(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    rows = (out / "custom_gt.txt").read_text(encoding="utf-8").splitlines()
    assert rows == [
        "1 1 0 100 200 [[10.0, 20.0], [60.0, 20.0], [60.0, 50.0], [10.0, 50.0]]",
        "2 1 0 100 200 [[20.0, 20.0], [70.0, 20.0], [70.0, 50.0], [20.0, 50.0]]",
    ]
    assert sidecar.is_file()
    host.close()


def test_odvg_export_uses_db_annotations(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [rectangle("cat")],
            }
        ]
    )
    image = root / "images" / "a.png"
    sidecar = _stale_sidecar(
        image,
        [rectangle("stale", [[0, 0], [20, 0], [20, 20], [0, 20]])],
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])
    out = tmp_path / "odvg_out"

    with destination(out) as popup:
        export_odvg_annotation(host)
        finish_export_thread(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    assert json.loads((out / "label_map.json").read_text(encoding="utf-8")) == {
        "0": "cat"
    }
    rows = [
        json.loads(line)
        for line in (out / "od.json").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert rows == [
        {
            "filename": "a.png",
            "height": 100,
            "width": 200,
            "detection": {
                "instances": [
                    {"bbox": [10.0, 10.0, 100.0, 80.0], "label": 0, "category": "cat"}
                ]
            },
        }
    ]
    assert _sha256(sidecar) == sidecar_hash
    host.close()


def test_vlm_r1_ovd_export_uses_db_annotations(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [rectangle("cat")],
            }
        ]
    )
    image = root / "images" / "a.png"
    sidecar = _stale_sidecar(
        image,
        [rectangle("stale", [[120, 10], [180, 10], [180, 80], [120, 80]])],
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])

    with (
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch("anylabeling.views.labeling.utils.export.Popup") as popup,
    ):
        export_vlm_r1_ovd_annotation(host)
        finish_export_thread(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    output = tmp_path / "vlm_r1_ovd.jsonl"
    rows = [
        json.loads(line)
        for line in output.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 1
    item = rows[0]
    assert item["id"] == 1
    assert item["image"] == "a.png"
    assert "cat" in item["conversations"][0]["value"]
    answer = item["conversations"][1]["value"]
    assert '{"bbox_2d": [10, 10, 100, 80], "label": "cat"}' in answer
    assert "stale" not in answer
    assert _sha256(sidecar) == sidecar_hash
    host.close()


@pytest.mark.parametrize("include_null", [False, True])
def test_mask_export_uses_db_annotations_and_include_null(
    tmp_path, dataset, include_null
):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [polygon("cat")],
            }
        ]
    )
    registered = root / "images" / "a.png"
    unregistered = root / "images" / "b.png"
    Image.new("RGB", (200, 100), (0, 0, 0)).save(unregistered)
    stale = _stale_sidecar(
        registered,
        [polygon("cat", [[100, 60], [180, 60], [180, 90], [100, 90]])],
    )
    stale_hash = _sha256(stale)
    color_map = tmp_path / "color_map.json"
    color_map.write_text(
        json.dumps({"type": "grayscale", "colors": {"cat": 1}}),
        encoding="utf-8",
    )
    host = make_export_host(root, repository, [registered, unregistered])

    with (
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_open_file",
            return_value=str(color_map),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked", return_value=include_null
        ),
        mock.patch("anylabeling.views.labeling.utils.export.Popup") as popup,
    ):
        export_mask_annotation(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    output_dir = tmp_path / "masks"
    mask = cv2.imread(str(output_dir / "a.png"), cv2.IMREAD_GRAYSCALE)
    assert mask.shape == (100, 200)
    assert mask[30, 30] == 1  # DB polygon
    assert mask[70, 150] == 0  # stale sidecar polygon
    empty_path = output_dir / "b.png"
    assert empty_path.exists() is include_null
    if include_null:
        empty = cv2.imread(str(empty_path), cv2.IMREAD_GRAYSCALE)
        assert empty.shape == (100, 200)
        assert int(empty.sum()) == 0
    assert _sha256(stale) == stale_hash
    assert _dataset_files(root) == [
        "images/a.json",
        "images/a.png",
        "images/b.png",
    ]
    host.close()


def test_ppocr_rec_export_uses_db_description(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [
                    {
                        "label": "text",
                        "shape_type": "rectangle",
                        "points": [[10, 10], [100, 10], [100, 80], [10, 80]],
                        "description": "数据库文本",
                        "group_id": None,
                    }
                ],
            }
        ]
    )
    image = root / "images" / "a.png"
    unregistered = root / "images" / "b.png"
    Image.new("RGB", (200, 100), (0, 0, 0)).save(unregistered)
    sidecar = _stale_sidecar(
        image,
        [
            {
                "label": "text",
                "shape_type": "rectangle",
                "points": [[10, 10], [100, 10], [100, 80], [10, 80]],
                "description": "stale",
                "group_id": None,
            }
        ],
    )
    sidecar_hash = _sha256(sidecar)
    stray_sidecar = _stale_sidecar(
        unregistered,
        [
            {
                "label": "text",
                "shape_type": "rectangle",
                "points": [[10, 10], [100, 10], [100, 80], [10, 80]],
                "description": "sidecar-only",
                "group_id": None,
            }
        ],
    )
    host = make_export_host(root, repository, [image, unregistered])

    with (
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch("anylabeling.views.labeling.utils.export.Popup") as popup,
    ):
        export_pporc_annotation(host, "rec")

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    output_dir = tmp_path / "ppocr_rec"
    label_text = (output_dir / "Label.txt").read_text(encoding="utf-8")
    assert "images/a.png" in label_text
    assert "数据库文本" in label_text
    assert "stale" not in label_text
    assert "b.png" not in label_text
    assert "sidecar-only" not in label_text
    rec_text = (output_dir / "rec_gt.txt").read_text(encoding="utf-8")
    assert "crop_img/a_crop_0.jpg" in rec_text
    assert "数据库文本" in rec_text
    assert "sidecar-only" not in rec_text
    assert (output_dir / "crop_img" / "a_crop_0.jpg").is_file()
    assert not (output_dir / "crop_img" / "b_crop_0.jpg").exists()
    assert _sha256(sidecar) == sidecar_hash
    assert stray_sidecar.is_file()
    host.close()


def test_ppocr_kie_export_uses_db_description(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [
                    {
                        "label": "field",
                        "shape_type": "rectangle",
                        "points": [[10, 10], [100, 10], [100, 80], [10, 80]],
                        "description": "数据库值",
                        "group_id": None,
                    }
                ],
            }
        ]
    )
    image = root / "images" / "a.png"
    sidecar = _stale_sidecar(
        image,
        [
            {
                "label": "field",
                "shape_type": "rectangle",
                "points": [[10, 10], [100, 10], [100, 80], [10, 80]],
                "description": "stale",
                "group_id": None,
            }
        ],
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])

    with (
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch("anylabeling.views.labeling.utils.export.Popup") as popup,
    ):
        export_pporc_annotation(host, "kie")

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    output_dir = tmp_path / "ppocr_kie"
    kie_text = (output_dir / "ppocr_kie.json").read_text(encoding="utf-8")
    assert "images/a.png" in kie_text
    assert "数据库值" in kie_text
    assert "stale" not in kie_text
    assert (output_dir / "class_list.txt").read_text(encoding="utf-8").splitlines() == [
        "FIELD"
    ]
    assert _sha256(sidecar) == sidecar_hash
    host.close()


def test_tlabel_export_uses_db_and_leaves_sidecar_untouched(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/train/a.png",
                "size": (200, 100),
                "shapes": [rectangle("数据库标签")],
                "tags": ["等级-2"],
                "extra": {"tlabel": {"version": "v4.0", "tag_keys": ["V"]}},
                "editor": "database-editor",
                "modified_at": "2026-10-21T23:34:34+08:00",
            }
        ]
    )
    image = root / "images" / "train" / "a.png"
    sidecar = _stale_sidecar(
        image,
        [rectangle("stale", [[0, 0], [50, 0], [50, 50], [0, 50]])],
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [image])
    out = tmp_path / "tlabel_out"

    with destination(out) as popup:
        export_tlabel_annotation(host, "hbb")

    assert "Exported: 1 files, 1 objects." in popup.call_args.args[0]
    document = json.loads(
        (out / "images" / "train" / "a.tlabel").read_text(encoding="utf-8")
    )
    assert document["bboxes"][0]["objectName"] == "数据库标签"
    assert document["bboxes"][0]["gradeId"] == 2
    assert document["annotatedBy"] == "database-editor"
    assert document["tags"] == {"V": ""}
    assert _sha256(sidecar) == sidecar_hash
    assert _dataset_files(root) == ["images/train/a.json", "images/train/a.png"]
    host.close()


def test_dota_export_uses_db_and_touches_unregistered(tmp_path, dataset):
    root, repository = dataset(
        [
            {
                "rel": "images/a.png",
                "size": (200, 100),
                "shapes": [
                    {
                        "label": "obb",
                        "shape_type": "rotation",
                        "points": [[10, 10], [50, 10], [50, 40], [10, 40]],
                        "group_id": None,
                    }
                ],
            }
        ]
    )
    registered = root / "images" / "a.png"
    unregistered = root / "images" / "b.png"
    Image.new("RGB", (200, 100), (0, 0, 0)).save(unregistered)
    sidecar = _stale_sidecar(
        registered,
        [
            {
                "label": "stale",
                "shape_type": "rotation",
                "points": [[100, 50], [150, 50], [150, 80], [100, 80]],
                "group_id": None,
            }
        ],
    )
    sidecar_hash = _sha256(sidecar)
    host = make_export_host(root, repository, [registered, unregistered])
    out = tmp_path / "dota_out"

    with destination(out) as popup:
        export_dota_annotation(host)

    assert "Exporting annotations successfully!" in popup.call_args.args[0]
    assert (out / "a.txt").read_text(encoding="utf-8") == (
        "10.0 10.0 50.0 10.0 50.0 40.0 10.0 40.0 obb 0\n"
    )
    assert (out / "b.txt").is_file()
    assert (out / "b.txt").read_text(encoding="utf-8") == ""
    assert _sha256(sidecar) == sidecar_hash
    host.close()


EXPORT_ENTRIES = [
    ("yolo", lambda host: export_yolo_annotation(host, "hbb")),
    ("voc", lambda host: export_voc_annotation(host, "rectangle")),
    ("coco", lambda host: export_coco_annotation(host, "rectangle")),
    ("dota", lambda host: export_dota_annotation(host)),
    ("mask", lambda host: export_mask_annotation(host)),
    ("mot", lambda host: export_mot_annotation(host, "mot")),
    ("mots", lambda host: export_mot_annotation(host, "mots")),
    ("odvg", lambda host: export_odvg_annotation(host)),
    ("ppocr_rec", lambda host: export_pporc_annotation(host, "rec")),
    ("ppocr_kie", lambda host: export_pporc_annotation(host, "kie")),
    ("vlm", lambda host: export_vlm_r1_ovd_annotation(host)),
    ("tlabel", lambda host: export_tlabel_annotation(host, "hbb")),
]


@pytest.mark.parametrize(
    ("entry", "call"),
    EXPORT_ENTRIES,
    ids=[name for name, _call in EXPORT_ENTRIES],
)
def test_every_export_entry_refuses_without_an_open_dataset(
    tmp_path, entry, call
):
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image = image_dir / "a.png"
    Image.new("RGB", (200, 100), (0, 0, 0)).save(image)
    sidecar = _stale_sidecar(image, [rectangle("stale")])
    before_hash = _sha256(sidecar)
    before_files = sorted(
        path.relative_to(tmp_path).as_posix()
        for path in tmp_path.rglob("*")
        if path.is_file()
    )

    host = QtWidgets.QWidget()
    host.filename = str(image)
    host.image_list = [str(image)]
    host.dataset_repository = None
    host.dataset_root = None
    host.may_continue = mock.Mock(return_value=True)

    with (
        mock.patch("anylabeling.views.labeling.utils.export.Popup") as popup,
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_export_destination"
        ) as choose_export,
        mock.patch(
            "anylabeling.views.labeling.utils.export.create_export_directory"
        ) as create_directory,
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_open_file"
        ) as choose_open,
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_save_file"
        ) as choose_save,
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter"
        ) as converter_class,
        mock.patch.object(QtWidgets.QDialog, "exec") as dialog_exec,
        mock.patch.object(
            QtWidgets.QFileDialog, "getOpenFileName"
        ) as file_open,
    ):
        call(host)

    assert popup.call_args.args[0] == "Open a dataset before opening images."
    choose_export.assert_not_called()
    create_directory.assert_not_called()
    choose_open.assert_not_called()
    choose_save.assert_not_called()
    converter_class.assert_not_called()
    dialog_exec.assert_not_called()
    file_open.assert_not_called()
    assert _sha256(sidecar) == before_hash
    after_files = sorted(
        path.relative_to(tmp_path).as_posix()
        for path in tmp_path.rglob("*")
        if path.is_file()
    )
    assert after_files == before_files
    host.close()


def test_checked_export_filters_are_removed_from_the_module():
    source = Path(export_module.__file__).read_text(encoding="utf-8")

    assert not hasattr(export_module, "_skip_export_status")
    assert not hasattr(export_module, "only_checked_images")
    for removed in (
        "Skip unchecked?",
        "Skip passed?",
        "Skip failed?",
        "Only export checked images?",
        "only_checked_images",
        "skip_statuses",
        "_skip_export_status",
        "converter.read_json",
        "self.output_dir",
        "label_dir_path",
    ):
        assert removed not in source
    # The only JSON read left is the user-selected color_map configuration.
    assert source.count("json.load(") == 1
    assert "read_json" not in source


def test_export_thread_forwards_annotations_without_sidecar_paths():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    annotations = {
        "/data/a.png": {
            "imagePath": "a.png",
            "imageWidth": 20,
            "imageHeight": 10,
            "shapes": [],
        }
    }
    image_list = ["/data/a.png"]

    cases = [
        (
            "rectangle",
            "custom_to_coco",
            ([str(image) for image in image_list], "", "/out", "rectangle"),
            {"annotations": annotations},
        ),
        (
            "mot",
            "custom_to_mot",
            ("", "/out"),
            {"annotations": annotations},
        ),
        (
            "mots",
            "custom_to_mots",
            ("", "/out"),
            {"annotations": annotations},
        ),
        (
            "odvg",
            "custom_to_odvg",
            (image_list, "", "/out"),
            {"annotations": annotations},
        ),
        (
            "vlm_r1_ovd",
            "custom_to_vlm_r1_ovd",
            (image_list, "", "/out", "pre/"),
            {"annotations": annotations},
        ),
    ]
    for mode, method_name, args, kwargs in cases:
        converter = mock.Mock()
        thread = ExportThread(
            converter,
            image_list,
            "/out",
            mode,
            prefix="pre/",
            annotations=annotations,
        )
        emitted = []
        thread.finished.connect(lambda ok, message: emitted.append((ok, message)))
        with mock.patch(
            "anylabeling.views.labeling.utils.export.time.sleep",
            return_value=None,
        ):
            thread.run()
        getattr(converter, method_name).assert_called_once_with(
            *args, **kwargs
        )
        assert emitted == [(True, "")]
    app.processEvents()


def test_export_thread_reports_converter_failures():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    converter = mock.Mock()
    converter.custom_to_coco.side_effect = RuntimeError("boom")
    thread = ExportThread(
        converter, ["/data/a.png"], "/out", "rectangle", annotations={}
    )
    emitted = []
    thread.finished.connect(lambda ok, message: emitted.append((ok, message)))
    with mock.patch(
        "anylabeling.views.labeling.utils.export.time.sleep",
        return_value=None,
    ):
        thread.run()
    assert emitted == [(False, "boom")]
    app.processEvents()
