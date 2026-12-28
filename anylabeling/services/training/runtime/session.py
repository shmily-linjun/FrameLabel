"""Per-window training sessions (T23, fork.126).

A training window used to be a framework-wide singleton: one settings file,
one materialized-datasets root and one default run root were shared by every
window of that framework.  T22 allowed several top-level training windows at
the same time; this module gives each of them an isolated session.

Layout (``<base>`` is the framework's historical data root, e.g.
``<work>/xanylabeling_data/trainer/ultralytics``):

* **primary** window (the first window of that framework, and any later window
  opened after the previous primary was released while additional windows were
  still alive): ``root=<base>``, ``settings.json``, datasets and default runs
  exactly where they always were, so existing settings and tests keep working.
  At most one active window can be primary, so two live windows never share
  the base root;
* **additional** windows: ``root=<base>/sessions/session-NN-<id>`` with its own
  ``settings.json``, ``datasets/`` materialization root and ``runs/`` root.

The shared base still owns the downloaded base-weight cache
(``<base>/weights``, see :mod:`..auto_training.ultralytics.trainer`); T23 keeps
that cache shared on purpose so concurrent windows never race on it.

Nothing here imports Qt or a view: the registry only hands out path bundles.
The view layer decides when a window exists (``allocate``) and when it is gone
(``release``); controllers/managers read their directories from the session.
"""

from __future__ import annotations

import os
import threading
import uuid
from dataclasses import dataclass

from .environment import resolve_training_data_directory

__all__ = [
    "SESSION_DIRNAME",
    "SETTINGS_FILENAME",
    "RUNS_DIRNAME",
    "TrainingSession",
    "TrainingSessionRegistry",
]

#: Sub-directory of the base root that holds additional session roots.
SESSION_DIRNAME = "sessions"
#: Settings file name inside a session root (and inside the base root).
SETTINGS_FILENAME = "settings.json"
#: Default runs directory name inside a session root (and inside the base).
RUNS_DIRNAME = "runs"

#: How many times a colliding session directory id is regenerated.
_ID_ATTEMPTS = 8


@dataclass(frozen=True)
class TrainingSession:
    """One training window's isolated paths.

    ``session_id`` is unique per allocation (it may be reused for the primary
    base root after the previous primary was released).  ``ordinal`` is the
    framework-wide allocation counter (1-based) and resets only after every
    session of that framework has been released.
    """

    session_id: str
    framework: str
    ordinal: int
    root: str
    settings_path: str
    training_data_directory: str
    default_project_dir: str
    primary: bool = False

    @property
    def label(self):
        """Short suffix: empty for primary, ``S2``... otherwise."""

        return "" if self.primary else f"S{self.ordinal}"

    @property
    def is_primary(self):
        """Readable alias for :attr:`primary`."""

        return self.primary


class TrainingSessionRegistry:
    """Allocate/release :class:`TrainingSession` objects per framework.

    ``base_roots`` (``{framework: path}``) and ``base_root_resolver``
    (``callable(framework) -> path``) let tests point the base root at a
    temporary directory.  Without them the historical
    :func:`resolve_training_data_directory` lookup is used, once per
    framework, and cached for the registry's lifetime.
    """

    def __init__(self, base_roots=None, base_root_resolver=None):
        self._base_roots_override = {
            str(framework).strip(): str(path)
            for framework, path in dict(base_roots or {}).items()
        }
        self._base_root_resolver = (
            base_root_resolver or self._default_base_root
        )
        self._base_roots = {}
        self._active = {}
        self._ordinals = {}
        self._lock = threading.RLock()

    # -- base root -----------------------------------------------------
    @staticmethod
    def _default_base_root(framework):
        return resolve_training_data_directory(None, framework)

    @staticmethod
    def _normalize_framework(framework):
        value = str(framework or "").strip()
        if not value:
            raise ValueError("A training session needs a framework name")
        return value

    def base_root(self, framework):
        """The framework's shared base root (weights cache lives here)."""

        framework = self._normalize_framework(framework)
        with self._lock:
            override = self._base_roots_override.get(framework)
            if override:
                return override
            if framework not in self._base_roots:
                self._base_roots[framework] = str(
                    self._base_root_resolver(framework)
                )
            return self._base_roots[framework]

    # -- allocation ----------------------------------------------------
    def allocate(self, framework):
        """Reserve a session for a new window; never reuses an active one."""

        framework = self._normalize_framework(framework)
        with self._lock:
            base = self.base_root(framework)
            active = self._active.setdefault(framework, [])
            ordinal = self._ordinals.get(framework, 0) + 1
            self._ordinals[framework] = ordinal
            # Primary means "base is not used by another live window": the
            # first window gets it, and it can be handed out again after the
            # previous primary was released even while additional sessions
            # (their own session-* directories) remain active.
            primary = not any(session.primary for session in active)
            session_id = uuid.uuid4().hex
            if primary:
                root = base
            else:
                root, session_id = self._unique_root(
                    base, ordinal, session_id
                )
            session = TrainingSession(
                session_id=session_id,
                framework=framework,
                ordinal=ordinal,
                root=root,
                settings_path=os.path.join(root, SETTINGS_FILENAME),
                training_data_directory=root,
                default_project_dir=os.path.join(root, RUNS_DIRNAME),
                primary=primary,
            )
            active.append(session)
            return session

    def _unique_root(self, base, ordinal, session_id):
        taken = {
            session.root
            for sessions in self._active.values()
            for session in sessions
        }
        for _attempt in range(_ID_ATTEMPTS):
            short_id = session_id[:8]
            candidate = os.path.join(
                base,
                SESSION_DIRNAME,
                f"session-{ordinal:02d}-{short_id}",
            )
            if candidate not in taken:
                return candidate, session_id
            session_id = uuid.uuid4().hex
        raise RuntimeError(
            "Could not allocate a unique training session directory"
        )

    def release(self, session):
        """Forget an active session; returns whether it was active."""

        if session is None:
            return False
        framework = getattr(session, "framework", "")
        if not framework:
            return False
        with self._lock:
            active = self._active.get(framework) or []
            remaining = [item for item in active if item is not session]
            if len(remaining) == len(active):
                return False
            self._active[framework] = remaining
            if not remaining:
                # Every window of this framework is gone: the next one is a
                # primary again and starts the S2... numbering over.
                self._ordinals[framework] = 0
            return True

    # -- inspection ----------------------------------------------------
    def active(self, framework=None):
        """Active sessions, oldest first; all frameworks when omitted."""

        with self._lock:
            if framework is None:
                sessions = []
                for framework_sessions in self._active.values():
                    sessions.extend(framework_sessions)
                return sessions
            framework = self._normalize_framework(framework)
            return list(self._active.get(framework) or [])

    def standalone(self, framework):
        """A primary-shaped session for direct controller construction.

        It is not registered and does not advance the ordinal counter, so
        ``UltralyticsController()`` / ``RFDETRDialog(host)`` keep the legacy
        paths without reserving a window slot.
        """

        framework = self._normalize_framework(framework)
        base = self.base_root(framework)
        return TrainingSession(
            session_id=uuid.uuid4().hex,
            framework=framework,
            ordinal=1,
            root=base,
            settings_path=os.path.join(base, SETTINGS_FILENAME),
            training_data_directory=base,
            default_project_dir=os.path.join(base, RUNS_DIRNAME),
            primary=True,
        )
