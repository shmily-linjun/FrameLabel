"""Tests for the model-file split (locate/validate/download) and resume (fork.79)."""

import os
from urllib.error import URLError

import pytest

from anylabeling.services.auto_labeling import model as auto_model
from anylabeling.services.auto_labeling.model import Model


class DummyModel(Model):
    def predict_shapes(self, image, filename=None):
        return None

    def unload(self):
        pass


class FakeResponse:
    def __init__(self, chunks, status=200, headers=None):
        self.chunks = list(chunks)
        self.status = status
        self.headers = headers or {}

    def read(self, _size):
        return self.chunks.pop(0) if self.chunks else b""


def _model(config=None):
    return DummyModel(config or {}, lambda _message: None)


@pytest.fixture(autouse=True)
def _no_user_config(monkeypatch):
    monkeypatch.setattr(auto_model, "get_config", lambda: {})


def _config(name="demo-model"):
    return {"name": name, "config_file": ":memory:"}


def test_locate_model_file_returns_the_download_destination(
    tmp_path, monkeypatch
):
    model = _model(_config())
    monkeypatch.setattr(
        model, "_resolve_download_directory", lambda: str(tmp_path)
    )

    path = model.locate_model_file(
        {"name": "demo-model", "encoder": "https://x/y/enc.onnx"}, "encoder"
    )

    assert path == os.path.join(str(tmp_path), "demo-model", "enc.onnx")
    assert os.path.isdir(os.path.dirname(path))
    assert not os.path.exists(path)


def test_locate_model_file_raises_for_a_missing_local_path(tmp_path):
    model = _model(_config())
    missing = str(tmp_path / "missing.onnx")

    with pytest.raises(Exception, match="Model path not found"):
        model.locate_model_file(
            {"name": "demo", "config_file": str(tmp_path / "c.yaml"),
             "encoder": missing},
            "encoder",
        )


def test_validate_model_file_never_downloads(tmp_path, monkeypatch):
    model = _model(_config())
    path = tmp_path / "model.onnx"
    path.write_bytes(b"bytes")
    downloads = []
    monkeypatch.setattr(
        model, "download_with_retry", lambda *a, **k: downloads.append(a)
    )
    monkeypatch.setattr(
        auto_model, "safe_check_model", lambda *_a, **_k: True
    )

    assert model.validate_model_file(str(path)) is True
    assert downloads == []


def test_download_resumes_with_a_range_request(tmp_path, monkeypatch):
    part = tmp_path / "model.onnx.part"
    part.write_bytes(b"abc")
    auto_model.write_part_meta(
        str(part), {"url": "https://x/model.onnx", "etag": "E1", "total": 6}
    )
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        return FakeResponse(
            [b"def"],
            status=206,
            headers={
                "Content-Range": "bytes 3-5/6",
                "ETag": "E1",
                "Content-Length": "3",
            },
        )

    monkeypatch.setattr(auto_model.urllib.request, "urlopen", fake_urlopen)
    model = _model(_config())
    dest = tmp_path / "model.onnx"

    assert model.download_with_retry(
        "https://x/model.onnx", str(dest), None
    )

    assert requests[0].get_header("Range") == "bytes=3-"
    assert requests[0].get_header("If-range") == "E1"
    assert dest.read_bytes() == b"abcdef"
    assert not part.exists()
    assert not os.path.exists(str(part) + ".meta")


def test_download_restarts_when_the_server_ignores_range(tmp_path, monkeypatch):
    part = tmp_path / "model.onnx.part"
    part.write_bytes(b"abc")
    auto_model.write_part_meta(
        str(part), {"url": "https://x/model.onnx", "etag": "E1", "total": 6}
    )

    monkeypatch.setattr(
        auto_model.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(
            [b"abcdef"], status=200, headers={"Content-Length": "6"}
        ),
    )
    model = _model(_config())
    dest = tmp_path / "model.onnx"

    assert model.download_with_retry(
        "https://x/model.onnx", str(dest), None
    )

    assert dest.read_bytes() == b"abcdef"


