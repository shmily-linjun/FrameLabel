"""T28/fork.131: independent image-analysis module (Qt-free)."""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

from anylabeling.services.image_analysis import (
    ANALYSIS_VERSION,
    CONTRACT_VERSION,
    CSV_COLUMNS,
    DEFINITIONS,
    ImageAnalysisError,
    analyze_image,
    analyze_images,
    brightness_metrics,
    collect_input,
    histograms,
    laplacian_variance,
    rgb_to_gray,
    tenengrad,
    write_csv_report,
    write_json_report,
)
from anylabeling.services.image_analysis.__main__ import run

REPO_ROOT = Path(__file__).resolve().parents[2]
ICON_PNG = REPO_ROOT / "anylabeling" / "resources" / "images" / "icon.png"
LOGO_PNG = REPO_ROOT / "anylabeling" / "resources" / "images" / "logo.png"


def write_rgb(path: Path, array: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.asarray(array, dtype=np.uint8), "RGB").save(path)
    return path


def solid(value: int, size=(8, 8)) -> np.ndarray:
    return np.full((size[1], size[0], 3), value, dtype=np.uint8)


def test_metric_versions_definitions_and_flat_images():
    assert CONTRACT_VERSION == 1
    assert ANALYSIS_VERSION == "1.0.0"
    assert DEFINITIONS["versions"] == {
        "contract_version": 1,
        "analysis_version": "1.0.0",
    }
    assert DEFINITIONS["overexposed_threshold"] == 250.0
    assert DEFINITIONS["underexposed_threshold"] == 5.0
    for key in (
        "grayscale",
        "mean_brightness",
        "contrast",
        "dynamic_range",
        "laplacian_variance",
        "tenengrad",
        "histograms",
    ):
        assert key in DEFINITIONS

    gray = rgb_to_gray(solid(128))
    metrics = brightness_metrics(gray)
    assert metrics["mean_brightness"] == pytest.approx(128.0, abs=1e-9)
    assert metrics["min_brightness"] == pytest.approx(128.0, abs=1e-9)
    assert metrics["max_brightness"] == pytest.approx(128.0, abs=1e-9)
    assert metrics["contrast"] == pytest.approx(0.0)
    assert metrics["dynamic_range"] == pytest.approx(0.0)
    assert metrics["overexposed_fraction"] == 0.0
    assert metrics["underexposed_fraction"] == 0.0
    assert laplacian_variance(gray) == 0.0
    assert tenengrad(gray) == 0.0
    histogram = histograms(solid(128), gray)
    assert set(histogram) == {"gray", "r", "g", "b"}
    assert all(len(values) == 256 for values in histogram.values())
    assert sum(histogram["gray"]) == 64
    assert histogram["gray"][128] == 64
    assert histogram["r"][128] == 64

    dark = brightness_metrics(rgb_to_gray(solid(0)))
    assert dark["mean_brightness"] == 0.0
    assert dark["underexposed_fraction"] == 1.0
    assert dark["overexposed_fraction"] == 0.0
    bright = brightness_metrics(rgb_to_gray(solid(255)))
    assert bright["mean_brightness"] == pytest.approx(255.0)
    assert bright["overexposed_fraction"] == 1.0
    assert bright["underexposed_fraction"] == 0.0


