"""Import external annotation formats into a dataset database (T10).

The Upload menu converts VOC / COCO / DOTA / MOT / MMGD / Mask / ODVG / PPOCR /
VLM-R1 annotations into the XLABEL payload shape.  In database mode the
dataset tables are the single source of truth, so every payload is written
through :func:`~anylabeling.services.dataset.annotation_import.store_annotation`
and no JSON sidecar is created.  All converters run with ``write=False`` and
the source annotation files are only read.

Scope is always the **active images of the current dataset**
(``repository.image_summaries()``), never the current file list or the current
image of the canvas.  Source entries that do not map to an active image are
reported in ``unmatched``; active images without a source annotation are
reported in ``no_annotation``.  A bad source file or an unreadable target image
never aborts the batch: it lands in ``failed`` and the remaining images are
still imported.

This module is Qt-free: the views layer calls the public ``import_*``
functions and renders :class:`FormatImportResult`; nothing here opens a dialog
or touches the canvas.

Matching rules
--------------
Targets are indexed by relative path, absolute path, basename and path suffix
(case-insensitive, ``/`` and ``\\`` unified).  Source image names/paths match
by exact relative path, then by path suffix, then by unique basename; an
ambiguous basename is reported as unmatched instead of guessing.  VOC, DOTA,
Mask and MMGD additionally scan ``label_dir`` for the historical label names
(``<stem>.xml``, ``<stem>.txt``, ``<stem>.png``/``.jpg``, ``<stem>.json``,
case-insensitive).

Known boundaries (kept from the historical converters, not widened here):
``Mask`` contours are imported as polygons and enclosed regions of another
colour become ``holes`` inner rings (T27, together with COCO RLE masks whose
holes are kept as inner rings and multi-component masks become grouped
shapes); MMGD objects below the selected thresholds or outside the selected
labels stay filtered; COCO RLE needs ``pycocotools`` and still rejects only
masks that cannot be represented losslessly (one-pixel lines/points, contour
approximation loss); PPOCR ``rec`` and ``kie`` both use the ``Label.txt``
``image<TAB>json`` line format.  Source labels are never rewritten and no
``<image>.json`` is created.  VOC / DOTA / Mask / MMGD look labels up by
``<stem>`` only, so two active targets with the same basename share the same
label file; source-driven formats report a second source entry that maps to an
already-claimed target as ``unmatched`` instead of overwriting the first.
"""

from __future__ import annotations

import json
import os
import os.path as osp
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from anylabeling.services.formats.label_converter import LabelConverter

from .annotation_import import (
    OUTCOME_SKIPPED,
    OUTCOME_WRITTEN,
    store_annotation,
)


@dataclass
class FormatImportResult:
    """Summary of one annotation format import into the dataset database."""

    #: ``(target image absolute path, object count)`` in target order.  With
    #: ``preserve_existing=True`` the count is the merged total on the image,
    #: exactly like the YOLO upload.
    written: list[tuple[str, int]] = field(default_factory=list)
    #: Source keys/label files that do not map to an active dataset image.
    unmatched: list[str] = field(default_factory=list)
    #: Active dataset images without a source annotation.
    no_annotation: list[str] = field(default_factory=list)
    #: ``(source/target key, reason)`` for entries that could not be imported.
    failed: list[tuple[str, str]] = field(default_factory=list)

    @property
    def written_count(self) -> int:
        return len(self.written)

    @property
    def object_count(self) -> int:
        return sum(count for _path, count in self.written)

    @property
    def unmatched_count(self) -> int:
        return len(self.unmatched)

    @property
    def failed_count(self) -> int:
        return len(self.failed)

    @property
    def no_annotation_count(self) -> int:
        return len(self.no_annotation)


@dataclass(frozen=True)
class _TargetImage:
    """One active dataset image in the import scope."""

    path: str
    rel_path: str
    file_name: str
    stem: str


