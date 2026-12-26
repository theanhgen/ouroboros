from unittest import mock

import pytest

from ouroboros import bluesky
from ouroboros.attention import cross_post_bluesky

class _Creds:
    api_key = "test-api-key"

def test_cross_post_bluesky_error_propagates():
    state = {}
    post = {"title": "A concrete failure", "content": "x" * 400}
    entry = {}
    notify = mock.Mock()

    with mock.patch.object(
        bluesky, "load_credentials", return_value=_Creds()
    ), mock.patch.object(
        bluesky, "create_session", side_effect=bluesky.BlueskyError("session failed")
    ):
        with pytest.raises(bluesky.BlueskyError):
            cross_post_bluesky(state, post, entry, notify)
