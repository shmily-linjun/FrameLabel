"""Standalone RF-DETR training worker (T16).

This file is executed as ``python -u worker.py <payload.json>`` (external
interpreter) or through ``anylabeling.app rfdetr-worker --payload ...``
(frozen/development), so it must stay self-contained: **no relative imports and
no PyQt**.  ``rfdetr``/``torch`` are imported inside the handlers so ``probe``
can report a helpful error when the selected environment lacks them.

Protocol (one JSON object per line on stdout)::

    __XANYLABELING_TRAIN_EVENT__={"event": "training_log", "message": "..."}

Terminal events are ``training_completed`` / ``training_error``; the probe
answers ``environment_detected`` / ``environment_error``.  Everything else the
framework prints stays plain stdout and the app turns it into a log line.
"""

import glob
import importlib.metadata
import json
import os
import re
import sys
import threading
import traceback

EVENT_PREFIX = "__XANYLABELING_TRAIN_EVENT__="
PROTOCOL_VERSION = 1


def emit(event, output_stream=None, **data):
    payload = {"event": event}
    payload.update(data)
    # ``sys.stdout`` (not ``__stdout__``) so tests can capture the protocol and
    # the app can redirect it; the process still writes to its real stdout.
    stream = output_stream or sys.stdout
    stream.write(
        EVENT_PREFIX
        + json.dumps(payload, ensure_ascii=False, default=str)
        + "\n"
    )
    stream.flush()


