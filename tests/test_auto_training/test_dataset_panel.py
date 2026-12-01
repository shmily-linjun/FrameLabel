"""Tests for the reusable “数据” page (P2).

The page used to live inside ``UltralyticsDialog``; these cases exercise it on
its own, which is what makes it reusable by a second training framework.
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from anylabeling.views.training.dataset_panel import DatasetPanel  # noqa: E402


@pytest.fixture
def app():
    application = QApplication.instance() or QApplication([])
    yield application


def build_dataset(root):
    """Write a minimal YOLO dataset and return its ``data.yaml`` path."""

    images = os.path.join(root, "images", "train")
    labels = os.path.join(root, "labels", "train")
    os.makedirs(images, exist_ok=True)
    os.makedirs(labels, exist_ok=True)
    for name in ("a.jpg", "b.jpg"):
        with open(os.path.join(images, name), "wb") as handle:
            handle.write(b"\xff\xd8\xff")
        with open(
            os.path.join(labels, os.path.splitext(name)[0] + ".txt"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("0 0.5 0.5 0.2 0.2\n1 0.4 0.4 0.1 0.1\n")
    data_yaml = os.path.join(root, "data.yaml")
    with open(data_yaml, "w", encoding="utf-8") as handle:
        handle.write(
            "path: %s\ntrain: images/train\nnc: 2\nnames:\n  0: bolt\n  1: nut\n"
            % root.replace(os.sep, "/")
        )
    return data_yaml


def test_panel_loads_a_dataset_and_exposes_the_mapping(app, tmp_path):
    panel = DatasetPanel()
    try:
        panel.set_dataset_path(build_dataset(str(tmp_path / "dataset")))

        snapshot = panel.snapshot()
        assert snapshot is not None and snapshot.ok
        assert snapshot.names == ("bolt", "nut")
        assert snapshot.total_images == 2
        assert panel.overview_table.rowCount() > 0
        assert panel.dataset_tabs.count() == 5
        assert panel.class_mapping_plan() == {
            "bolt": {"target": "bolt", "enabled": True},
            "nut": {"target": "nut", "enabled": True},
        }
    finally:
        panel.close_source()


def test_panel_reports_a_missing_database_without_opening_one(app, tmp_path):
    panel = DatasetPanel()
    try:
        folder = tmp_path / "plain"
        folder.mkdir()
        panel.set_data_source("database")
        panel.set_dataset_path(str(folder))

        assert panel.snapshot() is None
        assert "No dataset database found" in panel.dataset_status_label.text()
        assert panel.source_repository is None
    finally:
        panel.close_source()


def test_panel_uses_the_injected_path_resolver(app, tmp_path):
    data_yaml = build_dataset(str(tmp_path / "dataset"))
    calls = []

    def resolver(path):
        calls.append(path)
        return path, ""

    panel = DatasetPanel(path_resolver=resolver)
    try:
        panel.set_dataset_path(data_yaml)

        assert calls == [data_yaml]
        assert panel.snapshot().names == ("bolt", "nut")
    finally:
        panel.close_source()
