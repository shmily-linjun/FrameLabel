"""In-process format adapters (YOLO first; other formats follow).

Adapters are imported lazily by :mod:`anylabeling.services.formats.registry`
so importing the registry does not pull optional dependencies (PIL, cv2,
pycocotools, ...) for formats that are not used.
"""

from __future__ import annotations

__all__: list[str] = []
