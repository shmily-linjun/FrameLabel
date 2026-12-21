"""Logging formatter behaviour (fork.102)."""

import logging

from anylabeling.views.labeling.logger import ColoredFormatter


def test_colored_formatter_interpolates_lazy_arguments():
    record = logging.LogRecord(
        "xanylabeling",
        logging.INFO,
        __file__,
        1,
        "Image import backup: %s",
        ("E:/datasets/.backup/demo.db",),
        None,
    )
    text = ColoredFormatter("%(message2)s").format(record)
    assert "E:/datasets/.backup/demo.db" in text
    assert "%s" not in text
