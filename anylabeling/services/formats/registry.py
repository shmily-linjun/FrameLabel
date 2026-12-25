"""Static, lazy registry of in-process format adapters.

This is deliberately **not** a plugin system: the built-in formats are shipped
with the application, there is no entry-point/directory discovery, no
hot-plugging and no mutable global registry.  The table below is the single
place that maps a stable format id to its adapter class; adding a built-in
format is a code change plus a test, not a runtime extension.

Importing this module is cheap: adapter modules (and their optional
dependencies) are imported on first use.
"""

from __future__ import annotations

from importlib import import_module
from threading import RLock

from .contract import FormatSpec
from .errors import FormatUnsupportedError

#: ``format_id -> (module suffix under services.formats, class name)``.
#: Keep ids stable: they are used by provenance (``source_label_format``) and
#: by future CLI/UI format selectors.
_BUILTIN_ADAPTERS: dict[str, tuple[str, str]] = {
    "yolo": ("adapters.yolo", "YoloAdapter"),
}

_CLASS_CACHE: dict[str, object] = {}
_LOCK = RLock()


def get_adapter_class(format_id: str):
    """Return the adapter class for ``format_id`` (importing it lazily)."""

    key = str(format_id or "")
    with _LOCK:
        cached = _CLASS_CACHE.get(key)
    if cached is not None:
        return cached
    entry = _BUILTIN_ADAPTERS.get(key)
    if entry is None:
        raise FormatUnsupportedError(
            f"Unknown format: {format_id!r}", code="unknown_format"
        )
    module_suffix, class_name = entry
    module = import_module(f"{__package__}.{module_suffix}")
    adapter_class = getattr(module, class_name)
    with _LOCK:
        _CLASS_CACHE[key] = adapter_class
    return adapter_class


def get_adapter(format_id: str):
    """Return a fresh stateless adapter instance for ``format_id``."""

    return get_adapter_class(format_id)()


def get_spec(format_id: str) -> FormatSpec:
    """Return the capability declaration of ``format_id``."""

    return get_adapter_class(format_id).spec


def format_ids() -> tuple[str, ...]:
    """Return the registered built-in format ids."""

    return tuple(sorted(_BUILTIN_ADAPTERS))


def format_specs() -> tuple[FormatSpec, ...]:
    """Return every built-in capability declaration (lazy-importing each)."""

    return tuple(get_spec(format_id) for format_id in format_ids())


def supports(
    format_id: str,
    direction: str | None = None,
    task: str | None = None,
) -> bool:
    """Return whether ``format_id`` supports the direction/task pair.

    ``task`` accepts canonical task ids and declared aliases (``hbb``,
    ``seg`` for YOLO).  An unknown format raises
    :class:`FormatUnsupportedError`; an unknown direction/task returns
    ``False``.
    """

    spec = get_spec(format_id)
    if direction is not None and direction not in spec.directions:
        return False
    if task is not None:
        canonical = spec.task_aliases.get(str(task), str(task))
        if canonical not in spec.tasks:
            return False
    return True


def clear_cache() -> None:
    """Drop cached adapter classes (test helper; never needed in production)."""

    with _LOCK:
        _CLASS_CACHE.clear()


__all__ = [
    "clear_cache",
    "format_ids",
    "format_specs",
    "get_adapter",
    "get_adapter_class",
    "get_spec",
    "supports",
]
