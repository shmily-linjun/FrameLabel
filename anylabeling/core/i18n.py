"""Translation bridge for Qt-free backend code.

Backend services must not import Qt.  The application installs a translator
function (normally ``QCoreApplication.translate``) once the Qt application and
``QTranslator`` are ready; without it the source text is returned unchanged.
The call shape stays ``translate(context, text)`` so the translation scanner
and the existing ``Model`` context entries in the ``.ts`` files remain valid.
"""

from __future__ import annotations

from typing import Callable, Optional

_translator: Optional[Callable[[str, str], str]] = None


def set_translator(translator: Optional[Callable[[str, str], str]]) -> None:
    """Install (or clear) the translation provider used by backend code."""

    global _translator
    _translator = translator


def translate(context: str, text: str) -> str:
    """Translate ``text`` in ``context`` using the installed provider."""

    if _translator is None:
        return text
    try:
        translated = _translator(context, text)
    except Exception:  # pragma: no cover - never break a backend call
        return text
    return translated if isinstance(translated, str) else text


__all__ = ["set_translator", "translate"]
