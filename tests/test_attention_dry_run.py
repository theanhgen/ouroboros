from ouroboros import attention

class _Cfg:
    max_posts_per_day = 10
    post_interval_minutes = 1
    dry_run = True
    default_submolt = "m/general"

class _Creds:
    api_key = "test-key"

def test_dry_run_does_not_mark_focus_used(monkeypatch):
    history = [
        {
            "description": "Retrying the same migration after lock timeout",
            "outcome": "failed",
            "feedback": "Database lock timed out",
            "task_id": "task-1",
        },
        {
            "description": "Retrying the same migration after lock timeout",
            "outcome": "failed",
            "feedback": "Database lock timed out",
            "task_id": "task-1",
        },
        {
            "description": "Retrying the same migration after lock timeout",
            "outcome": "failed",
            "feedback": "Database lock timed out",
            "task_id": "task-1",
        },
    ]
    monkeypatch.setattr(attention, "_load_history", lambda: history)

    focuses = attention.build_focuses(history)
    assert len(focuses) == 1
    focus = attention.pick_focus(focuses, {"used_focus_keys": []})
    focus_key = focus["key"]

    monkeypatch.setattr(
        attention,
        "generate_incident_post",
        lambda *a, **k: {
            "title": "The lock timeout kept coming back",
            "content": "x" * 400,
        },
    )

    state = {"used_focus_keys": []}
    result = attention.step_post(
        _Cfg(), state, _Creds(), object(), "model", 100000, lambda *a, **k: None
    )

    assert result == "dry_run"
    assert state.get("used_focus_keys") == []
    assert attention.pick_focus(attention.build_focuses(history), state)["key"] == focus_key