def test_laplacian_variance_and_tenengrad_exact_patterns():
    # Horizontal ramp 0..9: Sobel Gx is 8 per interior pixel; Laplacian ~0.
    ramp = np.tile(np.arange(10, dtype=np.float64), (8, 1))
    assert tenengrad(ramp) == pytest.approx(64.0)
    assert laplacian_variance(ramp) == pytest.approx(0.0, abs=1e-20)

    # 4x4 impulse pattern: interiors are [10, 0; 0, 20].
    impulse = np.array(
        [
            [0.0, 0.0, 0.0, 0.0],
            [0.0, 10.0, 0.0, 0.0],
            [0.0, 0.0, 20.0, 0.0],
            [0.0, 0.0, 0.0, 0.0],
        ]
    )
    # Laplacian interiors: [40, -30, -30, 80] -> population variance 2225.
    assert laplacian_variance(impulse) == pytest.approx(2225.0)
    # Tenengrad interiors: [800, 2000, 2000, 200] -> mean 1250.
    assert tenengrad(impulse) == pytest.approx(1250.0)

    # Too small for a 3x3 stencil.
    tiny = np.zeros((2, 2))
    assert laplacian_variance(tiny) == 0.0
    assert tenengrad(tiny) == 0.0

    # A Nyquist checkerboard has a strong alternating Laplacian response but
    # cancels Sobel Gx/Gy at every interior pixel (Tenengrad 0).
    checker = (np.indices((32, 32)).sum(axis=0) % 2).astype(np.float64) * 255
    assert tenengrad(checker) == pytest.approx(0.0)
    assert laplacian_variance(checker) > 10000.0

    # Blurring a textured image lowers both sharpness scores.
    rng = np.random.default_rng(7)
    sharp = rng.integers(0, 256, size=(64, 64), dtype=np.uint8)
    blurred = np.asarray(
        Image.fromarray(sharp).filter(ImageFilter.GaussianBlur(radius=2)),
        dtype=np.float64,
    )
    sharp_gray = sharp.astype(np.float64)
    assert laplacian_variance(sharp_gray) > laplacian_variance(blurred)
    assert tenengrad(sharp_gray) > tenengrad(blurred)
    assert laplacian_variance(sharp_gray) > 0.0
    assert tenengrad(sharp_gray) > 10000.0


def test_analyze_image_rgb_contract_and_histograms(tmp_path):
    # Pure red 2x2: luma = 0.299 * 255 = 76.245.
    red = np.zeros((2, 2, 3), dtype=np.uint8)
    red[:, :, 0] = 255
    path = write_rgb(tmp_path / "red.png", red)
    entry = analyze_image(path)
    assert entry["path"] == str(path.resolve())
    assert entry["relative_path"] == "red.png"
    assert entry["name"] == "red.png"
    assert (entry["width"], entry["height"]) == (2, 2)
    assert entry["source_mode"] == "RGB"
    assert entry["mean_brightness"] == pytest.approx(76.245)
    assert entry["contrast"] == pytest.approx(0.0)
    assert entry["dynamic_range"] == pytest.approx(0.0)
    assert entry["overexposed_fraction"] == 0.0
    assert entry["underexposed_fraction"] == 0.0
    assert entry["laplacian_variance"] == 0.0
    assert entry["tenengrad"] == 0.0
    histogram = entry["histograms"]
    assert sum(histogram["r"]) == 4
    assert histogram["r"][255] == 4
    assert histogram["g"][0] == 4
    assert histogram["b"][0] == 4
    assert sum(histogram["gray"]) == 4
    assert histogram["gray"][76] == 4  # round(76.245)

    no_hist = analyze_image(path, include_histograms=False)
    assert "histograms" not in no_hist
    assert no_hist["mean_brightness"] == pytest.approx(76.245)

    # Grayscale source is converted to RGB for channel histograms.
    gray_path = tmp_path / "gray.png"
    Image.fromarray(np.full((3, 3), 200, dtype=np.uint8), "L").save(gray_path)
    gray_entry = analyze_image(gray_path)
    assert gray_entry["source_mode"] == "L"
    assert gray_entry["mean_brightness"] == pytest.approx(200.0)
    assert gray_entry["histograms"]["r"][200] == 9

    with pytest.raises(ImageAnalysisError):
        analyze_image(tmp_path / "missing.png")

    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"not an image")
    with pytest.raises(ImageAnalysisError):
        analyze_image(corrupt)


