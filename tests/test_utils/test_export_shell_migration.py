"""T25/fork.132: MASK/PPOCR/VLM use the shared export destination shell."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtWidgets

from anylabeling.services.export import destination as destination_service
from anylabeling.views.labeling.utils import export as export_module
from anylabeling.views.labeling.utils.export import (
    export_mask_annotation,
    export_pporc_annotation,
    export_vlm_r1_ovd_annotation,
)
from anylabeling.views.labeling.widgets.export_destination_dialog import (
    ExportDestinationDialog,
    _ask_existing_file,
    choose_export_destination,
)
from tests.test_utils.test_export_db import (
    finish_export_thread,
    make_db_dataset,
    make_export_host,
    rectangle,
)


@pytest.fixture(autouse=True)
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


def _dataset(tmp_path, rel="images/a.png", shapes=None):
    repository, database = make_db_dataset(
        tmp_path / "dataset",
        [{"rel": rel, "size": (200, 100), "shapes": shapes or []}],
    )
    return repository, database, tmp_path / "dataset" / rel


def test_file_mode_dialog_validates_previews_and_accepts(tmp_path):
    source_root = tmp_path / "images"
    source_root.mkdir()
    dialog = ExportDestinationDialog(
        None,
        source_root=str(source_root),
        parent_dir=str(tmp_path),
        dataset_name="",
        file_mode=True,
    )
    dialog.name_edit.setText("")
    dialog.accept()
    assert dialog.result() != QtWidgets.QDialog.DialogCode.Accepted
    assert "Please enter a file name." in dialog.error_label.text()
    assert dialog.preview_label.text() == "Final file: —"

    dialog.name_edit.setText("bad/name")
    dialog.accept()
    assert dialog.result() != QtWidgets.QDialog.DialogCode.Accepted
    assert "file name" in dialog.error_label.text()
    dialog.name_edit.setText("out.jsonl")
    dialog.accept()
    assert dialog.result() == QtWidgets.QDialog.DialogCode.Accepted
    assert dialog.final_path() == str(tmp_path / "out.jsonl")
    assert dialog.preview_label.text() == f"Final file: {tmp_path / 'out.jsonl'}"

    folder = tmp_path / "folder"
    folder.mkdir()
    dialog2 = ExportDestinationDialog(
        None,
        source_root=str(source_root),
        parent_dir=str(tmp_path),
        dataset_name="folder",
        file_mode=True,
    )
    dialog2.accept()
    assert dialog2.result() != QtWidgets.QDialog.DialogCode.Accepted
    assert "folder, not a file" in dialog2.error_label.text()
    dialog.close()
    dialog2.close()


def test_choose_file_destination_overwrite_cancel_and_rename(tmp_path):
    source_root = tmp_path / "images"
    source_root.mkdir()
    target = tmp_path / "out.jsonl"
    target.write_text("old", encoding="utf-8")
    accepted = QtWidgets.QDialog.DialogCode.Accepted

    with (
        mock.patch.object(ExportDestinationDialog, "exec", return_value=accepted),
        mock.patch(
            "anylabeling.views.labeling.widgets.export_destination_dialog."
            "_ask_existing_file",
            return_value="cancel",
        ) as ask,
    ):
        chosen = choose_export_destination(
            None,
            source_root=str(source_root),
            default_parent=str(tmp_path),
            default_name="out.jsonl",
            file_mode=True,
        )
    assert chosen is None
    assert target.read_text(encoding="utf-8") == "old"
    ask.assert_called_once()

    with (
        mock.patch.object(ExportDestinationDialog, "exec", return_value=accepted),
        mock.patch(
            "anylabeling.views.labeling.widgets.export_destination_dialog."
            "_ask_existing_file",
            return_value="overwrite",
        ),
    ):
        chosen = choose_export_destination(
            None,
            source_root=str(source_root),
            default_parent=str(tmp_path),
            default_name="out.jsonl",
            file_mode=True,
        )
    assert chosen is not None and chosen[0] == str(target)
    # Overwrite is confirmed, but the old file is only replaced when the
    # writer actually writes; the destination helper does not delete it.
    assert target.read_text(encoding="utf-8") == "old"

    target.write_text("again", encoding="utf-8")
    with (
        mock.patch.object(ExportDestinationDialog, "exec", return_value=accepted),
        mock.patch(
            "anylabeling.views.labeling.widgets.export_destination_dialog."
            "_ask_existing_file",
            side_effect=["rename", "cancel"],
        ) as ask,
    ):
        assert (
            choose_export_destination(
                None,
                source_root=str(source_root),
                default_parent=str(tmp_path),
                default_name="out.jsonl",
                file_mode=True,
            )
            is None
        )
    assert ask.call_count == 2
    assert target.read_text(encoding="utf-8") == "again"


def test_ask_existing_file_offers_overwrite_rename_and_cancel(monkeypatch):
    buttons = []

    def add_button(self, text, role):
        button = QtWidgets.QPushButton(text)
        buttons.append((text, button))
        return button

    monkeypatch.setattr(QtWidgets.QMessageBox, "addButton", add_button)
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "clickedButton",
        lambda self: buttons[1][1],
    )
    assert _ask_existing_file(None, "/tmp/out.jsonl") == "rename"
    assert [text for text, _button in buttons] == [
        "Overwrite",
        "Rename",
        "Cancel",
    ]


def test_mask_export_merges_without_deleting_existing_directory(
    tmp_path, monkeypatch
):
    repository, database, image = _dataset(
        tmp_path, shapes=[{"label": "cat", "shape_type": "polygon", "points": [[10, 20], [60, 20], [60, 50], [10, 50]]}]
    )
    host = make_export_host(tmp_path / "dataset", repository, [image])
    color_map = tmp_path / "color_map.json"
    color_map.write_text(
        json.dumps({"type": "grayscale", "colors": {"cat": 1}}), encoding="utf-8"
    )
    output_dir = tmp_path / "masks"
    output_dir.mkdir()
    old = output_dir / "old.png"
    old.write_bytes(b"old")
    try:
        with (
            mock.patch.object(
                export_module, "choose_open_file", return_value=str(color_map)
            ),
            mock.patch.object(
                QtWidgets.QDialog, "exec", return_value=1
            ),
            mock.patch(
                "anylabeling.views.labeling.widgets.export_destination_dialog."
                "_ask_existing_directory",
                return_value="cancel",
            ) as ask,
            mock.patch.object(export_module, "Popup") as popup,
        ):
            export_mask_annotation(host)
        assert ask.call_count == 1
        assert old.read_bytes() == b"old"
        assert not (output_dir / "a.png").exists()
        popup.assert_not_called()

        with (
            mock.patch.object(
                export_module, "choose_open_file", return_value=str(color_map)
            ),
            mock.patch.object(
                QtWidgets.QDialog, "exec", return_value=1
            ),
            mock.patch(
                "anylabeling.views.labeling.widgets.export_destination_dialog."
                "_ask_existing_directory",
                return_value="merge",
            ) as ask,
            mock.patch.object(export_module, "Popup") as popup,
        ):
            export_mask_annotation(host)
        assert ask.call_count == 1
        # Merge keeps unrelated files; it never deletes the directory.
        assert old.read_bytes() == b"old"
        assert (output_dir / "a.png").is_file()
        assert "Exporting annotations successfully!" in popup.call_args.args[0]
    finally:
        host.close()
        database.close()


def test_ppocr_merge_is_idempotent_and_keeps_stale_crops(tmp_path):
    repository, database, image = _dataset(
        tmp_path,
        shapes=[
            {
                "label": "text",
                "shape_type": "rectangle",
                "points": [[10, 10], [100, 10], [100, 80], [10, 80]],
                "description": "db text",
                "group_id": None,
            }
        ],
    )
    host = make_export_host(tmp_path / "dataset", repository, [image])
    output_dir = tmp_path / "ppocr_rec"
    (output_dir / "crop_img").mkdir(parents=True)
    (output_dir / "crop_img" / "stale.jpg").write_bytes(b"stale")
    (output_dir / "Label.txt").write_text("old-label\n", encoding="utf-8")
    (output_dir / "rec_gt.txt").write_text("old-rec\n", encoding="utf-8")
    popup = mock.Mock()

    try:
        for _ in range(2):
            with (
                mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
                mock.patch(
                    "anylabeling.views.labeling.widgets.export_destination_dialog."
                    "_ask_existing_directory",
                    return_value="merge",
                ),
                mock.patch.object(export_module, "Popup", return_value=popup),
            ):
                export_pporc_annotation(host, "rec")

        label_lines = (output_dir / "Label.txt").read_text(
            encoding="utf-8"
        ).splitlines()
        rec_lines = (output_dir / "rec_gt.txt").read_text(
            encoding="utf-8"
        ).splitlines()
        assert len(label_lines) == 1
        assert "old-label" not in label_lines[0]
        assert "db text" in label_lines[0]
        assert len(rec_lines) == 1
        assert "old-rec" not in rec_lines[0]
        assert (output_dir / "crop_img" / "stale.jpg").is_file()
        assert (output_dir / "crop_img" / "a_crop_0.jpg").is_file()
    finally:
        host.close()
        database.close()


def test_vlm_existing_file_cancel_and_overwrite(tmp_path):
    repository, database, image = _dataset(
        tmp_path, shapes=[rectangle("cat")]
    )
    host = make_export_host(tmp_path / "dataset", repository, [image])
    output = tmp_path / "vlm_r1_ovd.jsonl"
    output.write_text("old\n", encoding="utf-8")
    popup = mock.Mock()

    try:
        with (
            mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
            mock.patch(
                "anylabeling.views.labeling.widgets.export_destination_dialog."
                "_ask_existing_file",
                return_value="cancel",
            ) as ask,
            mock.patch.object(export_module, "Popup", return_value=popup),
        ):
            export_vlm_r1_ovd_annotation(host)
        assert ask.call_count == 1
        assert output.read_text(encoding="utf-8") == "old\n"
        popup.show_popup.assert_not_called()

        with (
            mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
            mock.patch(
                "anylabeling.views.labeling.widgets.export_destination_dialog."
                "_ask_existing_file",
                return_value="overwrite",
            ) as ask,
            mock.patch.object(export_module, "Popup", return_value=popup),
        ):
            export_vlm_r1_ovd_annotation(host)
            finish_export_thread(host)
        assert ask.call_count == 1
        rows = [
            json.loads(line)
            for line in output.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert len(rows) == 1
        assert "cat" in rows[0]["conversations"][1]["value"]
        assert "old" not in output.read_text(encoding="utf-8")
    finally:
        host.close()
        database.close()


def test_export_view_has_no_private_destination_dialogs_or_directory_delete():
    source = Path(export_module.__file__).read_text(encoding="utf-8")
    assert "rmtree" not in source
    assert "Output Directory Exists!" not in source
    assert "Export VLM-R1 OVD Annotation" not in source
    # YOLO/VOC/COCO/DOTA/MASK/MOT/PPOCR/VLM/tlabel all go through the shell.
    assert source.count("choose_export_destination(") == 9
    assert "file_mode=True" in source
    for name in ("controller.py", "source.py", "destination.py"):
        path = (
            Path(export_module.__file__).resolve().parents[3]
            / "services"
            / "export"
            / name
        )
        assert "rmtree" not in path.read_text(encoding="utf-8")
    # Destination wording for the file mode.
    assert destination_service.validate_file_name("out.jsonl") == "out.jsonl"
