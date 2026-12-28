"""Contract between the training shell and one framework's config page (T17).

The shell (:class:`views.training.training_window.TrainingWindow`) owns what is
identical for every framework: the data tab, the environment field and probe,
the log, the start/stop/export state machine and the auto-labeling registration
call.  A framework controller owns what differs: its config page, argument
collection/validation, its process manager, and how an exported model is turned
into an auto-labeling config.

Composition, not inheritance: the shell never imports a framework, and a
framework never imports another framework.  Adding a model family means adding
one controller + one menu entry.
"""

from PyQt6.QtWidgets import QWidget


#: Export format keys the shell knows how to label (T21), in selector order.
#: A framework controller advertises the subset it can produce through
#: :attr:`TrainingFrameworkController.export_formats`; the shell renders one
#: selector entry per key and passes the selected key to the controller as
#: ``export_format``.  Keys follow Ultralytics' ``model.export(format=...)``
#: names so the Ultralytics controller can advertise this tuple directly.
EXPORT_FORMAT_KEYS = (
    "onnx",
    "torchscript",
    "openvino",
    "engine",
    "coreml",
    "saved_model",
    "tflite",
    "edgetpu",
    "tfjs",
    "paddle",
    "mnn",
    "ncnn",
    "imx",
    "rknn",
)

#: Export format selected unless the framework declares another default.
DEFAULT_EXPORT_FORMAT = "onnx"


class TrainingFrameworkController:
    """Base class for one training framework (YOLO, RF-DETR, ...)."""

    #: Stable identifier used for settings and logs ("rfdetr").
    key = ""
    #: Window title; the shell prefixes nothing, the controller translates it.
    window_title = ""
    #: Button label for the export action ("Export ONNX").
    export_label = "Export"
    #: Format keys the framework can export, in selector order (T21).  The
    #: shell hides the selector when only one format is listed and passes the
    #: selected key to the export call as ``export_format``.
    export_formats: tuple[str, ...] = (DEFAULT_EXPORT_FORMAT,)
    #: Format preselected in the shell's selector.
    default_export_format = DEFAULT_EXPORT_FORMAT

    # -- configuration page -------------------------------------------
    def prepare_window(self, window) -> None:
        """Hook called before the shell builds its tabs (optional)."""

        return None

    def build_config_page(self, parent) -> QWidget:
        """Return the framework's config tab widget."""

        raise NotImplementedError

    def collect_args(self) -> dict:
        """Read the page into the arguments the worker receives."""

        raise NotImplementedError

    def validate_args(self, args: dict) -> list:
        """Return human-readable problems; empty means start."""

        return []

    # -- settings persistence -----------------------------------------
    def collect_settings(self) -> dict:
        """Values the shell persists next to the framework's data root."""

        return {}

    def apply_settings(self, settings: dict) -> None:
        """Restore values from :meth:`collect_settings` (may be empty)."""

        return None

    # -- configuration presets ----------------------------------------
    def collect_preset(self) -> dict:
        """Values written to an exported preset (defaults to settings)."""

        return self.collect_settings()

    def apply_preset(self, settings: dict) -> None:
        """Apply an imported preset (defaults to settings)."""

        self.apply_settings(settings)

    # -- run-artifact preview -----------------------------------------
    #: Whether the shell shows the thumbnail strip in the data tab.
    supports_preview = False

    def preview_images(self, limit: int = 6) -> list:
        """Images produced by the run (batch mosaics, curves, ...)."""

        return []

    # -- environment / process ----------------------------------------
    def default_python(self) -> str | None:
        return None

    def create_environment_manager(self):
        """Return an ``EnvironmentManager`` for the probe, or ``None``."""

        return None

    def create_manager(self):
        """Return the framework's QObject process manager."""

        raise NotImplementedError

    def expected_epochs(self, args: dict) -> int:
        """Total epochs for the KPI progress (0 when unknown)."""

        try:
            return max(0, int((args or {}).get("epochs") or 0))
        except (TypeError, ValueError):
            return 0

    def start(self, manager, args: dict, python: str | None, external: bool):
        """Start training; return ``(ok, message)``."""

        raise NotImplementedError

    def start_export(
        self, manager, args: dict, python: str | None, external: bool
    ):
        """Export the trained artifact; return ``(ok, message)``."""

        raise NotImplementedError

    # -- auto-labeling registration -----------------------------------
    def register_export(self, export_data: dict, args: dict) -> str:
        """Write the auto-labeling config for ``export_data``; return its path."""

        raise NotImplementedError
