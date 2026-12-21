"""A review that could not be read is not a review that objected.

18 of the recorded rejections were "Reviewer rejection: ..."; 5 of those were
actually "Reviewer failed to provide structured feedback" -- a parse failure
reported as the reviewer judging the change and finding a defect. The verdict
stays fail-closed (an unreadable review must never merge code); only the reason
changes, so the log distinguishes "objected" from "never answered".
"""

import json

import pytest

from ouroboros import llm


class _Client:
    """Duck-types the OpenAI client; returns whatever text it is given."""

    def __init__(self, text=None, exc=None):
        self._text, self._exc = text, exc
        self.chat = self

    @property
    def completions(self):
        return self

    def create(self, **_kw):
        if self._exc:
            raise self._exc
        msg = type("M", (), {"content": self._text})()
        choice = type("C", (), {"message": msg})()
        return type("R", (), {"choices": [choice], "usage": None})()


TASK = {"description": "fix a bug"}
CHANGES = [{"file_path": "a.py", "description": "d", "new_content": "x = 1"}]


def _review(client):
    return llm.review_code_changes(client, TASK, CHANGES, model="m")


class TestGenuineVerdicts:
    def test_approval_is_passed_through(self):
        ok, feedback, _ = _review(_Client(json.dumps({"approved": True, "feedback": "fine"})))
        assert ok is True
        assert feedback == "fine"

    def test_a_real_rejection_is_passed_through(self):
        ok, feedback, _ = _review(
            _Client(json.dumps({"approved": False, "feedback": "drops the None check"}))
        )
        assert ok is False
        assert "drops the None check" in feedback
        assert "not a rejection" not in feedback

    def test_json_wrapped_in_prose_still_parses(self):
        ok, _, _ = _review(_Client('Sure!\n{"approved": true, "feedback": "ok"}\nDone.'))
        assert ok is True


class TestFailuresAreNotRejections:
    def test_a_failed_call_says_so(self):
        ok, feedback, _ = _review(_Client(exc=RuntimeError("agy exited 1: permission denied")))
        assert ok is False, "must still fail closed"
        assert "not a rejection" in feedback
        assert "permission denied" in feedback

    def test_empty_output_says_so(self):
        ok, feedback, _ = _review(_Client(""))
        assert ok is False
        assert "not a rejection" in feedback
        assert "no output" in feedback

    def test_unparseable_output_says_so_and_shows_it(self):
        ok, feedback, _ = _review(_Client("I think this looks reasonable to me."))
        assert ok is False
        assert "not a rejection" in feedback
        assert "reasonable" in feedback, "the actual output should be quoted for diagnosis"

    def test_every_failure_mode_still_fails_closed(self):
        """Safety posture is unchanged -- only the reason improves."""
        for client in (_Client(exc=RuntimeError("boom")), _Client(""), _Client("prose")):
            ok, _, _ = _review(client)
            assert ok is False

    def test_the_three_failure_reasons_are_distinct(self):
        reasons = {
            _review(_Client(exc=RuntimeError("boom")))[1],
            _review(_Client(""))[1],
            _review(_Client("prose"))[1],
        }
        assert len(reasons) == 3, "a caller must be able to tell them apart"

    def test_a_failure_is_never_confusable_with_a_verdict(self):
        _, failure, _ = _review(_Client("prose"))
        _, verdict, _ = _review(
            _Client(json.dumps({"approved": False, "feedback": "real defect"}))
        )
        assert "not a rejection" in failure
        assert "not a rejection" not in verdict

RETIRED_404 = (
    "NotFoundError: Error code: 404 - {'error': {'message': "
    "'This model is unavailable for free. The paid version is available now - "
    "use this slug instead: meta/muse-ember-1.1', 'code': 404}}"
)