def _normalize_key(value: Any) -> str:
    """Normalize a path/key for case-insensitive, slash-agnostic matching."""

    text = str(value or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lower()


def _normalize_reason(exc: BaseException) -> str:
    message = str(exc).strip()
    if not message:
        return type(exc).__name__
    return f"{type(exc).__name__}: {message}"


def _target_index(repository, dataset_root) -> "_ImageIndex":
    """Build the matching index from the dataset's active images."""

    root = osp.abspath(str(dataset_root))
    targets = []
    for row in repository.image_summaries():
        rel_path = str(row.get("rel_path") or "").replace("\\", "/")
        if not rel_path:
            continue
        file_name = str(row.get("file_name") or osp.basename(rel_path))
        targets.append(
            _TargetImage(
                path=osp.abspath(osp.join(root, rel_path)),
                rel_path=rel_path,
                file_name=file_name,
                stem=osp.splitext(file_name)[0],
            )
        )
    return _ImageIndex(targets, root)


class _ImageIndex:
    """Map source image names/paths to active dataset images."""

    def __init__(self, targets: Sequence[_TargetImage], root: str):
        self.targets = list(targets)
        self.root = root
        self._by_rel = {
            _normalize_key(target.rel_path): target for target in self.targets
        }
        self._by_abs = {
            _normalize_key(target.path): target for target in self.targets
        }
        self._by_basename: dict[str, list[_TargetImage]] = {}
        self._by_suffix: dict[str, list[_TargetImage]] = {}
        for target in self.targets:
            self._by_basename.setdefault(
                _normalize_key(target.file_name), []
            ).append(target)
            rel_key = _normalize_key(target.rel_path)
            parts = rel_key.split("/")
            for position in range(len(parts)):
                suffix = "/".join(parts[position:])
                self._by_suffix.setdefault(suffix, []).append(target)

    def match(self, source_key: Any) -> _TargetImage | None:
        """Return the target for ``source_key`` or ``None`` when ambiguous."""

        raw = str(source_key or "").strip()
        if not raw:
            return None
        key = _normalize_key(raw)
        if key in self._by_rel:
            return self._by_rel[key]
        if osp.isabs(raw):
            absolute = _normalize_key(osp.abspath(raw))
            if absolute in self._by_abs:
                return self._by_abs[absolute]
            try:
                relative = osp.relpath(osp.abspath(raw), self.root)
            except ValueError:
                relative = None
            if (
                relative
                and relative != os.pardir
                and not relative.startswith(os.pardir + os.sep)
            ):
                key = _normalize_key(relative)
                if key in self._by_rel:
                    return self._by_rel[key]
            else:
                # Outside the dataset root: only the basename can match.
                key = absolute
        if "/" in key:
            suffix = self._by_suffix.get(key, [])
            if len(suffix) == 1:
                return suffix[0]
            if len(suffix) > 1:
                return None
        base = key.rsplit("/", 1)[-1]
        candidates = self._by_basename.get(base, [])
        if len(candidates) == 1:
            return candidates[0]
        return None


def _store_payload(
    repository,
    dataset_root,
    result: FormatImportResult,
    target: _TargetImage,
    payload: Mapping[str, Any] | None,
    preserve_existing: bool,
) -> None:
    """Store one converted payload and record its outcome."""

    if payload is None:
        result.no_annotation.append(target.path)
        return
    try:
        outcome, count, reason = store_annotation(
            repository,
            dataset_root,
            target.path,
            payload,
            preserve_existing=preserve_existing,
        )
    except Exception as exc:  # noqa: BLE001 - reported per image
        result.failed.append((target.path, _normalize_reason(exc)))
        return
    if outcome == OUTCOME_WRITTEN:
        result.written.append((target.path, count))
    elif outcome == OUTCOME_SKIPPED:
        # The image was removed between the active listing and the write.
        result.no_annotation.append(target.path)
    else:
        result.failed.append(
            (target.path, reason or "failed to store annotation")
        )


def _list_label_files(
    label_dir: str, extensions: Sequence[str]
) -> tuple[dict[str, str], list[str]]:
    """List top-level label files in deterministic order.

    ``extensions`` is in preference order (``.png`` before ``.jpg``) and the
    match is case-insensitive.  Returns ``(by_stem, matching_names)`` where
    ``by_stem`` maps a lower-case stem to the preferred label path and
    ``matching_names`` keeps every matching file name in source order for the
    unmatched report.
    """

    priority = {ext.lower(): index for index, ext in enumerate(extensions)}
    names = sorted(
        os.listdir(label_dir), key=lambda name: (name.lower(), name)
    )
    by_stem: dict[str, str] = {}
    matching: list[str] = []
    for name in names:
        stem, ext = osp.splitext(name)
        ext = ext.lower()
        if ext not in priority:
            continue
        path = osp.join(label_dir, name)
        if not osp.isfile(path):
            continue
        matching.append(name)
        key = stem.lower()
        current = by_stem.get(key)
        if current is None or priority[ext] < priority[
            osp.splitext(current)[1].lower()
        ]:
            by_stem[key] = path
    return by_stem, matching


def _import_from_label_dir(
    repository,
    dataset_root,
    label_dir,
    result: FormatImportResult,
    extensions: Sequence[str],
    convert: Callable[[_TargetImage, str], Mapping[str, Any] | None],
    preserve_existing: bool,
) -> FormatImportResult:
    """Shared flow for VOC / DOTA / Mask / MMGD (one label file per image)."""

    if not osp.isdir(str(label_dir)):
        result.failed.append((str(label_dir), "label folder does not exist"))
        return result
    index = _target_index(repository, dataset_root)
    by_stem, matching = _list_label_files(str(label_dir), extensions)
    target_stems = {target.stem.lower() for target in index.targets}
    for name in matching:
        if osp.splitext(name)[0].lower() not in target_stems:
            result.unmatched.append(name)
    for target in index.targets:
        label_path = by_stem.get(target.stem.lower())
        if label_path is None:
            result.no_annotation.append(target.path)
            continue
        try:
            payload = convert(target, label_path)
        except Exception as exc:  # noqa: BLE001 - reported per image
            result.failed.append(
                (
                    target.path,
                    f"{osp.basename(label_path)}: {_normalize_reason(exc)}",
                )
            )
            continue
        _store_payload(
            repository,
            dataset_root,
            result,
            target,
            payload,
            preserve_existing,
        )
    return result


def _unique_basename_targets(
    targets: Sequence[_TargetImage],
) -> dict[str, _TargetImage]:
    """Map a lower-case basename to its target only when it is unambiguous."""

    buckets: dict[str, list[_TargetImage]] = {}
    for target in targets:
        buckets.setdefault(_normalize_key(target.file_name), []).append(target)
    return {
        key: items[0] for key, items in buckets.items() if len(items) == 1
    }


# ---------------------------------------------------------------------------
# VOC / DOTA / Mask / MMGD
# ---------------------------------------------------------------------------


def import_voc(
    repository,
    dataset_root,
    label_dir,
    mode,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import Pascal VOC XML annotations (``rectangle``/``polygon``)."""

    if mode not in ("rectangle", "polygon"):
        raise ValueError(f"unsupported VOC upload mode: {mode!r}")
    converter = LabelConverter()
    result = FormatImportResult()

    def _convert(target: _TargetImage, label_path: str):
        return converter.voc_to_custom(
            label_path,
            None,
            target.file_name,
            mode,
            write=False,
        )

    return _import_from_label_dir(
        repository,
        dataset_root,
        label_dir,
        result,
        (".xml",),
        _convert,
        preserve_existing,
    )


def import_dota(
    repository,
    dataset_root,
    label_dir,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import DOTA oriented-box ``.txt`` annotations (rotation shapes)."""

    converter = LabelConverter()
    result = FormatImportResult()

    def _convert(target: _TargetImage, label_path: str):
        return converter.dota_to_custom(
            label_path, None, target.path, write=False
        )

    return _import_from_label_dir(
        repository,
        dataset_root,
        label_dir,
        result,
        (".txt",),
        _convert,
        preserve_existing,
    )


def import_mask(
    repository,
    dataset_root,
    color_map_file,
    label_dir,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import colour-mask annotations as polygons, keeping enclosed holes."""

    result = FormatImportResult()
    try:
        with open(color_map_file, "r", encoding="utf-8") as handle:
            mapping_table = json.load(handle)
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(color_map_file),
                f"cannot read color map: {_normalize_reason(exc)}",
            )
        )
        return result
    colors = (
        mapping_table.get("colors")
        if isinstance(mapping_table, dict)
        else None
    )
    if (
        not isinstance(mapping_table, dict)
        or mapping_table.get("type") not in ("rgb", "grayscale")
        or not isinstance(colors, dict)
        or not colors
    ):
        result.failed.append(
            (
                str(color_map_file),
                "color map must contain 'type' (rgb|grayscale) and a "
                "non-empty 'colors' mapping",
            )
        )
        return result

    converter = LabelConverter()

    def _convert(target: _TargetImage, label_path: str):
        return converter.mask_to_custom(
            label_path, None, target.path, mapping_table, write=False
        )

    return _import_from_label_dir(
        repository,
        dataset_root,
        label_dir,
        result,
        (".png", ".jpg"),
        _convert,
        preserve_existing,
    )


def _normalize_mmgd_selection(labels, thresholds):
    """Normalize the selected categories and thresholds.

    ``labels`` may be a list of names, a mapping or a list of
    ``(name, threshold)`` pairs.  ``thresholds`` may be a mapping
    (``{name: threshold}``, the historical upload shape), a sequence parallel to
    ``labels``, or ``None`` when ``labels`` already carries the pairs.
    Returns ``(selected_names, threshold_map)``.
    """

    label_items = (
        list(labels.items())
        if isinstance(labels, Mapping)
        else list(labels or ())
    )
    pairs: list[tuple[str, float]] = []
    plain: list[str] = []
    for item in label_items:
        if (
            isinstance(item, (tuple, list))
            and len(item) == 2
            and isinstance(item[0], str)
            and isinstance(item[1], (int, float))
            and not isinstance(item[1], bool)
        ):
            pairs.append((item[0], float(item[1])))
        else:
            plain.append(str(item))

    threshold_map: dict[str, float] = {}
    if isinstance(thresholds, Mapping):
        for name, value in thresholds.items():
            threshold_map[str(name)] = float(value)
    elif thresholds is not None:
        values = list(thresholds)
        if pairs and not plain:
            if len(values) != len(pairs):
                raise ValueError("thresholds must match labels")
            for (name, _pair_value), value in zip(pairs, values):
                threshold_map[name] = float(value)
        elif plain and not pairs:
            if len(values) != len(plain):
                raise ValueError("thresholds must match labels")
            for name, value in zip(plain, values):
                threshold_map[name] = float(value)
        else:
            raise ValueError("thresholds must match labels")
    if pairs and not plain:
        for name, value in pairs:
            threshold_map.setdefault(name, value)

    selected: list[str] = []
    for name in plain + [pair[0] for pair in pairs]:
        if name and name not in selected:
            selected.append(name)
    for name in selected:
        if name not in threshold_map:
            raise ValueError(f"missing threshold for label: {name!r}")
    return selected, threshold_map


def import_mmgd(
    repository,
    dataset_root,
    classes_file,
    label_dir,
    labels,
    thresholds,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import MM-Grounding-DINO JSON annotations with score thresholds."""

    result = FormatImportResult()
    try:
        converter = LabelConverter(classes_file=str(classes_file))
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(classes_file),
                f"cannot read classes file: {_normalize_reason(exc)}",
            )
        )
        return result
    if not any(name.strip() for name in converter.classes):
        result.failed.append((str(classes_file), "classes file is empty"))
        return result
    selected, threshold_map = _normalize_mmgd_selection(labels, thresholds)
    if not selected:
        raise ValueError("at least one MMGD label must be selected")

    def _convert(target: _TargetImage, label_path: str):
        return converter.mmgd_to_custom(
            label_path,
            None,
            target.path,
            selected,
            threshold_map,
            write=False,
        )

    return _import_from_label_dir(
        repository,
        dataset_root,
        label_dir,
        result,
        (".json",),
        _convert,
        preserve_existing,
    )


# ---------------------------------------------------------------------------
# MOT
# ---------------------------------------------------------------------------


def _read_mot_frames(gt_file) -> list[int]:
    """Return the ground-truth frame ids in first-appearance order."""

    frames: list[int] = []
    seen: set[int] = set()
    with open(gt_file, "r", encoding="utf-8") as handle:
        for line_number, raw in enumerate(handle, 1):
            line = raw.strip()
            if not line:
                continue
            try:
                frame_id = int(line.split(",")[0])
            except (IndexError, ValueError) as exc:
                raise ValueError(
                    f"invalid MOT row at line {line_number}: {line!r}"
                ) from exc
            if frame_id not in seen:
                seen.add(frame_id)
                frames.append(frame_id)
    return frames


def import_mot(
    repository,
    dataset_root,
    classes_file,
    gt_file,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import MOT ground truth; targets are matched by frame id in the name."""

    result = FormatImportResult()
    try:
        converter = LabelConverter(classes_file=str(classes_file))
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(classes_file),
                f"cannot read classes file: {_normalize_reason(exc)}",
            )
        )
        return result
    if not any(name.strip() for name in converter.classes):
        result.failed.append((str(classes_file), "classes file is empty"))
        return result
    try:
        gt_frames = _read_mot_frames(gt_file)
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(gt_file),
                f"cannot read MOT ground truth: {_normalize_reason(exc)}",
            )
        )
        return result

    index = _target_index(repository, dataset_root)
    targets = index.targets
    target_frames = {
        target.path: LabelConverter._mot_frame_id(target.file_name)
        for target in targets
    }
    matched_frames = set(target_frames.values())
    for frame_id in gt_frames:
        if frame_id not in matched_frames:
            result.unmatched.append(f"frame {frame_id}")

    try:
        payloads = converter.mot_to_custom(
            str(gt_file),
            None,
            None,
            image_files=[target.path for target in targets],
            write=False,
        )
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(gt_file),
                f"MOT conversion failed: {_normalize_reason(exc)}",
            )
        )
        return result

    payload_by_path: dict[str, Mapping[str, Any]] = {}
    for payload in payloads or ():
        key = _normalize_key((payload or {}).get("imagePath"))
        if key:
            payload_by_path[key] = payload

    gt_frame_set = set(gt_frames)
    for target in targets:
        payload = payload_by_path.get(_normalize_key(target.path))
        if payload is not None:
            _store_payload(
                repository,
                dataset_root,
                result,
                target,
                payload,
                preserve_existing,
            )
        elif target_frames[target.path] in gt_frame_set:
            result.failed.append(
                (
                    target.path,
                    "ground-truth frame could not be converted "
                    "(unreadable image or invalid annotation)",
                )
            )
        else:
            result.no_annotation.append(target.path)
    return result


# ---------------------------------------------------------------------------
# ODVG
# ---------------------------------------------------------------------------


def import_odvg(
    repository,
    dataset_root,
    input_file,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import ODVG records (``.jsonl``, a JSON object or a JSON array)."""

    result = FormatImportResult()
    converter = LabelConverter()
    try:
        payloads = converter.odvg_to_custom(
            str(input_file), None, write=False
        )
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(input_file),
                f"cannot read ODVG file: {_normalize_reason(exc)}",
            )
        )
        return result

    index = _target_index(repository, dataset_root)
    payload_by_target: dict[str, Mapping[str, Any]] = {}
    for position, payload in enumerate(payloads or ()):
        source_key = str((payload or {}).get("imagePath") or "")
        target = index.match(source_key)
        if target is None or target.path in payload_by_target:
            result.unmatched.append(source_key or f"record {position + 1}")
            continue
        payload_by_target[target.path] = payload

    for target in index.targets:
        payload = payload_by_target.get(target.path)
        if payload is None:
            result.no_annotation.append(target.path)
        else:
            _store_payload(
                repository,
                dataset_root,
                result,
                target,
                payload,
                preserve_existing,
            )
    return result


