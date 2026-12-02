"""RF-DETR binding of the shared training runtime (T16).

Only the two framework-specific facts live here: where ``worker.py`` is and
which hidden CLI command the frozen app exposes.  Everything else (``Env``
resolution, payload, probe, process tree, event protocol) comes from
``services/training/runtime/environment.py``.
"""

from __future__ import annotations

from ...training.runtime import environment as runtime

WORKER_RELATIVE_PATH = "anylabeling/services/auto_training/rfdetr/worker.py"
WORKER_CLI_COMMAND = "rfdetr-worker"
WORKER_EVENT_PREFIX = runtime.WORKER_EVENT_PREFIX
WORKER_PROTOCOL_VERSION = runtime.WORKER_PROTOCOL_VERSION

get_default_training_python = runtime.get_default_training_python
expand_training_path = runtime.expand_training_path
resolve_training_python = runtime.resolve_training_python
create_worker_payload = runtime.create_worker_payload
get_worker_creation_flags = runtime.get_worker_creation_flags
parse_worker_output = runtime.parse_worker_output
terminate_process_tree = runtime.terminate_process_tree
build_worker_environment = runtime.build_worker_environment


def get_worker_script_path() -> str:
    return runtime.find_worker_script(
        WORKER_RELATIVE_PATH, __file__, description="RF-DETR worker"
    )


def resolve_training_data_directory(value: str | None) -> str:
    return runtime.resolve_training_data_directory(value, "rfdetr")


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


class EnvironmentManager(runtime.EnvironmentManager):
    def __init__(self) -> None:
        super().__init__(
            worker_script_path=get_worker_script_path,
            cli_command=WORKER_CLI_COMMAND,
        )


_environment_manager = EnvironmentManager()


def get_environment_manager() -> EnvironmentManager:
    return _environment_manager
