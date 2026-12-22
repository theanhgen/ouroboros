from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.ouroboros.attention import step_replies

def test_step_replies_verification_blocked_preserves_daily_counter():
    cfg = SimpleNamespace(
        max_replies_per_cycle=10,
        max_replies_per_day=10,
        dry_run=False,
    )
    now = 1_700_000_000
    state = {
        "attention_day": {"date": "2023-11-14", "posts": 0, "replies": 0},
        "my_posts": [{"id": "post1", "ts": now}],
        "handled_comment_ids": [],
    }
    creds = SimpleNamespace(api_key="key", agent_name="ouroboros")
    client = MagicMock()
    model = "test-model"

    comments = {
        "comments": [
            {
                "id": "c1",
                "content": "hello",
                "author": {"name": "other"},
                "replies": [],
            }
        ]
    }

    with patch(
        "src.ouroboros.attention.verification_blocked", side_effect=[False, True]
    ), patch(
        "src.ouroboros.attention.moltbook.create_comment",
        return_value={"post": {"id": "123"}},
    ), patch(
        "src.ouroboros.attention.publish", return_value=False
    ), patch(
        "src.ouroboros.attention.moltbook._request", return_value=comments
    ), patch(
        "src.ouroboros.attention.generate_reply", return_value="thanks for the comment"
    ):
        sent = step_replies(cfg, state, creds, client, model, now)

    assert sent == 0
    assert state["attention_day"]["replies"] == 0
