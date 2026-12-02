"""Validation and package helpers of the Ultralytics training window.

Only the checks the window still performs live here:

* ``validate_basic_config()`` — project/name/model/data are filled in and the
  run directory is new;
* ``install_packages_with_timeout()`` — used by the export path to install an
  export backend on request.

The former task/class-index/data-file validators (``validate_classes()``,
``validate_data_file()``, ``validate_task_requirements()``) were removed on
2026-12-02: they belonged to the pre-fork.63 "image list -> dataset" flow and
had no production caller.  See ``CHANGELOG-fork.md`` fork.79 §11.
"""

import os
import subprocess
import sys
from typing import Dict, Tuple, Union


def validate_basic_config(
    config: Dict, allow_model_name: bool = False
) -> Tuple[Union[bool, str], str]:
    """Validate basic training configuration

    Args:
        config: Training configuration dictionary

    Returns:
        Tuple of (is_valid_or_status, error_message_or_path)
        - (True, "") - validation passed
        - (False, error_message) - validation failed
        - ("directory_exists", directory_path) - directory exists, needs user confirmation
    """
    basic = config.get("basic", {})

    if not basic.get("project", "").strip():
        return False, "Project field is required"

    if not basic.get("name", "").strip():
        return False, "Name field is required"

    save_dir = os.path.join(basic["project"], basic["name"])
    if os.path.exists(save_dir):
        return "directory_exists", save_dir

    model_path = basic.get("model", "").strip()
    is_bare_model_name = (
        allow_model_name
        and os.path.basename(model_path) == model_path
        and model_path.lower().endswith(".pt")
    )
    if not model_path or (
        not os.path.exists(model_path) and not is_bare_model_name
    ):
        return False, "Valid model file is required"

    data_path = basic.get("data", "").strip()
    if not data_path or not os.path.exists(data_path):
        return False, "Valid data file is required"

    return True, ""


def install_packages_with_timeout(packages, timeout=30):
    cmd = [sys.executable, "-m", "pip", "install"] + packages

    try:
        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )

        stdout, stderr = process.communicate(timeout=timeout)
        return process.returncode == 0, stdout, stderr

    except subprocess.TimeoutExpired:
        process.kill()
        return False, "", "Installation timed out"
    except Exception as e:
        return False, "", str(e)
