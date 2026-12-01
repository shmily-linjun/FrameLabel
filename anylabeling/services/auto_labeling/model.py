import json
import os
import pathlib
import yaml
import urllib.request
import time
import multiprocessing
from urllib.parse import urlparse
from urllib.error import URLError

import socket

socket.setdefaulttimeout(240)  # Prevent timeout when downloading models

from abc import abstractmethod

from PyQt6.QtCore import QCoreApplication, QFile, QObject
from .types import AutoLabelingResult, DownloadCancelledError
from .model_storage import default_model_directory, resolve_model_directory
from anylabeling.config import get_config, get_work_directory
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.label_file import LabelFile, LabelFileError
from anylabeling.views.labeling import utils


class _ModelConfigLoader(yaml.SafeLoader):
    def resolve(self, kind, value, implicit):
        if self.yaml_path_resolvers:
            exact_paths = self.resolver_exact_paths[-1]
            if kind in exact_paths:
                return exact_paths[kind]
            if None in exact_paths:
                return exact_paths[None]
        return super().resolve(kind, value, implicit)


for _key in ("classes", "filter_classes"):
    _ModelConfigLoader.add_path_resolver(
        "tag:yaml.org,2002:str", [_key, None], str
    )
    _ModelConfigLoader.add_path_resolver("tag:yaml.org,2002:str", [_key], str)


def load_model_config(stream):
    """Load YAML while preserving class and filter names as strings."""
    return yaml.load(stream, Loader=_ModelConfigLoader)


def _check_model_worker(model_path):
    """Worker function to validate model in subprocess."""
    try:
        file_extension = os.path.splitext(model_path)[1].lower()
        if file_extension == ".onnx":
            import onnx

            onnx.checker.check_model(model_path)
        elif file_extension in [".pth", ".pt"]:
            import torch

            torch.load(model_path, map_location="cpu")
        else:
            raise ValueError(f"Unsupported model format: {file_extension}")
    except Exception as e:
        import sys

        print(f"Model check failed: {e}", file=sys.stderr)
        sys.exit(1)


def _validation_marker_path(model_path):
    return model_path + ".validated"


def _file_stamp(model_path):
    """Identity of a file: size + modification time (fork.78)."""

    stat = os.stat(model_path)
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def _read_validation_marker(model_path):
    try:
        with open(
            _validation_marker_path(model_path), encoding="utf-8"
        ) as handle:
            return handle.read().strip()
    except OSError:
        return None


def _write_validation_marker(model_path):
    marker = _validation_marker_path(model_path)
    temporary = marker + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_file_stamp(model_path))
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
        os.remove(_validation_marker_path(model_path))
    except OSError:
        pass


def is_validation_cached(model_path):
    """Whether the on-disk file still matches the cached validation."""

    if not os.path.isfile(model_path):
        return False
    cached = _read_validation_marker(model_path)
    if not cached:
        return False
    try:
        return cached == _file_stamp(model_path)
    except OSError:
        return False


def _run_check_subprocess(model_path, timeout):
    ctx = multiprocessing.get_context("spawn")
    p = ctx.Process(target=_check_model_worker, args=(model_path,))
    p.start()
    p.join(timeout)

    if p.exitcode == 0:
        return True
    elif p.exitcode is None:
        logger.warning(
            f"Model check timeout after {timeout}s for {model_path}"
        )
        p.terminate()
        p.join(1)
        if p.is_alive():
            p.kill()
            p.join()
        return False
    else:
        logger.warning(
            f"Model check failed with exit code {p.exitcode} for {model_path}"
        )
        return False


def safe_check_model(model_path, timeout=60, use_cache=True):
    """Safely check model integrity in subprocess to prevent crashes.

    The check reads the whole file (SAM3's three graphs total ~3.2 GB), so a
    successful result is cached next to the model as ``<file>.validated``
    holding ``size:mtime_ns``.  Any change to the file invalidates the cache
    (fork.78); pass ``use_cache=False`` to force a check.
    """

    if use_cache and is_validation_cached(model_path):
        logger.info(f"Model check cached: {model_path}")
        return True
    valid = _run_check_subprocess(model_path, timeout)
    if valid:
        _write_validation_marker(model_path)
    else:
        clear_validation_marker(model_path)
    return valid



class IncompleteDownloadError(Exception):
    """Raised when a download stops before the advertised byte count."""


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


