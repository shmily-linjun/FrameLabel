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


def test_latest_image_results_for_model_merges_per_image_completed_runs(tmp_path):
    database = DatasetDatabase.create(tmp_path / "xanylabeling.db", name="demo")
    try:
        repository = DatasetRepository(database)
        id_a = repository.add_image("a.png", width=64, height=64)
        id_b = repository.add_image("b.png", width=64, height=64)
        store = EvaluationStore(database)

        r1 = store.create_run(model_key="m", model_type="yolo11", image_count=1)
        store.add_image_result(
            r1["id"], image_id=id_a, object_count=2, duration_ms=10,
            predictions=[{"label": "a1", "shape_type": "rectangle"}, {"label": "a2", "shape_type": "rectangle"}],
        )
        store.finish_run(r1["id"], status="completed", metrics={"input_width": 64, "input_height": 64})

        # Failed later run on A must NOT overwrite A's completed result.
        r_bad = store.create_run(model_key="m", model_type="yolo11", image_count=1)
        store.add_image_result(r_bad["id"], image_id=id_a, object_count=99)
        store.finish_run(r_bad["id"], status="failed", error="boom")

        # Separate current-image run on B.
        r2 = store.create_run(model_key="m", model_type="yolo11", image_count=1)
        store.add_image_result(
            r2["id"], image_id=id_b, object_count=3, duration_ms=20,
            predictions=[{"label": "b1"}, {"label": "b2"}, {"label": "b3"}],
        )
        store.finish_run(r2["id"], status="completed", metrics={})

        rows = store.latest_image_results_for_model("m")
        by_img = {r["image_id"]: r for r in rows}
        assert set(by_img) == {id_a, id_b}
        assert by_img[id_a]["run_id"] == r1["id"]
        assert by_img[id_a]["object_count"] == 2
        assert [p["label"] for p in by_img[id_a]["predictions"]] == ["a1", "a2"]
        assert by_img[id_b]["run_id"] == r2["id"]
        assert by_img[id_b]["object_count"] == 3
        assert by_img[id_a]["image_width"] == 64

        # A newer completed run on A updates only A; B stays from r2.
        r3 = store.create_run(model_key="m", model_type="yolo11", image_count=1)
        store.add_image_result(r3["id"], image_id=id_a, object_count=1, predictions=[{"label": "new_a"}])
        store.finish_run(r3["id"], status="completed", metrics={})
        by_img2 = {r["image_id"]: r for r in store.latest_image_results_for_model("m")}
        assert by_img2[id_a]["run_id"] == r3["id"] and by_img2[id_a]["object_count"] == 1
        assert by_img2[id_b]["run_id"] == r2["id"]

        # Demonstrate why old single-run view hid other images: counts_for_run(r3) only has A.
        assert store.counts_for_run(r3["id"]) == {id_a: 1}
        assert store.latest_completed_run("m")["id"] == r3["id"]
    finally:
        database.close()
