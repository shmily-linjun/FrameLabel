import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import threading
import traceback
from pathlib import Path
from typing import Dict, Tuple
from urllib.parse import urlparse

from ...models.artifacts import download_with_resume, ensure_asset_validated

from .config import get_settings_config_path, get_trainer_root_dir
from .environment import (
    WORKER_EVENT_PREFIX,
    build_worker_environment,
    create_worker_payload,
    get_worker_creation_flags,
    get_worker_script_path,
    parse_worker_output,
    terminate_process_tree,
)
from ...training.runtime.environment import (
    build_app_worker_command,
    emit_worker_event,
    handle_worker_output,
)

TRAINING_WORKER_EVENT_PREFIX = "__XANYLABELING_TRAIN_EVENT__="






class TrainingManager:
    """Run one Ultralytics training process.

    The UI creates one manager per training window (T23) with that window's
    session ``data_directory``; the module-level singleton returned by
    :func:`get_training_manager` remains for external/legacy callers and falls
    back to the shared trainer root.
    """

    def __init__(self, data_directory="", settings_path=""):
        #: Session root used for the worker's ``data_directory`` payload path.
        #: Empty means the shared base root (legacy singleton behaviour).
        self.data_directory = data_directory or ""
        #: Session settings file copied into the run directory; empty means
        #: the historical base ``settings.json``.
        self.settings_path = settings_path or ""
        self.training_process = None
        self.is_training = False
        self.callbacks = []
        self.total_epochs = 100
        self.stop_event = threading.Event()
        self.python_executable = None
        self.auto_install_packages = True
        self.external_environment = False

    def configure_environment(
        self,
        python_executable=None,
        auto_install_packages=True,
    ):
        self.python_executable = python_executable
        self.auto_install_packages = bool(auto_install_packages)
        self.external_environment = bool(python_executable)

    def notify_callbacks(self, event_type: str, data: dict):
        for callback in self.callbacks:
            try:
                callback(event_type, data)
            except Exception:
                pass

    def _create_payload(self, train_args: Dict) -> str:
        if not self.external_environment:
            return create_training_payload(train_args)
        return create_worker_payload(
            "train",
            args=train_args,
            paths={
                "data_directory": (
                    self.data_directory or get_trainer_root_dir()
                ),
                "weights_directory": get_training_weights_dir(),
            },
            options={"auto_install_packages": self.auto_install_packages},
        )

    def _run_training(self, payload_path: str) -> None:
        try:
            if self.stop_event.is_set():
                self.is_training = False
                return
            if not self.external_environment:
                self.notify_callbacks(
                    "training_started",
                    {"total_epochs": self.total_epochs},
                )
            self.training_process = subprocess.Popen(
                build_training_worker_command(
                    payload_path,
                    python_executable=self.python_executable,
                    external=self.external_environment,
                ),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=build_training_worker_env(self.auto_install_packages),
                preexec_fn=os.setsid if os.name != "nt" else None,
                creationflags=get_worker_creation_flags(),
            )
            terminal_event_seen = False
            output_handler = (
                parse_worker_output
                if self.external_environment
                else handle_training_worker_output
            )
            if self.training_process.stdout is None:
                raise RuntimeError("Training process output is unavailable")

            while True:
                if self.stop_event.is_set():
                    terminate_process_tree(self.training_process)
                    self.is_training = False
                    self.notify_callbacks("training_stopped", {})
                    return

                output = self.training_process.stdout.readline()
                if self.stop_event.is_set():
                    terminate_process_tree(self.training_process)
                    self.is_training = False
                    self.notify_callbacks("training_stopped", {})
                    return
                if output == "" and self.training_process.poll() is not None:
                    break
                if not output:
                    continue
                if output_handler(output, self.notify_callbacks):
                    terminal_event_seen = True

            return_code = self.training_process.poll()
            self.is_training = False
            if terminal_event_seen:
                return
            if return_code == 0:
                self.notify_callbacks(
                    "training_completed",
                    {"results": "Training completed successfully"},
                )
            else:
                self.notify_callbacks(
                    "training_error",
                    {
                        "error": (
                            f"Training process exited with code {return_code}"
                        )
                    },
                )
        except Exception as exc:
            self.is_training = False
            if self.stop_event.is_set():
                self.notify_callbacks("training_stopped", {})
            else:
                self.notify_callbacks("training_error", {"error": str(exc)})
        finally:
            self.training_process = None
            try:
                os.remove(payload_path)
            except OSError:
                pass

    def _save_settings_config(self, train_args: Dict) -> None:
        save_path = os.path.join(train_args["project"], train_args["name"])
        save_file = os.path.join(save_path, "settings.json")
        while (
            self.is_training
            and not self.stop_event.is_set()
            and not os.path.exists(save_path)
        ):
            time.sleep(1)
        source = self.settings_path or get_settings_config_path()
        if os.path.exists(save_path) and os.path.isfile(source):
            shutil.copy2(source, save_file)

    def start_training(self, train_args: Dict) -> Tuple[bool, str]:
        if self.is_training:
            return False, "Training is already in progress"

        try:
            self.total_epochs = train_args.get("epochs", 100)
            self.stop_event.clear()
            self.is_training = True
            payload_path = self._create_payload(train_args)
            training_thread = threading.Thread(
                target=self._run_training,
                args=(payload_path,),
            )
            training_thread.daemon = True
            training_thread.start()

            config_thread = threading.Thread(
                target=self._save_settings_config,
                args=(train_args,),
            )
            config_thread.daemon = True
            config_thread.start()

            return True, "Training started successfully"

        except Exception as e:
            self.is_training = False
            return False, f"Failed to start training: {str(e)}"

    def start_training_mp(self, train_args: Dict) -> Tuple[bool, str]:
        return self.start_training(train_args)

    def stop_training(self, wait: bool = False) -> bool:
        if not self.is_training:
            return False

        try:
            self.stop_event.set()
            if wait:
                terminate_process_tree(self.training_process)
                return True
            threading.Thread(
                target=terminate_process_tree,
                args=(self.training_process,),
                daemon=True,
            ).start()
            return True
        except Exception:
            return False