def load_payload(payload_path):
    with open(payload_path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _rfdetr_version():
    try:
        return importlib.metadata.version("rfdetr")
    except importlib.metadata.PackageNotFoundError:
        return ""


def probe_environment():
    info = {
        "framework": "rfdetr",
        "python": sys.version.split()[0],
        "executable": sys.executable,
    }
    try:
        import torch

        info["torch"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        info["mps_available"] = bool(
            getattr(torch.backends, "mps", None)
            and torch.backends.mps.is_available()
        )
        if info["cuda_available"]:
            info["device_name"] = torch.cuda.get_device_name(0)
        else:
            info["device_name"] = "CPU"
    except Exception as error:  # noqa: BLE001 - reported to the UI
        emit(
            "environment_error",
            error=f"PyTorch 不可用：{error}",
            error_type="torch_missing",
        )
        return

    try:
        import rfdetr  # noqa: F401

        info["rfdetr"] = _rfdetr_version()
    except Exception as error:  # noqa: BLE001 - reported to the UI
        emit(
            "environment_error",
            error=f"RF-DETR 不可用：{error}",
            error_type="rfdetr_missing",
        )
        return

    emit("environment_detected", **info)


def _build_train_kwargs(args, output_dir):
    kwargs = {
        "dataset_dir": os.path.abspath(args["dataset_dir"]),
        "output_dir": os.path.abspath(output_dir),
    }
    optional = {
        "epochs": int,
        "grad_accum_steps": int,
        "lr": float,
        "lr_encoder": float,
        "use_ema": bool,
        "early_stopping": bool,
        "early_stopping_patience": int,
        "eval_interval": int,
        "tensorboard": bool,
        "num_workers": int,
        "eval_batch_size": int,
        "multi_scale": bool,
    }
    for key, caster in optional.items():
        value = args.get(key)
        if value is None or value == "":
            continue
        kwargs[key] = caster(value)

    batch_size = args.get("batch_size")
    if batch_size in ("", None):
        kwargs["batch_size"] = "auto"
    elif str(batch_size).strip().lower() == "auto":
        kwargs["batch_size"] = "auto"
    else:
        kwargs["batch_size"] = int(batch_size)

    resolution = args.get("resolution") or 0
    if int(resolution):
        kwargs["resolution"] = int(resolution)

    device = (args.get("device") or "").strip()
    if device:
        kwargs["device"] = device

    resume = (args.get("resume") or "").strip()
    if resume:
        kwargs["resume"] = resume

    if kwargs["batch_size"] == "auto" and kwargs.get("device") == "cpu":
        raise ValueError("CPU 训练不支持 batch_size='auto'，请填写具体值")
    # CPU-only machines (and CPU training on a GPU host) have no spare
    # DataLoader processes and far less memory than CUDA.  RF-DETR's defaults
    # (2 workers, multi-scale up to ~20% larger images) can fail on Windows
    # with a small pagefile; keep CPU runs deterministic and memory-bounded.
    # GPU/MPS runs keep the framework defaults, and explicit args still win.
    if _cpu_only_training(kwargs.get("device")):
        kwargs.setdefault("num_workers", 0)
        kwargs.setdefault("multi_scale", False)
        kwargs.setdefault("eval_batch_size", 1)
    return kwargs


def _cpu_only_training(device):
    """True when the selected device has no CUDA/MPS accelerator."""

    selected = (device or "").strip().lower()
    if selected == "cpu":
        return True
    if selected and selected not in ("auto", "cuda") and not selected.startswith(
        "cuda:"
    ):
        # mps/xla or another explicit accelerator: leave framework defaults.
        return False
    if selected.startswith("cuda"):
        return False
    try:
        import torch

        mps = getattr(torch.backends, "mps", None)
        return not torch.cuda.is_available() and not (
            mps is not None and mps.is_available()
        )
    except Exception:  # noqa: BLE001 - torch missing is reported by train()
        return selected in ("", "auto", "cpu")


def find_best_weights(output_dir):
    """Pick the most useful checkpoint RF-DETR wrote (best > newest)."""

    candidates = []
    for pattern in ("**/checkpoint_best_total.pth", "**/checkpoint_best_ema.pth"):
        candidates.extend(glob.glob(os.path.join(output_dir, pattern), recursive=True))
    if not candidates:
        candidates = glob.glob(
            os.path.join(output_dir, "**/*.pth"), recursive=True
        )
    if not candidates:
        return None
    if any(path.endswith("checkpoint_best_total.pth") for path in candidates):
        for path in candidates:
            if path.endswith("checkpoint_best_total.pth"):
                return path
    return max(candidates, key=os.path.getmtime)


def _latest_event_file(output_dir):
    files = glob.glob(
        os.path.join(output_dir, "**", "events.out.tfevents.*"), recursive=True
    )
    if not files:
        return ""
    return max(files, key=os.path.getmtime)


_PROGRESS = {"epoch": 0, "total": 0}
_PROGRESS_LOCK = threading.Lock()
_EPOCH_RE = re.compile(r"Epoch\s+(\d+)\s*/\s*(\d+)")


def current_epoch():
    with _PROGRESS_LOCK:
        return int(_PROGRESS["epoch"])


class ProgressTap:
    """Forward stdout while parsing `Epoch N/M` from the framework output."""

    def __init__(self, stream):
        self._stream = stream
        self._buffer = ""

    def write(self, text):
        if not text:
            return 0
        self._stream.write(text)
        self._stream.flush()
        # tqdm uses \r and Lightning uses \n; scan the tail for both.
        self._buffer = (self._buffer + text)[-4096:]
        match = _EPOCH_RE.search(self._buffer)
        if match:
            with _PROGRESS_LOCK:
                _PROGRESS["epoch"] = int(match.group(1))
                _PROGRESS["total"] = int(match.group(2))
        return len(text)

    def flush(self):
        self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def stream_tensorboard_metrics(output_dir, stop_event):
    """Emit ``training_metrics`` from the Lightning TensorBoard scalars (T19).

    RF-DETR trains through PyTorch Lightning and writes scalars (loss, mAP, lr)
    to TensorBoard.  ``tensorboard`` ships with ``rfdetr[train,loggers]``; when
    it is missing the chart simply stays empty and training is unaffected.
    """

    try:
        from tensorboard.backend.event_processing.event_accumulator import (
            EventAccumulator,
        )
    except Exception:  # noqa: BLE001 - metrics are optional
        return

    seen = set()
    while not stop_event.wait(3.0):
        path = _latest_event_file(output_dir)
        if not path:
            continue
        try:
            accumulator = EventAccumulator(
                path, size_guidance={"scalars": 0}
            )
            accumulator.Reload()
            tags = accumulator.Tags().get("scalars", [])
        except Exception:  # noqa: BLE001 - a half-written file is normal
            continue
        for tag in tags:
            try:
                events = accumulator.Scalars(tag)
            except Exception:  # noqa: BLE001 - tag vanished mid-read
                continue
            for index, event in enumerate(events):
                key = (tag, int(event.step))
                if key in seen:
                    continue
                seen.add(key)
                metrics = {tag: float(event.value)}
                if index:
                    previous = events[index - 1]
                    seconds = float(event.wall_time) - float(
                        previous.wall_time
                    )
                    steps = int(event.step) - int(previous.step)
                    if seconds > 0 and steps > 0:
                        metrics["speed"] = steps / seconds
                emit(
                    "training_metrics",
                    epoch=current_epoch() or int(event.step) + 1,
                    metrics=metrics,
                )
        if len(seen) > 20000:
            seen.clear()


def train(payload):
    args = dict(payload.get("args") or {})
    paths = dict(payload.get("paths") or {})
    variant_key = args.get("variant", "")
    class_name = args.get("class_name", "")
    output_dir = paths.get("output_dir") or args.get("output_dir") or ""

    import rfdetr

    model_class = getattr(rfdetr, class_name, None)
    if model_class is None:
        raise ValueError(
            f"当前安装的 rfdetr 没有模型类 {class_name!r}"
            f"（variant={variant_key}）"
        )

    emit(
        "training_log",
        message=f"开始训练 {class_name}：dataset={args.get('dataset_dir')}",
    )
    os.makedirs(output_dir, exist_ok=True)
    kwargs = _build_train_kwargs(args, output_dir)
    emit("training_log", message=f"训练参数：{json.dumps(kwargs, ensure_ascii=False, default=str)}")

    metrics_stop = threading.Event()
    metrics_thread = threading.Thread(
        target=stream_tensorboard_metrics,
        args=(output_dir, metrics_stop),
        daemon=True,
    )
    metrics_thread.start()
    model = model_class()
    original_stdout = sys.stdout
    progress_tap = ProgressTap(original_stdout)
    sys.stdout = progress_tap
    try:
        model.train(**kwargs)
    finally:
        sys.stdout = original_stdout
        progress_tap.flush()
        metrics_stop.set()
        metrics_thread.join(timeout=3)

    best_weights = find_best_weights(output_dir)
    emit(
        "training_completed",
        output_dir=output_dir,
        best_weights=best_weights or "",
    )


def export(payload):
    args = dict(payload.get("args") or {})
    paths = dict(payload.get("paths") or {})
    class_name = args.get("class_name", "")
    weights = args.get("weights") or ""
    output_dir = paths.get("output_dir") or args.get("output_dir") or ""

    import rfdetr

    model_class = getattr(rfdetr, class_name, None)
    if model_class is None:
        raise ValueError(f"当前安装的 rfdetr 没有模型类 {class_name!r}")

    os.makedirs(output_dir, exist_ok=True)
    if weights and hasattr(model_class, "from_checkpoint"):
        model = model_class.from_checkpoint(weights)
    else:
        model = model_class()

    export_kwargs = {"output_dir": output_dir, "format": "onnx"}
    resolution = args.get("resolution") or 0
    if int(resolution):
        export_kwargs["shape"] = (int(resolution), int(resolution))
    model.export(**export_kwargs)

    onnx_files = sorted(
        glob.glob(os.path.join(output_dir, "**/*.onnx"), recursive=True),
        key=os.path.getmtime,
    )
    if not onnx_files:
        raise FileNotFoundError("导出完成但没有找到 .onnx 文件")
    emit("export_completed", model_path=onnx_files[-1], output_dir=output_dir)


def describe_training_error(error):
    """Map exceptions to the UI error payload (OOM gets an actionable text)."""

    message = str(error)
    error_type = type(error).__name__
    if error_type == "OutOfMemoryError" or "out of memory" in message.lower():
        return (
            "out_of_memory",
            "GPU 显存不足（CUDA out of memory）。请降低 Batch size 或 "
            "Resolution，或改用更小的 RF-DETR 变体（Large/Medium），"
            "并关闭其他占用 GPU 的程序。",
        )
    return error_type, message


def main(payload_path):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        payload = load_payload(payload_path)
    except Exception as error:  # noqa: BLE001 - nothing else can be reported
        emit(
            "training_error",
            error=f"无法读取训练参数：{error}",
            error_type="payload_error",
        )
        return 1
    finally:
        try:
            os.remove(payload_path)
        except OSError:
            pass

    action = payload.get("action", "")
    try:
        if action == "probe":
            probe_environment()
            return 0
        if action == "train":
            train(payload)
            return 0
        if action == "export":
            export(payload)
            return 0
        raise ValueError(f"未知的 worker 动作：{action!r}")
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - always report to the app
        traceback.print_exc()
        error_type, message = describe_training_error(error)
        emit(
            "training_error",
            error=message,
            error_type=error_type,
            traceback=traceback.format_exc(),
        )
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
