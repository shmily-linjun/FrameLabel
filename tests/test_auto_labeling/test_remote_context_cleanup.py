"""Batch teardown must release the remote-server UI context."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

from anylabeling.views.labeling.utils import batch


def test_reset_batch_state_clears_remote_server_context():
    model = Mock()
    host = SimpleNamespace(
        _batch_processing_active=True,
        auto_labeling_widget=SimpleNamespace(
            model_manager=SimpleNamespace(
                loaded_model_config={"model": model}
            )
        ),
    )

    batch._reset_batch_processing_state(host)

    model.set_context.assert_called_once_with(None)
    assert host._batch_processing_active is False


def test_reset_batch_state_tolerates_hosts_without_remote_models():
    host = SimpleNamespace(
        _batch_processing_active=True,
        auto_labeling_widget=SimpleNamespace(
            model_manager=SimpleNamespace(loaded_model_config=None)
        ),
    )

    batch._reset_batch_processing_state(host)

    assert host._batch_processing_active is False
