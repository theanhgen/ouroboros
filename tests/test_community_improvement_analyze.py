"""Regression tests for _step_analyze low-confidence handling."""

import json
from unittest.mock import MagicMock, patch

from src.ouroboros import llm
from src.ouroboros.community_improvement import _step_analyze

def test_low_confidence_analysis_returns_skipped_reason():
    """When LLM returns analysis with confidence < 0.6, _step_analyze returns
    the analysis dict with a skipped_reason field set to 'low_confidence'."""
    # Arrange
    state = {
        "community_improvement": {
            "description": "Fix off-by-one error in parser",
            "code_context": {"parser.py": "def parse(x): return x"},
            "comments_snapshot": [
                {
                    "author": "reviewer1",
                    "content": "Try adding a bounds check",
                    "comment_id": "comment_42",
                }
            ],
        }
    }
    client = MagicMock()
    cfg = MagicMock()
    cfg.improvement_model = "gpt-test"

    analysis_payload = {
        "has_actionable": True,
        "suggestions": [
            {
                "author": "reviewer1",
                "approach": "Try adding a bounds check",
                "comment_id": "comment_42",
                "confidence": 0.3,
                "code_snippets": [],
            }
        ],
    }

    # Act
    with patch.object(
        llm, "analyze_code_suggestions", return_value=analysis_payload
    ):
        result = _step_analyze(client, state, cfg)

    # Assert
    assert isinstance(result, dict)
    assert result.get("skipped_reason") == "low_confidence"