def test_incomplete_download_keeps_the_partial_file(tmp_path, monkeypatch):
    monkeypatch.setattr(
        auto_model.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(
            [b"abc"], status=200, headers={"Content-Length": "10"}
        ),
    )
    model = _model(_config())
    model.MAX_RETRIES = 1
    dest = tmp_path / "model.onnx"

    with pytest.raises(auto_model.IncompleteDownloadError):
        model.download_with_retry("https://x/model.onnx", str(dest), None)

    assert not dest.exists()
    assert (tmp_path / "model.onnx.part").read_bytes() == b"abc"


def test_cancel_discards_the_partial_file(tmp_path, monkeypatch):
    part = tmp_path / "model.onnx.part"
    part.write_bytes(b"abc")
    auto_model.write_part_meta(
        str(part), {"url": "https://x/model.onnx", "etag": "E1", "total": 6}
    )
    model = _model(_config())
    monkeypatch.setattr(
        model, "_check_cancelled", lambda: (_ for _ in ()).throw(
            auto_model.DownloadCancelledError("cancelled")
        )
    )

    with pytest.raises(auto_model.DownloadCancelledError):
        model.download_with_retry(
            "https://x/model.onnx", str(tmp_path / "model.onnx"), None
        )

    assert not part.exists()
    assert not os.path.exists(str(part) + ".meta")


def test_invalid_file_is_kept_as_corrupt_and_replaced(tmp_path, monkeypatch):
    model = _model(_config("demo-model"))
    monkeypatch.setattr(
        model, "_resolve_download_directory", lambda: str(tmp_path)
    )
    dest = tmp_path / "demo-model" / "enc.onnx"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"broken")
    monkeypatch.setattr(
        auto_model, "safe_check_model", lambda *_a, **_k: False
    )

    def fake_download(url, dest_path, progress=None):
        with open(dest_path, "wb") as handle:
            handle.write(b"rebuilt")
        return dest_path

    monkeypatch.setattr(model, "download_model_file", fake_download)

    path = model.get_model_abs_path(
        {"name": "demo-model", "encoder": "https://x/enc.onnx"}, "encoder"
    )

    assert path == str(dest)
    assert dest.read_bytes() == b"rebuilt"
    assert not os.path.exists(str(dest) + ".corrupt")


def test_corrupt_file_survives_a_failed_download(tmp_path, monkeypatch):
    model = _model(_config("demo-model"))
    monkeypatch.setattr(
        model, "_resolve_download_directory", lambda: str(tmp_path)
    )
    dest = tmp_path / "demo-model" / "enc.onnx"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"broken")
    monkeypatch.setattr(
        auto_model, "safe_check_model", lambda *_a, **_k: False
    )

    def failing_download(url, dest_path, progress=None):
        raise URLError("offline")

    monkeypatch.setattr(model, "download_model_file", failing_download)

    with pytest.raises(URLError):
        model.get_model_abs_path(
            {"name": "demo-model", "encoder": "https://x/enc.onnx"},
            "encoder",
        )

    corrupt = tmp_path / "demo-model" / "enc.onnx.corrupt"
    assert corrupt.read_bytes() == b"broken"
    assert not dest.exists()


def test_local_invalid_file_raises_instead_of_downloading(
    tmp_path, monkeypatch
):
    model = _model(_config())
    path = tmp_path / "local.onnx"
    path.write_bytes(b"broken")
    monkeypatch.setattr(
        auto_model, "safe_check_model", lambda *_a, **_k: False
    )
    downloads = []
    monkeypatch.setattr(
        model, "download_model_file", lambda *a, **k: downloads.append(a)
    )

    with pytest.raises(Exception, match="not valid"):
        model.get_model_abs_path(
            {"name": "demo", "config_file": ":memory:",
             "encoder": str(path)},
            "encoder",
        )

    assert downloads == []
    assert (tmp_path / "local.onnx.corrupt").exists()
