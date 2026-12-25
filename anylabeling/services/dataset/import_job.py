"""Background execution for dataset image imports (Qt-free).

The image import workflow has two long-running phases: scanning the sources
(:func:`anylabeling.services.dataset.image_import.plan_image_import`) and
executing the plan
(:func:`anylabeling.services.dataset.image_import.import_image_plan`).
Both run on a worker thread and publish progress and terminal events to a
:class:`queue.Queue`.  The view polls that queue from its own event loop and
keeps the UI responsive; this module never imports Qt.

Producer/consumer contract:

* the task callable is invoked as ``task(progress=..., cancel_check=...)``;
* ``progress(done, total)`` appends a progress event;
* ``cancel_check()`` returns ``True`` once :meth:`ImportJob.cancel` was
  called;
* a task reports cancellation either by raising one of
  ``cancel_exceptions`` or by returning a result accepted by
  ``cancelled_result``;
* exactly one terminal event (``finished``/``failed``/``cancelled``) is
  appended after all progress events.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, Iterable

if TYPE_CHECKING:
    from .image_import import ImageImportOptions, ImageImportPlan

__all__ = [
    "ImportJob",
    "ImportJobCancelled",
    "ImportJobEvent",
    "ImportJobEventKind",
    "ImportJobState",
    "create_image_import_execute_job",
    "create_image_import_scan_job",
]


class ImportJobState(str, Enum):
    """Lifecycle state of an :class:`ImportJob`."""

    PENDING = "pending"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ImportJobEventKind(str, Enum):
    """Kind of an event published by an :class:`ImportJob`."""

    PROGRESS = "progress"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ImportJobCancelled(Exception):
    """Raised by a task to report cooperative cancellation."""


@dataclass(frozen=True)
class ImportJobEvent:
    """One message from the worker (producer) to the view (consumer)."""

    kind: ImportJobEventKind
    done: int = 0
    total: int = 0
    result: Any = None
    error: BaseException | None = None
    message: str = ""


class ImportJob:
    """Run one callable on a daemon worker thread.

    ``task`` is invoked as ``task(progress=..., cancel_check=...)``.
    ``progress(done, total)`` may be called any number of times; the job
    appends a matching :class:`ImportJobEvent` to its queue.  When the task
    returns, the job appends one terminal event and stores ``result``.
    When the task raises, the job stores ``error`` and appends a ``failed``
    event, unless the exception is one of ``cancel_exceptions`` (then it is
    a ``cancelled`` event).  If ``cancelled_result(result)`` returns true
    the terminal event is ``cancelled`` and still carries the result.

    Cancellation is cooperative: :meth:`cancel` sets a
    :class:`threading.Event`; the task observes it through ``cancel_check``
    and should stop.  A task that ignores a late cancellation and returns
    normally ends ``finished``.
    """

    def __init__(
        self,
        task: Callable[..., Any],
        *,
        name: str = "dataset-import",
        cancel_exceptions: Iterable[type[BaseException]] = (),
        cancelled_result: Callable[[Any], bool] | None = None,
    ) -> None:
        if not callable(task):
            raise TypeError("task must be callable")
        self._task = task
        self._name = name
        exceptions = (ImportJobCancelled,) + tuple(
            cancel_exceptions or ()
        )
        self._cancel_exceptions = tuple(dict.fromkeys(exceptions))
        self._cancelled_result = cancelled_result
        self._cancel_event = threading.Event()
        self._events: queue.Queue[ImportJobEvent] = queue.Queue()
        self._lock = threading.Lock()
        self._state = ImportJobState.PENDING
        self._thread: threading.Thread | None = None
        self._result: Any = None
        self._error: BaseException | None = None

    # -- state ---------------------------------------------------------
    @property
    def state(self) -> ImportJobState:
        with self._lock:
            return self._state

    @property
    def done(self) -> bool:
        return self.state in (
            ImportJobState.FINISHED,
            ImportJobState.FAILED,
            ImportJobState.CANCELLED,
        )

    @property
    def running(self) -> bool:
        return self.state is ImportJobState.RUNNING

    @property
    def cancelled(self) -> bool:
        """True when the job ended in the cancelled state."""
        return self.state is ImportJobState.CANCELLED

    @property
    def cancel_requested(self) -> bool:
        """True once :meth:`cancel` was called, even if still pending."""
        return self._cancel_event.is_set()

    @property
    def cancel_event(self) -> threading.Event:
        """The underlying event, exposed for callers that poll it."""
        return self._cancel_event

    @property
    def result(self) -> Any:
        with self._lock:
            return self._result

    @property
    def error(self) -> BaseException | None:
        with self._lock:
            return self._error

    # -- lifecycle -----------------------------------------------------
    def start(self) -> "ImportJob":
        """Start the worker thread; returns ``self`` for chaining."""
        with self._lock:
            if self._state is not ImportJobState.PENDING:
                raise RuntimeError("import job can only be started once")
            self._state = ImportJobState.RUNNING
        thread = threading.Thread(
            target=self._run,
            name=self._name,
            daemon=True,
        )
        self._thread = thread
        try:
            thread.start()
        except BaseException:
            with self._lock:
                self._state = ImportJobState.PENDING
            self._thread = None
            raise
        return self

    def cancel(self) -> bool:
        """Ask the worker to stop at its next ``cancel_check``.

        Returns ``True`` when the request was recorded and ``False`` when
        the job had already reached a terminal state.
        """
        with self._lock:
            if self._state not in (
                ImportJobState.PENDING,
                ImportJobState.RUNNING,
            ):
                return False
            self._cancel_event.set()
            return True

    def wait(self, timeout: float | None = None) -> bool:
        """Join the worker thread; ``False`` when it is still running."""
        thread = self._thread
        if thread is None:
            return False
        thread.join(timeout)
        return not thread.is_alive()

    # -- events --------------------------------------------------------
    def drain(self) -> list[ImportJobEvent]:
        """Remove and return every currently queued event (non-blocking)."""
        events: list[ImportJobEvent] = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                return events

    def poll(self, timeout: float | None = None) -> ImportJobEvent | None:
        """Return the next event, or ``None`` when the timeout expires."""
        try:
            return self._events.get(timeout=timeout)
        except queue.Empty:
            return None

    def next_event(
        self, timeout: float | None = None
    ) -> ImportJobEvent | None:
        """Alias of :meth:`poll` for callers that prefer a sequential read."""
        return self.poll(timeout)

    # -- worker --------------------------------------------------------
    def _run(self) -> None:
        try:
            result = self._task(
                progress=self._emit_progress,
                cancel_check=self._cancel_event.is_set,
            )
        except BaseException as error:  # noqa: BLE001 - published as event
            if isinstance(error, self._cancel_exceptions):
                self._publish(
                    ImportJobState.CANCELLED,
                    ImportJobEvent(
                        kind=ImportJobEventKind.CANCELLED,
                        error=error,
                        message=str(error),
                    ),
                    error=error,
                )
            else:
                self._publish(
                    ImportJobState.FAILED,
                    ImportJobEvent(
                        kind=ImportJobEventKind.FAILED,
                        error=error,
                        message=str(error),
                    ),
                    error=error,
                )
            return
        cancelled = False
        if self._cancelled_result is not None:
            try:
                cancelled = bool(self._cancelled_result(result))
            except Exception as error:  # noqa: BLE001 - predicate bug
                self._publish(
                    ImportJobState.FAILED,
                    ImportJobEvent(
                        kind=ImportJobEventKind.FAILED,
                        error=error,
                        message=str(error),
                    ),
                    error=error,
                )
                return
        if cancelled:
            self._publish(
                ImportJobState.CANCELLED,
                ImportJobEvent(
                    kind=ImportJobEventKind.CANCELLED,
                    result=result,
                ),
                result=result,
            )
        else:
            self._publish(
                ImportJobState.FINISHED,
                ImportJobEvent(
                    kind=ImportJobEventKind.FINISHED,
                    result=result,
                ),
                result=result,
            )

    def _emit_progress(self, done: int, total: int) -> None:
        if self.done:
            return
        self._events.put(
            ImportJobEvent(
                kind=ImportJobEventKind.PROGRESS,
                done=int(done),
                total=int(total),
            )
        )

    def _publish(
        self,
        state: ImportJobState,
        event: ImportJobEvent,
        *,
        result: Any = None,
        error: BaseException | None = None,
    ) -> None:
        with self._lock:
            self._state = state
            self._result = result
            self._error = error
        self._events.put(event)


def create_image_import_scan_job(
    target_db_path,
    source_paths,
    *,
    options: "ImageImportOptions | None" = None,
) -> ImportJob:
    """Build a job that runs ``plan_image_import`` on a worker thread.

    Cancellation is reported by ``ImageImportCancelled``, raised by the
    planner as soon as its ``cancel_check`` fires.
    """
    from .image_import import ImageImportCancelled, plan_image_import

    sources = list(source_paths or ())

    def task(*, progress, cancel_check):
        return plan_image_import(
            target_db_path,
            sources,
            options=options,
            progress=progress,
            cancel_check=cancel_check,
        )

    return ImportJob(
        task,
        name="image-import-scan",
        cancel_exceptions=(ImageImportCancelled,),
    )


def create_image_import_execute_job(
    plan: "ImageImportPlan",
    *,
    options: "ImageImportOptions | None" = None,
) -> ImportJob:
    """Build a job that runs ``import_image_plan`` on a worker thread.

    The importer reports a cancelled run through ``report.cancelled``
    instead of raising, so the result predicate marks the job cancelled and
    still publishes the report for the caller.
    """
    from .image_import import ImageImportCancelled, import_image_plan

    def task(*, progress, cancel_check):
        return import_image_plan(
            plan,
            options=options,
            progress=progress,
            cancel_check=cancel_check,
        )

    def cancelled_result(report):
        return bool(getattr(report, "cancelled", False))

    return ImportJob(
        task,
        name="image-import-execute",
        cancel_exceptions=(ImageImportCancelled,),
        cancelled_result=cancelled_result,
    )
