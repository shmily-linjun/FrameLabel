import os
from datetime import datetime
from pathlib import Path

from anylabeling.services.export.destination import (
    DESTINATION_CONTAINS_SOURCE,
    DESTINATION_INSIDE_SOURCE,
    EMPTY_NAME,
    EMPTY_PARENT,
    INVALID_NAME,
    NAME_RESERVED,
    NAME_TOO_LONG,
    NAME_TRAILING_DOT_OR_SPACE,
    PARENT_NOT_DIRECTORY,
    DestinationError,
    default_dataset_name,
    destination_path,
    directory_state,
    validate_dataset_name,
    validate_destination_path,
    validate_parent,
)


def test_default_dataset_name_uses_the_year_and_month_day():
    assert (
        default_dataset_name(datetime(2026, 12, 7, 9, 30))
        == "dataset_20261207"
    )


def test_dataset_name_accepts_chinese_and_common_punctuation():
    for name in ("dataset_20261207", "缺陷数据集", "line-1_a (b)"):
        assert validate_dataset_name(name) == name


def test_dataset_name_rejects_invalid_windows_names():
    cases = {
        "": EMPTY_NAME,
        "a/b": INVALID_NAME,
        "a\\b": INVALID_NAME,
        "a:b": INVALID_NAME,
        "CON": NAME_RESERVED,
        "con.txt": NAME_RESERVED,
        "abc.": NAME_TRAILING_DOT_OR_SPACE,
        "abc..": NAME_TRAILING_DOT_OR_SPACE,
        "a" * 101: NAME_TOO_LONG,
        ".": INVALID_NAME,
        "..": INVALID_NAME,
    }
    for name, code in cases.items():
        try:
            validate_dataset_name(name)
        except DestinationError as error:
            assert error.code == code, (name, error.code)
        else:
            raise AssertionError(f"{name!r} should have been rejected")


def test_parent_must_be_an_existing_directory_or_creatable(tmp_path):
    assert validate_parent(str(tmp_path)) == os.path.abspath(tmp_path)
    missing = tmp_path / "new" / "parent"
    assert validate_parent(str(missing)) == os.path.abspath(missing)

    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    try:
        validate_parent(str(file_path))
    except DestinationError as error:
        assert error.code == PARENT_NOT_DIRECTORY
    else:
        raise AssertionError("a file cannot be a parent directory")

    try:
        validate_parent("")
    except DestinationError as error:
        assert error.code == EMPTY_PARENT
    else:
        raise AssertionError("an empty parent must be rejected")


def test_directory_state_distinguishes_missing_empty_and_non_empty(tmp_path):
    assert directory_state(str(tmp_path / "missing")) == "missing"

    empty = tmp_path / "empty"
    empty.mkdir()
    assert directory_state(str(empty)) == "empty"

    non_empty = tmp_path / "non_empty"
    non_empty.mkdir()
    (non_empty / "file.txt").write_text("x", encoding="utf-8")
    assert directory_state(str(non_empty)) == "non_empty"

    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    assert directory_state(str(file_path)) == "file"


def test_destination_path_joins_parent_and_name(tmp_path):
    assert destination_path(str(tmp_path), "dataset_20261207") == str(
        Path(tmp_path) / "dataset_20261207"
    )


def test_destination_cannot_live_inside_or_contain_the_image_folder(tmp_path):
    source = tmp_path / "images"
    source.mkdir()

    for path, code in (
        (source / "export", DESTINATION_INSIDE_SOURCE),
        (tmp_path, DESTINATION_CONTAINS_SOURCE),
    ):
        try:
            validate_destination_path(str(source), str(path))
        except DestinationError as error:
            assert error.code == code
        else:
            raise AssertionError(f"{path} should have been rejected")

    sibling = tmp_path / "export"
    assert validate_destination_path(str(source), str(sibling)) == str(
        sibling
    )
