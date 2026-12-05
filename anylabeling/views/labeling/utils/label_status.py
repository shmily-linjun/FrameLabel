"""Item role and colours shared by the category-status UIs (fork.85).

``LABEL_STATUS_ROLE`` is stored on the object-edit category items.  The module
is deliberately Qt-free (a plain int mirrors ``Qt.ItemDataRole.UserRole + 1``),
because ``label_categories`` syncs the dialog without a ``QApplication``.

The colour helper lives here too so the "Classes" tab and the object-edit
dialog always paint the same status the same way.
"""

from __future__ import annotations

from ....services.dataset.category_status import (
    STATUS_DISABLED,
    STATUS_ENABLED,
    STATUS_RESERVED,
)
from .theme import get_theme

#: ``Qt.ItemDataRole.UserRole + 1`` (256 + 1); kept as an int on purpose.
LABEL_STATUS_ROLE = 0x0101

_COLOR_KEYS = {
    STATUS_ENABLED: "success_text",
    STATUS_RESERVED: "warning_text",
    STATUS_DISABLED: "error_text",
}


def status_color(status: object) -> str:
    """Return the theme colour used for a category status value."""

    theme = get_theme()
    key = _COLOR_KEYS.get(str(status or ""), "")
    return theme.get(key, theme.get("text", "#000000"))
