"""Shared ground-truth snapshot hash for evaluation runs.

Model evaluation (``EvaluationPanel``) and external prediction CSV runs must
hash the same ground truth identically, otherwise the comparison window cannot
tell whether two runs are actually comparable.  The algorithm is the one the
panel has always used:

* rows are sorted by ``id``;
* per row the digest consumes ``id``, ``updated_at`` and ``object_count``;
* then the annotation's ``shapes`` and ``flags`` are serialized with
  ``json.dumps(..., sort_keys=True, ensure_ascii=False)``.

The panel passes ``updated_at=""`` and ``object_count=len(shapes)`` so that
in-memory evaluation tasks and freshly loaded annotations hash the same.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping

__all__ = ["snapshot_hash"]


def snapshot_hash(
    rows: Iterable[Mapping[str, Any]],
    annotations: Mapping[int, Mapping[str, Any]],
) -> str:
    """Return the SHA-256 snapshot hash for evaluation rows and annotations.

    ``rows`` contains mappings with at least ``id`` and optionally
    ``updated_at``/``object_count`` (the panel always supplies them, with
    ``updated_at=""`` and ``object_count=len(annotation.shapes)``).
    ``annotations`` maps ``image_id`` to ``{"shapes": [...], "flags": {...}}``.
    Missing annotations hash as empty shapes/flags.
    """

    digest = hashlib.sha256()
    for row in sorted(rows, key=lambda item: int(item["id"])):
        digest.update(str(row["id"]).encode("utf-8"))
        digest.update(str(row.get("updated_at") or "").encode("utf-8"))
        digest.update(str(row.get("object_count") or 0).encode("utf-8"))
        annotation = annotations.get(int(row["id"]), {})
        digest.update(
            json.dumps(
                {
                    "shapes": annotation.get("shapes", []),
                    "flags": annotation.get("flags", {}),
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        )
    return digest.hexdigest()
