"""Framework-neutral training runtime (T15/D2).

The training window starts a *separate Python process* for every framework:
the app process cannot import torch reliably, must not die with a CUDA crash,
and must be able to run against a user-selected interpreter (the ``Env``
field).  This module owns that machinery once:

* interpreter / path resolution and the ``Env`` default;
* the JSON payload handed to the worker (``version/action/args/paths/options``);
* how to launch the worker (script path + CLI command when frozen);
* the stdout event protocol (``__XANYLABELING_WORKER_EVENT__=`` lines);
* the probe (environment detection) manager and process-tree termination.

A framework binds it in a few lines: see
``services/auto_training/ultralytics/environment.py``.  Nothing here imports
Ultralytics, RF-DETR, Qt or a translation function.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from typing import Any, Callable

from anylabeling.config import get_work_directory

WORKER_EVENT_PREFIX = "__XANYLABELING_WORKER_EVENT__="
WORKER_PROTOCOL_VERSION = 1


class WorkerScriptMissing(FileNotFoundError):
    """The framework's worker script could not be located."""


def get_default_training_python() -> str | None:
    return None if getattr(sys, "frozen", False) else sys.executable


def expand_training_path(value: str, base_directory: str | None = None) -> str:
    expanded = os.path.expandvars(value.strip())
    expanded = re.sub(
        r"%([^%]+)%",
        lambda match: os.environ.get(match.group(1), match.group(0)),
        expanded,
    )
    expanded = os.path.expanduser(expanded)
    if not os.path.isabs(expanded):
        expanded = os.path.join(
            base_directory or get_work_directory(), expanded
        )
    return os.path.abspath(expanded)


def resolve_training_python(value: str | None) -> str:
    if not value:
        return sys.executable
    return expand_training_path(value)


def resolve_training_data_directory(
    value: str | None, framework: str
) -> str:
    """Return the framework's data root (``<work>/xanylabeling_data/trainer/<f>``)."""

    if value:
        return expand_training_path(value)
    return os.path.join(
        get_work_directory(), "xanylabeling_data", "trainer", framework
    )


def prepare_training_data_directory(path: str) -> None:
    for directory in ("datasets", "weights", "runs"):
        os.makedirs(os.path.join(path, directory), exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path):
        pass


def find_worker_script(
    relative_path: str, module_file: str, description: str = "worker"
) -> str:
    """Locate a worker script next to ``module_file`` or inside the bundle."""

    relative = Path(relative_path)
    candidates = []
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.append(Path(bundle_root) / relative)
    candidates.append(Path(module_file).resolve().with_name(relative.name))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise WorkerScriptMissing(
        f"The bundled {description} script was not found"
    )


def create_worker_payload(
    action: str,
    args: dict[str, Any] | None = None,
    paths: dict[str, str] | None = None,
    options: dict[str, Any] | None = None,
) -> str:
    payload = {
        "version": WORKER_PROTOCOL_VERSION,
        "action": action,
        "args": args or {},
        "paths": paths or {},
        "options": options or {},
    }
    fd, payload_path = tempfile.mkstemp(
        prefix="xanylabeling-worker-", suffix=".json"
    )
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False)
    return payload_path


def build_worker_command(
    python_executable: str, script_path: str, payload_path: str
) -> list[str]:
    return [python_executable, "-u", script_path, payload_path]


def build_probe_command(
    python_executable: str,
    payload_path: str,
    external_environment: bool,
    script_path: str,
    cli_command: str,
) -> list[str]:
    """Build the probe command; frozen builds go through the app's CLI."""

    if not external_environment and getattr(sys, "frozen", False):
        return [
            sys.executable,
            "--work-dir",
            get_work_directory(),
            cli_command,
            "--payload",
            payload_path,
        ]
    return build_worker_command(python_executable, script_path, payload_path)


def build_worker_environment(
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update({key: str(value) for key, value in extra.items()})
    return env


def get_worker_creation_flags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
        subprocess, "CREATE_NO_WINDOW", 0
    )


def parse_worker_output(
    output: str,
    notify_callbacks: Callable[[str, dict], None],
    plain_log_event: str = "training_log",
) -> bool:
    cleaned_output = output.strip()
    if not cleaned_output:
        return False
    if not cleaned_output.startswith(WORKER_EVENT_PREFIX):
        notify_callbacks(plain_log_event, {"message": cleaned_output})
        return False
    payload_text = cleaned_output[len(WORKER_EVENT_PREFIX) :]
    try:
        payload = json.loads(payload_text)
    except json.JSONDecodeError:
        notify_callbacks(plain_log_event, {"message": cleaned_output})
        return False
    if payload.get("version") != WORKER_PROTOCOL_VERSION:
        notify_callbacks(
            "environment_error",
            {
                "error": "Unsupported worker protocol",
                "error_type": "protocol_error",
            },
        )
        return True
    event_type = payload.pop("event", "")
    payload.pop("version", None)
    if not event_type:
        return False
    notify_callbacks(event_type, payload)
    return (
        event_type == "environment_detected"
        or event_type.endswith("_completed")
        or event_type.endswith("_error")
    )


def build_app_worker_command(
    payload_path: str,
    cli_command: str,
    script_path: str | None = None,
    python_executable: str | None = None,
    external: bool = False,
    app_module: str = "anylabeling.app",
) -> list[str]:
    """Launch a worker through the app CLI, or through an external interpreter.

    The frozen build and the development run both go through ``app.py`` (the
    hidden ``<cli_command> --payload`` sub-command); ``external=True`` runs the
    framework's worker script with the user-selected interpreter instead.
    """

    if external:
        if not script_path:
            raise ValueError("An external worker requires a script path")
        return build_worker_command(
            resolve_training_python(python_executable),
            script_path,
            payload_path,
        )
    if getattr(sys, "frozen", False):
        return [
            sys.executable,
            "--work-dir",
            get_work_directory(),
            cli_command,
            "--payload",
            payload_path,
        ]
    return [
        sys.executable,
        "-m",
        app_module,
        "--work-dir",
        get_work_directory(),
        cli_command,
        "--payload",
        payload_path,
    ]


