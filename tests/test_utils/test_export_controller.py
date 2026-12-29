"""T25/fork.132: Qt-free export controllers (write loops, progress, cancel)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from anylabeling.services.export import controller
from anylabeling.services.export import destination

REPO_ROOT = Path(__file__).resolve().parents[2]


def _image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (10, 20, 30)).save(path)
    return path


class YoloConverter:
    def __init__(self, empty=False, raises=None):
        self.classes = ["cat", "dog"]
        self.calls = []
        self.empty = empty
        self.raises = raises

    def custom_to_yolo(self, input_file, output_file, mode, **kwargs):
        self.calls.append((input_file, output_file, mode, kwargs))
        if self.raises is not None:
            raise self.raises
        Path(output_file).write_text("label\n", encoding="utf-8")
        return self.empty


def test_controller_modules_are_qt_free():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import anylabeling.services.export.controller; "
                "import anylabeling.services.export.source; "
                "assert 'PyQt6' not in sys.modules; "
                "assert not [m for m in sys.modules "
                "if m.startswith('anylabeling.views')]; "
                "print('qt-free')"
            ),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "qt-free"
    for name in ("controller.py", "source.py", "destination.py"):
        text = (
            REPO_ROOT
            / "anylabeling"
            / "services"
            / "export"
            / name
        ).read_text(encoding="utf-8")
        assert "PyQt6" not in text
        assert "anylabeling.views" not in text
        assert "rmtree" not in text


def test_run_converter_export_delegates_to_converter():
    calls = []

    class Converter:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))

            return record

    converter = Converter()
    annotations = {"/data/a.png": {"shapes": []}}
    controller.run_converter_export(
        converter, ["/data/a.png"], "/out", "rectangle", annotations=annotations
    )
    controller.run_converter_export(
        converter, ["/data/a.png"], "/out", "mot", annotations=annotations
    )
    controller.run_converter_export(
        converter, ["/data/a.png"], "/out", "mots", annotations=annotations
    )
    controller.run_converter_export(
        converter, ["/data/a.png"], "/out", "odvg", annotations=annotations
    )
    controller.run_converter_export(
        converter,
        ["/data/a.png"],
        "/out",
        "vlm_r1_ovd",
        prefix="pre/",
        annotations=annotations,
    )
    assert calls[0] == (
        "custom_to_coco",
        (["/data/a.png"], "", "/out", "rectangle"),
        {"annotations": annotations},
    )
    assert calls[1] == (
        "custom_to_mot",
        ("", "/out"),
        {"annotations": annotations},
    )
    assert calls[2] == (
        "custom_to_mots",
        ("", "/out"),
        {"annotations": annotations},
    )
    assert calls[3] == (
        "custom_to_odvg",
        (["/data/a.png"], "", "/out"),
        {"annotations": annotations},
    )
    assert calls[4] == (
        "custom_to_vlm_r1_ovd",
        (["/data/a.png"], "", "/out", "pre/"),
        {"annotations": annotations},
    )


def test_run_yolo_export_writes_split_layout_and_callbacks(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "sub" / "b.png")
    save_path = tmp_path / "out"
    export_files = [
        (str(first), str(save_path / "labels" / "train" / "a.txt"), str(save_path / "images" / "train" / "a.png")),
        (str(second), str(save_path / "labels" / "val" / "sub" / "b.txt"), str(save_path / "images" / "val" / "sub" / "b.png")),
    ]
    annotations = {
        str(first.resolve()): {"imageWidth": 8, "imageHeight": 8, "shapes": []},
    }
    converter = YoloConverter()
    progress = []
    seen_images = []

    controller.run_yolo_export(
        converter,
        export_files,
        annotations,
        mode="hbb",
        save_path=str(save_path),
        save_images=True,
        skip_empty_files=False,
        split_layout=True,
        classes=("cat", "dog"),
        progress=progress.append,
        on_image=seen_images.append,
    )

    assert progress == [0, 1]
    assert seen_images == [str(first), str(second), None]
    assert converter.calls[0][3]["data"] == annotations[str(first.resolve())]
    assert converter.calls[1][3]["data"]["shapes"] == []
    assert (save_path / "labels" / "train" / "a.txt").is_file()
    assert (save_path / "labels" / "val" / "sub" / "b.txt").is_file()
    assert (save_path / "images" / "train" / "a.png").is_file()
    assert (save_path / "images" / "val" / "sub" / "b.png").is_file()
    data_yaml = (save_path / "data.yaml").read_text(encoding="utf-8")
    assert "names:" in data_yaml and "cat" in data_yaml and "nc: 2" in data_yaml


def test_run_yolo_export_skip_empty_and_cancel(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "b.png")
    save_path = tmp_path / "out"
    export_files = [
        (str(first), str(save_path / "labels" / "a.txt"), str(save_path / "images" / "a.png")),
        (str(second), str(save_path / "labels" / "b.txt"), str(save_path / "images" / "b.png")),
    ]
    converter = YoloConverter(empty=True)
    progress = []

    controller.run_yolo_export(
        converter,
        export_files,
        {},
        mode="hbb",
        save_path=str(save_path),
        save_images=True,
        skip_empty_files=True,
        progress=progress.append,
        is_cancelled=lambda: True,
    )

    assert progress == [0]
    assert len(converter.calls) == 1
    assert not (save_path / "labels" / "a.txt").exists()
    assert not (save_path / "images" / "a.png").exists()


def test_run_yolo_export_raises_with_tracked_image(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    save_path = tmp_path / "out"
    converter = YoloConverter(raises=RuntimeError("boom"))
    seen = []

    with pytest.raises(RuntimeError, match="boom"):
        controller.run_yolo_export(
            converter,
            [(str(first), str(save_path / "a.txt"), str(save_path / "a.png"))],
            {},
            mode="hbb",
            save_path=str(save_path),
            save_images=False,
            skip_empty_files=False,
            on_image=seen.append,
        )
    assert seen == [str(first)]


class VocConverter:
    def __init__(self, empty=False):
        self.calls = []
        self.empty = empty

    def custom_to_voc(self, image_file, input_file, output_file, mode, skip_empty, **kwargs):
        self.calls.append((image_file, output_file, mode, skip_empty, kwargs))
        Path(output_file).write_text("<annotation/>", encoding="utf-8")
        return self.empty


def test_run_voc_export_skips_empty_and_copies_images(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "b.png")
    save_path = tmp_path / "out"
    save_path.mkdir()
    annotations = {str(first.resolve()): {"shapes": []}}
    converter = VocConverter()
    progress = []

    controller.run_voc_export(
        converter,
        [str(first), str(second)],
        annotations,
        str(save_path),
        "rectangle",
        save_images=True,
        skip_empty_files=True,
        progress=progress.append,
    )

    assert progress == [0, 1]
    assert len(converter.calls) == 1
    assert (save_path / "a.xml").is_file()
    assert not (save_path / "b.xml").exists()
    assert (save_path / "a.png").is_file()
    # An unregistered image is skipped before the images are copied.
    assert not (save_path / "b.png").exists()


class DotaConverter:
    def __init__(self):
        self.calls = []

    def custom_to_dota(self, input_file, output_file, **kwargs):
        self.calls.append((output_file, kwargs))
        Path(output_file).write_text("dota\n", encoding="utf-8")


def test_run_dota_export_writes_empty_file_for_unregistered(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "b.png")
    save_path = tmp_path / "out"
    save_path.mkdir()
    converter = DotaConverter()
    progress = []

    controller.run_dota_export(
        converter,
        [str(first), str(second)],
        {str(first.resolve()): {"shapes": []}},
        str(save_path),
        progress=progress.append,
    )

    assert progress == [0, 1]
    assert converter.calls == [
        (str(save_path / "a.txt"), {"data": {"shapes": []}})
    ]
    assert (save_path / "a.txt").read_text(encoding="utf-8") == "dota\n"
    assert (save_path / "b.txt").is_file()
    assert (save_path / "b.txt").read_text(encoding="utf-8") == ""


class MaskConverter:
    def __init__(self):
        self.masks = []
        self.empty_masks = []

    def custom_to_mask(self, input_file, output_file, mapping_table, **kwargs):
        self.masks.append((output_file, mapping_table, kwargs))

    def custom_image_to_empty_mask(self, image_file, output_file, mapping_table):
        self.empty_masks.append((image_file, output_file, mapping_table))


def test_run_mask_export_progress_and_cancellation(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "b.png")
    converter = MaskConverter()
    progress = []
    annotations = {str(first.resolve()): {"shapes": []}}

    controller.run_mask_export(
        converter,
        [str(first), str(second)],
        str(tmp_path / "masks"),
        {"type": "grayscale", "colors": {}},
        True,
        annotations,
        progress=progress.append,
        is_cancelled=lambda: True,
    )

    assert progress == [1]
    assert converter.masks == [
        (
            str(tmp_path / "masks" / "a.png"),
            {"type": "grayscale", "colors": {}},
            {"data": {"shapes": []}},
        )
    ]
    assert converter.empty_masks == []


class PpocrConverter:
    def __init__(self, kie_classes=None):
        self.calls = []
        self.kie_classes = kie_classes or set()

    def custom_to_ppocr(self, image_file, input_file, save_path, mode, **kwargs):
        self.calls.append((image_file, save_path, mode, kwargs))
        if mode == "rec":
            with open(Path(save_path) / "Label.txt", "a", encoding="utf-8") as stream:
                stream.write("new-label\n")
            with open(Path(save_path) / "rec_gt.txt", "a", encoding="utf-8") as stream:
                stream.write("new-rec\n")
            crop = Path(save_path) / "crop_img" / (Path(image_file).stem + "_crop_0.jpg")
            crop.parent.mkdir(parents=True, exist_ok=True)
            crop.write_bytes(b"crop")
        elif mode == "kie":
            (Path(save_path) / "ppocr_kie.json").write_text("new-kie\n", encoding="utf-8")
        return self.kie_classes


def test_run_ppocr_export_resets_owned_files_before_appending(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "b.png")
    save_path = tmp_path / "ppocr_rec"
    crop_dir = save_path / "crop_img"
    crop_dir.mkdir(parents=True)
    (crop_dir / "stale.jpg").write_bytes(b"stale")
    (save_path / "Label.txt").write_text("old-label\n", encoding="utf-8")
    (save_path / "rec_gt.txt").write_text("old-rec\n", encoding="utf-8")
    annotations = {str(first.resolve()): {"shapes": []}}
    converter = PpocrConverter()
    progress = []

    controller.run_ppocr_export(
        converter,
        [str(first), str(second)],
        annotations,
        str(save_path),
        "rec",
        progress=progress.append,
    )

    assert progress == [0, 1]
    assert (save_path / "Label.txt").read_text(encoding="utf-8") == "new-label\n"
    assert (save_path / "rec_gt.txt").read_text(encoding="utf-8") == "new-rec\n"
    # Merge never deletes the directory or unrelated stale crops.
    assert (crop_dir / "stale.jpg").is_file()
    assert (crop_dir / "a_crop_0.jpg").is_file()
    assert len(converter.calls) == 1


def test_run_ppocr_kie_resets_json_and_writes_class_list(tmp_path):
    first = _image(tmp_path / "images" / "a.png")
    second = _image(tmp_path / "images" / "b.png")
    save_path = tmp_path / "ppocr_kie"
    save_path.mkdir()
    (save_path / "ppocr_kie.json").write_text("old-kie\n", encoding="utf-8")
    annotations = {
        str(first.resolve()): {"shapes": []},
        str(second.resolve()): {"shapes": []},
    }
    converter = PpocrConverter(kie_classes={"field", "value"})

    controller.run_ppocr_export(
        converter,
        [str(first), str(second)],
        annotations,
        str(save_path),
        "kie",
    )

    assert (save_path / "ppocr_kie.json").read_text(encoding="utf-8") == "new-kie\n"
    assert set(
        (save_path / "class_list.txt").read_text(encoding="utf-8").splitlines()
    ) == {"FIELD", "VALUE"}


def test_run_tlabel_export_returns_summary_and_handles_errors(
    tmp_path, monkeypatch
):
    image = _image(tmp_path / "dataset" / "images" / "a.png")
    empty_image = _image(tmp_path / "dataset" / "images" / "b.png")
    missing_image = tmp_path / "dataset" / "images" / "missing.png"
    save_path = tmp_path / "tlabel-out"
    sources = {
        str(image): {
            "shapes": [
                {
                    "label": "cat",
                    "shape_type": "rectangle",
                    "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
                }
            ],
            "tags": ["等级-2", "等级-3"],
            "extra": {},
            "editor": "tester",
            "modified_at": "2026-12-29T10:00:00+08:00",
            "width": 8,
            "height": 8,
        },
        str(empty_image): {
            "shapes": [],
            "tags": [],
            "extra": {},
            "editor": "",
            "modified_at": "",
            "width": 8,
            "height": 8,
        },
    }
    monkeypatch.setattr(
        controller, "tlabel_source", lambda host, path: sources.get(str(path))
    )
    progress = []
    result = controller.run_tlabel_export(
        SimpleNamespace(),
        [str(image), str(empty_image), str(missing_image)],
        str(save_path),
        source_root=str(tmp_path / "dataset"),
        class_index={"cat": 0},
        compute_hash=False,
        save_images=True,
        skip_empty_files=True,
        progress=progress.append,
    )

    assert progress == [0, 1, 2]
    assert result.written == 1
    assert result.skipped_empty == 1
    assert result.skipped_missing == 1
    assert result.ambiguous_grade == 1
    assert result.errors == []
    assert (save_path / "images" / "a.tlabel").is_file()
    assert (save_path / "images" / "a.png").is_file()
    assert not (save_path / "images" / "b.tlabel").exists()

    # A source whose size cannot be determined is reported per image.
    broken = _image(tmp_path / "dataset" / "images" / "c.png")
    sources[str(broken)] = {
        "shapes": [{"label": "cat", "shape_type": "rectangle", "points": [[0, 0], [1, 1], [1, 1], [0, 0]]}],
        "tags": [],
        "extra": {},
        "editor": "",
        "modified_at": "",
        "width": 0,
        "height": 0,
    }
    broken.write_bytes(b"not an image")
    result = controller.run_tlabel_export(
        SimpleNamespace(),
        [str(broken)],
        str(save_path),
        source_root=str(tmp_path / "dataset"),
        class_index={},
        compute_hash=False,
        save_images=False,
        skip_empty_files=False,
    )
    assert result.written == 0
    assert result.errors and "cannot determine the image size" in result.errors[0]


def test_destination_file_rules(tmp_path):
    source_root = tmp_path / "images"
    source_root.mkdir()
    target = tmp_path / "out.jsonl"
    assert destination.file_destination_path(str(tmp_path), "out.jsonl") == str(target)
    assert destination.validate_file_destination_path(str(source_root), str(target)) == str(target)
    with pytest.raises(destination.DestinationError) as error:
        destination.validate_file_destination_path(
            str(source_root), str(source_root / "out.jsonl")
        )
    assert error.value.code == destination.DESTINATION_INSIDE_SOURCE
    folder = tmp_path / "folder"
    folder.mkdir()
    with pytest.raises(destination.DestinationError) as error:
        destination.validate_file_destination_path(str(source_root), str(folder))
    assert error.value.code == destination.DESTINATION_IS_DIRECTORY
    assert destination.file_state(str(target)) == "missing"
    target.write_text("old", encoding="utf-8")
    assert destination.file_state(str(target)) == "file"
    destination.prepare_file_destination(str(target.parent / "nested" / "line.jsonl"))
    assert (target.parent / "nested").is_dir()
    # The destination helper never removes an existing file; the writer
    # replaces it only when it actually opens the output.
    destination.prepare_file_destination(str(target))
    assert target.read_text(encoding="utf-8") == "old"
    with pytest.raises(destination.DestinationError):
        destination.prepare_file_destination(str(folder))
    assert folder.is_dir()
