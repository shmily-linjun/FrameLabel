"""Framework-neutral model-artifact helpers (T15).

Two training/inference paths need the same three things around a large model
file, and they used to implement them separately:

* **resume** — a partially written ``<file>.part`` plus a ``.part.meta``
  sidecar (URL/ETag/Last-Modified/total) so a flaky network continues instead
  of restarting, and a changed remote file restarts on purpose;
* **a validation stamp** — ``<file>.validated`` records ``size:mtime_ns`` so a
  file that was already checked is not checked again;
* **quarantine** — an invalid file is renamed to ``<file>.corrupt`` instead of
  being deleted.

What is *not* here: how to check the content.  The auto-labeling side runs
``onnx.checker`` in a subprocess; a training base ``.pt`` follows A1 (only the
byte count and the stamp are checked, never ``torch.load``).  Callers own that
decision, this module owns the file mechanics.

Qt-free and translation-free.
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
import time
import urllib.error
import urllib.request

from anylabeling.views.labeling.logger import logger

#: Canonical cancellation exception: the auto-labeling download manager and the
#: model classes already share this class (``services/auto_labeling/types.py``
#: has no imports, so this does not drag Qt in).
from ..auto_labeling.types import DownloadCancelledError


class IncompleteDownloadError(Exception):
    """Raised when a download stops before the advertised byte count."""


# -- partial downloads -------------------------------------------------------
def part_meta_path(part_path):
    """Sidecar file that records what the partial download belongs to."""

    return part_path + ".meta"


def read_part_meta(part_path):
    try:
        with open(part_meta_path(part_path), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def write_part_meta(part_path, meta):
    path = part_meta_path(part_path)
    temporary = path + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(meta, handle)
        os.replace(temporary, path)
    except OSError as error:  # noqa: BLE001 - resume is best effort
        logger.debug(f"Could not write download metadata {path}: {error}")


def clear_part_meta(part_path):
    for path in (part_meta_path(part_path), part_meta_path(part_path) + ".tmp"):
        try:
            os.remove(path)
        except OSError:
            pass


def total_from_content_range(value):
    """Total size advertised by a ``Content-Range: bytes a-b/total`` header."""

    if not value:
        return 0
    try:
        return int(str(value).rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return 0


def corrupt_path_for(model_path):
    return model_path + ".corrupt"


def quarantine_corrupt_file(model_path):
    """Keep an invalid file as ``<file>.corrupt``; return the new path or None."""

    corrupt = corrupt_path_for(model_path)
    try:
        if os.path.exists(corrupt):
            os.remove(corrupt)
        os.replace(model_path, corrupt)
        clear_validation_marker(model_path)
        logger.warning(f"Model validation failed, kept the file as {corrupt}")
        return corrupt
    except OSError as error:  # noqa: BLE001 - keep going, download anyway
        logger.error(f"Could not quarantine {model_path}: {error}")
        return None


# -- validation stamp --------------------------------------------------------
def validation_marker_path(model_path):
    return model_path + ".validated"


def file_stamp(model_path):
    """Identity of a file: size + modification time (fork.78)."""

    stat = os.stat(model_path)
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def read_validation_marker(model_path):
    try:
        with open(
            validation_marker_path(model_path), encoding="utf-8"
        ) as handle:
            return handle.read().strip()
    except OSError:
        return None


def write_validation_marker(model_path):
    marker = validation_marker_path(model_path)
    temporary = marker + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(file_stamp(model_path))
        os.replace(temporary, marker)
    except OSError as error:  # noqa: BLE001 - the cache is best effort
        logger.debug(f"Could not write validation marker {marker}: {error}")
        try:
            os.remove(temporary)
        except OSError:
            pass


def clear_validation_marker(model_path):
    """Forget the cached validation of ``model_path`` (fork.78)."""

    try:
        os.remove(validation_marker_path(model_path))
    except OSError:
        pass


def is_validation_cached(model_path):
    """Whether the on-disk file still matches the cached validation."""

    if not os.path.isfile(model_path):
        return False
    cached = read_validation_marker(model_path)
    if not cached:
        return False
    try:
        return cached == file_stamp(model_path)
    except OSError:
        return False


def ensure_asset_validated(model_path, min_bytes=1):
    """A1 check for a downloaded base weight: size only, cached by stamp.

    Training base weights are ``.pt`` archives (pickle); loading them just to
    verify would be slow and would execute code, so the contract is: the file
    exists, is not empty, and its ``size:mtime`` stamp is recorded.  Returns
    False when the file is missing/empty (the caller should re-download).
    """

    try:
        if not os.path.isfile(model_path):
            return False
        if os.path.getsize(model_path) < min_bytes:
            return False
    except OSError:
        return False
    if not is_validation_cached(model_path):
        write_validation_marker(model_path)
    return True


# -- download ----------------------------------------------------------------
def download_with_resume(
    url,
    dest_path,
    part_path=None,
    *,
    progress=None,
    cancel=None,
    retries=2,
    retry_delay=3.0,
    timeout=30,
    chunk_size=64 * 1024,
    on_message=None,
):
    """Download ``url`` to ``dest_path`` with resume, retries and cancel.

    ``cancel`` is a zero-argument callable that raises
    :class:`DownloadCancelledError` when the user aborted; ``progress`` receives
    ``(downloaded, total)``; ``on_message`` receives retry log lines.  A
    cancelled download discards the partial file; a network failure keeps it so
    the next call resumes.
    """

    part_path = part_path or dest_path + ".part"
    Path(dest_path).parent.mkdir(parents=True, exist_ok=True)

    def check_cancelled():
        if cancel is not None:
            cancel()

    def discard_partial():
        try:
            os.remove(part_path)
        except OSError:
            pass
        clear_part_meta(part_path)

    def notify(text):
        if on_message is not None:
            try:
                on_message(text)
            except Exception:  # noqa: BLE001 - logging must not break resume
                pass

    last_error = None
    for attempt in range(retries):
        try:
            if attempt > 0:
                logger.warning(f"Retry attempt {attempt + 1}/{retries}")
            check_cancelled()

            meta = read_part_meta(part_path)
            offset = (
                os.path.getsize(part_path)
                if os.path.isfile(part_path)
                else 0
            )
            headers = {}
            if offset > 0 and meta and meta.get("url") == url:
                if_range = meta.get("etag") or meta.get("last_modified")
                if if_range:
                    headers["If-Range"] = if_range
                headers["Range"] = f"bytes={offset}-"
            else:
                offset = 0

            request = urllib.request.Request(url, headers=headers)
            response = urllib.request.urlopen(request, timeout=timeout)
            status = getattr(response, "status", 200)
            if offset and status == 206:
                mode = "ab"
                downloaded = offset
                total_size = total_from_content_range(
                    response.headers.get("Content-Range")
                ) or int((meta or {}).get("total") or 0)
            else:
                mode = "wb"
                downloaded = 0
                total_size = int(
                    response.headers.get("Content-Length", 0) or 0
                )
                if offset:
                    logger.info(
                        "Server ignored the resume request; "
                        "restarting the download from zero."
                    )

            write_part_meta(
                part_path,
                {
                    "url": url,
                    "etag": response.headers.get("ETag") or "",
                    "last_modified": (
                        response.headers.get("Last-Modified") or ""
                    ),
                    "total": total_size,
                },
            )

            with open(part_path, mode) as handle:
                while True:
                    check_cancelled()
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if progress is not None:
                        progress(downloaded, total_size)

            if total_size and downloaded < total_size:
                raise IncompleteDownloadError(
                    f"Incomplete download: {downloaded}/{total_size} bytes"
                )

            os.replace(part_path, dest_path)
            clear_part_meta(part_path)
            return dest_path

        except DownloadCancelledError:
            discard_partial()
            raise

        except (urllib.error.URLError, socket.timeout, OSError) as error:
            last_error = error
        except IncompleteDownloadError as error:
            logger.warning(str(error))
            last_error = error

        if attempt >= retries - 1:
            logger.warning(f"All download attempts failed ({retries} tries)")
            raise last_error
        delay = retry_delay * (attempt + 1)
        logger.warning(
            f"Connection failed, retrying in {delay}s... "
            f"(Attempt {attempt + 1}/{retries} failed)"
        )
        notify(
            f"Connection failed, retrying in {delay}s... "
            f"(Attempt {attempt + 1}/{retries} failed)"
        )
        for _ in range(int(delay)):
            check_cancelled()
            time.sleep(1)

    raise last_error
