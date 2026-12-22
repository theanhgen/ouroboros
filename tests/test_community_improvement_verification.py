from unittest.mock import patch

from ouroboros.community_improvement import _step_post

def test_step_post_returns_verification_blocked_when_attention_blocks():
    state = {
        "community_improvement": {
            "status": "identified",
            "task_type": "bugfix",
            "description": "Something is broken",
            "target_files": ["src/foo.py"],
            "evidence": "tests fail",
        },
        "last_community_post": None,
    }

    def verification_blocked_stub(state, now):
        return True

    with patch("ouroboros.attention.verification_blocked", verification_blocked_stub):
        result = _step_post(None, state, None, None)

    assert result == "verification_blocked"
