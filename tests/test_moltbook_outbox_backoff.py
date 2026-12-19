"""Tests for outbox retry backoff in moltbook.py."""

import time
from unittest.mock import patch

from ouroboros.moltbook import (
    RunnerConfig,
    _drain_knowledge_outbox,
)

def test_knowledge_outbox_retry_backoff():
    """A failing storage write is retried only after the backoff delay.

    On the unfixed code, _drain_knowledge_outbox retries on every call with
    no delay. After the fix, it sets outbox_retry_after on failure and skips
    draining while now < outbox_retry_after.
    """
    cfg = RunnerConfig(knowledge_retry_delay=60)

    state = {"knowledge_outbox": [{"id": "post-1", "title": "t", "content": "c"}]}

    with patch(
        "ouroboros.knowledge_base.add_entries",
        side_effect=Exception("db down"),
    ) as mock_add:
        # First call: attempt fails, retry_after is set
        _drain_knowledge_outbox(state, cfg)
        assert mock_add.call_count == 1
        assert state.get("outbox_retry_after") is not None
        assert state["outbox_retry_after"] > time.time()

        # Second call immediately after: must be skipped due to backoff
        _drain_knowledge_outbox(state, cfg)
        assert mock_add.call_count == 1, "outbox was retried without honoring backoff"

        # Outbox still holds the entry
        assert len(state.get("knowledge_outbox", [])) == 1

def test_knowledge_outbox_clears_backoff_on_success():
    """A successful write clears outbox_retry_after and empties the outbox."""
    cfg = RunnerConfig(knowledge_retry_delay=60)

    state = {
        "knowledge_outbox": [{"id": "post-1", "title": "t", "content": "c"}],
        "outbox_retry_after": int(time.time()) - 3600,  # backoff long expired
    }

    with patch("ouroboros.knowledge_base.add_entries", return_value=None) as mock_add:
        _drain_knowledge_outbox(state, cfg)
        assert mock_add.call_count == 1
        assert state.get("outbox_retry_after") is None
        assert state.get("knowledge_outbox") == []
