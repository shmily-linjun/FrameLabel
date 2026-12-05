"""Framework-neutral training metrics (T19).

Both training workers stream plain-text logs, but monitoring needs structured
points.  This module defines the contract every framework emits and the
aggregation the shell renders:

* a worker emits one JSON line per epoch::

    __XANYLABELING_TRAIN_EVENT__={"event": "training_metrics",
        "epoch": 3, "metrics": {"loss": 1.2, "map": 0.41}, "ts": 1700000000}

* :class:`MetricsAggregator` keeps at most ``max_points`` points per series
  (old runs are decimated), answers "best/latest/progress" for the KPI strip and
  stores error lines for the log panel.

Qt-free and framework-free; the parsing/normalising of framework column names
happens in the worker, so the UI never learns about ``train/box_loss`` etc.
"""

from dataclasses import dataclass, field
import time

#: Canonical names the UI knows. Extra names are kept verbatim.
CORE_METRICS = ("loss", "map", "map50", "lr", "speed")

#: Aliases used by the frameworks' result files, mapped to canonical names.
ALIASES = {
    "train/box_loss": "loss",
    "train/seg_loss": "loss",
    "train/cls_loss": "loss",
    "train/dfl_loss": "loss",
    "train/loss": "loss",
    "val/box_loss": "val_loss",
    "val/seg_loss": "val_loss",
    "metrics/mAP50-95(B)": "map",
    "metrics/mAP50-95(M)": "map",
    "metrics/mAP50(B)": "map50",
    "metrics/mAP50(M)": "map50",
    "metrics/mAP50-95": "map",
    "metrics/mAP50": "map50",
    "val/mAP": "map",
    "val/mAP_50_95": "map",
    "val/segm_mAP": "map",
    "val/mAP50": "map50",
    "val/loss": "val_loss",
    "lr/pg0": "lr",
    "lr/pg1": "lr",
    "lr/pg2": "lr",
    "lr-Adam": "lr",
    "lr-AdamW": "lr",
    "train/lr": "lr",
    "learning_rate": "lr",
    "train/loss_mask": "loss",
    "train/loss_ce": "loss",
    "train/loss_bbox": "loss",
    "train/loss_giou": "loss",
    "val/mAP_50": "map50",
    "val/mAP_75": "map50",
}


def normalise_metrics(values):
    """Map framework column names to canonical ones (keep unknowns)."""

    normalised = {}
    for key, value in (values or {}).items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        name = ALIASES.get(key, key)
        # "first wins" for duplicates (e.g. box+seg loss both -> loss)
        normalised.setdefault(name, number)
    return normalised


@dataclass(frozen=True)
class MetricPoint:
    epoch: int
    metrics: dict = field(default_factory=dict)
    ts: float = 0.0


class MetricsAggregator:
    """Bounded, per-metric series plus KPI queries."""

    def __init__(self, max_points=2000):
        self.max_points = max(32, int(max_points))
        self._points = []
        self.errors = []
        self.total_epochs = 0

    # -- ingestion -----------------------------------------------------
    def ingest(self, data) -> bool:
        """Add one worker event payload; return False when it is unusable."""

        if not isinstance(data, dict):
            return False
        if data.get("event") not in (None, "training_metrics", "metrics"):
            return False
        try:
            epoch = int(data.get("epoch"))
        except (TypeError, ValueError):
            return False
        metrics = normalise_metrics(data.get("metrics") or data)
        metrics.pop("event", None)
        metrics.pop("epoch", None)
        if not metrics:
            return False
        point = MetricPoint(
            epoch=epoch,
            metrics=metrics,
            ts=float(data.get("ts") or time.time()),
        )
        if self._points and self._points[-1].epoch == epoch:
            # TensorBoard logs several scalars for the same epoch; they are one
            # point, not several points on the same X.
            merged = dict(self._points[-1].metrics)
            merged.update(metrics)
            self._points[-1] = MetricPoint(
                epoch=epoch, metrics=merged, ts=point.ts
            )
        else:
            self._points.append(point)
        self._points = self._decimate(self._points)
        return True

    def add_error(self, message):
        text = str(message or "").strip()
        if text:
            self.errors.append(text)
            self.errors = self.errors[-50:]

    def clear(self):
        self._points = []
        self.errors = []
        self.total_epochs = 0

    # -- queries -------------------------------------------------------
    @property
    def points(self):
        return list(self._points)

    def latest(self):
        return self._points[-1] if self._points else None

    def latest_value(self, name):
        """Newest value of one metric (not "the newest point's value")."""

        for point in reversed(self._points):
            if name in point.metrics:
                return point.metrics[name]
        return None

    def series(self, name):
        return [
            (point.epoch, point.metrics[name])
            for point in self._points
            if name in point.metrics
        ]

    def best(self, name, higher_is_better=True):
        values = self.series(name)
        if not values:
            return None
        getter = max if higher_is_better else min
        return getter(values, key=lambda item: item[1])

    def progress(self):
        if not self._points:
            return 0, self.total_epochs
        return self._points[-1].epoch, self.total_epochs

    def elapsed(self):
        if len(self._points) < 2:
            return 0.0
        return max(0.0, self._points[-1].ts - self._points[0].ts)

    # -- helpers -------------------------------------------------------
    def _decimate(self, points):
        if len(points) <= self.max_points:
            return points
        count = self.max_points
        if count == 1:
            return [points[-1]]
        step = (len(points) - 1) / float(count - 1)
        indices = [int(round(index * step)) for index in range(count)]
        indices[-1] = len(points) - 1
        return [points[index] for index in indices]
