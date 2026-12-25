"""Qt-free context supplied by the UI for remote-server batch inference.

The remote server adapter must not reach into widgets.  The batch controller
passes the image list, range, cancellation probe, progress callbacks and a
result saver through this plain object instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class RemoteServerContext:
    """Batch context for ``RemoteServer`` video propagation."""

    image_list: list[str] = field(default_factory=list)
    batch_processing_active: bool = False
    batch_start_index: int | None = None
    batch_end_index: int | None = None
    cancel_requested: Callable[[], bool] = lambda: False
    progress_begin: Callable[[int, str], None] | None = None
    progress_update: Callable[[int, int, str], None] | None = None
    save_result: Callable[[str, Any], None] | None = None


__all__ = ["RemoteServerContext"]
