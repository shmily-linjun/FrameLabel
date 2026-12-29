"""RF-DETR execution layer tests (T16).

The worker itself needs ``rfdetr``/``torch``, which the test environment does
not have; these tests cover the parts that must be right *before* a training
stack exists: the variant table, argument validation, the CLI/worker command,
and the worker's own error reporting.
"""

import json

from anylabeling.services.auto_training.rfdetr import config as rf_config
from anylabeling.services.auto_training.rfdetr import environment as rf_env
from anylabeling.services.auto_training.rfdetr import trainer as rf_trainer
from anylabeling.services.auto_training.rfdetr import worker as rf_worker
from anylabeling.services.training.runtime import environment as runtime


def _dataset(tmp_path):
    dataset = tmp_path / "dataset"
    (dataset / "images" / "train").mkdir(parents=True)
    (dataset / "images" / "val").mkdir(parents=True)
    (dataset / "data.yaml").write_text("names: [bolt]\n", encoding="utf-8")
    return dataset


def _args(tmp_path, **overrides):
    args = rf_config.default_train_args("Segment")
    args.update(
        dataset_dir=str(_dataset(tmp_path)),
        output_dir=str(tmp_path / "out"),
    )
    args.update(overrides)
    return args


def test_segmentation_is_the_default_task():
    args = rf_config.default_train_args()

    assert args["task"] == "Segment"
    assert args["variant"] == "seg_small"
    assert args["class_name"] == "RFDETRSegSmall"


def test_variant_table_matches_the_documented_resolution_steps():
    assert rf_config.VARIANTS["seg_nano"].resolution_step == 12
    assert rf_config.VARIANTS["seg_small"].resolution_step == 24
    assert rf_config.VARIANTS["seg_2xlarge"].resolution_step == 24
    assert rf_config.VARIANTS["det_small"].resolution_step == 32
    assert {v.task for v in rf_config.VARIANTS.values()} == {
        "Detect",
        "Segment",
    }


def test_validate_accepts_a_yolo_dataset(tmp_path):
    assert rf_config.validate_train_args(_args(tmp_path)) == []


def test_validate_rejects_a_resolution_that_breaks_the_step(tmp_path):
    problems = rf_config.validate_train_args(_args(tmp_path, resolution=500))

    assert any("divisible by 24" in problem for problem in problems)


def test_validate_rejects_a_missing_dataset_and_output(tmp_path):
    args = _args(tmp_path)
    args["dataset_dir"] = str(tmp_path / "missing")
    args["output_dir"] = ""

    problems = rf_config.validate_train_args(args)

    assert any("Dataset directory not found" in p for p in problems)
    assert any("output directory" in p for p in problems)


def test_validate_rejects_cpu_with_auto_batch(tmp_path):
    problems = rf_config.validate_train_args(
        _args(tmp_path, device="cpu", batch_size="auto")
    )

    assert any("concrete batch size" in problem for problem in problems)


def test_validate_rejects_a_variant_for_the_other_task(tmp_path):
    problems = rf_config.validate_train_args(
        _args(tmp_path, task="Detect", variant="seg_small")
    )

    assert any("cannot run the Detect task" in problem for problem in problems)


def test_cpu_training_uses_bounded_loader_and_scale_defaults(tmp_path):
    args = _args(
        tmp_path, device="cpu", batch_size=2, resolution=144
    )

    kwargs = rf_worker._build_train_kwargs(args, str(tmp_path / "out"))

    assert kwargs["num_workers"] == 0
    assert kwargs["multi_scale"] is False
    assert kwargs["eval_batch_size"] == 1
    assert kwargs["resolution"] == 144


def test_explicit_cpu_loader_and_scale_options_win(tmp_path):
    args = _args(
        tmp_path,
        device="cpu",
        batch_size=2,
        num_workers=1,
        multi_scale=True,
        eval_batch_size=2,
    )

    kwargs = rf_worker._build_train_kwargs(args, str(tmp_path / "out"))

    assert kwargs["num_workers"] == 1
    assert kwargs["multi_scale"] is True
    assert kwargs["eval_batch_size"] == 2


def test_accelerator_training_keeps_framework_defaults(tmp_path):
    args = _args(tmp_path, device="mps", batch_size=2)

    kwargs = rf_worker._build_train_kwargs(args, str(tmp_path / "out"))

    assert "num_workers" not in kwargs
    assert "multi_scale" not in kwargs
    assert "eval_batch_size" not in kwargs


def test_environment_binds_the_rfdetr_worker_and_data_root(monkeypatch):
    monkeypatch.setattr(
        runtime, "get_work_directory", lambda: "/work"
    )

    assert rf_env.resolve_training_data_directory(None).replace("\\", "/") == (
        "/work/xanylabeling_data/trainer/rfdetr"
    )
    script = rf_env.get_worker_script_path()
    assert script.replace("\\", "/").endswith(
        "anylabeling/services/auto_training/rfdetr/worker.py"
    )


def test_training_command_goes_through_the_rfdetr_cli(monkeypatch):
    captured = {}

    def fake_build(payload_path, cli_command, **kwargs):
        captured["payload"] = payload_path
        captured["cli"] = cli_command
        captured.update(kwargs)
        return ["cmd"]

    monkeypatch.setattr(rf_trainer, "build_app_worker_command", fake_build)

    assert rf_trainer.build_training_worker_command("payload.json") == ["cmd"]
    assert captured["cli"] == "rfdetr-worker"
    assert captured["external"] is False
    assert captured["script_path"] is None


def test_worker_reports_an_unknown_action(tmp_path, capsys):
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(
        json.dumps({"version": 1, "action": "nope"}), encoding="utf-8"
    )

    assert rf_worker.main(str(payload_path)) == 1
    output = capsys.readouterr().out
    assert rf_worker.EVENT_PREFIX in output
    assert "training_error" in output
    assert "unknown" in output.lower() or "未知" in output
    assert not payload_path.exists()


def test_worker_probe_reports_a_missing_training_stack(capsys):
    # The test environment has neither torch nor rfdetr: the probe must answer
    # with a structured error instead of crashing.
    assert rf_worker.main.__name__ == "main"
    rf_worker.probe_environment()

    output = capsys.readouterr().out
    assert "environment_error" in output
    assert "torch_missing" in output or "rfdetr_missing" in output


def test_out_of_memory_errors_get_an_actionable_message():
    from anylabeling.services.auto_training.rfdetr import worker

    class OutOfMemoryError(Exception):
        pass

    error_type, message = worker.describe_training_error(
        OutOfMemoryError("CUDA out of memory")
    )
    assert error_type == "out_of_memory"
    assert "Batch size" in message
    assert worker.describe_training_error(ValueError("bad")) == (
        "ValueError",
        "bad",
    )
