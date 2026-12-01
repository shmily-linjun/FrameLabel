"""YAML reading/writing shared by every dataset format.

Moved out of ``services/training/dataset/io.py`` in P1b: YAML is a format
concern, not a training-kernel concern, and ``services/formats/yolo.py`` needs
it to read ``names``.  The Ultralytics dialog's ``settings.json`` helpers stay
in ``services/auto_training/ultralytics/_io.py`` because they are bound to that
framework's settings path.
"""

import yaml
from typing import Any, Dict


def save_yaml_config(config: Dict[str, Any], file_path: str) -> bool:
    """Write ``config`` as YAML; return False instead of raising."""

    try:
        with open(file_path, "w", encoding="utf-8") as f:
            yaml.dump(config, f, default_flow_style=False)
        return True
    except Exception:
        return False


def load_yaml_config(file_path: str) -> Dict[str, Any]:
    """Read a YAML file, tolerating the usual encodings; None on failure."""

    try:
        with open(file_path, "rb") as f:
            content = f.read()
    except OSError:
        return None

    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return yaml.safe_load(content.decode(encoding))
        except UnicodeDecodeError:
            continue
        except yaml.YAMLError:
            return None
    return None
