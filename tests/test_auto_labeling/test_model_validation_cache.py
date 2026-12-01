"""Tests for the model-validation cache (fork.78)."""

import os

from anylabeling.services.auto_labeling import model as model_module


def _write(path, payload=b"onnx-bytes"):
    with open(path, "wb") as handle:
        handle.write(payload)
    return str(path)


def test_validation_marker_round_trip(tmp_path):
    path = _write(tmp_path / "encoder.onnx")

    assert model_module.is_validation_cached(path) is False
    model_module._write_validation_marker(path)

    assert model_module.is_validation_cached(path) is True
    marker = path + ".validated"
    assert os.path.isfile(marker)
    assert ":" in open(marker, encoding="utf-8").read()


def test_marker_is_invalidated_by_size_or_mtime(tmp_path):
    path = _write(tmp_path / "encoder.onnx")
    model_module._write_validation_marker(path)
    assert model_module.is_validation_cached(path) is True

    with open(path, "ab") as handle:
        handle.write(b"-more")

    assert model_module.is_validation_cached(path) is False


def test_marker_is_dropped_when_the_file_is_gone(tmp_path):
    path = _write(tmp_path / "encoder.onnx")
    model_module._write_validation_marker(path)
    os.remove(path)

    assert model_module.is_validation_cached(path) is False


def test_safe_check_model_skips_the_subprocess_when_cached(
    tmp_path, monkeypatch
):
    path = _write(tmp_path / "encoder.onnx")
    calls = []

    def fake_run(model_path, timeout):
        calls.append(model_path)
        return True

    monkeypatch.setattr(model_module, "_run_check_subprocess", fake_run)

    assert model_module.safe_check_model(path) is True
    assert len(calls) == 1
    # second load of the same unchanged file: no subprocess at all
    assert model_module.safe_check_model(path) is True
    assert len(calls) == 1
    # forcing a check ignores the cache
    assert model_module.safe_check_model(path, use_cache=False) is True
    assert len(calls) == 2


def test_safe_check_model_does_not_cache_a_failure(tmp_path, monkeypatch):
    path = _write(tmp_path / "encoder.onnx")
    monkeypatch.setattr(
        model_module,
        "_run_check_subprocess",
        lambda model_path, timeout: False,
    )

    assert model_module.safe_check_model(path) is False
    assert model_module.is_validation_cached(path) is False


def test_clear_validation_marker_is_idempotent(tmp_path):
    path = _write(tmp_path / "encoder.onnx")
    model_module._write_validation_marker(path)

    model_module.clear_validation_marker(path)
    model_module.clear_validation_marker(path)

    assert model_module.is_validation_cached(path) is False