def test_collect_input_directory_manifest_and_single(tmp_path):
    first = write_rgb(tmp_path / "data" / "a.png", solid(10))
    second = write_rgb(tmp_path / "data" / "sub" / "b.png", solid(20))
    (tmp_path / "data" / "note.txt").write_text("hello", encoding="utf-8")
    write_rgb(tmp_path / "data" / ".hidden.png", solid(30))
    write_rgb(tmp_path / "data" / ".trash" / "c.png", solid(40))

    spec = collect_input(tmp_path / "data")
    assert spec.kind == "directory"
    assert spec.images == (first.resolve(), second.resolve())
    assert spec.relative_path(first) == "a.png"
    assert spec.relative_path(second) == "sub/b.png"

    flat = collect_input(tmp_path / "data", recursive=False)
    assert flat.images == (first.resolve(),)
    png_only = collect_input(tmp_path / "data", extensions=[".png"])
    assert png_only.images == (first.resolve(), second.resolve())
    with pytest.raises(ImageAnalysisError):
        collect_input(tmp_path / "data", extensions=[])

    single = collect_input(first)
    assert single.kind == "image"
    assert single.images == (first.resolve(),)
    assert single.root == first.parent.resolve()

    manifest_json = tmp_path / "data" / "manifest.json"
    manifest_json.write_text(
        json.dumps(
            {
                "images": [
                    "a.png",
                    {"path": "sub/b.png"},
                    str(tmp_path / "outside.png"),
                ]
            }
        ),
        encoding="utf-8",
    )
    manifest = collect_input(manifest_json)
    assert manifest.kind == "manifest"
    assert manifest.root == (tmp_path / "data").resolve()
    assert manifest.images == (
        first.resolve(),
        second.resolve(),
        (tmp_path / "outside.png").resolve(),
    )
    assert manifest.relative_path(second) == "sub/b.png"
    assert manifest.relative_path(tmp_path / "outside.png").endswith(
        "outside.png"
    )

    manifest_list = tmp_path / "list.json"
    manifest_list.write_text(json.dumps(["data/a.png"]), encoding="utf-8")
    assert collect_input(manifest_list).images == (first.resolve(),)

    manifest_txt = tmp_path / "list.txt"
    manifest_txt.write_text(
        "# comment\ndata/a.png\n\ndata/sub/b.png\n", encoding="utf-8"
    )
    assert collect_input(manifest_txt).images == (
        first.resolve(),
        second.resolve(),
    )

    with pytest.raises(ImageAnalysisError):
        collect_input(tmp_path / "missing")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ImageAnalysisError):
        collect_input(bad)
    bad.write_text('{"images": [123]}', encoding="utf-8")
    with pytest.raises(ImageAnalysisError):
        collect_input(bad)


def test_analyze_images_directory_report_and_summary(tmp_path):
    write_rgb(tmp_path / "images" / "a.png", solid(0))
    write_rgb(tmp_path / "images" / "sub" / "b.png", solid(255))
    write_rgb(tmp_path / "images" / "sub" / "c.png", solid(128))

    report = analyze_images(
        tmp_path / "images",
        include_histograms=False,
        now="2026-12-29T00:00:00Z",
    )
    assert report["schema_version"] == CONTRACT_VERSION
    assert report["analysis_version"] == ANALYSIS_VERSION
    assert report["generated_at"] == "2026-12-29T00:00:00Z"
    assert report["definitions"] == DEFINITIONS
    assert report["input"]["kind"] == "directory"
    assert report["input"]["image_count"] == 3
    assert report["input"]["recursive"] is True
    assert [entry["relative_path"] for entry in report["images"]] == [
        "a.png",
        "sub/b.png",
        "sub/c.png",
    ]
    assert all("histograms" not in entry for entry in report["images"])
    assert all("error" not in entry for entry in report["images"])
    summary = report["summary"]
    assert summary["image_count"] == 3
    assert summary["failed_count"] == 0
    assert summary["total_pixels"] == 3 * 8 * 8
    assert summary["metrics"]["mean_brightness"]["min"] == 0.0
    assert summary["metrics"]["mean_brightness"]["max"] == 255.0
    assert summary["metrics"]["mean_brightness"]["mean"] == pytest.approx(
        (0.0 + 255.0 + 128.0) / 3.0, abs=1e-5
    )
    assert summary["metrics"]["overexposed_fraction"]["max"] == 1.0
    assert summary["metrics"]["underexposed_fraction"]["max"] == 1.0
    # Sorted by relative path, not filesystem enumeration order.
    assert report["images"][1]["relative_path"] == "sub/b.png"

    with_hist = analyze_images(
        tmp_path / "images", include_histograms=True
    )
    assert all("histograms" in entry for entry in with_hist["images"])
    assert sum(with_hist["images"][0]["histograms"]["gray"]) == 64


