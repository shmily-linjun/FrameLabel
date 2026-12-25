"""Error hierarchy of the dataset-format adapter layer.

Format adapters are Qt-free and are called from services and thin controllers.
Every error subclasses :class:`FormatError`, which in turn subclasses
``ValueError`` so callers that historically caught ``ValueError`` keep
working.  ``source``, ``line`` and ``code`` carry machine-readable context;
``message`` stays human-readable for logs and batch reports.

The legacy exceptions (``YoloAnnotationError``, ``TLabelError``, ...) keep
their own class names in their modules.  New adapters raise the types below;
controllers that need the old names can map them at the boundary.
"""

from __future__ import annotations


class FormatError(ValueError):
    """Base class for all format-adapter failures."""

    code = "format_error"

    def __init__(
        self,
        message: str = "",
        *,
        source: str = "",
        line: int | None = None,
        code: str | None = None,
    ):
        super().__init__(message)
        self.message = str(message)
        self.source = str(source or "")
        self.line = line
        if code:
            self.code = str(code)


class FormatUnsupportedError(FormatError):
    """The requested format, direction or task is not supported."""

    code = "format_unsupported"


class FormatConfigError(FormatError):
    """The request is missing configuration (classes, pose, mapping, ...)."""

    code = "format_config"


class FormatParseError(FormatError):
    """A source document or row cannot be interpreted."""

    code = "format_parse"


class FormatValidationError(FormatError):
    """A document parses but violates a format invariant."""

    code = "format_validation"


class FormatWriteError(FormatError):
    """The target cannot be written."""

    code = "format_write"


class FormatDependencyError(FormatError):
    """An optional dependency required by the format is missing."""

    code = "format_dependency"


__all__ = [
    "FormatConfigError",
    "FormatDependencyError",
    "FormatError",
    "FormatParseError",
    "FormatUnsupportedError",
    "FormatValidationError",
    "FormatWriteError",
]
