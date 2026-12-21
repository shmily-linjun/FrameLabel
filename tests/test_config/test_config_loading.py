import copy

import pytest

from anylabeling import config as config_module


@pytest.fixture
def default_config(monkeypatch):
    defaults = {
        "auto_save": True,
        "labels": None,
        "shortcuts": {"auto_label": "Ctrl+A"},
        "file_list": {"column_widths": {}},
    }
    monkeypatch.setattr(
        config_module,
        "get_default_config",
        lambda: copy.deepcopy(defaults),
    )
    return defaults


@pytest.mark.parametrize(
    "content", ["", "# only a comment\n", "null\n", "---\n"]
)
def test_empty_user_config_uses_defaults(
    tmp_path, default_config, content
):
    path = tmp_path / ".xanylabelingrc"
    path.write_text(content, encoding="utf-8")

    loaded = config_module.get_config(str(path))

    assert loaded["auto_save"] is True
    assert loaded["labels"] is None


@pytest.mark.parametrize(
    "content", ["- one\n- two\n", "just-a-string\n", "auto_save: [\n"]
)
def test_invalid_user_config_uses_defaults(
    tmp_path, default_config, content
):
    path = tmp_path / ".xanylabelingrc"
    path.write_text(content, encoding="utf-8")

    loaded = config_module.get_config(str(path))

    assert loaded["auto_save"] is True


def test_valid_user_config_still_merges(tmp_path, default_config):
    path = tmp_path / ".xanylabelingrc"
    path.write_text(
        "auto_save: false\nshortcuts:\n  auto_label: Ctrl+A\n",
        encoding="utf-8",
    )

    loaded = config_module.get_config(str(path))

    assert loaded["auto_save"] is False
    assert loaded["shortcuts"]["auto_label"] == "Ctrl+Alt+A"


def test_update_dict_ignores_non_mapping():
    target = {"auto_save": True}

    config_module.update_dict(target, None)

    assert target == {"auto_save": True}


def test_save_config_keeps_previous_file_when_dump_fails(
    tmp_path, monkeypatch
):
    path = tmp_path / ".xanylabelingrc"
    path.write_text("auto_save: true\n", encoding="utf-8")
    monkeypatch.setattr(
        config_module, "get_work_directory", lambda: str(tmp_path)
    )

    def fail_dump(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(config_module.yaml, "safe_dump", fail_dump)

    config_module.save_config({"auto_save": False})

    assert path.read_text(encoding="utf-8") == "auto_save: true\n"
    assert [item.name for item in tmp_path.iterdir()] == [".xanylabelingrc"]


def test_save_config_replaces_file_after_success(tmp_path, monkeypatch):
    monkeypatch.setattr(
        config_module, "get_work_directory", lambda: str(tmp_path)
    )

    config_module.save_config({"auto_save": False})

    assert config_module.yaml.safe_load(
        (tmp_path / ".xanylabelingrc").read_text(encoding="utf-8")
    ) == {"auto_save": False}
    assert [item.name for item in tmp_path.iterdir()] == [".xanylabelingrc"]
