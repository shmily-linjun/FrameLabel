"""Tests for the Qt-free inference registry shared by UI entry points."""

from __future__ import annotations

import pytest

from anylabeling.services.inference import registry


def test_builtin_model_types_are_registered_lazily():
    model_types = registry.model_types()
    assert "yolov5" in model_types
    assert "remote_server" in model_types
    assert "rfdetr" in model_types
    assert len(model_types) >= 90


def test_unknown_model_type_is_rejected():
    with pytest.raises(ValueError):
        registry.get_model_class("__missing_model_type__")


def test_extension_registration_roundtrip():
    class ExtensionModel:
        pass

    registry.register_model_class("__extension_test__", ExtensionModel)
    try:
        assert registry.get_model_class("__extension_test__") is ExtensionModel
        with pytest.raises(ValueError):
            registry.register_model_class(
                "__extension_test__", ExtensionModel
            )
    finally:
        registry.unregister_model_class("__extension_test__")