class TrainingWorkerLogStream:
    def __init__(self, output_stream):
        self._buffer = ""
        self._output_stream = output_stream

    def write(self, text):
        if not text:
            return

        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.strip()
            if line:
                emit_training_worker_event(
                    "training_log",
                    message=line,
                    output_stream=self._output_stream,
                )

    def flush(self):
        line = self._buffer.strip()
        if line:
            emit_training_worker_event(
                "training_log",
                message=line,
                output_stream=self._output_stream,
            )
        self._buffer = ""


def build_training_worker_env(auto_install_packages=True):
    return build_worker_environment(auto_install_packages)


def build_training_worker_command(
    payload_path: str,
    python_executable=None,
    external=False,
):
    """Launch the training worker; the launch rules live in the runtime."""

    return build_app_worker_command(
        payload_path,
        "train-worker",
        script_path=get_worker_script_path() if external else None,
        python_executable=python_executable,
        external=external,
    )


def create_training_payload(train_args: Dict) -> str:
    payload_train_args = dict(train_args)
    payload_train_args["model"] = resolve_training_model_path(
        payload_train_args["model"]
    )
    fd, payload_path = tempfile.mkstemp(
        prefix="xanylabeling-train-", suffix=".json"
    )
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(payload_train_args, f, ensure_ascii=False)
    return payload_path


def emit_training_worker_event(event_type: str, output_stream=None, **data):
    emit_worker_event(
        event_type,
        TRAINING_WORKER_EVENT_PREFIX,
        output_stream=output_stream,
        **data,
    )


def handle_training_worker_output(output: str, notify_callbacks) -> bool:
    cleaned_output = (output or "").strip()
    if cleaned_output.startswith(WORKER_EVENT_PREFIX):
        # The worker emits the versioned protocol; the frozen/local launch path
        # historically used the training prefix, so accept both.
        return parse_worker_output(output, notify_callbacks)
    return handle_worker_output(
        TRAINING_WORKER_EVENT_PREFIX,
        output,
        notify_callbacks,
        terminal_events=frozenset({"training_completed", "training_error"}),
    )


def get_training_weights_dir() -> str:
    return os.path.join(get_trainer_root_dir(), "weights")


def resolve_training_model_path(model):
    """Resolve a training base weight to a local file (T15).

    ``http(s)://`` URLs and bare ``*.pt`` names are cached under
    ``<trainer>/weights``; both go through the shared artifact helpers so a
    flaky network resumes instead of restarting, and a non-empty stamp is
    recorded (A1: byte count + ``size:mtime`` marker, never ``torch.load``).
    Local paths are only checked for being non-empty.
    """

    if not isinstance(model, str):
        return model

    model_path = Path(model)
    weights_dir = Path(get_training_weights_dir())

    if model.startswith(("http://", "https://")):
        weights_dir.mkdir(parents=True, exist_ok=True)
        cached_model_path = weights_dir / os.path.basename(urlparse(model).path)
        if ensure_asset_validated(str(cached_model_path)):
            return str(cached_model_path)
        download_with_resume(model, str(cached_model_path))
        if not ensure_asset_validated(str(cached_model_path)):
            raise ValueError(
                f"Downloaded model is empty: {cached_model_path}"
            )
        return str(cached_model_path)

    if (
        model_path.is_absolute()
        or model_path.parent != Path(".")
        or model_path.suffix.lower() != ".pt"
    ):
        if os.path.isfile(model) and os.path.getsize(model) == 0:
            raise ValueError(f"Model file is empty: {model}")
        return model

    weights_dir.mkdir(parents=True, exist_ok=True)
    cached_model_path = weights_dir / model_path.name
    if ensure_asset_validated(str(cached_model_path)):
        return str(cached_model_path)

    from ultralytics.utils.downloads import attempt_download_asset

    resolved = attempt_download_asset(str(cached_model_path))
    if not ensure_asset_validated(str(resolved)):
        raise ValueError(f"Downloaded model is empty: {resolved}")
    return resolved


def run_training_worker_command(args):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    with open(args.payload, "r", encoding="utf-8") as f:
        train_args = json.load(f)

    old_stdout = sys.stdout
    old_stderr = sys.stderr
    log_stream = TrainingWorkerLogStream(old_stdout)

    try:
        sys.stdout = log_stream
        sys.stderr = log_stream

        import matplotlib

        matplotlib.use("Agg")

        from ultralytics import YOLO

        model = YOLO(train_args.pop("model"))
        train_args["verbose"] = False
        train_args["show"] = False
        model.train(**train_args)
    except Exception as e:
        log_stream.flush()
        emit_training_worker_event(
            "training_error",
            error=str(e),
            traceback=traceback.format_exc(),
            output_stream=old_stdout,
        )
        raise SystemExit(1) from e
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr

    emit_training_worker_event(
        "training_completed",
        results="Training completed successfully",
        output_stream=old_stdout,
    )


_training_manager = TrainingManager()


def get_training_manager() -> TrainingManager:
    """Legacy process-wide manager; UI windows never share it (T23)."""

    return _training_manager
