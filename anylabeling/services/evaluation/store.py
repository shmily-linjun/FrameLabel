"""Persistence for model evaluation runs inside a dataset database.

Evaluation data is deliberately kept out of the annotation tables: it never
changes ``annotation_object``/``image_file.object_count`` and is never read by
export/training.  The tables are created by dataset schema v4.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

_RUN_JSON_FIELDS = ("classes_json", "params_json", "match_params_json", "metrics_json")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _run_to_dict(row) -> dict[str, Any]:
    result = dict(row)
    for key in _RUN_JSON_FIELDS:
        data_key = key[:-5] if key.endswith("_json") else key
        result[data_key] = _load(result.pop(key, None), {} if key != "classes_json" else [])
    return result


class EvaluationStore:
    """CRUD helpers for evaluation runs, image rows and predictions."""

    def __init__(self, database):
        self.db = database

    # -- runs --------------------------------------------------------------
    def create_run(
        self,
        *,
        model_key: str,
        model_name: str = "",
        model_type: str = "",
        model_path: str = "",
        classes: Any = None,
        params: Any = None,
        match_params: Any = None,
        snapshot_hash: str = "",
        image_count: int = 0,
        app_version: str = "",
    ) -> dict[str, Any]:
        run_uuid = uuid4().hex
        with self.db.transaction():
            cursor = self.db.execute(
                "INSERT INTO evaluation_run "
                "(uuid, model_key, model_name, model_type, model_path, "
                " classes_json, params_json, match_params_json, snapshot_hash, "
                " image_count, status, app_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?)",
                (
                    run_uuid,
                    str(model_key),
                    str(model_name or ""),
                    str(model_type or ""),
                    str(model_path or ""),
                    _dump(classes if classes is not None else []),
                    _dump(params if params is not None else {}),
                    _dump(match_params if match_params is not None else {}),
                    str(snapshot_hash or ""),
                    int(image_count),
                    str(app_version or ""),
                ),
            )
            run_id = int(cursor.lastrowid)
        return self.get_run(run_id)

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM evaluation_run WHERE id = ?", (int(run_id),)
        )
        return _run_to_dict(row) if row is not None else None

    def list_runs(self, *, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.db.query(
                "SELECT * FROM evaluation_run WHERE status = ? ORDER BY id DESC",
                (status,),
            )
        else:
            rows = self.db.query(
                "SELECT * FROM evaluation_run ORDER BY id DESC"
            )
        return [_run_to_dict(row) for row in rows]

    def latest_completed_run(self, model_key: str) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM evaluation_run WHERE model_key = ? "
            "AND status = 'completed' ORDER BY id DESC LIMIT 1",
            (str(model_key),),
        )
        return _run_to_dict(row) if row is not None else None

    def latest_completed_run_any(self) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM evaluation_run WHERE status = 'completed' "
            "ORDER BY id DESC LIMIT 1"
        )
        return _run_to_dict(row) if row is not None else None

    def latest_completed_runs_by_model(self) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT r.* FROM evaluation_run r "
            "JOIN (SELECT model_key, MAX(id) AS last_id FROM evaluation_run "
            "      WHERE status = 'completed' GROUP BY model_key) latest "
            "ON latest.last_id = r.id ORDER BY r.id DESC"
        )
        return [_run_to_dict(row) for row in rows]

    def finish_run(
        self,
        run_id: int,
        *,
        status: str,
        metrics: Any = None,
        duration_ms: float = 0,
        model_load_ms: float = 0,
        error: str = "",
    ) -> None:
        if status not in ("completed", "failed", "cancelled"):
            raise ValueError(f"unsupported evaluation status: {status}")
        with self.db.transaction():
            self.db.execute(
                "UPDATE evaluation_run SET status = ?, error = ?, "
                "metrics_json = ?, duration_ms = ?, model_load_ms = ?, "
                "finished_at = ? WHERE id = ?",
                (
                    status,
                    str(error or ""),
                    _dump(metrics if metrics is not None else {}),
                    float(duration_ms or 0),
                    float(model_load_ms or 0),
                    _now(),
                    int(run_id),
                ),
            )

    def delete_run(self, run_id: int) -> None:
        with self.db.transaction():
            self.db.execute(
                "DELETE FROM evaluation_run WHERE id = ?", (int(run_id),)
            )

    # -- per-image results -------------------------------------------------
    def add_image_result(
        self,
        run_id: int,
        *,
        image_id: int,
        status: str = "completed",
        error: str = "",
        object_count: int = 0,
        duration_ms: float = 0,
        result: Any = None,
        predictions: list[dict[str, Any]] | None = None,
    ) -> None:
        status = "failed" if status != "completed" else "completed"
        with self.db.transaction():
            self.db.execute(
                "DELETE FROM evaluation_image WHERE run_id = ? AND image_id = ?",
                (int(run_id), int(image_id)),
            )
            self.db.execute(
                "DELETE FROM evaluation_prediction WHERE run_id = ? AND image_id = ?",
                (int(run_id), int(image_id)),
            )
            self.db.execute(
                "INSERT INTO evaluation_image "
                "(run_id, image_id, status, error, object_count, duration_ms, result_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    int(run_id),
                    int(image_id),
                    status,
                    str(error or ""),
                    int(object_count),
                    float(duration_ms or 0),
                    _dump(result if result is not None else {}),
                ),
            )
            for index, shape in enumerate(predictions or []):
                self.db.execute(
                    "INSERT INTO evaluation_prediction "
                    "(run_id, image_id, sort_index, label, score, shape_type, payload_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        int(run_id),
                        int(image_id),
                        index,
                        str(shape.get("label") or ""),
                        shape.get("score"),
                        str(shape.get("shape_type") or ""),
                        _dump(shape),
                    ),
                )

    def counts_for_run(self, run_id: int) -> dict[int, int]:
        rows = self.db.query(
            "SELECT image_id, object_count FROM evaluation_image WHERE run_id = ?",
            (int(run_id),),
        )
        return {int(row["image_id"]): int(row["object_count"]) for row in rows}

    def image_result(self, run_id: int, image_id: int) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM evaluation_image WHERE run_id = ? AND image_id = ?",
            (int(run_id), int(image_id)),
        )
        if row is None:
            return None
        result = dict(row)
        result["result"] = _load(result.pop("result_json", None), {})
        return result

    def predictions_for_image(
        self, run_id: int, image_id: int
    ) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT payload_json FROM evaluation_prediction "
            "WHERE run_id = ? AND image_id = ? ORDER BY sort_index",
            (int(run_id), int(image_id)),
        )
        return [_load(row["payload_json"], {}) for row in rows]
