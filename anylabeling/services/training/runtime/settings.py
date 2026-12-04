"""Small JSON settings helpers shared by training frameworks (T17).

Ultralytics keeps its ``settings.json`` in
``services/auto_training/ultralytics/_io.py``; RF-DETR needs the same shape, so
the mechanics live here (Qt-free) and each framework only decides the path and
the keys.
"""

import json
import os


def load_training_settings(path):
    """Read a JSON object; return ``{}`` on any problem."""

    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_training_settings(path, values):
    """Atomically write a JSON object; never raise."""

    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(values, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
        return True
    except OSError:
        return False