class _RecordingClient:
    """Records every create() call (kwargs) and replays scripted texts/exceptions."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.chat = self

    @property
    def completions(self):
        return self

    def create(self, **kw):
        self.calls.append(kw)
        if not self.responses:
            raise RuntimeError("no more scripted responses")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        msg = type("M", (), {"content": item})()
        choice = type("C", (), {"message": msg})()
        return type("R", (), {"choices": [choice], "usage": None})()

class TestModelRetirementRedirect:
    def test_retired_model_is_retried_with_suggested_slug(self, monkeypatch):
        monkeypatch.setattr(llm, "_review_slug_redirects", {})
        client = _RecordingClient(
            [RuntimeError(RETIRED_404), '{"approved": true, "feedback": ""}']
        )
        ok, feedback, _ = llm.review_code_changes(client, TASK, CHANGES, model="m")
        assert ok is True
        assert feedback == ""
        assert len(client.calls) == 2
        assert client.calls[1]["model"] == "meta/muse-ember-1.1"

    def test_second_call_goes_straight_to_redirect(self, monkeypatch):
        monkeypatch.setattr(llm, "_review_slug_redirects", {})
        client = _RecordingClient(
            [
                RuntimeError(RETIRED_404),
                '{"approved": true, "feedback": ""}',
                '{"approved": true, "feedback": ""}',
            ]
        )
        ok1, _, _ = llm.review_code_changes(client, TASK, CHANGES, model="m")
        assert ok1 is True
        assert len(client.calls) == 2
        assert client.calls[1]["model"] == "meta/muse-ember-1.1"

        ok2, _, _ = llm.review_code_changes(client, TASK, CHANGES, model="m")
        assert ok2 is True
        assert len(client.calls) == 3
        assert client.calls[2]["model"] == "meta/muse-ember-1.1"

    def test_404_without_slug_hint_fails_closed_after_one_call(self, monkeypatch):
        monkeypatch.setattr(llm, "_review_slug_redirects", {})
        client = _RecordingClient(
            [RuntimeError("NotFoundError: Error code: 404 - model retired, no hint")]
        )
        ok, feedback, _ = llm.review_code_changes(client, TASK, CHANGES, model="m")
        assert ok is False
        assert "not a rejection" in feedback
        assert len(client.calls) == 1


class _Choice:
    def __init__(self, content, finish_reason="stop"):
        self.message = type("M", (), {"content": content})()
        self.finish_reason = finish_reason


class _CutOffThenClient(_RecordingClient):
    """First reply hits the output cap; later ones are scripted texts."""

    def create(self, **kw):
        if not self.calls:
            self.calls.append(kw)
            return type("R", (), {"choices": [_Choice("", "length")], "usage": None})()
        return super().create(**kw)


class TestFreeToPaidAndTruncation:
    def test_a_free_reviewer_is_never_moved_to_the_paid_slug(self, monkeypatch):
        monkeypatch.setattr(llm, "_review_slug_redirects", {})
        client = _RecordingClient([RuntimeError(RETIRED_404), '{"approved": true, "feedback": ""}'])
        ok, feedback, _ = llm.review_code_changes(client, TASK, CHANGES, model="meta/muse-ember-1.1:free")
        assert ok is False and "not a rejection" in feedback
        assert len(client.calls) == 1
        assert llm._review_slug_redirects == {}

    def test_a_cut_off_verdict_is_asked_for_once_more(self):
        client = _CutOffThenClient(['{"approved": true, "feedback": ""}'])
        ok, feedback, _ = llm.review_code_changes(client, TASK, CHANGES, model="m")
        assert ok is True and feedback == ""
        assert len(client.calls) == 2
        assert "cut off" in client.calls[1]["messages"][1]["content"]

    def test_a_second_cut_off_still_fails_closed(self):
        class _AlwaysCutOff(_RecordingClient):
            def create(self, **kw):
                self.calls.append(kw)
                return type("R", (), {"choices": [_Choice("", "length")], "usage": None})()

        client = _AlwaysCutOff([])
        ok, feedback, _ = llm.review_code_changes(client, TASK, CHANGES, model="m")
        assert ok is False and "TruncatedResponse" in feedback
        assert len(client.calls) == 2
