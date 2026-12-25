"""DeviceManager now lives in the Qt-free backend; keep import compatibility."""
from anylabeling.core.device_manager import (  # noqa: F401
    DeviceManager,
    DeviceType,
    device_manager,
    get_preferred_device,
)
__all__ = ["DeviceManager", "DeviceType", "device_manager", "get_preferred_device"]
