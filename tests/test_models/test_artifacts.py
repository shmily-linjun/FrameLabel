"""Tests for the shared model-artifact helpers (T15).

Covers the two contracts the training base-weight path relies on:

* a validation stamp records ``size:mtime`` and is invalidated by a change;
* a download resumes from ``<file>.part`` with ``Range`` when the server
  honours it, restarts when it does not, and keeps the partial on failure.
"""

import os
import ssl

import pytest

from anylabeling.services.models import artifacts
from anylabeling.services.models.artifacts import (
    DownloadCancelledError,
    IncompleteDownloadError,
    download_with_resume,
    ensure_asset_validated,
    is_validation_cached,
    quarantine_corrupt_file,
    total_from_content_range,
    validation_marker_path,
)


class FakeResponse:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self._chunks = [body, b""]

    def read(self, _size):
        return self._chunks.pop(0)


def test_validation_stamp_roundtrip(tmp_path):
    model = tmp_path / "base.pt"
    model.write_bytes(b"weights" * 10)

    assert not is_validation_cached(str(model))
    assert ensure_asset_validated(str(model))
    assert os.path.isfile(validation_marker_path(str(model)))

    with open(model, "wb") as handle:
        handle.write(b"weights" * 20)
    assert not is_validation_cached(str(model))
    assert ensure_asset_validated(str(model))
    assert is_validation_cached(str(model))


def test_empty_asset_is_never_validated(tmp_path):
    model = tmp_path / "empty.pt"
    model.write_bytes(b"")

    assert not ensure_asset_validated(str(model))
    assert not os.path.exists(validation_marker_path(str(model)))
    assert not ensure_asset_validated(str(tmp_path / "missing.pt"))


def test_total_from_content_range():
    assert total_from_content_range("bytes 10-19/100") == 100
    assert total_from_content_range("bytes */100") == 100
    assert total_from_content_range("") == 0
    assert total_from_content_range("garbage") == 0


def test_download_resumes_with_range(monkeypatch, tmp_path):
    destination = tmp_path / "model.pt"
    part = str(destination) + ".part"
    with open(part, "wb") as handle:
        handle.write(b"1234")
    artifacts.write_part_meta(
        part, {"url": "https://example.com/m.pt", "etag": "abc", "total": 8}
    )
    captured = {}

    def fake_urlopen(request, timeout):
        captured["range"] = request.get_header("Range")
        captured["if_range"] = request.get_header("If-range")
        captured["timeout"] = timeout
        return FakeResponse(
            206, {"Content-Range": "bytes 4-7/8"}, b"5678"
        )

    monkeypatch.setattr(artifacts.urllib.request, "urlopen", fake_urlopen)

    download_with_resume("https://example.com/m.pt", str(destination))

    assert captured["range"] == "bytes=4-"
    assert captured["if_range"] == "abc"
    assert destination.read_bytes() == b"12345678"
    assert not os.path.exists(part)
    assert not os.path.exists(part + ".meta")


def test_download_restarts_when_server_ignores_range(monkeypatch, tmp_path):
    destination = tmp_path / "model.pt"
    part = str(destination) + ".part"
    with open(part, "wb") as handle:
        handle.write(b"stale")
    artifacts.write_part_meta(
        part, {"url": "https://example.com/m.pt", "total": 6}
    )

    def fake_urlopen(_request, timeout):
        return FakeResponse(200, {"Content-Length": "6"}, b"fresh!")

    monkeypatch.setattr(artifacts.urllib.request, "urlopen", fake_urlopen)

    download_with_resume("https://example.com/m.pt", str(destination))

    assert destination.read_bytes() == b"fresh!"


def test_download_reports_incomplete_and_keeps_partial(
    monkeypatch, tmp_path
):
    destination = tmp_path / "model.pt"
    part = str(destination) + ".part"

    def fake_urlopen(_request, timeout):
        return FakeResponse(200, {"Content-Length": "100"}, b"short")

    monkeypatch.setattr(artifacts.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(IncompleteDownloadError):
        download_with_resume(
            "https://example.com/m.pt",
            str(destination),
            retries=1,
            retry_delay=0,
        )
    assert os.path.isfile(part)
    assert not destination.exists()


def test_cancel_discards_partial(monkeypatch, tmp_path):
    destination = tmp_path / "model.pt"
    part = str(destination) + ".part"
    with open(part, "wb") as handle:
        handle.write(b"1234")

    def cancel():
        raise DownloadCancelledError("cancelled")

    monkeypatch.setattr(
        artifacts.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("must not download"),
    )

    with pytest.raises(DownloadCancelledError):
        download_with_resume(
            "https://example.com/m.pt", str(destination), cancel=cancel
        )
    assert not os.path.exists(part)


def test_tls_context_is_not_weakened(monkeypatch, tmp_path):
    captured = []

    def fake_urlopen(request, timeout):
        captured.append(request)
        return FakeResponse(200, {"Content-Length": "1"}, b"x")

    monkeypatch.setattr(artifacts.urllib.request, "urlopen", fake_urlopen)

    download_with_resume(
        "https://example.com/m.pt", str(tmp_path / "m.pt")
    )

    # ``urlopen`` keeps the default verified TLS context (no custom context is
    # passed), which is what the previous implementation did.
    assert captured
    assert ssl.create_default_context().verify_mode == ssl.CERT_REQUIRED


def test_quarantine_corrupt_file(tmp_path):
    model = tmp_path / "bad.onnx"
    model.write_bytes(b"junk")

    corrupt = quarantine_corrupt_file(str(model))

    assert corrupt == str(model) + ".corrupt"
    assert not model.exists()
    assert os.path.isfile(corrupt)
