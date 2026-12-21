from pathlib import Path

from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.evaluation.store import EvaluationStore


def test_evaluation_store_roundtrip_and_latest(tmp_path):
    database = DatasetDatabase.create(tmp_path / "xanylabeling.db", name="demo")
    try:
        repository = DatasetRepository(database)
        image_id = repository.add_image("a.png", width=10, height=10)
        store = EvaluationStore(database)
        first = store.create_run(
            model_key="model-a",
            model_name="Model A",
            model_type="yolo11",
            classes=["bolt"],
            image_count=1,
        )
        store.add_image_result(
            first["id"],
            image_id=image_id,
            object_count=2,
            duration_ms=12.5,
            predictions=[
                {
                    "label": "bolt",
                    "score": 0.9,
                    "shape_type": "rectangle",
                    "points": [[0, 0], [2, 2]],
                }
            ],
            result={"flags": {}, "tags": []},
        )
        store.finish_run(
            first["id"],
            status="completed",
            metrics={"overall": {"tp": 1}},
            duration_ms=20,
            model_load_ms=5,
        )
        second = store.create_run(
            model_key="model-a",
            model_name="Model A",
            model_type="yolo11",
            image_count=1,
        )
        store.finish_run(second["id"], status="failed", error="boom")

        latest = store.latest_completed_run("model-a")
        assert latest["id"] == first["id"]
        assert latest["image_count"] == 1
        assert latest["metrics"]["overall"]["tp"] == 1
        assert latest["duration_ms"] == 20
        assert store.counts_for_run(first["id"]) == {image_id: 2}
        predictions = store.predictions_for_image(first["id"], image_id)
        assert predictions[0]["label"] == "bolt"
        assert store.image_result(first["id"], image_id)["object_count"] == 2
        assert store.latest_completed_runs_by_model()[0]["id"] == first["id"]
        # The eval rows must not alter annotation counts.
        summary = repository.image_summaries()[0]
        assert summary["object_count"] == 0
        store.delete_run(first["id"])
        assert store.latest_completed_run("model-a") is None
    finally:
        database.close()
