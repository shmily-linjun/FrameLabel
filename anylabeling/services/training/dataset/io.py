"""YAML reading/writing shared by the dataset readers and the staging code.

The JSON settings helpers of the Ultralytics dialog stay with that framework
(``services/auto_training/ultralytics/_io.py``), because they are bound to the
``trainer/ultralytics/settings.json`` path.  Only the format-neutral YAML part
lives here, so a second training framework does not inherit Ultralytics'
settings file.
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
