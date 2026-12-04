"""RF-DETR training process manager (T16).

A Qt object (signals) around the shared runtime: it builds the payload, starts
``rfdetr-worker`` (or ``python worker.py`` with a user-selected interpreter),
streams stdout events back as Qt signals and terminates the process tree on
stop.  The worker itself owns all ``rfdetr``/``torch`` imports, so the GUI
process never loads the training stack.
"""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Dict, Tuple

from PyQt6.QtCore import QObject, pyqtSignal

from ...training.runtime.environment import (
    build_app_worker_command,
    build_worker_environment,
    create_worker_payload,
    get_worker_creation_flags,
    handle_worker_output,
    terminate_process_tree,
)
from .config import validate_train_args
from .environment import get_worker_script_path

#: Same wire protocol as the Ultralytics training worker (plain JSON lines).
TRAINING_WORKER_EVENT_PREFIX = "__XANYLABELING_TRAIN_EVENT__="

_TERMINAL_EVENTS = frozenset(
    {"training_completed", "training_error", "export_completed"}
)


def build_training_worker_command(
    payload_path: str,
    python_executable=None,
    external=False,
):
    return build_app_worker_command(
        payload_path,
        "rfdetr-worker",
        script_path=get_worker_script_path() if external else None,
        python_executable=python_executable,
        external=external,
    )


class RFDETRTrainingManager(QObject):
    training_log = pyqtSignal(str)
    training_started = pyqtSignal(dict)
    training_completed = pyqtSignal(dict)
    training_error = pyqtSignal(str)
    training_stopped = pyqtSignal()
    export_completed = pyqtSignal(dict)
    training_metrics = pyqtSignal(dict)

    def __init__(self) -> None:
        super().__init__()
        self.process: subprocess.Popen | None = None
        self.is_training = False
        self.stop_event = threading.Event()
        self._terminal_seen = False
        self._action = ""

    # -- public API ----------------------------------------------------
    def start_training(
        self,
        train_args: Dict,
        python_executable=None,
        external: bool = False,
    ) -> Tuple[bool, str]:
        if self.is_training:
            return False, "Training is already running"

        problems = validate_train_args(train_args)
        if problems:
            return False, "\n".join(problems)

        payload_path = create_worker_payload(
            "train",
            args=dict(train_args),
            paths={"output_dir": train_args.get("output_dir", "")},
        )
        return self._spawn(
            "train",
            payload_path,
            python_executable=python_executable,
            external=external,
        )

    def start_export(
        self,
        class_name: str,
        weights: str,
        output_dir: str,
        python_executable=None,
        external: bool = False,
    ) -> Tuple[bool, str]:
        if self.is_training:
            return False, "Training is already running"
        if not weights or not os.path.isfile(weights):
            return False, "训练权重不存在，无法导出"

        payload_path = create_worker_payload(
            "export",
            args={"class_name": class_name, "weights": weights},
            paths={"output_dir": output_dir},
        )
        return self._spawn(
            "export",
            payload_path,
            python_executable=python_executable,
            external=external,
        )

    def stop_training(self, wait: bool = False) -> bool:
        if not self.is_training:
            return False
        self.stop_event.set()
        process = self.process
        if wait:
            terminate_process_tree(process)
            return True
        threading.Thread(
            target=terminate_process_tree, args=(process,), daemon=True
        ).start()
        return True

    # -- internals -----------------------------------------------------
    def _spawn(
        self,
        action: str,
        payload_path: str,
        python_executable=None,
        external: bool = False,
    ) -> Tuple[bool, str]:
        command = build_training_worker_command(
            payload_path,
            python_executable=python_executable,
            external=external,
        )
        try:
            self.stop_event.clear()
            self._terminal_seen = False
            self._action = action
            self.process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=build_worker_environment(),
                start_new_session=os.name != "nt",
                creationflags=get_worker_creation_flags(),
            )
        except Exception as error:  # noqa: BLE001 - reported to the UI
            try:
                os.remove(payload_path)
            except OSError:
                pass
            return False, f"Failed to start the worker: {error}"

        self.is_training = True
        self.training_started.emit({"action": action})
        threading.Thread(
            target=self._read_output, args=(self.process,), daemon=True
        ).start()
        return True, ""

    def _read_output(self, process):
        stream = process.stdout
        try:
            for raw_line in iter(stream.readline, b""):
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                terminal = handle_worker_output(
                    TRAINING_WORKER_EVENT_PREFIX,
                    line,
                    self._on_event,
                    terminal_events=_TERMINAL_EVENTS,
                )
                if terminal:
                    self._terminal_seen = True
        except Exception as error:  # noqa: BLE001 - keep the manager alive
            self.training_error.emit(f"读取训练输出失败：{error}")
        finally:
            try:
                stream.close()
            except Exception:
                pass
            process.wait()
            self.is_training = False
            if self.stop_event.is_set():
                self.training_stopped.emit()
            elif not self._terminal_seen:
                self.training_error.emit(
                    f"训练进程异常退出（代码 {process.returncode}）"
                )
            self.process = None

    def _on_event(self, event_type: str, data: dict) -> None:
        if event_type in ("training_log", "log", "message"):
            self.training_log.emit(str(data.get("message", "")))
        elif event_type == "training_completed":
            self.training_completed.emit(data)
        elif event_type == "export_completed":
            self.export_completed.emit(data)
        elif event_type == "training_metrics":
            self.training_metrics.emit(dict(data))
        elif event_type == "training_error":
            self.training_error.emit(str(data.get("error", "Training failed")))
        else:
            self.training_log.emit(
                f"[{event_type}] {data}" if data else event_type
            )
