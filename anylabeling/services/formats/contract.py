"""Data contract of the in-process format adapters.

The format layer is split into two kinds of objects:

* **codecs** (:class:`FormatAdapter`) convert between an external format and
  the canonical XLABEL record.  They know format syntax and layout facts, but
  never DB/JSON storage, Qt, dialogs, threads or user defaults;
* **sources/sinks** (:class:`AnnotationSource`, :class:`AnnotationSink`) move
  canonical records in and out of the dataset database or JSON sidecars.

The split is deliberate: the database importer and the JSON upload path can
share one codec, while the open-dataset / sidecar decisions stay in the
controller.  It also keeps adapters stateless and testable without a window.

Canonical payloads use the XLABEL shape dictionary contract (``shapes``,
``flags``, ``tags``, ``description``, ``split``, ``relations``, ``extra``,
``author``/``editor``, ``modified_at``) because the existing converters,
``tlabel`` and the database ``build_annotation`` already speak it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol, Sequence, runtime_checkable


@dataclass(frozen=True)
class ImageRef:
    """Identity and storage facts of one image, independent of its format."""

    path: str
    width: int = 0
    height: int = 0
    relative_path: str = ""
    split: str = "none"
    image_id: int | None = None


@dataclass
class FormatRecord:
    """One image plus its canonical annotation payload.

    ``payload`` is ``None`` when the image has no annotation (for example a
    JSON folder without a sidecar).  JSON-only fields such as ``checked`` stay
    in the record so a JSON source/sink can preserve their semantics without
    teaching the codec about storage.
    """

    image: ImageRef
    payload: dict | None = None
    checked: bool | str | None = None
    source: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PoseSchema:
    """Keypoint schema of a pose dataset (class -> ordered keypoint names)."""

    classes: Mapping[str, tuple[str, ...]]
    has_visible: bool = True


@dataclass(frozen=True)
class FormatSpec:
    """Capabilities of one in-process format adapter.

    ``tasks`` uses canonical task ids (``detect``, ``segment``, ``obb``,
    ``pose``, ``ocr_rec``, ``ocr_kie``); ``task_aliases`` maps historical mode
    ids (``hbb``, ``seg``) to those canonical ids.  ``class_sources`` is
    ``direction -> accepted sources`` and is used by controllers/dialogs; the
    precedence between sources is an interaction policy and stays out of the
    adapter.  No translated text belongs here: ``display_key`` is an i18n key.
    """

    format_id: str
    display_key: str
    tasks: tuple[str, ...]
    directions: frozenset[str]
    granularity: str = "image"
    class_sources: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    task_aliases: Mapping[str, str] = field(default_factory=dict)
    target_kind: str = "dir"
    extensions: tuple[str, ...] = ()
    options: tuple[str, ...] = ()
    supports_layout: bool = False
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class CodecConfig:
    """Per-call configuration passed to an adapter.

    The adapter never mutates this object or keeps it between calls.  Static
    options (e.g. split layout, save images) live in ``options``; ``progress``
    returns a truthy value to request cancellation, and ``cancel_check`` is an
    additional cooperative flag.  Both are plain callables so adapters remain
    usable from a worker thread without importing Qt.
    """

    task: str
    classes: tuple[str, ...] = ()
    classes_source: str = ""
    pose: PoseSchema | None = None
    mapping: Mapping[str, Any] | None = None
    options: Mapping[str, Any] = field(default_factory=dict)
    progress: Callable[[int, int], bool | None] | None = None
    cancel_check: Callable[[], bool] | None = None


@dataclass(frozen=True)
class ImportInput:
    """Format-specific input handles.

    The fields are the union of what the current formats need; a controller
    fills only what its dialog collected and the adapter validates the rest.
    ``dataset`` is a ``data.yaml`` / dataset root for layout imports; the
    per-image fields serve the upload/update paths.
    """

    images: tuple[ImageRef, ...] = ()
    label_dir: str = ""
    label_file: str = ""
    image_dir: str = ""
    dataset: str = ""


@dataclass(frozen=True)
class ExportTarget:
    """Where an export writes (a directory or a file, per ``target_kind``)."""

    path: str


@dataclass
class FormatIssue:
    """A recoverable per-file/per-record problem.

    ``code`` is machine-readable; ``message`` keeps the historical wording so
    batch reports and existing operator messages remain informative.
    """

    source: str
    message: str
    code: str = ""
    line: int | None = None


@dataclass
class ImportResult:
    """Result of reading one source (one label file, a folder or a dataset)."""

    records: list[FormatRecord] = field(default_factory=list)
    classes: tuple[str, ...] = ()
    pose: PoseSchema | None = None
    issues: list[FormatIssue] = field(default_factory=list)
    missing: int = 0
    total: int = 0


@dataclass
class ExportResult:
    """Result of writing records to a format target.

    ``written`` lists the annotation files that were created; ``objects`` is
    the number of encoded objects; ``skipped`` counts objects the format could
    not represent (unknown class, unsupported shape, out-of-bounds OBB, ...).
    """

    written: list[str] = field(default_factory=list)
    objects: int = 0
    skipped: int = 0
    issues: list[FormatIssue] = field(default_factory=list)


@dataclass(frozen=True)
class StoreOutcome:
    """Outcome of one sink write (``written`` / ``skipped`` / ``failed``)."""

    outcome: str
    objects: int = 0
    reason: str = ""


@runtime_checkable
class FormatAdapter(Protocol):
    """One format's in-process codec.

    Implementations are stateless: all data comes from arguments, so a single
    registry entry can serve concurrent calls.  ``read``/``write`` are
    synchronous; long-running batch work belongs to a controller/worker using
    the progress/cancel callbacks on :class:`CodecConfig`.
    """

    spec: FormatSpec

    def read(self, source: ImportInput, config: CodecConfig) -> ImportResult:
        ...

    def write(
        self,
        records: Sequence[FormatRecord],
        target: ExportTarget,
        config: CodecConfig,
    ) -> ExportResult:
        ...


class AnnotationSource(Protocol):
    """DB or JSON sidecar adapter that loads canonical records for export."""

    def classes(self) -> tuple[str, ...]:
        ...

    def load(self, image: ImageRef) -> FormatRecord | None:
        ...


class AnnotationSink(Protocol):
    """DB or JSON sidecar adapter that stores canonical records on import."""

    def store(
        self,
        record: FormatRecord,
        *,
        preserve_existing: bool = False,
    ) -> StoreOutcome:
        ...


__all__ = [
    "AnnotationSink",
    "AnnotationSource",
    "CodecConfig",
    "ExportResult",
    "ExportTarget",
    "FormatAdapter",
    "FormatIssue",
    "FormatRecord",
    "FormatSpec",
    "ImageRef",
    "ImportInput",
    "ImportResult",
    "PoseSchema",
    "StoreOutcome",
]