def test_analyze_images_captures_per_image_errors(tmp_path):
    write_rgb(tmp_path / "images" / "good.png", solid(100))
    corrupt = tmp_path / "images" / "bad.png"
    corrupt.write_bytes(b"broken")
    manifest = tmp_path / "images" / "manifest.txt"
    manifest.write_text("good.png\nbad.png\nmissing.png\n", encoding="utf-8")

    report = analyze_images(
        manifest, include_histograms=False, now="2026-12-29T01:00:00Z"
    )
    assert report["input"]["kind"] == "manifest"
    assert report["input"]["image_count"] == 3
    by_name = {entry["name"]: entry for entry in report["images"]}
    assert "error" not in by_name["good.png"]
    assert by_name["bad.png"]["error"]
    assert by_name["missing.png"]["error"]
    assert report["summary"]["image_count"] == 1
    assert report["summary"]["failed_count"] == 2
    assert report["summary"]["total_pixels"] == 64

    only_bad = tmp_path / "only-bad"
    only_bad.mkdir()
    (only_bad / "bad.png").write_bytes(b"broken")
    empty = analyze_images(only_bad, include_histograms=False)
    assert empty["summary"]["image_count"] == 0
    assert empty["summary"]["failed_count"] == 1
    assert empty["summary"]["metrics"] == {}
    assert empty["summary"]["total_pixels"] == 0


def test_export_json_and_csv(tmp_path):
    write_rgb(tmp_path / "images" / "a.png", solid(10))
    write_rgb(tmp_path / "images" / "b.png", solid(240))
    (tmp_path / "images" / "bad.png").write_bytes(b"broken")
    report = analyze_images(
        tmp_path / "images",
        include_histograms=False,
        now="2026-12-29T02:00:00Z",
    )
    json_path = write_json_report(report, tmp_path / "out" / "report.json")
    csv_path = write_csv_report(report, tmp_path / "out" / "report.csv")
    assert json_path.is_file() and csv_path.is_file()
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded == report
    assert json_path.read_text(encoding="utf-8").endswith("\n")
    assert not list((tmp_path / "out").glob(".*.tmp"))

    with csv_path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert tuple(rows[0].keys()) == CSV_COLUMNS
    assert len(rows) == 3
    by_name = {row["name"]: row for row in rows}
    assert by_name["a.png"]["mean_brightness"] == "10.000000"
    assert by_name["b.png"]["mean_brightness"] == "240.000000"
    assert by_name["a.png"]["laplacian_variance"] == "0.000000"
    assert by_name["a.png"]["error"] == ""
    assert by_name["bad.png"]["error"]
    assert by_name["bad.png"]["mean_brightness"] == ""
    assert by_name["b.png"]["width"] == "8"