class Model(QObject):
    BASE_DOWNLOAD_URL = (
        "https://github.com/CVHub520/X-AnyLabeling/releases/tag"
    )

    MAX_RETRIES = 2
    RETRY_DELAY = 3  # seconds
    DOWNLOAD_CHUNK_SIZE = 64 * 1024  # 64KB
    DOWNLOAD_TIMEOUT = 30  # seconds per connection/read

    class Meta(QObject):
        required_config_names = []
        widgets = ["button_run"]
        output_modes = {
            "rectangle": QCoreApplication.translate("Model", "Rectangle"),
        }
        default_output_mode = "rectangle"

    def __init__(self, model_config, on_message) -> None:
        super().__init__()
        self.on_message = on_message
        if isinstance(model_config, str):
            if not os.path.isfile(model_config):
                raise FileNotFoundError(
                    QCoreApplication.translate(
                        "Model", "Config file not found: {model_config}"
                    ).format(model_config=model_config)
                )
            with open(model_config, "r") as f:
                self.config = load_model_config(f)
        elif isinstance(model_config, dict):
            self.config = model_config
        else:
            raise ValueError(
                QCoreApplication.translate(
                    "Model", "Unknown config type: {type}"
                ).format(type=type(model_config))
            )
        self._cancel_event = self.config.pop("_cancel_event", None)
        self._on_progress = self.config.pop("_on_progress", None)
        self.check_missing_config(
            config_names=self.Meta.required_config_names,
            config=self.config,
        )
        self.output_mode = self.Meta.default_output_mode
        self._config = get_config()

    def get_required_widgets(self):
        """
        Get required widgets for showing in UI
        """
        return self.Meta.widgets

    @staticmethod
    def allow_migrate_data():
        """Check if the current env have write permissions"""
        work_dir = get_work_directory()
        old_model_path = os.path.join(work_dir, "anylabeling_data")
        new_model_path = os.path.join(work_dir, "xanylabeling_data")

        if os.path.exists(new_model_path) or not os.path.exists(
            old_model_path
        ):
            return True

        if not os.access(work_dir, os.W_OK):
            return False

        try:
            os.rename(old_model_path, new_model_path)
            return True
        except Exception as e:
            logger.error(f"An error occurred during data migration: {str(e)}")
            return False

    def _resolve_download_directory(self) -> str:
        """Return the directory where downloaded models are stored.

        A user configured ``model_directory`` always wins. Otherwise the
        default location is used, keeping the legacy ``anylabeling_data``
        folder when the old data could not be migrated.
        """
        work_dir = get_work_directory()
        if self._config.get("model_directory"):
            return resolve_model_directory(self._config, work_dir=work_dir)
        if self.allow_migrate_data():
            return default_model_directory(work_dir)
        legacy_directory = os.path.abspath(
            os.path.join(work_dir, "anylabeling_data", "models")
        )
        os.makedirs(legacy_directory, exist_ok=True)
        return legacy_directory

    def _check_cancelled(self):
        if self._cancel_event and self._cancel_event.is_set():
            raise DownloadCancelledError("Download cancelled by user")

    @staticmethod
    def _ensure_path_within_directory(path, directory):
        directory = pathlib.Path(directory).resolve()
        path = pathlib.Path(path).resolve()
        if path == directory or directory not in path.parents:
            raise ValueError(
                f"Model path must be within the model directory: {path}"
            )
        return str(path)

    @classmethod
    def _ensure_download_paths(cls, dest_path, directory):
        if directory is None:
            return dest_path, dest_path + ".part"
        dest_path = cls._ensure_path_within_directory(dest_path, directory)
        part_path = cls._ensure_path_within_directory(
            dest_path + ".part", directory
        )
        return dest_path, part_path

    def download_with_retry(
        self, url, dest_path, progress_callback, model_directory=None
    ):
        """Download a file with retries, cancellation and resume (fork.79).

        A partially written ``<dest>.part`` is kept on network errors and the
        next attempt resumes it with an HTTP ``Range`` request.  The sidecar
        ``<dest>.part.meta`` stores the ETag / Last-Modified / total size, so a
        changed remote file restarts from zero instead of silently mixing two
        versions.  Cancelling a download discards the partial file; running out
        of retries keeps it for the next load.
        """

        dest_path, part_path = self._ensure_download_paths(
            dest_path, model_directory
        )

        for attempt in range(self.MAX_RETRIES):
            try:
                if attempt > 0:
                    logger.warning(
                        f"Retry attempt {attempt + 1}/{self.MAX_RETRIES}"
                    )
                self._check_cancelled()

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
                response = urllib.request.urlopen(
                    request, timeout=self.DOWNLOAD_TIMEOUT
                )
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
                        self._check_cancelled()
                        chunk = response.read(self.DOWNLOAD_CHUNK_SIZE)
                        if not chunk:
                            break
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback:
                            progress_callback(downloaded, total_size)

                if total_size and downloaded < total_size:
                    raise IncompleteDownloadError(
                        f"Incomplete download: {downloaded}/{total_size} bytes"
                    )

                os.replace(part_path, dest_path)
                clear_part_meta(part_path)
                return True

            except DownloadCancelledError:
                self._discard_partial(part_path)
                raise

            except (URLError, socket.timeout, OSError) as error:
                self._retry_later(url, attempt, error)
                last_error = error

            except IncompleteDownloadError as error:
                logger.warning(str(error))
                self._retry_later(url, attempt, error)
                last_error = error

        raise last_error

    def _discard_partial(self, part_path):
        try:
            os.remove(part_path)
        except OSError:
            pass
        clear_part_meta(part_path)

    def _retry_later(self, url, attempt, error):
        """Sleep before the next attempt; raise when retries are exhausted."""

        if attempt >= self.MAX_RETRIES - 1:
            logger.warning(
                f"All download attempts failed ({self.MAX_RETRIES} tries)"
            )
            raise error
        delay = self.RETRY_DELAY * (attempt + 1)
        logger.warning(
            f"Connection failed, retrying in {delay}s... "
            f"(Attempt {attempt + 1}/{self.MAX_RETRIES} failed)"
        )
        self.on_message(
            f"Connection failed, retrying in {delay}s... "
            f"(Attempt {attempt + 1}/{self.MAX_RETRIES} failed)"
        )
        for _ in range(delay):
            self._check_cancelled()
            time.sleep(1)

    def locate_model_file(self, model_config, model_path_field_name):
        """Resolve the absolute path a model file should have (fork.79).

        Local configs must exist (a missing path raises, as before); remote
        configs return the destination inside the model directory, which may
        not exist yet.  This method never validates and never downloads, so a
        caller can decide on its own whether to validate, download or skip.
        """

        model_path = model_config[model_path_field_name]
        if not model_path.startswith(("http://", "https://")):
            model_abs_path = os.path.abspath(model_path)
            if os.path.exists(model_abs_path):
                return model_abs_path

            config_file_path = model_config["config_file"]
            config_folder = os.path.dirname(config_file_path)
            model_abs_path = os.path.abspath(
                os.path.join(config_folder, model_path)
            )
            if os.path.exists(model_abs_path):
                return model_abs_path

            raise FileNotFoundError(
                QCoreApplication.translate(
                    "Model", "Model path not found: {model_path}"
                ).format(model_path=model_path)
            )

        model_directory = self._resolve_download_directory()
        filename = os.path.basename(urlparse(model_path).path)
        model_abs_path = self._ensure_path_within_directory(
            os.path.join(model_directory, model_config["name"], filename),
            model_directory,
        )
        pathlib.Path(model_abs_path).parent.mkdir(
            parents=True, exist_ok=True
        )
        return model_abs_path

    def validate_model_file(self, model_path, use_cache=True):
        """Validate an existing model file; never downloads (fork.79)."""

        return safe_check_model(model_path, use_cache=use_cache)

    def download_model_file(self, url, dest_path, progress_callback=None):
        """Download ``url`` to ``dest_path``; no validation (fork.79)."""

        self.download_with_retry(url, dest_path, progress_callback)
        return dest_path

    def _quarantine_corrupt_file(self, model_abs_path):
        """Keep an invalid file as ``<file>.corrupt`` instead of deleting it."""

        corrupt = corrupt_path_for(model_abs_path)
        try:
            if os.path.exists(corrupt):
                os.remove(corrupt)
            os.replace(model_abs_path, corrupt)
            clear_validation_marker(model_abs_path)
            logger.warning(
                f"Model validation failed, kept the file as {corrupt}"
            )
            return corrupt
        except OSError as error:  # noqa: BLE001 - keep going, download anyway
            logger.error(f"Could not quarantine {model_abs_path}: {error}")
            return None

    def _resolve_download_url(self, model_config, url):
        """Map a registry URL to the configured mirror (unchanged logic)."""

        use_modelscope = False
        env_model_hub = os.getenv("XANYLABELING_MODEL_HUB")
        if env_model_hub == "modelscope":
            use_modelscope = True
        elif env_model_hub is None or env_model_hub == "":
            if self._config.get("model_hub") == "modelscope":
                use_modelscope = True
            elif (
                self._config.get("model_hub") is None
                or self._config.get("model_hub") == ""
            ):
                if self._config.get("language") == "zh_CN":
                    use_modelscope = True

        if not use_modelscope:
            return url
        model_type = model_config["name"].split("-")[0]
        model_name = os.path.basename(url)
        return (
            f"https://www.modelscope.cn/models/CVHub520/"
            f"{model_type}/resolve/master/{model_name}"
        )

    def get_model_abs_path(self, model_config, model_path_field_name):
        """Return a usable model file, validating or downloading as needed.

        Composition of :meth:`locate_model_file`,
        :meth:`validate_model_file` and :meth:`download_model_file`; the model
        classes keep calling only this method.
        """

        model_path = model_config[model_path_field_name]
        is_remote = model_path.startswith(("http://", "https://"))
        model_abs_path = self.locate_model_file(
            model_config, model_path_field_name
        )

        if os.path.exists(model_abs_path):
            if self.validate_model_file(model_abs_path):
                return model_abs_path
            logger.warning(
                f"Model validation failed: {model_abs_path}"
            )
            self._quarantine_corrupt_file(model_abs_path)
            if not is_remote:
                raise RuntimeError(
                    QCoreApplication.translate(
                        "Model", "Model file is not valid: {model_path}"
                    ).format(model_path=model_abs_path)
                )

        if not is_remote:
            raise FileNotFoundError(
                QCoreApplication.translate(
                    "Model", "Model path not found: {model_path}"
                ).format(model_path=model_path)
            )

        self.on_message(
            QCoreApplication.translate(
                "Model", "Downloading model from registry..."
            )
        )
        download_url = self._resolve_download_url(model_config, model_path)
        ellipsis_url = download_url
        if len(download_url) > 40:
            ellipsis_url = download_url[:20] + "..." + download_url[-20:]

        def _progress(downloaded, total_size):
            percent = int(downloaded * 100 / total_size) if total_size else 0
            self.on_message(
                QCoreApplication.translate(
                    "Model", "Downloading {download_url}: {percent}%"
                ).format(download_url=ellipsis_url, percent=percent)
            )
            if self._on_progress:
                self._on_progress(downloaded, total_size)

        model_directory = self._resolve_download_directory()
        self.download_model_file(
            download_url,
            self._ensure_path_within_directory(
                model_abs_path, model_directory
            ),
            _progress,
        )
        corrupt = corrupt_path_for(model_abs_path)
        if os.path.exists(corrupt):
            try:
                os.remove(corrupt)
            except OSError:
                pass
        return model_abs_path

    def check_missing_config(self, config_names, config):
        """
        Check if config has all required config names
        """
        for name in config_names:
            if name not in config:
                raise Exception(f"Missing config: {name}")

    @abstractmethod
    def predict_shapes(self, image, filename=None) -> AutoLabelingResult:
        """
        Predict image and return AnyLabeling shapes
        """
        raise NotImplementedError

    @abstractmethod
    def unload(self):
        """
        Unload memory
        """
        raise NotImplementedError

    @staticmethod
    def load_image_from_filename(filename):
        """Load image from labeling file and return image data and image path."""
        label_file = os.path.splitext(filename)[0] + ".json"
        if QFile.exists(label_file) and LabelFile.is_label_file(label_file):
            try:
                label_file = LabelFile(label_file)
            except LabelFileError as e:
                logger.error("Error reading {}: {}".format(label_file, e))
                return None, None
            image_data = label_file.image_data
        else:
            image_data = LabelFile.load_image_file(filename)
        image = utils.img_data_to_qimage(image_data, filename)
        if image.isNull():
            logger.error("Error reading {}".format(filename))
        return image

    def on_next_files_changed(self, next_files):
        """
        Handle next files changed. This function can preload next files
        and run inference to save time for user.
        """
        pass

    def set_output_mode(self, mode):
        """
        Set output mode
        """
        self.output_mode = mode
