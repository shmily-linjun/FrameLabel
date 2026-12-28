"""CLI for the independent image-analysis module (T28/fork.131).

Examples::

    python -m anylabeling.services.image_analysis D:/images \\
        --output-dir D:/analysis
    python -m anylabeling.services.image_analysis manifest.json \\
        --json report.json --csv report.csv --no-histograms
    python -m anylabeling.services.image_analysis icon.png --json -

Exit codes: 0 when at least one image was analyzed (partial per-image errors
are printed as warnings), 1 for invalid input / no analyzable image / write
failure.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import (
    ImageAnalysisError,
    analyze_images,
    write_csv_report,
    write_json_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m anylabeling.services.image_analysis",
        description=(
            "Analyze image brightness/exposure and sharpness without "
            "annotation/training dependencies."
        ),
    )
    parser.add_argument(
        "input",
        help="image directory, image manifest (.json/.txt) or single image",
    )
    parser.add_argument(
        "--json",
        dest="json_path",
        help="write the versioned JSON report to this path ('-' = stdout)",
    )
    parser.add_argument(
        "--csv",
        dest="csv_path",
        help="write per-image metrics CSV to this path",
    )
    parser.add_argument(
        "--output-dir",
        help=(
            "write image_analysis.json and image_analysis.csv into this "
            "directory (explicit --json/--csv win per format)"
        ),
    )
    parser.add_argument(
        "--no-histograms",
        action="store_true",
        help="omit the 256-bin histograms from the JSON report",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="directory input: only analyze top-level images",
    )
    parser.add_argument(
        "--extensions",
        help=(
            "comma-separated extensions for directory input "
            "(default: .jpg,.jpeg,.png,.bmp,.tif,.tiff,.webp)"
        ),
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="do not print the summary/warnings when writing report files",
    )
    return parser


def _output_paths(args) -> tuple[Path | None, Path | None]:
    json_path = Path(args.json_path) if args.json_path else None
    csv_path = Path(args.csv_path) if args.csv_path else None
    if args.output_dir:
        directory = Path(args.output_dir)
        if json_path is None:
            json_path = directory / "image_analysis.json"
        if csv_path is None:
            csv_path = directory / "image_analysis.csv"
    return json_path, csv_path


def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    extensions = (
        [item for item in args.extensions.split(",") if item.strip()]
        if args.extensions
        else None
    )
    try:
        report = analyze_images(
            args.input,
            recursive=not args.no_recursive,
            extensions=extensions,
            include_histograms=not args.no_histograms,
        )
    except ImageAnalysisError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    json_path, csv_path = _output_paths(args)
    wrote_files = False
    stdout_json = args.json_path == "-" or (
        json_path is None and csv_path is None
    )
    try:
        if stdout_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            json_path = None
        elif json_path is not None:
            write_json_report(report, json_path)
            wrote_files = True
        if csv_path is not None:
            write_csv_report(report, csv_path)
            wrote_files = True
    except OSError as error:
        print(f"Error: could not write report: {error}", file=sys.stderr)
        return 1

    summary = report["summary"]
    if not args.quiet:
        for entry in report["images"]:
            if entry.get("error"):
                print(
                    f"Warning: {entry['path']}: {entry['error']}",
                    file=sys.stderr,
                )
        if wrote_files and not stdout_json:
            if wrote_files:
                parts = []
                if json_path is not None:
                    parts.append(f"JSON: {json_path}")
                if csv_path is not None:
                    parts.append(f"CSV: {csv_path}")
                suffixes = " (" + "; ".join(parts) + ")"
            else:
                suffixes = ""
            print(
                f"Analyzed {summary['image_count']} image(s); "
                f"failed {summary['failed_count']}; "
                f"total pixels {summary['total_pixels']}{suffixes}"
            )
    if summary["image_count"] == 0:
        print("Error: no image could be analyzed.", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    return run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
