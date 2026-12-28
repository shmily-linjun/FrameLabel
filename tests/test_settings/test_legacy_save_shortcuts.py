"""T29 close: removed Save As / output-directory shortcuts and old configs.

The DB-only main app keeps only ``shortcuts.save`` (Ctrl+S).  Old
``.xanylabelingrc`` files that still carry ``save_as`` / ``save_to`` must load
and save without crashing: the config loader skips unknown shortcut keys, so
the merged config drops them and the next save never writes them back.
"""

import copy

import pytest

from anylabeling import config as config_module
from anylabeling.views.labeling.settings.controller import (
    SettingsController,
    SettingsValidationError,
)
from anylabeling.views.labeling.settings.schema import (
    SETTINGS_KEYS,
    defaults_map,
)


def _write_legacy_rc(tmp_path):
    rc_file = tmp_path / ".xanylabelingrc"
    rc_file.write_text(
        "auto_save: false\n"
        "shortcuts:\n"
        "  save: Ctrl+Alt+S\n"
        "  save_as: Ctrl+Shift+S\n"
        "  save_to: Ctrl+Alt+O\n"
        "  open: Ctrl+K\n",
        encoding="utf-8",
    )
    return rc_file


def test_legacy_save_as_shortcuts_are_ignored_on_load_and_save(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(config_module, "_work_directory", str(tmp_path))
    rc_file = _write_legacy_rc(tmp_path)

    loaded = config_module.get_config(str(rc_file))
    shortcuts = loaded["shortcuts"]

    assert "save_as" not in shortcuts
    assert "save_to" not in shortcuts
    assert shortcuts["save"] == "Ctrl+Alt+S"
    assert shortcuts["open"] == "Ctrl+K"
    # Unrelated defaults and user values survive the cleanup.
    assert shortcuts["close"] == "Ctrl+W"
    assert loaded["auto_save"] is False

    # Saving the merged config persists only known shortcut keys.
    config_module.save_config(loaded)
    persisted = config_module.yaml.safe_load(
        rc_file.read_text(encoding="utf-8")
    )
    assert "save_as" not in persisted["shortcuts"]
    assert "save_to" not in persisted["shortcuts"]
    assert persisted["shortcuts"]["save"] == "Ctrl+Alt+S"
    assert persisted["shortcuts"]["open"] == "Ctrl+K"


def test_settings_pipeline_with_legacy_rc_does_not_crash_or_persist(
    tmp_path, monkeypatch
):
    """Load -> controller -> save: removed keys are never settings fields."""

    monkeypatch.setattr(config_module, "_work_directory", str(tmp_path))
    rc_file = _write_legacy_rc(tmp_path)
    loaded = config_module.get_config(str(rc_file))
    saved = []

    def save_callback(payload):
        # The real settings save calls ``save_config``; capture it too.
        saved.append(copy.deepcopy(payload))
        config_module.save_config(payload)
        return True

    controller = SettingsController(
        config=loaded,
        apply_callback=lambda _key, _value: None,
        save_callback=save_callback,
        save_delay_ms=1000,
    )
    try:
        assert "shortcuts.save" in controller.keys
        assert "shortcuts.save_as" not in controller.keys
        assert "shortcuts.save_to" not in controller.keys
        assert controller.get_value("shortcuts.save") == "Ctrl+Alt+S"
        assert controller.get_value("shortcuts.open") == "Ctrl+K"

        # Conflict detection for the remaining shortcuts is unchanged.
        with pytest.raises(SettingsValidationError):
            controller.update_field(
                "shortcuts.open", "Ctrl+Alt+S", schedule_save=False
            )

        # The old ``save_to`` binding is free now: it is not a shortcut.
        assert controller.update_field(
            "shortcuts.open", "Ctrl+Alt+O", schedule_save=False
        )
        controller.save_now()
    finally:
        controller.flush()

    assert saved, "settings save callback never ran"
    assert "save_as" not in saved[-1]["shortcuts"]
    assert "save_to" not in saved[-1]["shortcuts"]
    persisted = config_module.yaml.safe_load(
        rc_file.read_text(encoding="utf-8")
    )
    assert persisted["shortcuts"]["open"] == "Ctrl+Alt+O"
    assert "save_as" not in persisted["shortcuts"]
    assert "save_to" not in persisted["shortcuts"]


def test_removed_shortcuts_are_not_in_schema_defaults_or_keys():
    assert "shortcuts.save" in SETTINGS_KEYS
    assert "shortcuts.save_as" not in SETTINGS_KEYS
    assert "shortcuts.save_to" not in SETTINGS_KEYS
    defaults = defaults_map()
    assert defaults["shortcuts.save"] == "Ctrl+S"
    assert "shortcuts.save_as" not in defaults
    assert "shortcuts.save_to" not in defaults