# ---------------------------------------------------------------------------
# PPOCR
# ---------------------------------------------------------------------------


def _ppocr_source_entries(input_file) -> tuple[list[tuple[int, str, str]], list]:
    """Parse a PPOCR Label.txt enough to map and report malformed lines.

    Returns ``(entries, failures)`` where ``entries`` holds
    ``(line_number, image_name, json_text)`` for well-formed lines and
    ``failures`` holds ``(key, reason)`` for non-empty lines without the
    ``image<TAB>json`` separator.
    """

    entries: list[tuple[int, str, str]] = []
    failures: list[tuple[str, str]] = []
    name = osp.basename(str(input_file))
    with open(input_file, "r", encoding="utf-8") as handle:
        for line_number, raw in enumerate(handle, 1):
            line = raw.strip()
            if not line:
                continue
            parts = line.split("\t", 1)
            if len(parts) != 2:
                failures.append(
                    (
                        f"{name}:{line_number}",
                        "expected '<image>\\t<json>'",
                    )
                )
                continue
            entries.append((line_number, parts[0], parts[1]))
    return entries, failures


def import_ppocr(
    repository,
    dataset_root,
    input_file,
    mode,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import PPOCR ``Label.txt`` annotations (``rec`` or ``kie``)."""

    if mode not in ("rec", "kie"):
        raise ValueError(f"unsupported PPOCR upload mode: {mode!r}")
    result = FormatImportResult()
    try:
        entries, malformed = _ppocr_source_entries(str(input_file))
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(input_file),
                f"cannot read PPOCR Label.txt: {_normalize_reason(exc)}",
            )
        )
        return result
    result.failed.extend(malformed)

    index = _target_index(repository, dataset_root)
    unique_by_name = _unique_basename_targets(index.targets)
    expected_paths: set[str] = set()
    for _line, image_name, _json_text in entries:
        basename = osp.basename(image_name)
        target = unique_by_name.get(_normalize_key(basename))
        if target is None:
            result.unmatched.append(basename or image_name)
        else:
            expected_paths.add(target.path)

    converter = LabelConverter()
    try:
        payloads = converter.ppocr_to_custom(
            str(input_file),
            None,
            None,
            mode,
            image_files=[target.path for target in index.targets],
            write=False,
        )
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(input_file),
                f"PPOCR conversion failed: {_normalize_reason(exc)}",
            )
        )
        return result

    payload_by_path: dict[str, Mapping[str, Any]] = {}
    for payload in payloads or ():
        key = _normalize_key((payload or {}).get("imagePath"))
        if key:
            payload_by_path[key] = payload

    for target in index.targets:
        payload = payload_by_path.get(_normalize_key(target.path))
        if payload is not None:
            _store_payload(
                repository,
                dataset_root,
                result,
                target,
                payload,
                preserve_existing,
            )
        elif target.path in expected_paths:
            result.failed.append(
                (
                    target.path,
                    "annotation entry could not be converted "
                    "(unreadable image or invalid annotation JSON)",
                )
            )
        else:
            result.no_annotation.append(target.path)
    return result


# ---------------------------------------------------------------------------
# VLM-R1 OVD
# ---------------------------------------------------------------------------


def _read_vlm_rows(
    input_file,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Parse a VLM-R1 OVD JSONL into ``(source_image, answer)`` rows.

    Malformed non-empty lines are returned as ``(key, reason)`` failures so a
    single bad row cannot abort the import.
    """

    rows: list[tuple[str, str]] = []
    failures: list[tuple[str, str]] = []
    name = osp.basename(str(input_file))
    with open(input_file, "r", encoding="utf-8") as handle:
        for line_number, raw in enumerate(handle, 1):
            line = raw.strip()
            if not line:
                continue
            key = f"{name}:{line_number}"
            try:
                data = json.loads(line)
            except ValueError as exc:
                failures.append((key, f"invalid JSON: {exc}"))
                continue
            if not isinstance(data, dict):
                failures.append((key, "row must be a JSON object"))
                continue
            image = data.get("image")
            conversations = data.get("conversations")
            try:
                answer = conversations[1]["value"]
            except (TypeError, IndexError, KeyError):
                failures.append(
                    (key, "missing conversations[1].value")
                )
                continue
            if not isinstance(image, str) or not image.strip():
                failures.append((key, "missing image"))
                continue
            if not isinstance(answer, str):
                failures.append(
                    (key, "conversations[1].value must be a string")
                )
                continue
            rows.append((image, answer))
    return rows, failures


def import_vlm_r1(
    repository,
    dataset_root,
    input_file,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import VLM-R1 OVD JSONL answers (one line per image)."""

    result = FormatImportResult()
    try:
        rows, malformed = _read_vlm_rows(str(input_file))
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(input_file),
                f"cannot read VLM-R1 file: {_normalize_reason(exc)}",
            )
        )
        return result
    result.failed.extend(malformed)

    index = _target_index(repository, dataset_root)
    answer_by_target: dict[str, str] = {}
    for source_image, answer in rows:
        target = index.match(source_image)
        if target is None or target.path in answer_by_target:
            result.unmatched.append(source_image)
            continue
        answer_by_target[target.path] = answer

    converter = LabelConverter()
    for target in index.targets:
        answer = answer_by_target.get(target.path)
        if answer is None:
            result.no_annotation.append(target.path)
            continue
        try:
            payload = converter.vlm_r1_ovd_to_custom(
                answer, None, target.path, write=False
            )
        except Exception as exc:  # noqa: BLE001 - reported per image
            result.failed.append(
                (
                    target.path,
                    f"{osp.basename(target.path)}: "
                    f"{_normalize_reason(exc)}",
                )
            )
            continue
        _store_payload(
            repository,
            dataset_root,
            result,
            target,
            payload,
            preserve_existing,
        )
    return result


# ---------------------------------------------------------------------------
# COCO
# ---------------------------------------------------------------------------


def import_coco(
    repository,
    dataset_root,
    input_file,
    mode,
    *,
    preserve_existing=False,
) -> FormatImportResult:
    """Import COCO annotations (``rectangle``/``polygon``/``pose``).

    A file-level parse or conversion error (for example invalid JSON, an
    unknown category or a lossy RLE mask) is reported as one ``failed`` entry
    for the whole file; nothing from that file is written.
    """

    if mode not in ("rectangle", "polygon", "pose"):
        raise ValueError(f"unsupported COCO upload mode: {mode!r}")
    result = FormatImportResult()
    try:
        with open(input_file, "r", encoding="utf-8") as handle:
            source = json.load(handle)
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(input_file),
                f"cannot read COCO file: {_normalize_reason(exc)}",
            )
        )
        return result
    if not isinstance(source, dict):
        result.failed.append(
            (str(input_file), "COCO JSON root must be an object")
        )
        return result
    image_names: list[str] = []
    images = source.get("images")
    if isinstance(images, list):
        for image in images:
            image_names.append(
                str(image.get("file_name") or "")
                if isinstance(image, dict)
                else ""
            )

    converter = LabelConverter()
    try:
        payloads = converter.coco_to_custom(
            str(input_file), None, mode, write=False
        )
    except Exception as exc:  # noqa: BLE001 - reported to the operator
        result.failed.append(
            (
                str(input_file),
                f"COCO conversion failed: {_normalize_reason(exc)}",
            )
        )
        return result

    index = _target_index(repository, dataset_root)
    payload_by_target: dict[str, Mapping[str, Any]] = {}
    for position, payload in enumerate(payloads or ()):
        source_key = ""
        if position < len(image_names):
            source_key = image_names[position]
        if not source_key:
            source_key = str((payload or {}).get("imagePath") or "")
        target = index.match(source_key)
        if target is None or target.path in payload_by_target:
            result.unmatched.append(
                source_key or f"image {position + 1}"
            )
            continue
        payload_by_target[target.path] = payload

    for target in index.targets:
        payload = payload_by_target.get(target.path)
        if payload is None:
            result.no_annotation.append(target.path)
        else:
            _store_payload(
                repository,
                dataset_root,
                result,
                target,
                payload,
                preserve_existing,
            )
    return result


__all__ = [
    "FormatImportResult",
    "import_coco",
    "import_dota",
    "import_mask",
    "import_mmgd",
    "import_mot",
    "import_odvg",
    "import_ppocr",
    "import_vlm_r1",
    "import_voc",
]
