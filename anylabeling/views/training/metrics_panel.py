"""Training monitor panel shared by every framework (T19).

Layout of the "Train" tab:

* KPI strip: epoch/progress, latest loss, best mAP (and its epoch), learning
  rate, speed and elapsed time;
* two line charts (loss, mAP) fed by the framework-neutral metrics contract;
* a log panel with a level filter (default: everything), plus a pinned "latest
  error" line so a failure is never lost in the scrollback.

The panel knows nothing about YOLO/RF-DETR: it consumes
``{"event": "training_metrics", "epoch": ..., "metrics": {...}}`` payloads and
plain log lines.
"""

import re

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from anylabeling.views.common.charts import LineChart
from anylabeling.views.labeling.utils.style import (
    FONT_LARGE,
    FONT_SMALL,
    qss_font,
)
from anylabeling.views.labeling.utils.theme import get_theme

from ...services.training.runtime.metrics import MetricsAggregator

_WARNING_RE = re.compile(
    r"\b(warning|warn|error|traceback|exception|failed|failure)\b"
    r"|警告|错误|失败",
    re.IGNORECASE,
)
_ERROR_RE = re.compile(
    r"\b(error|traceback|exception|failed|failure)\b|错误|失败",
    re.IGNORECASE,
)


class TrainingMetricsPanel(QWidget):
    """KPI + charts + filtered log for one training run."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.aggregator = MetricsAggregator()
        self._log_lines = []
        self._errors = []
        self._dirty = False
        self._log_epoch = 0
        self._log_total = 0
        self._finished = False
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1000)
        self._refresh_timer.timeout.connect(self._refresh_if_dirty)
        self._refresh_timer.start()
        self._build_ui()

    # -- UI ------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        kpi = QGridLayout()
        kpi.setHorizontalSpacing(18)
        self._kpi_values = {}
        for column, (key, caption) in enumerate(
            (
                ("epoch", self.tr("Epoch")),
                ("loss", self.tr("Loss")),
                ("map", self.tr("Best mAP")),
                ("lr", self.tr("Learning rate")),
                ("speed", self.tr("Speed")),
                ("elapsed", self.tr("Elapsed")),
            )
        ):
            caption_label = QLabel(caption)
            caption_label.setStyleSheet(qss_font(FONT_SMALL))
            value_label = QLabel("-")
            value_label.setStyleSheet(qss_font(FONT_LARGE))
            kpi.addWidget(caption_label, 0, column)
            kpi.addWidget(value_label, 1, column)
            self._kpi_values[key] = value_label
        layout.addLayout(kpi)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("trainingProgressBar")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel(self.tr("Ready"))
        self.status_label.setStyleSheet(qss_font(FONT_SMALL))
        layout.addWidget(self.status_label)

        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(qss_font(FONT_SMALL))
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        charts = QHBoxLayout()
        self.loss_chart = LineChart(
            self,
            title=self.tr("Loss"),
            empty_hint=self.tr("No metrics yet"),
        )
        self.map_chart = LineChart(
            self,
            title=self.tr("mAP"),
            empty_hint=self.tr("No metrics yet"),
        )
        charts.addWidget(self.loss_chart, 1)
        charts.addWidget(self.map_chart, 1)
        layout.addLayout(charts, 2)

        log_header = QHBoxLayout()
        log_header.addWidget(QLabel(self.tr("Log")))
        log_header.addStretch(1)
        self.log_filter = QComboBox()
        self.log_filter.addItem(self.tr("All"), "all")
        self.log_filter.addItem(self.tr("Warnings and errors"), "warn")
        self.log_filter.addItem(self.tr("Errors only"), "error")
        self.log_filter.currentIndexChanged.connect(self._render_log)
        log_header.addWidget(self.log_filter)
        layout.addLayout(log_header)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setStyleSheet(qss_font(FONT_SMALL))
        layout.addWidget(self.log_view, 2)

    # -- state ---------------------------------------------------------
    def clear(self):
        self.aggregator.clear()
        self._log_lines = []
        self._errors = []
        self._dirty = False
        self._log_epoch = 0
        self._log_total = 0
        self._finished = False
        self._set_progress_style(False)
        self.progress_bar.setValue(0)
        self.log_view.clear()
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.loss_chart.clear()
        self.map_chart.clear()
        for value in self._kpi_values.values():
            value.setText("-")

    def set_total_epochs(self, total):
        try:
            self.aggregator.total_epochs = max(0, int(total))
        except (TypeError, ValueError):
            self.aggregator.total_epochs = 0
        self._dirty = True

    def set_status(self, text):
        self.status_label.setText(text or "")

    def ingest(self, data):
        """Feed one ``training_metrics`` payload."""

        if self.aggregator.ingest(data):
            self._dirty = True

    def append_log(self, message):
        text = str(message or "").rstrip()
        if not text:
            return
        self._log_lines.extend(text.splitlines())
        match = re.search(r"Epoch\s+(\d+)\s*/\s*(\d+)", text)
        if match:
            self._log_epoch = int(match.group(1))
            self._log_total = int(match.group(2))
            self._dirty = True
        if len(self._log_lines) > 5000:
            self._log_lines = self._log_lines[-5000:]
        if _ERROR_RE.search(text):
            self._errors.append(text)
            self._errors = self._errors[-20:]
            self._update_error_label()
        self._render_log()

    def log_text(self):
        return "\n".join(self._log_lines)

    # -- rendering -----------------------------------------------------
    def _update_error_label(self):
        theme = get_theme()
        self.error_label.setText(
            self.tr("Latest error: %1").replace("%1", self._errors[-1][:400])
        )
        self.error_label.setStyleSheet(
            qss_font(FONT_SMALL) + f" color: {theme['warning']};"
        )
        self.error_label.setVisible(True)

    def _render_log(self):
        mode = self.log_filter.currentData() or "all"
        if mode == "all":
            lines = self._log_lines
        elif mode == "warn":
            lines = [line for line in self._log_lines if _WARNING_RE.search(line)]
        else:
            lines = [line for line in self._log_lines if _ERROR_RE.search(line)]
        self.log_view.setPlainText("\n".join(lines))
        self.log_view.verticalScrollBar().setValue(
            self.log_view.verticalScrollBar().maximum()
        )

    def _refresh_if_dirty(self):
        if self._dirty:
            self._dirty = False
            self._refresh()

    def _progress_values(self):
        current, total = self.aggregator.progress()
        if self._log_epoch:
            current = max(current, self._log_epoch)
        if self._log_total:
            total = self._log_total
        return current, total

    def finish_training(self, stopped=False):
        """Freeze the bar when the run ends without reaching the last epoch.

        Returns `(current, total, early)`; the bar stays at the real epoch so
        an early stop is visible, never a misleading 100%.
        """

        current, total = self._progress_values()
        self._finished = True
        if total:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(current, total))
            early = current < total
            self._set_progress_style(early)
            return current, total, early
        return current, total, False

    def _set_progress_style(self, warning):
        theme = get_theme()
        color = theme["warning"] if warning else theme["primary"]
        self.progress_bar.setStyleSheet(
            "QProgressBar { border: none; background: transparent; }"
            f"QProgressBar::chunk {{ background-color: {color}; "
            "border-radius: 3px; }"
        )

    def _refresh(self):
        aggregator = self.aggregator
        current, total = self._progress_values()
        self._kpi_values["epoch"].setText(
            f"{current}/{total}" if total else str(current)
        )
        if total:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(current, total))
        loss = aggregator.latest_value("loss")
        self._kpi_values["loss"].setText(
            f"{loss:.4g}" if loss is not None else "-"
        )
        best_map = aggregator.best("map")
        self._kpi_values["map"].setText(
            f"{best_map[1]:.4f} (ep {best_map[0]})" if best_map else "-"
        )
        lr = aggregator.latest_value("lr")
        self._kpi_values["lr"].setText(f"{lr:.2e}" if lr is not None else "-")
        speed = aggregator.latest_value("speed")
        self._kpi_values["speed"].setText(
            f"{speed:.2f}" if speed is not None else "-"
        )
        elapsed = aggregator.elapsed()
        self._kpi_values["elapsed"].setText(
            f"{int(elapsed // 60)}m {int(elapsed % 60)}s" if elapsed else "-"
        )

        loss_series = {"loss": aggregator.series("loss")}
        val_loss = aggregator.series("val_loss")
        if val_loss:
            loss_series["val_loss"] = val_loss
        self.loss_chart.set_series(
            {name: points for name, points in loss_series.items() if points},
            log_y=False,
        )
        map_series = {
            name: aggregator.series(name) for name in ("map", "map50")
        }
        self.map_chart.set_series(
            {name: points for name, points in map_series.items() if points}
        )
