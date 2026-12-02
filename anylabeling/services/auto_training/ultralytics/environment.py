"""Ultralytics binding of the shared training runtime (T15/D2).

The interpreter/payload/process machinery lives in
``services/training/runtime/environment.py``; this module only says where the
Ultralytics worker script is and what its frozen CLI command is called.  The
public names are kept so existing imports (``trainer.py``, ``exporter.py``, the
training dialog, tests) do not change.
"""

from __future__ import annotations

from ...training.runtime import environment as runtime

WORKER_RELATIVE_PATH = (
    "anylabeling/services/auto_training/ultralytics/worker.py"
)
WORKER_CLI_COMMAND = "training-worker"
WORKER_EVENT_PREFIX = runtime.WORKER_EVENT_PREFIX
WORKER_PROTOCOL_VERSION = runtime.WORKER_PROTOCOL_VERSION
WorkerScriptMissing = runtime.WorkerScriptMissing

get_default_training_python = runtime.get_default_training_python
expand_training_path = runtime.expand_training_path
resolve_training_python = runtime.resolve_training_python
create_worker_payload = runtime.create_worker_payload
get_worker_creation_flags = runtime.get_worker_creation_flags
parse_worker_output = runtime.parse_worker_output
terminate_process_tree = runtime.terminate_process_tree


def get_worker_script_path() -> str:
    return runtime.find_worker_script(
        WORKER_RELATIVE_PATH, __file__, description="Ultralytics worker"
    )


def resolve_training_data_directory(value: str | None) -> str:
    return runtime.resolve_training_data_directory(value, "ultralytics")


def prepare_training_data_directory(path: str) -> None:
    runtime.prepare_training_data_directory(path)


def build_worker_command(
    python_executable: str, payload_path: str
) -> list[str]:
    return runtime.build_worker_command(
        python_executable, get_worker_script_path(), payload_path
    )


def build_probe_command(
    python_executable: str,
    payload_path: str,
    external_environment: bool,
) -> list[str]:
    return runtime.build_probe_command(
        python_executable,
        payload_path,
        external_environment,
        get_worker_script_path(),
        WORKER_CLI_COMMAND,
    )


def build_worker_environment(auto_install_packages: bool) -> dict[str, str]:
    return runtime.build_worker_environment(
        {
            "YOLO_AUTOINSTALL": (
                "true" if auto_install_packages else "false"
            )
        }
    )


class EnvironmentManager(runtime.EnvironmentManager):
    def __init__(self) -> None:
        super().__init__(
            worker_script_path=get_worker_script_path,
            cli_command=WORKER_CLI_COMMAND,
        )


_environment_manager = EnvironmentManager()


def get_environment_manager() -> EnvironmentManager:
    return _environment_manager
