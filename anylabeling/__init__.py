from .app_info import __appdescription__, __appname__, __version__

__all__ = (
    "__version__",
    "__appname__",
    "__appdescription__",
    "checks",
    "convert",
    "list_supported_tasks",
    "SUPPORTED_TASKS",
)


def __getattr__(name):
    """Load CLI/check helpers lazily so importing ``app_info``/``core`` does
    not pull the view package (previously this made ``anylabeling`` itself
    part of a view/service import cycle)."""

    if name == "checks":
        from anylabeling.views.common.checks import run_checks

        value = run_checks
    elif name in ("SUPPORTED_TASKS", "convert", "list_supported_tasks"):
        from anylabeling.views.common import converter

        value = {
            "SUPPORTED_TASKS": converter.SUPPORTED_TASKS,
            "convert": converter.run_conversion,
            "list_supported_tasks": converter.list_supported_tasks,
        }[name]
    else:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}"
        )
    globals()[name] = value
    return value