def emit_worker_event(
    event_type: str,
    prefix: str,
    output_stream=None,
    **data: Any,
) -> None:
    payload = {"event": event_type}
    payload.update(data)
    stream = output_stream or sys.__stdout__ or sys.stdout
    stream.write(f"{prefix}{json.dumps(payload, ensure_ascii=False)}\n")
    stream.flush()


def handle_worker_output(
    prefix: str,
    output: str,
    notify_callbacks: Callable[[str, dict], None],
    terminal_events: frozenset[str] = frozenset(),
    log_event: str = "training_log",
) -> bool:
    """Parse one stdout line and return whether it ends the run."""

    cleaned_output = output.strip()
    if not cleaned_output:
        return False
    if not cleaned_output.startswith(prefix):
        notify_callbacks(log_event, {"message": cleaned_output})
        return False
    payload_text = cleaned_output[len(prefix) :]
    try:
        payload = json.loads(payload_text)
    except json.JSONDecodeError:
        notify_callbacks(log_event, {"message": cleaned_output})
        return False
    event_type = payload.pop("event", "")
    if not event_type:
        return False
    notify_callbacks(event_type, payload)
    return event_type in terminal_events


def terminate_process_tree(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except OSError:
        process.kill()


class EnvironmentManager:
    """Run the framework's ``probe`` action and report its events.

    The framework supplies how to find its worker script and which CLI command
    the frozen app exposes; everything else is shared.
    """

    def __init__(
        self,
        worker_script_path: Callable[[], str],
        cli_command: str = "training-worker",
        extra_environment: dict | None = None,
    ) -> None:
        self.callbacks: list[Callable[[str, dict], None]] = []
        self._worker_script_path = worker_script_path
        self._cli_command = cli_command
        self._extra_environment = dict(extra_environment or {})
        self._process: subprocess.Popen | None = None
        self._request_id: str | None = None
        self._lock = threading.Lock()

    def notify_callbacks(self, event_type: str, data: dict) -> None:
        for callback in self.callbacks:
            try:
                callback(event_type, data)
            except Exception:
                pass

    def probe(
        self,
        python_executable: str,
        auto_install_packages: bool = True,
        timeout: float = 30,
        external_environment: bool = False,
    ) -> str:
        request_id = uuid.uuid4().hex
        with self._lock:
            previous_process = self._process
            self._request_id = request_id
        if previous_process is not None:
            threading.Thread(
                target=terminate_process_tree,
                args=(previous_process,),
                daemon=True,
            ).start()
        payload_path = create_worker_payload("probe")

        def run_probe() -> None:
            try:
                command = build_probe_command(
                    python_executable,
                    payload_path,
                    external_environment,
                    self._worker_script_path(),
                    self._cli_command,
                )
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env=build_worker_environment(self._extra_environment),
                    start_new_session=os.name != "nt",
                    creationflags=get_worker_creation_flags(),
                )
                with self._lock:
                    if self._request_id != request_id:
                        terminate_process_tree(process)
                        return
                    self._process = process
                try:
                    output, _ = process.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    terminate_process_tree(process)
                    self._notify_current(
                        request_id,
                        "environment_error",
                        {
                            "error": f"Environment detection timed out after {timeout:g} seconds",
                            "error_type": "probe_timeout",
                        },
                    )
                    return
                terminal_event_seen = False
                diagnostic_lines = []
                for line in output.decode(
                    "utf-8", errors="replace"
                ).splitlines():
                    if line.strip() and not line.strip().startswith(
                        WORKER_EVENT_PREFIX
                    ):
                        diagnostic_lines.append(line.strip())
                        diagnostic_lines = diagnostic_lines[-20:]
                    terminal_event_seen = (
                        parse_worker_output(
                            line,
                            lambda event, data: self._notify_current(
                                request_id, event, data
                            ),
                        )
                        or terminal_event_seen
                    )
                if process.returncode and not terminal_event_seen:
                    self._notify_current(
                        request_id,
                        "environment_error",
                        {
                            "error": f"Environment process exited with code {process.returncode}",
                            "error_type": "process_exit",
                            "details": "\n".join(diagnostic_lines),
                        },
                    )
                elif not terminal_event_seen:
                    self._notify_current(
                        request_id,
                        "environment_error",
                        {
                            "error": "Environment process returned no result",
                            "error_type": "invalid_output",
                        },
                    )
            except Exception as exc:
                error_type = (
                    "worker_missing"
                    if isinstance(exc, WorkerScriptMissing)
                    else "python_start_failed"
                )
                self._notify_current(
                    request_id,
                    "environment_error",
                    {
                        "error": (
                            f"Failed to start training Python "
                            f"'{python_executable}': {exc}"
                        ),
                        "error_type": error_type,
                    },
                )
            finally:
                try:
                    os.remove(payload_path)
                except OSError:
                    pass
                with self._lock:
                    if self._request_id == request_id:
                        self._process = None

        threading.Thread(target=run_probe, daemon=True).start()
        return request_id

    def _notify_current(
        self, request_id: str, event_type: str, data: dict
    ) -> None:
        with self._lock:
            if self._request_id != request_id:
                return
        self.notify_callbacks(event_type, data)

    def cancel(self) -> None:
        with self._lock:
            process = self._process
            self._request_id = None
        if process is not None:
            threading.Thread(
                target=terminate_process_tree,
                args=(process,),
                daemon=True,
            ).start()
