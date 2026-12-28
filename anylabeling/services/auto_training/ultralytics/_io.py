"""JSON settings of the Ultralytics training dialog.

Only the dialog's own ``settings.json`` lives here; it is bound to
``trainer/ultralytics/settings.json`` through :func:`..config.get_settings_config_path`.
The format-neutral YAML helpers moved to
``anylabeling/services/training/dataset/io.py`` (P1a) so a second training
framework does not inherit this file.
"""

import json
import os
from typing import Any, Dict

from .config import get_settings_config_path


def ensure_config_dir():
    """
    Ensure the configuration directory exists, create it if it doesn't.
    """
    config_dir = os.path.dirname(get_settings_config_path())
    if not os.path.exists(config_dir):
        os.makedirs(config_dir)


def save_config(config: Dict[str, Any]) -> bool:
    """
    Save configuration dictionary to JSON file.

    Args:
        config: Dictionary containing configuration data

    Returns:
        bool: True if save successful, False otherwise
    """
    return save_config_to_file(config, get_settings_config_path())


def save_config_to_file(config: Dict[str, Any], file_path: str) -> bool:
    """Write a config dictionary to an explicit settings path (T23).

    Each training session owns its ``settings.json``; this helper writes that
    file while :func:`save_config` keeps the legacy base-root path.
    """

    try:
        config_dir = os.path.dirname(file_path)
        if config_dir and not os.path.exists(config_dir):
            os.makedirs(config_dir)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
        return True
    except Exception:
        return False


def load_config() -> Dict[str, Any]:
    """
    Load configuration from default JSON config file.

    Returns:
        Dict: Configuration dictionary if successful, empty dict otherwise
    """
    try:
        settings_config_path = get_settings_config_path()
        if os.path.exists(settings_config_path):
            with open(settings_config_path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def load_config_from_file(file_path: str) -> Dict[str, Any]:
    """
    Load configuration from specified JSON file.

    Args:
        file_path: Path to the JSON config file

    Returns:
        Dict: Configuration dictionary if successful, None otherwise
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None