def test_cli_output_dir_stdout_and_exit_codes(tmp_path, capsys):
    write_rgb(tmp_path / "images" / "a.png", solid(50))
    write_rgb(tmp_path / "images" / "b.png", solid(200))
    out_dir = tmp_path / "analysis"

    code = run(
        [
            str(tmp_path / "images"),
            "--output-dir",
            str(out_dir),
            "--no-histograms",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert (out_dir / "image_analysis.json").is_file()
    assert (out_dir / "image_analysis.csv").is_file()
    assert "Analyzed 2 image(s); failed 0" in captured.out
    assert "JSON:" in captured.out and "CSV:" in captured.out
    report = json.loads(
        (out_dir / "image_analysis.json").read_text(encoding="utf-8")
    )
    assert report["summary"]["image_count"] == 2
    csv_path = write_csv_report(report, tmp_path / "explicit.csv")
    assert csv_path.is_file()
    _ = out_dir

    # JSON to stdout must be valid JSON with no summary mixed into stdout.
    code = run(
        [
            str(tmp_path / "images" / "a.png"),
            "--json",
            "-",
            "--no-histograms",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["summary"]["image_count"] == 1
    assert "Analyzed" not in captured.out

    # No output option at all: the full JSON report goes to stdout.
    code = run([str(tmp_path / "images" / "a.png"), "--no-histograms"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["summary"]["image_count"] == 1
    assert "Analyzed" not in captured.out

    # Partial failures still exit 0 with warnings on stderr.
    (tmp_path / "images" / "bad.png").write_bytes(b"broken")
    code = run(
        [
            str(tmp_path / "images"),
            "--json",
            str(tmp_path / "partial.json"),
            "--no-histograms",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "Warning:" in captured.err
    assert json.loads(
        (tmp_path / "partial.json").read_text(encoding="utf-8")
    )["summary"]["failed_count"] == 1

    # Invalid input and all-failed input exit 1.
    assert run([str(tmp_path / "missing")]) == 1
    only_bad = tmp_path / "only-bad"
    only_bad.mkdir()
    (only_bad / "bad.png").write_bytes(b"broken")
    assert run([str(only_bad), "--no-histograms", "--quiet"]) == 1

    # Explicit --json/--csv win over --output-dir for their format.
    code = run(
        [
            str(tmp_path / "images" / "a.png"),
            "--output-dir",
            str(tmp_path / "dir2"),
            "--json",
            str(tmp_path / "custom.json"),
            "--csv",
            str(tmp_path / "custom.csv"),
            "--no-histograms",
        ]
    )
    assert code == 0
    assert (tmp_path / "custom.json").is_file()
    assert (tmp_path / "custom.csv").is_file()
    assert not (tmp_path / "dir2" / "image_analysis.json").exists()
    assert not (tmp_path / "dir2" / "image_analysis.csv").exists()


def test_cli_module_entrypoint_subprocess(tmp_path):
    write_rgb(tmp_path / "images" / "a.png", solid(90))
    output = tmp_path / "report.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "anylabeling.services.image_analysis",
            str(tmp_path / "images"),
            "--json",
            str(output),
            "--no-histograms",
            "--quiet",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["analysis_version"] == ANALYSIS_VERSION
    assert payload["summary"]["image_count"] == 1
    assert payload["images"][0]["mean_brightness"] == pytest.approx(90.0)


def test_real_repository_images_are_analyzed():
    assert ICON_PNG.is_file() and LOGO_PNG.is_file()
    icon = analyze_image(ICON_PNG)
    assert (icon["width"], icon["height"]) == (512, 512)
    assert icon["source_mode"] == "RGBA"
    assert math.isfinite(icon["mean_brightness"])
    assert 0.0 <= icon["mean_brightness"] <= 255.0
    assert icon["contrast"] > 0.0
    assert icon["laplacian_variance"] > 0.0
    assert icon["tenengrad"] > 0.0
    assert sum(icon["histograms"]["gray"]) == 512 * 512
    assert sum(icon["histograms"]["r"]) == 512 * 512

    report = analyze_images(
        ICON_PNG.parent, extensions=[".png"], include_histograms=False
    )
    # Directory includes brand icons too; the repository icon is present and
    # every analyzed entry has finite metrics.
    names = {entry["name"] for entry in report["images"]}
    assert "icon.png" in names
    assert "logo.png" in names
    assert report["summary"]["image_count"] == len(report["images"])
    assert report["summary"]["failed_count"] == 0
    assert report["summary"]["metrics"]["tenengrad"]["max"] > 0.0
    assert report["summary"]["total_pixels"] > 0


def test_module_is_qt_free_and_independent():
    source = "".join(
        path.read_text(encoding="utf-8")
        for path in (
            REPO_ROOT
            / "anylabeling"
            / "services"
            / "image_analysis"
        ).glob("*.py")
    )
    assert "PyQt6" not in source
    assert "anylabeling.views" not in source
    assert "anylabeling.services.dataset" not in source
    assert "sqlite3" not in source

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; from anylabeling.services.image_analysis "
                "import analyze_images; "
                "assert 'PyQt6' not in sys.modules; "
                "assert 'anylabeling.views' not in sys.modules; "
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
