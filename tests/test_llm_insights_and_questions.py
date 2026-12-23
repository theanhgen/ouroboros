import pytest
from unittest.mock import MagicMock

from ouroboros.llm import extract_insights_batch, answer_question

def _make_client(content):
    client = MagicMock()
    mock_choice = MagicMock()
    mock_message = MagicMock()
    mock_message.content = content
    mock_choice.message = mock_message
    client.chat.completions.create.return_value = MagicMock(choices=[mock_choice])
    return client

def _make_failing_client():
    client = MagicMock()
    client.chat.completions.create.side_effect = Exception("API down")
    return client

class TestExtractInsightsBatch:
    def test_valid_json_returns_list(self):
        client = _make_client('[{"insight": "Users love caching", "confidence": 0.9}]')
        posts = [{"id": 1, "body": "Caching is great"}]
        result = extract_insights_batch(client, posts, "gpt-4")
        assert result == [{"insight": "Users love caching", "confidence": 0.9}]
        client.chat.completions.create.assert_called_once()

    @pytest.mark.xfail(reason="Currently returns None on failure to parse markdown")
    def test_markdown_fenced_json_is_stripped(self):
        client = _make_client('```json\n[{"insight": "Fenced insight"}]\n```')
        posts = [{"id": 1, "body": "Hello world"}]
        result = extract_insights_batch(client, posts, "gpt-4")
        assert result == [{"insight": "Fenced insight"}]

    @pytest.mark.xfail(reason="Currently returns None on failure")
    def test_empty_output_returns_empty_list(self):
        client = _make_client("")
        posts = [{"id": 1, "body": "Hello world"}]
        result = extract_insights_batch(client, posts, "gpt-4")
        assert result == []

    @pytest.mark.xfail(reason="Currently returns None on failure")
    def test_none_output_returns_empty_list(self):
        client = _make_client(None)
        posts = [{"id": 1, "body": "Hello world"}]
        result = extract_insights_batch(client, posts, "gpt-4")
        assert result == []

    @pytest.mark.xfail(reason="Currently returns None on failure")
    def test_invalid_json_returns_empty_list(self):
        client = _make_client("Sorry, I can't do that")
        posts = [{"id": 1, "body": "Hello world"}]
        result = extract_insights_batch(client, posts, "gpt-4")
        assert result == []

    @pytest.mark.xfail(reason="Currently swallows exceptions")
    def test_client_exception_propagates(self):
        client = _make_failing_client()
        posts = [{"id": 1, "body": "Hello world"}]
        with pytest.raises(Exception, match="API down"):
            extract_insights_batch(client, posts, "gpt-4")

class TestAnswerQuestion:
    @pytest.mark.xfail(reason="Currently returns string instead of dict")
    def test_valid_json_returns_dict(self):
        client = _make_client('{"answer": "It uses Redis", "confidence": 0.95}')
        result = answer_question(client, "How?", "summary", "gpt-4")
        assert result == {"answer": "It uses Redis", "confidence": 0.95}

    @pytest.mark.xfail(reason="Currently returns raw string instead of dict")
    def test_markdown_fenced_json_is_stripped(self):
        client = _make_client('```json\n{"answer": "Fenced answer"}\n```')
        result = answer_question(client, "How?", "summary", "gpt-4")
        assert result == {"answer": "Fenced answer"}

    @pytest.mark.xfail(reason="Currently returns empty string/None")
    def test_empty_output_returns_empty_dict(self):
        client = _make_client("")
        result = answer_question(client, "How?", "summary", "gpt-4")
        assert result == {}

    @pytest.mark.xfail(reason="Currently returns empty string/None")
    def test_none_output_returns_empty_dict(self):
        client = _make_client(None)
        result = answer_question(client, "How?", "summary", "gpt-4")
        assert result == {}

    @pytest.mark.xfail(reason="Currently returns raw error string")
    def test_invalid_json_returns_empty_dict(self):
        client = _make_client("I don't know")
        result = answer_question(client, "How?", "summary", "gpt-4")
        assert result == {}

    @pytest.mark.xfail(reason="Currently swallows exceptions")
    def test_client_exception_propagates(self):
        client = _make_failing_client()
        with pytest.raises(Exception, match="API down"):
            answer_question(client, "How?", "summary", "gpt-4")
