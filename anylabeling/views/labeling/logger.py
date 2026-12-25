"""Compatibility import path for the application logger singleton.

The implementation lives in :mod:`anylabeling.core.logging` and does not
depend on the view package.  Keep this module as a thin re-export so existing
view and test imports keep working.
"""

from anylabeling.core.logging import (
    COLORS,
    EMOJI_PREFIXES,
    AppLogger,
    ColoredFormatter,
    logger,
    singleton,
    strip_emoji_prefix,
)

__all__ = [
    "COLORS",
    "EMOJI_PREFIXES",
    "AppLogger",
    "ColoredFormatter",
    "logger",
    "singleton",
    "strip_emoji_prefix",
]
