"""Behaviours of memory, holographic and storage_helper helpers that no other test asserts."""

import numpy as np
import pytest

from ouroboros.holographic import bundle, similarity
from ouroboros.memory import FactRetriever, _fts5_match_query
from ouroboros.storage_helper import load_json_file, write_json_file


def test_match_query_cap_keeps_longest_tokens_in_original_order():
    query = "fix parser bug holographic"
    assert _fts5_match_query(query, match_all=False, max_tokens=2) == (
        '"parser" OR "holographic"'
    )


def test_tokenize_lowercases_strips_punctuation_and_dedupes():
    assert FactRetriever._tokenize('Parser, (PARSER) "issue:123"! ...') == {
        "parser",
        "issue:123",
    }
    assert FactRetriever._tokenize("") == set()


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ({"x", "y"}, {"x", "y"}, 1.0),
        ({"x"}, {"y"}, 0.0),
        ({"x", "y"}, {"y", "z"}, 1 / 3),
        (set(), set(), 0.0),
    ],
)
def test_jaccard_is_intersection_over_union(a, b, expected):
    assert FactRetriever._jaccard(a, b) == pytest.approx(expected)


def test_similarity_of_all_zero_vectors_is_zero():
    zero = np.zeros(8)
    assert similarity(zero, zero) == 0.0


def test_bundle_of_one_vector_returns_the_same_phases():
    phases = np.array([0.5, 3.0, 6.0])  # 6.0 > pi, so the result must be wrapped back
    assert np.allclose(bundle(phases), phases)


def test_load_json_file_falls_back_to_default(tmp_path):
    assert load_json_file(tmp_path, "missing.json", default={"d": 1}) == {"d": 1}

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not json", encoding="utf-8")
    assert load_json_file(tmp_path, "corrupt.json", default=[]) == []
    assert corrupt.read_text(encoding="utf-8") == "{not json"


def test_write_json_file_creates_parents_and_overwrites(tmp_path):
    write_json_file(tmp_path, "a/b/data.json", {"old": 1})
    path = write_json_file(tmp_path, "a/b/data.json", {"new": [1, 2]})

    assert path == tmp_path / "a" / "b" / "data.json"
    assert load_json_file(tmp_path, "a/b/data.json") == {"new": [1, 2]}
    assert [p.name for p in path.parent.iterdir()] == ["data.json"]
