"""Tests for holographic memory and AST-based code indexing."""

import sqlite3
import tempfile
from pathlib import Path
import pytest
import textwrap

from ouroboros import holographic as hrr
from ouroboros.memory import FactRetriever, IndexManager, MemoryStore


@pytest.fixture
def temp_store(tmp_path):
    db_path = tmp_path / "test_memory.db"
    store = MemoryStore(db_path=db_path)
    yield store
    store.close()


def _fact_by_id(store, fact_id):
    row = store._conn.execute(
        "SELECT fact_id, trust_score, retrieval_count, created_at "
        "FROM facts WHERE fact_id = ?",
        (fact_id,),
    ).fetchone()
    return dict(row) if row else None


def _set_fact_state(store, fact_id, **fields):
    assignments = [f"{name} = ?" for name in fields]
    store._conn.execute(
        f"UPDATE facts SET {', '.join(assignments)} WHERE fact_id = ?",
        [*fields.values(), fact_id],
    )
    store._conn.commit()


def _set_fact_hrr(store, fact_id, content, entities):
    vector = hrr.encode_fact(content, entities, store.hrr_dim)
    store._conn.execute(
        "UPDATE facts SET hrr_vector = ? WHERE fact_id = ?",
        (hrr.phases_to_bytes(vector), fact_id),
    )
    store._conn.commit()


def test_memory_store_index_code_normalizes_file_paths(temp_store):
    code_content = textwrap.dedent('''
        """Module docs."""

        def helper(value: int) -> str:
            """Helper docs."""
            return str(value)
    ''').strip()

    # Test with different path variations
    path_variations = [
        "src/helper.py",
        "src\\helper.py",
        "src/./helper.py",
        "src/../src/helper.py",
        "src//helper.py",
    ]

    normalized_paths = set()
    for path in path_variations:
        fact_ids = temp_store.index_code(path, code_content)
        facts = temp_store.list_facts(category="code")
        normalized_paths.update({fact["tags"] for fact in facts})

    assert len(normalized_paths) == 1
    assert normalized_paths == {"src/helper.py"}


def test_index_code_replaces_stale_facts_for_same_file(temp_store):
    old_content = textwrap.dedent('''
        class OldWidget:
            """Legacy Entity."""
            pass

        def stale_function():
            return None
    ''').strip()
    current_content = textwrap.dedent('''
        class CurrentWidget:
            """Current Entity."""
            pass

        def current_function():
            return None
    ''').strip()
    other_content = "class OtherWidget:\n    pass"

    old_ids = set(temp_store.index_code("src/widget.py", old_content))
    other_ids = set(temp_store.index_code("src/other.py", other_content))

    current_ids = set(temp_store.index_code("src/widget.py", current_content))
    facts = temp_store.list_facts(category="code", limit=20)
    fact_ids = {fact["fact_id"] for fact in facts}
    fact_contents = {fact["content"] for fact in facts}

    assert old_ids.isdisjoint(fact_ids)
    assert current_ids <= fact_ids
    assert other_ids <= fact_ids
    assert not any("OldWidget" in content for content in fact_contents)
    assert not any("stale_function" in content for content in fact_contents)
    assert "[code] src/widget.py: class CurrentWidget" in fact_contents
    assert "[code] src/widget.py: def current_function()" in fact_contents
    assert "[code] src/other.py: class OtherWidget" in fact_contents
    assert temp_store.search_facts("OldWidget", category="code") == []
    assert temp_store.search_facts("stale_function", category="code") == []
    assert any(
        "CurrentWidget" in result["content"]
        for result in temp_store.search_facts("CurrentWidget", category="code")
    )
    assert any(
        "OtherWidget" in result["content"]
        for result in temp_store.search_facts("OtherWidget", category="code")
    )

    placeholders = ",".join("?" for _ in old_ids)
    linked_stale_entities = temp_store._conn.execute(
        f"SELECT COUNT(*) FROM fact_entities WHERE fact_id IN ({placeholders})",
        list(old_ids),
    ).fetchone()[0]
    assert linked_stale_entities == 0
    if hrr.HAS_NUMPY:
        bank = temp_store._conn.execute(
            "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
            ("cat:code",),
        ).fetchone()
        assert bank["fact_count"] == len(facts)


def test_remove_code_file_deletes_exact_normalized_code_path(temp_store):
    deleted_content = textwrap.dedent('''
        class DeletedWidget:
            """Deleted Entity."""
            pass

        def removed_function():
            """Removed Function Entity."""
            return "gone"
    ''').strip()
    survivor_content = textwrap.dedent('''
        class SurvivorWidget:
            pass

        def survivor_function():
            return "alive"
    ''').strip()
    neighbor_content = "class NeighborWidget:\n    pass"

    manager = IndexManager(storage=temp_store)
    deleted_ids = set(temp_store.index_code(r"src\deleted.py", deleted_content))
    survivor_ids = set(temp_store.index_code("src/survivor.py", survivor_content))
    neighbor_ids = set(temp_store.index_code("src/deleted_extra.py", neighbor_content))
    note_id = temp_store.add_fact(
        'DeletedWidget archival note tagged "Deleted Entity".',
        category="notes",
        tags="src/deleted.py",
    )

    deleted_rows = [
        fact for fact in temp_store.list_facts(category="code", limit=20)
        if fact["fact_id"] in deleted_ids
    ]
    assert {fact["tags"] for fact in deleted_rows} == {"src/deleted.py"}
    assert any("[code] src/deleted.py: class DeletedWidget" == fact["content"]
               for fact in deleted_rows)

    assert manager.remove_file("src/./deleted.py") == len(deleted_ids)
    assert temp_store.remove_code_file(r"src\deleted.py") == 0
    assert temp_store.remove_code_file("src/missing.py") == 0

    facts = temp_store.list_facts(category="code", limit=20)
    fact_ids = {fact["fact_id"] for fact in facts}
    fact_contents = {fact["content"] for fact in facts}
    retriever = FactRetriever(temp_store)

    assert deleted_ids.isdisjoint(fact_ids)
    assert survivor_ids <= fact_ids
    assert neighbor_ids <= fact_ids
    assert _fact_by_id(temp_store, note_id) is not None
    assert temp_store.search_facts("DeletedWidget", category="code") == []
    assert temp_store.search_facts("removed_function", category="code") == []
    assert retriever.search("DeletedWidget", category="code") == []
    assert any("SurvivorWidget" in result["content"]
               for result in temp_store.search_facts("SurvivorWidget", category="code"))
    assert any("SurvivorWidget" in result["content"]
               for result in retriever.search("SurvivorWidget", category="code"))
    assert "[code] src/deleted_extra.py: class NeighborWidget" in fact_contents
    assert temp_store.search_facts("archival", category="notes")[0]["fact_id"] == note_id

    placeholders = ",".join("?" for _ in deleted_ids)
    linked_deleted_entities = temp_store._conn.execute(
        f"SELECT COUNT(*) FROM fact_entities WHERE fact_id IN ({placeholders})",
        list(deleted_ids),
    ).fetchone()[0]
    assert linked_deleted_entities == 0

    if hrr.HAS_NUMPY:
        bank = temp_store._conn.execute(
            "SELECT fact_count, vector FROM memory_banks WHERE bank_name = ?",
            ("cat:code",),
        ).fetchone()
        remaining_vectors = [
            hrr.bytes_to_phases(row["hrr_vector"])
            for row in temp_store._conn.execute(
                """
                SELECT hrr_vector FROM facts
                WHERE category = ? AND hrr_vector IS NOT NULL
                ORDER BY fact_id
                """,
                ("code",),
            )
        ]
        assert bank["fact_count"] == len(remaining_vectors) == len(survivor_ids | neighbor_ids)
        assert hrr.similarity(
            hrr.bytes_to_phases(bank["vector"]),
            hrr.bundle(*remaining_vectors),
        ) == pytest.approx(1.0)

        assert manager.remove_file("src/survivor.py") == len(survivor_ids)
        assert temp_store.remove_code_file("src/deleted_extra.py") == len(neighbor_ids)
        assert temp_store._conn.execute(
            "SELECT 1 FROM memory_banks WHERE bank_name = ?",
            ("cat:code",),
        ).fetchone() is None


def test_index_code_is_idempotent_for_unchanged_content(temp_store):
    code_content = textwrap.dedent('''
        """Stable module."""

        class StableWidget:
            pass

        def stable_function():
            return None
    ''').strip()

    first_ids = temp_store.index_code("src/stable.py", code_content)
    _set_fact_state(
        temp_store, first_ids[0],
        trust_score=0.91, retrieval_count=4, helpful_count=2,
    )
    before = [
        dict(row)
        for row in temp_store._conn.execute(
            """
            SELECT fact_id, content, category, tags, trust_score,
                   retrieval_count, helpful_count, created_at, updated_at
            FROM facts WHERE category = ? ORDER BY fact_id
            """,
            ("code",),
        )
    ]

    second_ids = temp_store.index_code("src/stable.py", code_content)
    after = [
        dict(row)
        for row in temp_store._conn.execute(
            """
            SELECT fact_id, content, category, tags, trust_score,
                   retrieval_count, helpful_count, created_at, updated_at
            FROM facts WHERE category = ? ORDER BY fact_id
            """,
            ("code",),
        )
    ]

    assert second_ids == first_ids
    assert len(after) == len(first_ids)
    assert len({row["content"] for row in after}) == len(after)
    assert after == before


def test_index_file_python_ast(temp_store):
    manager = IndexManager(storage=temp_store)

    code_content = textwrap.dedent('''
        """Module-level documentation."""

        class OuterClass:
            """Outer class doc."""
            
            def outer_method(self, a: int, b: str = "default") -> bool:
                """Method doc."""
                return True

            class InnerClass:
                pass

        async def standalone_async_func(x):
            """Async doc."""
            pass
    ''').strip()

    file_path = "src/example.py"
    manager.index_file(file_path, code_content)

    # Let's search for the indexed facts and check if they are correct
    facts = temp_store.list_facts(category="code")
    fact_contents = {f["content"] for f in facts}

    expected_facts = {
        "[code] src/example.py: module docstring: Module-level documentation.",
        "[code] src/example.py: class OuterClass",
        "[code] src/example.py: class OuterClass docstring: Outer class doc.",
        "[code] src/example.py: class OuterClass.InnerClass",
        "[code] src/example.py: def OuterClass.outer_method(self, a: int, b: str='default') -> bool",
        "[code] src/example.py: def OuterClass.outer_method docstring: Method doc.",
        "[code] src/example.py: async def standalone_async_func(x)",
        "[code] src/example.py: def standalone_async_func docstring: Async doc.",
    }

    # Verify that all expected facts are in fact_contents
    for expected in expected_facts:
        assert expected in fact_contents, f"Missing expected fact: {expected}"

    assert len(fact_contents) == len(expected_facts)


def test_index_file_fallback_syntax_error(temp_store):
    manager = IndexManager(storage=temp_store)

    # Python file with syntax error
    code_content = "class IncompleteOuter:\n  def method(self"
    file_path = "src/error.py"
    manager.index_file(file_path, code_content)

    facts = temp_store.list_facts(category="code")
    assert len(facts) == 1
    assert facts[0]["content"] == f"[code] src/error.py: {code_content}"


def test_index_code_malformed_reindex_preserves_previous_facts(temp_store):
    valid_content = textwrap.dedent('''
        """Valid module."""

        class KeptWidget:
            """Kept docs."""
            pass

        def kept_function():
            return None
    ''').strip()
    malformed_content = "class KeptWidget:\n  def broken(self"

    first_ids = temp_store.index_code("src/kept.py", valid_content)
    before = [
        dict(row)
        for row in temp_store._conn.execute(
            """
            SELECT fact_id, content, category, tags, trust_score,
                   retrieval_count, helpful_count, created_at, updated_at
            FROM facts WHERE category = ? ORDER BY fact_id
            """,
            ("code",),
        )
    ]

    second_ids = temp_store.index_code("src/kept.py", malformed_content)
    after = [
        dict(row)
        for row in temp_store._conn.execute(
            """
            SELECT fact_id, content, category, tags, trust_score,
                   retrieval_count, helpful_count, created_at, updated_at
            FROM facts WHERE category = ? ORDER BY fact_id
            """,
            ("code",),
        )
    ]

    assert sorted(second_ids) == sorted(first_ids)
    assert after == before
    assert not any("broken" in row["content"] for row in after)
    assert any(
        "kept_function" in result["content"]
        for result in temp_store.search_facts("kept_function", category="code")
    )


def test_index_code_visitor_error_falls_back_instead_of_partial_facts(temp_store, monkeypatch):
    from ouroboros import memory as memory_mod

    def boom(self, node):
        raise RuntimeError("visitor failed")

    monkeypatch.setattr(memory_mod.CodeASTVisitor, "visit", boom)
    content = '"""Doc."""\n\nclass Dropped:\n    pass'

    temp_store.index_code("src/partial.py", content)

    rows = temp_store._conn.execute(
        "SELECT content FROM facts WHERE category = ? AND tags = ?",
        ("code", "src/partial.py"),
    ).fetchall()
    assert [row["content"] for row in rows] == [f"[code] src/partial.py: {content}"]


def test_index_code_repeated_parse_failure_refreshes_fallback(temp_store):
    first = "def one(:\n    pass"
    second = "def two(:\n    pass"

    temp_store.index_code("src/broken.py", first)
    temp_store.index_code("src/broken.py", second)

    rows = temp_store._conn.execute(
        "SELECT content FROM facts WHERE category = ? AND tags = ?",
        ("code", "src/broken.py"),
    ).fetchall()
    assert [row["content"] for row in rows] == [f"[code] src/broken.py: {second}"]


def test_index_file_fallback_non_python(temp_store):
    manager = IndexManager(storage=temp_store)

    # Non-python file
    text_content = "This is some plain text document."
    file_path = "docs/readme.txt"
    manager.index_file(file_path, text_content)

    facts = temp_store.list_facts(category="code")
    assert len(facts) == 1
    assert facts[0]["content"] == f"[code] docs/readme.txt: {text_content}"


def test_index_file_fallback_empty_python(temp_store):
    manager = IndexManager(storage=temp_store)

    # Empty python file or python file with no structure (no docstring, no classes, no functions)
    code_content = ""
    file_path = "src/empty.py"
    manager.index_file(file_path, code_content)

    facts = temp_store.list_facts(category="code")
    assert len(facts) == 1
    assert facts[0]["content"] == f"[code] src/empty.py:"


def test_memory_store_crud_entities_search_and_feedback(temp_store):
    fact_id = temp_store.add_fact(
        'Ada Lovelace wrote "Analytical Engine" notes for '
        "'Bernoulli Numbers'.",
        category="history",
        tags="computing math",
    )

    assert temp_store.fact_count() == 1
    stored = temp_store.list_facts(category="history")
    assert stored[0]["fact_id"] == fact_id
    assert stored[0]["content"].startswith("Ada Lovelace wrote")
    assert stored[0]["tags"] == "computing math"
    assert stored[0]["trust_score"] == pytest.approx(0.5)

    linked_entities = {
        row["name"]
        for row in temp_store._conn.execute(
            "SELECT e.name FROM entities e "
            "JOIN fact_entities fe ON fe.entity_id = e.entity_id "
            "WHERE fe.fact_id = ?",
            (fact_id,),
        )
    }
    assert linked_entities == {
        "Ada Lovelace",
        "Analytical Engine",
        "Bernoulli Numbers",
    }

    results = temp_store.search_facts("math", category="history")
    assert [result["fact_id"] for result in results] == [fact_id]
    assert temp_store.list_facts()[0]["retrieval_count"] == 1

    helpful = temp_store.record_feedback(fact_id, helpful=True)
    assert helpful["old_trust"] == pytest.approx(0.5)
    assert helpful["new_trust"] == pytest.approx(0.55)
    unhelpful = temp_store.record_feedback(fact_id, helpful=False)
    assert unhelpful["new_trust"] == pytest.approx(0.45)
    after_feedback = temp_store.list_facts()[0]
    assert after_feedback["helpful_count"] == 1
    assert after_feedback["trust_score"] == pytest.approx(0.45)

    assert temp_store.update_fact(
        fact_id,
        content='Grace Hopper documented "FLOW MATIC" compilers.',
        category="software",
        tags="compiler",
        trust_delta=0.4,
    )
    updated = temp_store.search_facts("compilers", category="software", min_trust=0.8)
    assert [result["fact_id"] for result in updated] == [fact_id]
    assert temp_store.search_facts("Bernoulli", category="software") == []

    updated_entities = {
        row["name"]
        for row in temp_store._conn.execute(
            "SELECT e.name FROM entities e "
            "JOIN fact_entities fe ON fe.entity_id = e.entity_id "
            "WHERE fe.fact_id = ?",
            (fact_id,),
        )
    }
    assert updated_entities == {"Grace Hopper", "FLOW MATIC"}

    assert temp_store.remove_fact(fact_id)
    assert temp_store.fact_count() == 0
    assert temp_store.search_facts("compilers", category="software") == []
    assert not temp_store.update_fact(fact_id, trust_delta=0.1)
    assert not temp_store.remove_fact(fact_id)
    with pytest.raises(KeyError):
        temp_store.record_feedback(fact_id, helpful=True)


def test_update_fact_category_migration_updates_memory_bank_counts(temp_store):
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for memory bank assertions")

    source_ids = [
        temp_store.add_fact(f"source category fact {i}", category="source")
        for i in range(3)
    ]
    destination_id = temp_store.add_fact("destination category fact", category="destination")

    source_before = temp_store._conn.execute(
        "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
        ("cat:source",),
    ).fetchone()
    destination_before = temp_store._conn.execute(
        "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
        ("cat:destination",),
    ).fetchone()
    assert source_before["fact_count"] == 3
    assert destination_before["fact_count"] == 1

    assert temp_store.update_fact(source_ids[0], category="destination")

    source_facts = temp_store.list_facts(category="source")
    destination_facts = temp_store.list_facts(category="destination")
    assert {fact["fact_id"] for fact in source_facts} == set(source_ids[1:])
    assert {fact["fact_id"] for fact in destination_facts} == {
        source_ids[0],
        destination_id,
    }

    source_after = temp_store._conn.execute(
        "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
        ("cat:source",),
    ).fetchone()
    destination_after = temp_store._conn.execute(
        "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
        ("cat:destination",),
    ).fetchone()
    assert source_after["fact_count"] == 2
    assert destination_after["fact_count"] == 2


def test_prune_to_snr_capacity_limit(tmp_path):
    store = MemoryStore(db_path=tmp_path / "snr.db", hrr_dim=16)
    try:
        for i in range(6):
            store.add_fact(f"snr capacity fact {i}", category="test")

        assert store.prune_to_snr(category="test", min_snr=2.0) == 2

        count = store._conn.execute(
            "SELECT COUNT(*) FROM facts WHERE category = ?", ("test",)
        ).fetchone()[0]
        assert count == 4
    finally:
        store.close()


def test_prune_to_snr_selection_order(tmp_path):
    store = MemoryStore(db_path=tmp_path / "snr_order.db", hrr_dim=16)
    try:
        low_trust = store.add_fact("prune lowest trust", category="order")
        low_helpful = store.add_fact("prune lowest helpful count", category="order")
        older = store.add_fact("prune older equal fact", category="order")
        newer = store.add_fact("keep newer equal fact", category="order")
        keep_a = store.add_fact("keep trusted fact a", category="order")
        keep_b = store.add_fact("keep trusted fact b", category="order")
        keep_c = store.add_fact("keep trusted fact c", category="order")

        _set_fact_state(
            store, low_trust, trust_score=0.10, helpful_count=9,
            created_at="2024-01-05 00:00:00"
        )
        _set_fact_state(
            store, low_helpful, trust_score=0.20, helpful_count=0,
            created_at="2024-01-06 00:00:00"
        )
        _set_fact_state(
            store, older, trust_score=0.20, helpful_count=1,
            created_at="2024-01-01 00:00:00"
        )
        _set_fact_state(
            store, newer, trust_score=0.20, helpful_count=1,
            created_at="2024-01-02 00:00:00"
        )
        for fact_id in (keep_a, keep_b, keep_c):
            _set_fact_state(store, fact_id, trust_score=0.80, helpful_count=0)

        assert store.prune_to_snr(category="order", min_snr=2.0) == 3

        remaining = {
            row["fact_id"]
            for row in store._conn.execute("SELECT fact_id FROM facts")
        }
        assert {low_trust, low_helpful, older}.isdisjoint(remaining)
        assert {newer, keep_a, keep_b, keep_c} <= remaining
    finally:
        store.close()


def test_prune_to_snr_all_categories(tmp_path):
    store = MemoryStore(db_path=tmp_path / "snr_all.db", hrr_dim=16)
    try:
        for category, total in (("cat_a", 5), ("cat_b", 6), ("cat_c", 3)):
            for i in range(total):
                store.add_fact(f"{category} fact {i}", category=category)

        assert store.prune_to_snr(min_snr=2.0) == 3

        counts = dict(
            store._conn.execute(
                "SELECT category, COUNT(*) FROM facts GROUP BY category"
            ).fetchall()
        )
        assert counts == {"cat_a": 4, "cat_b": 4, "cat_c": 3}
    finally:
        store.close()


def test_prune_to_snr_under_capacity_no_op(tmp_path):
    store = MemoryStore(db_path=tmp_path / "snr_noop.db", hrr_dim=16)
    try:
        fact_ids = [
            store.add_fact(f"under capacity fact {i}", category="small")
            for i in range(3)
        ]

        assert store.prune_to_snr(category="small", min_snr=2.0) == 0

        remaining = [
            row["fact_id"]
            for row in store._conn.execute(
                "SELECT fact_id FROM facts WHERE category = ? ORDER BY fact_id",
                ("small",),
            )
        ]
        assert remaining == fact_ids
    finally:
        store.close()


@pytest.mark.parametrize("min_snr", [0, -1.0])
def test_prune_to_snr_invalid_min_snr(temp_store, min_snr):
    with pytest.raises(ValueError, match="min_snr must be positive"):
        temp_store.prune_to_snr(min_snr=min_snr)


def test_prune_to_snr_updates_memory_bank(tmp_path):
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for memory bank assertions")

    store = MemoryStore(db_path=tmp_path / "snr_bank.db", hrr_dim=16)
    try:
        for i in range(6):
            store.add_fact(f"memory bank fact {i}", category="bank")

        before = store._conn.execute(
            "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
            ("cat:bank",),
        ).fetchone()
        assert before["fact_count"] == 6

        assert store.prune_to_snr(category="bank", min_snr=2.0) == 2

        after = store._conn.execute(
            "SELECT fact_count FROM memory_banks WHERE bank_name = ?",
            ("cat:bank",),
        ).fetchone()
        assert after["fact_count"] == 4
    finally:
        store.close()


@pytest.mark.parametrize(
    "query",
    [
        "col:val",        # unknown column
        'foo"bar',        # unbalanced double quote
        '"unclosed',      # unterminated phrase
        "NEAR/",          # malformed NEAR
        "*",              # bare special-query prefix
        "***",
        '" "',
    ],
)
def test_search_facts_no_hits_for_fts5_syntax_text(temp_store, query):
    """FTS5 syntax characters in user text must not escape as an exception."""
    temp_store.add_fact("the cat sat on the mat", category="test")

    assert temp_store.search_facts(query) == []


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("cat:", "the cat sat on the mat"),          # punctuation is a separator
        ("issue:123", "see issue:123 for details"),  # colon is not a column filter
        ("http://example.com", "visit http://example.com now"),
        ("user's manual", "the user's manual"),
        ("a AND", "a AND b are both listed"),        # AND is not an operator
    ],
)
def test_search_facts_treats_query_as_literal_text(temp_store, query, expected):
    """Text with FTS5 metacharacters searches literally instead of failing."""
    for content in (
        "the cat sat on the mat",
        "see issue:123 for details",
        "visit http://example.com now",
        "the user's manual",
        "a AND b are both listed",
    ):
        temp_store.add_fact(content, category="test")

    assert [r["content"] for r in temp_store.search_facts(query)] == [expected]


def test_search_facts_handles_embedded_nul(temp_store):
    """U+0000 truncates the MATCH expression however it is quoted."""
    temp_store.add_fact("the cat sat on the mat", category="test")

    assert temp_store.search_facts("\x00") == []
    assert [r["content"] for r in temp_store.search_facts("cat\x00")] == [
        "the cat sat on the mat"
    ]
    assert [r["content"] for r in temp_store.search_facts("cat\x00mat")] == [
        "the cat sat on the mat"
    ]


@pytest.mark.parametrize("query", ["", "   ", "\x00", "\x00\x00"])
def test_search_facts_empty_query_short_circuits(temp_store, query):
    temp_store.add_fact("the cat sat on the mat", category="test")

    assert temp_store.search_facts(query) == []


def test_search_facts_no_hits_does_not_bump_retrieval_count(temp_store):
    fact_id = temp_store.add_fact("the cat sat on the mat", category="test")

    assert temp_store.search_facts("col:val") == []

    stored = temp_store.list_facts()[0]
    assert stored["fact_id"] == fact_id
    assert stored["retrieval_count"] == 0


@pytest.mark.parametrize(
    "query",
    [
        "col:val",
        'foo"bar',
        '"unclosed',
        "NEAR/",
        "*",
        "***",
        '" "',
    ],
)
def test_fact_retriever_fts_candidates_no_hits_for_fts5_syntax_text(
    temp_store,
    query,
):
    temp_store.add_fact("the cat sat on the mat", category="test")
    retriever = FactRetriever(temp_store, hrr_weight=0.0)

    assert retriever._fts_candidates(query, None, 0.3, 10) == []
    assert retriever.search(query) == []


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("cat:", "the cat sat on the mat"),
        ("issue:123", "see issue:123 for details"),
        ("http://example.com", "visit http://example.com now"),
        ("user's manual", "the user's manual"),
        # "parser AND", not "a AND": the RETRIEVER (unlike search_facts above)
        # compiles OR queries with stopwords filtered, so a query made only of
        # stopwords now compiles to nothing -- deliberately, because OR-ing
        # common English words floods the candidate set before the reranker
        # sees a relevant row. The property under test is unchanged: AND must
        # be a literal token, not an FTS5 operator.
        ("parser AND", "parser AND indexer are both listed"),
    ],
)
def test_fact_retriever_fts_candidates_treats_query_as_literal_text(
    temp_store,
    query,
    expected,
):
    for content in (
        "the cat sat on the mat",
        "see issue:123 for details",
        "visit http://example.com now",
        "the user's manual",
        "parser AND indexer are both listed",
    ):
        temp_store.add_fact(content, category="test")
    retriever = FactRetriever(
        temp_store,
        fts_weight=1.0,
        jaccard_weight=0.0,
        hrr_weight=0.0,
    )

    candidates = retriever._fts_candidates(query, "test", 0.3, 10)
    assert [result["content"] for result in candidates] == [expected]
    assert candidates[0]["fts_rank"] == pytest.approx(1.0)

    results = retriever.search(query, category="test")
    assert [result["content"] for result in results] == [expected]
    assert results[0]["score"] == pytest.approx(0.5)


@pytest.mark.parametrize("query", ["", "   ", "\x00", "\x00\x00"])
def test_fact_retriever_fts_candidates_empty_query_short_circuits(
    temp_store,
    query,
):
    temp_store.add_fact("the cat sat on the mat", category="test")
    temp_store._conn.execute("DROP TABLE facts_fts")
    retriever = FactRetriever(temp_store, hrr_weight=0.0)

    assert retriever._fts_candidates(query, None, 0.3, 10) == []
    assert retriever.search(query) == []


def test_fact_retriever_fts_candidates_propagates_real_database_errors(temp_store):
    temp_store.add_fact("the cat sat on the mat", category="test")
    temp_store._conn.execute("DROP TABLE facts_fts")

    with pytest.raises(sqlite3.OperationalError, match="facts_fts"):
        FactRetriever(temp_store)._fts_candidates("cat", None, 0.3, 10)


@pytest.mark.parametrize("hrr_dim", [0, -1, -1024])
def test_memory_store_rejects_non_positive_hrr_dim(tmp_path, hrr_dim):
    """Reject before touching the DB, so no partial fact row can be committed."""
    db_path = tmp_path / "bad_dim.db"

    with pytest.raises(ValueError, match="hrr_dim must be positive"):
        MemoryStore(db_path=db_path, hrr_dim=hrr_dim)

    assert not db_path.exists()


def test_search_facts_propagates_real_database_errors(temp_store):
    """Infrastructure failures must not be masked as "no results"."""
    temp_store.add_fact("the cat sat on the mat", category="test")
    temp_store._conn.execute("DROP TABLE facts_fts")

    with pytest.raises(sqlite3.OperationalError, match="facts_fts"):
        temp_store.search_facts("cat")


def test_fact_retriever_hybrid_search_uses_fts_jaccard_and_hrr(tmp_path):
    store = MemoryStore(db_path=tmp_path / "hybrid.db", hrr_dim=128)
    try:
        exact_id = store.add_fact("cache eviction", category="jaccard")
        noisy_id = store.add_fact(
            "cache eviction unrelated banana satellite calculus",
            category="jaccard",
        )
        jaccard_results = FactRetriever(
            store, fts_weight=0.0, jaccard_weight=1.0, hrr_weight=0.0
        ).search("cache eviction", category="jaccard", limit=2)
        assert [result["fact_id"] for result in jaccard_results] == [
            exact_id,
            noisy_id,
        ]
        assert jaccard_results[0]["score"] > jaccard_results[1]["score"]

        repeated_id = store.add_fact(
            "cache eviction cache eviction",
            category="fts",
        )
        plain_id = store.add_fact("cache eviction ordinary", category="fts")
        fts_results = FactRetriever(
            store, fts_weight=1.0, jaccard_weight=0.0, hrr_weight=0.0
        ).search("cache eviction", category="fts", limit=2)
        assert [result["fact_id"] for result in fts_results] == [
            repeated_id,
            plain_id,
        ]
        assert fts_results[0]["fts_rank"] > fts_results[1]["fts_rank"]

        if not hrr.HAS_NUMPY:
            pytest.skip("NumPy is required for HRR similarity assertions")

        matching_id = store.add_fact("vector probe cache", category="hrr")
        distant_id = store.add_fact("vector probe unrelated", category="hrr")
        query_vec = hrr.encode_text("vector probe", store.hrr_dim)
        distant_vec = hrr.encode_text("orthogonal archive", store.hrr_dim)
        store._conn.execute(
            "UPDATE facts SET hrr_vector = ? WHERE fact_id = ?",
            (hrr.phases_to_bytes(query_vec), matching_id),
        )
        store._conn.execute(
            "UPDATE facts SET hrr_vector = ? WHERE fact_id = ?",
            (hrr.phases_to_bytes(distant_vec), distant_id),
        )
        store._conn.commit()

        hrr_results = FactRetriever(
            store, fts_weight=0.0, jaccard_weight=0.0, hrr_weight=1.0
        ).search("vector probe", category="hrr", limit=2)
        assert [result["fact_id"] for result in hrr_results] == [
            matching_id,
            distant_id,
        ]
        assert hrr_results[0]["score"] == pytest.approx(0.5)
        assert hrr_results[0]["score"] > hrr_results[1]["score"]
    finally:
        store.close()


def test_fact_retriever_probe_returns_single_entity_matches(temp_store):
    first_id = temp_store.add_fact(
        'Ada Lovelace designed notes for the "Analytical Engine".',
        category="history",
    )
    second_id = temp_store.add_fact(
        'Ada Lovelace corresponded with "Charles Babbage".',
        category="history",
    )
    unrelated_id = temp_store.add_fact(
        'Grace Hopper popularized "COBOL".',
        category="history",
    )

    results = FactRetriever(temp_store).probe(
        "Ada Lovelace",
        category="history",
        limit=2,
    )

    assert [result["fact_id"] for result in results] == [first_id, second_id]
    assert unrelated_id not in {result["fact_id"] for result in results}
    assert all(result["score"] == pytest.approx(0.5) for result in results)
    assert _fact_by_id(temp_store, first_id)["retrieval_count"] == 1
    assert _fact_by_id(temp_store, second_id)["retrieval_count"] == 1
    assert _fact_by_id(temp_store, unrelated_id)["retrieval_count"] == 0


def test_fact_retriever_reason_returns_multi_entity_joint_matches(temp_store):
    joint_id = temp_store.add_fact(
        'Ada Lovelace documented the "Analytical Engine".',
        category="history",
    )
    ada_only_id = temp_store.add_fact(
        'Ada Lovelace corresponded with "Charles Babbage".',
        category="history",
    )
    engine_only_id = temp_store.add_fact(
        'Charles Babbage proposed the "Analytical Engine".',
        category="history",
    )

    results = FactRetriever(temp_store).reason(
        ["Ada Lovelace", "Analytical Engine"],
        category="history",
        limit=3,
    )

    assert [result["fact_id"] for result in results] == [joint_id]
    assert results[0]["score"] == pytest.approx(0.5)
    assert _fact_by_id(temp_store, joint_id)["retrieval_count"] == 1
    assert _fact_by_id(temp_store, ada_only_id)["retrieval_count"] == 0
    assert _fact_by_id(temp_store, engine_only_id)["retrieval_count"] == 0


def test_hrr_unbind_role_entity_recovers_bundled_entities():
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for HRR similarity assertions")

    dim = 1024
    role_entity = hrr.encode_atom("__hrr_role_entity__", dim)
    fact_vec = hrr.encode_fact(
        "lowercase analytical engine memo",
        ["Ada Lovelace", "Analytical Engine"],
        dim,
    )

    recovered = hrr.unbind(fact_vec, role_entity)
    ada_sim = hrr.similarity(recovered, hrr.encode_atom("ada lovelace", dim))
    engine_sim = hrr.similarity(recovered, hrr.encode_atom("analytical engine", dim))
    unrelated_sim = hrr.similarity(recovered, hrr.encode_atom("grace hopper", dim))

    assert ada_sim > unrelated_sim + 0.20
    assert engine_sim > unrelated_sim + 0.20
    assert max(ada_sim, engine_sim) > 0.30
    assert abs(unrelated_sim) < 0.15


def test_fact_retriever_probe_hrr_similarity_ranking(temp_store):
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for HRR retrieval assertions")

    target_content = "lowercase vector target memo"
    unrelated_content = "lowercase vector unrelated memo"
    target_id = temp_store.add_fact(target_content, category="hrr_probe_rank")
    unrelated_id = temp_store.add_fact(unrelated_content, category="hrr_probe_rank")
    _set_fact_hrr(temp_store, target_id, target_content, ["Ada Lovelace"])
    _set_fact_hrr(temp_store, unrelated_id, unrelated_content, ["Grace Hopper"])

    results = FactRetriever(temp_store).probe(
        "Ada Lovelace",
        category="hrr_probe_rank",
        limit=2,
    )

    assert [result["fact_id"] for result in results] == [target_id, unrelated_id]
    assert results[0]["score"] > results[1]["score"] + 0.05


def test_fact_retriever_reason_hrr_similarity_ranking(temp_store):
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for HRR retrieval assertions")

    targets = ["Ada Lovelace", "Analytical Engine"]
    role_entity = hrr.encode_atom("__hrr_role_entity__", temp_store.hrr_dim)
    target_vecs = [hrr.encode_atom(target.lower(), temp_store.hrr_dim) for target in targets]

    partial_vec = hrr.encode_fact("lowercase partial vector memo", [targets[0]], temp_store.hrr_dim)
    partial_recovered = hrr.unbind(partial_vec, role_entity)
    partial_min = min(hrr.similarity(partial_recovered, tv) for tv in target_vecs)
    unrelated_entity = None
    for candidate in ("Grace Hopper", "COBOL", "FORTRAN", "Compiler Design"):
        candidate_vec = hrr.encode_fact("lowercase unrelated vector memo", [candidate], temp_store.hrr_dim)
        candidate_recovered = hrr.unbind(candidate_vec, role_entity)
        candidate_min = min(hrr.similarity(candidate_recovered, tv) for tv in target_vecs)
        if partial_min > candidate_min + 0.02:
            unrelated_entity = candidate
            break
    assert unrelated_entity is not None

    joint_content = "lowercase joint vector memo"
    partial_content = "lowercase partial vector memo"
    unrelated_content = "lowercase unrelated vector memo"
    joint_id = temp_store.add_fact(joint_content, category="hrr_reason_rank")
    partial_id = temp_store.add_fact(partial_content, category="hrr_reason_rank")
    unrelated_id = temp_store.add_fact(unrelated_content, category="hrr_reason_rank")
    _set_fact_hrr(temp_store, joint_id, joint_content, targets)
    _set_fact_hrr(temp_store, partial_id, partial_content, [targets[0]])
    _set_fact_hrr(temp_store, unrelated_id, unrelated_content, [unrelated_entity])

    results = FactRetriever(temp_store).reason(
        targets,
        category="hrr_reason_rank",
        limit=3,
    )

    assert [result["fact_id"] for result in results] == [
        joint_id,
        partial_id,
        unrelated_id,
    ]
    assert results[0]["score"] > results[1]["score"] + 0.05


def test_fact_retriever_probe_and_reason_count_hrr_scored_results(temp_store):
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for HRR retrieval assertions")

    probe_ids = [
        temp_store.add_fact("alpha vector retrieval target", category="hrr_probe"),
        temp_store.add_fact("beta vector retrieval alternate", category="hrr_probe"),
    ]
    probe_results = FactRetriever(temp_store).probe(
        "unlinked probe entity",
        category="hrr_probe",
        limit=1,
    )

    assert len(probe_results) == 1
    assert _fact_by_id(temp_store, probe_results[0]["fact_id"])["retrieval_count"] == 1
    assert [
        _fact_by_id(temp_store, fact_id)["retrieval_count"]
        for fact_id in probe_ids
        if fact_id != probe_results[0]["fact_id"]
    ] == [0]

    reason_ids = [
        temp_store.add_fact("gamma vector reasoning target", category="hrr_reason"),
        temp_store.add_fact("delta vector reasoning alternate", category="hrr_reason"),
        temp_store.add_fact("epsilon vector reasoning reserve", category="hrr_reason"),
    ]
    reason_results = FactRetriever(temp_store).reason(
        ["unlinked reason one", "unlinked reason two"],
        category="hrr_reason",
        limit=2,
    )

    returned_reason_ids = {result["fact_id"] for result in reason_results}
    assert len(reason_results) == 2
    assert [
        _fact_by_id(temp_store, fact_id)["retrieval_count"]
        for fact_id in reason_ids
        if fact_id in returned_reason_ids
    ] == [1, 1]
    assert [
        _fact_by_id(temp_store, fact_id)["retrieval_count"]
        for fact_id in reason_ids
        if fact_id not in returned_reason_ids
    ] == [0]


def test_fact_retriever_contradict_detects_shared_entity_divergence(temp_store):
    if not hrr.HAS_NUMPY:
        pytest.skip("NumPy is required for HRR contradiction detection")

    green_id = temp_store.add_fact(
        'Project Atlas deployment status is "green".',
        category="ops",
    )
    red_id = temp_store.add_fact(
        'Project Atlas deployment status is "red".',
        category="ops",
    )
    unrelated_id = temp_store.add_fact(
        'Project Borealis deployment status is "stable".',
        category="ops",
    )

    contradictions = FactRetriever(temp_store).contradict(
        category="ops",
        threshold=0.05,
        limit=5,
    )
    matching = [
        item for item in contradictions
        if {item["fact_a"]["fact_id"], item["fact_b"]["fact_id"]} == {green_id, red_id}
    ]

    assert matching
    assert matching[0]["shared_entities"] == ["project atlas"]
    assert matching[0]["contradiction_score"] >= 0.05
    assert all(
        unrelated_id not in {item["fact_a"]["fact_id"], item["fact_b"]["fact_id"]}
        for item in contradictions
    )


def test_run_hygiene_resolves_contradiction_penalizes_lower_trust(temp_store):
    manager = IndexManager(storage=temp_store)
    low_id = temp_store.add_fact('Project Atlas deployment status is "red".')
    high_id = temp_store.add_fact('Project Atlas deployment status is "green".')
    _set_fact_state(temp_store, low_id, trust_score=0.30)
    _set_fact_state(temp_store, high_id, trust_score=0.70)
    manager._retriever.contradict = lambda: [
        {
            "fact_a": {"fact_id": high_id, "trust_score": 0.10},
            "fact_b": {"fact_id": low_id, "trust_score": 0.90},
        }
    ]

    assert manager.run_hygiene() == 0

    assert _fact_by_id(temp_store, low_id)["trust_score"] == pytest.approx(0.20)
    assert _fact_by_id(temp_store, high_id)["trust_score"] == pytest.approx(0.70)


def test_run_hygiene_resolves_contradiction_penalizes_older_equal_trust_fact(temp_store):
    manager = IndexManager(storage=temp_store)
    old_id = temp_store.add_fact('Project Atlas deployment status is "red".')
    new_id = temp_store.add_fact('Project Atlas deployment status is "green".')
    _set_fact_state(
        temp_store, old_id, trust_score=0.50, created_at="2024-01-01 00:00:00"
    )
    _set_fact_state(
        temp_store, new_id, trust_score=0.50, created_at="2024-01-02 00:00:00"
    )
    manager._retriever.contradict = lambda: [
        {"fact_a": {"fact_id": new_id}, "fact_b": {"fact_id": old_id}}
    ]

    assert manager.run_hygiene() == 0

    assert _fact_by_id(temp_store, old_id)["trust_score"] == pytest.approx(0.40)
    assert _fact_by_id(temp_store, new_id)["trust_score"] == pytest.approx(0.50)


def test_run_hygiene_skips_contradictions_with_removed_facts(temp_store):
    manager = IndexManager(storage=temp_store)
    removed_id = temp_store.add_fact('Project Atlas deployment status is "red".')
    survivor_id = temp_store.add_fact('Project Atlas deployment status is "green".')
    temp_store.remove_fact(removed_id)
    manager._retriever.contradict = lambda: [
        {"fact_a": {"fact_id": removed_id}, "fact_b": {"fact_id": survivor_id}}
    ]

    assert manager.run_hygiene() == 0
    assert _fact_by_id(temp_store, survivor_id)["trust_score"] == pytest.approx(0.50)


def test_run_hygiene_prunes_contradictory_fact_below_threshold(temp_store):
    manager = IndexManager(storage=temp_store)
    loser_id = temp_store.add_fact('Project Atlas deployment status is "red".')
    winner_id = temp_store.add_fact('Project Atlas deployment status is "green".')
    _set_fact_state(temp_store, loser_id, trust_score=0.10, retrieval_count=1)
    _set_fact_state(temp_store, winner_id, trust_score=0.60)
    manager._retriever.contradict = lambda: [
        {"fact_a": {"fact_id": loser_id}, "fact_b": {"fact_id": winner_id}}
    ]

    assert manager.run_hygiene() == 1

    assert _fact_by_id(temp_store, loser_id) is None
    assert _fact_by_id(temp_store, winner_id)["trust_score"] == pytest.approx(0.60)


def test_run_hygiene_spares_low_trust_facts_that_proved_useful(temp_store):
    """A reprieve is earned by being useful, not by being surfaced.

    This guard used to key on retrieval_count, back when nothing on the
    improvement cycle's path incremented it -- so "never retrieved" was every
    fact and the clause never fired. Now that retrieval counts, keying on it
    would invert the intent: a discredited fact retrieved once would become
    permanently unprunable, and the more often a bad fact got surfaced the
    safer it would be. helpful_count records the thing that should actually
    buy protection.
    """
    manager = IndexManager(storage=temp_store)
    never_useful_id = temp_store.add_fact("discarded low trust fact")
    was_useful_id = temp_store.add_fact("retained low trust fact that once helped")
    normal_id = temp_store.add_fact("retained ordinary fact")
    _set_fact_state(temp_store, never_useful_id, trust_score=0.05, retrieval_count=9)
    _set_fact_state(temp_store, was_useful_id, trust_score=0.05, retrieval_count=0)
    temp_store._conn.execute(
        "UPDATE facts SET helpful_count = 1 WHERE fact_id = ?", (was_useful_id,)
    )
    temp_store._conn.commit()
    manager._retriever.contradict = lambda: []

    assert manager.run_hygiene() == 1

    # Retrieved nine times and never once helpful -- being surfaced is not a defence.
    assert _fact_by_id(temp_store, never_useful_id) is None
    assert _fact_by_id(temp_store, was_useful_id)["trust_score"] == pytest.approx(0.05)
    assert _fact_by_id(temp_store, normal_id)["trust_score"] == pytest.approx(0.50)


def test_run_hygiene_prunes_to_snr(tmp_path):
    store = MemoryStore(db_path=tmp_path / "hygiene_snr.db", hrr_dim=16)
    try:
        manager = IndexManager(storage=store)
        manager._retriever.contradict = lambda: []
        for i in range(6):
            store.add_fact(f"hygiene snr fact {i}", category="hygiene")

        assert manager.run_hygiene() == 2

        count = store._conn.execute(
            "SELECT COUNT(*) FROM facts WHERE category = ?", ("hygiene",)
        ).fetchone()[0]
        assert count == 4
    finally:
        store.close()


def test_run_hygiene_calls_contradict_with_no_numpy(temp_store, monkeypatch):
    manager = IndexManager(storage=temp_store)
    fact_id = temp_store.add_fact("Project Atlas deployment status is stable.")
    original_contradict = FactRetriever.contradict
    called = False

    def spy_contradict(self):
        nonlocal called
        called = True
        return original_contradict(self)

    monkeypatch.setattr(FactRetriever, "contradict", spy_contradict)
    monkeypatch.setattr(hrr, "HAS_NUMPY", False)

    assert manager.run_hygiene() == 0
    assert called
    assert _fact_by_id(temp_store, fact_id) is not None


def test_index_code_normalization(tmp_path) -> None:
    """Ensure facts are normalized consistently, preventing data loss."""
    db_path = tmp_path / "memory.db"
    store = MemoryStore(db_path=db_path)

    try:
        # Test 1: file content ending with newline
        file_path = "/test/foo.py"
        content_with_newline = "def hello():\n    pass\n"
        ids1 = store.index_code(file_path, content_with_newline)
        count1 = store.fact_count()
        ids2 = store.index_code(file_path, content_with_newline)
        count2 = store.fact_count()
        assert ids1 == ids2, f"Fact IDs differ on re‑indexing of unchanged file (got {ids1} vs {ids2})"
        assert count1 == count2, f"Fact count changed after re‑indexing (got {count1} vs {count2})"

        # Test 2: content with leading/trailing spaces and newline
        content_stripped = "   def foo():\n       pass   \n   "
        ids3 = store.index_code("/test/bar.py", content_stripped)
        count3 = store.fact_count()
        ids4 = store.index_code("/test/bar.py", content_stripped)
        count4 = store.fact_count()
        assert ids3 == ids4, f"Fact IDs differ with stripped content (got {ids3} vs {ids4})"
        assert count3 == count4, f"Fact count changed with stripped content (got {count3} vs {count4})"
    finally:
        store.close()


def test_index_code_parse_failure_with_existing_ast_facts_preserves_and_rebuilds_hrr(temp_store):
    """When AST parsing fails but AST-derived facts exist, only AST-derived facts are preserved and HRR vectors are rebuilt."""
    import textwrap
    from ouroboros import holographic as hrr

    # Index a valid Python file to create AST-derived facts
    valid_content = textwrap.dedent('''
        class MyClass:
            """My class doc."""
            def method(self):
                return 42
    ''').strip()
    file_path = "src/valid.py"
    initial_ids = temp_store.index_code(file_path, valid_content)
    assert len(initial_ids) > 0

    # Verify that facts were created
    initial_facts = temp_store.list_facts(category="code")
    assert len(initial_facts) == len(initial_ids)

    # Determine which categories are present (code and possibly code_structure)
    all_categories = {fact["category"] for fact in temp_store.list_facts()}
    assert "code" in all_categories
    code_structure_present = "code_structure" in all_categories

    # Record the state of memory banks before the parse failure (if numpy available)
    if hrr.HAS_NUMPY:
        initial_bank_counts = {}
        for cat in ["code", "code_structure"]:
            if cat in all_categories:
                bank = temp_store._conn.execute(
                    "SELECT fact_count, vector FROM memory_banks WHERE bank_name = ?",
                    (f"cat:{cat}",),
                ).fetchone()
                assert bank is not None
                initial_bank_counts[cat] = bank
            else:
                # No facts in this category, ensure no bank entry
                bank = temp_store._conn.execute(
                    "SELECT 1 FROM memory_banks WHERE bank_name = ?",
                    (f"cat:{cat}",),
                ).fetchone()
                assert bank is None, f"Unexpected memory bank for category {cat}"

    # Now index the same file with malformed content that triggers AST parse failure
    malformed_content = "def broken(:"
    temp_store.index_code(file_path, malformed_content)

    # After the failure, the fallback logic should have filtered out any new fact,
    # leaving the original AST-derived facts intact.
    after_facts = temp_store.list_facts(category="code")
    assert len(after_facts) == len(initial_facts), "Fact count changed unexpectedly"

    # Ensure no fact contains the malformed content (stale content-prefix fact filtered)
    for fact in after_facts:
        assert malformed_content not in fact["content"]

    # Verify that memory banks have been rebuilt for 'code' and 'code_structure' categories.
    if hrr.HAS_NUMPY:
        for cat in ["code", "code_structure"]:
            if cat in all_categories:
                bank = temp_store._conn.execute(
                    "SELECT fact_count, vector FROM memory_banks WHERE bank_name = ?",
                    (f"cat:{cat}",),
                ).fetchone()
                assert bank is not None, f"Memory bank missing for category {cat}"

                # fact_count should match current number of facts in that category
                current_count = temp_store._conn.execute(
                    "SELECT COUNT(*) FROM facts WHERE category = ?",
                    (cat,),
                ).fetchone()[0]
                assert bank["fact_count"] == current_count, f"fact_count mismatch for {cat}"

                # The bank vector should match the bundle of current HRR vectors
                current_vectors = [
                    hrr.bytes_to_phases(row["hrr_vector"])
                    for row in temp_store._conn.execute(
                        "SELECT hrr_vector FROM facts WHERE category = ? AND hrr_vector IS NOT NULL",
                        (cat,),
                    )
                ]
                if current_vectors:
                    assert hrr.similarity(
                        hrr.bytes_to_phases(bank["vector"]),
                        hrr.bundle(*current_vectors),
                    ) == pytest.approx(1.0), f"Bank vector mismatch for {cat}"
            else:
                # No facts in this category, ensure no bank entry
                bank = temp_store._conn.execute(
                    "SELECT 1 FROM memory_banks WHERE bank_name = ?",
                    (f"cat:{cat}",),
                ).fetchone()
                assert bank is None, f"Unexpected memory bank for category {cat}"


def test_index_code_parse_failure_filters_stale_content_prefix_fact_and_rebuilds_memory_banks(temp_store, monkeypatch):
    """When a parse-failure creates a stale content-prefix fact, later successful indexing filters it out and rebuilds HRR vectors."""
    import textwrap
    from ouroboros import holographic as hrr
    from ouroboros import memory as memory_mod

    # First, cause a parse failure by monkeypatching the AST visitor to raise an error.
    original_visit = memory_mod.CodeASTVisitor.visit
    def boom(self, node):
        raise RuntimeError("visitor failed")
    monkeypatch.setattr(memory_mod.CodeASTVisitor, "visit", boom)

    # Index the file with some content; the visitor error will trigger fallback.
    content = '"""Doc."""\n\nclass Dropped:\n    pass'
    file_path = "src/fallback.py"
    fallback_ids = temp_store.index_code(file_path, content)
    # Expect a single fallback fact
    assert len(fallback_ids) == 1
    fallback_fact = temp_store.list_facts(category="code")[0]
    assert fallback_fact["content"] == f"[code] {file_path}: {content}"
    # Ensure no other facts for this file (only the fallback)
    assert len(temp_store.list_facts(category="code")) == 1

    # Now, revert the monkeypatch so that AST parsing works normally.
    monkeypatch.undo()

    # Index the same file with valid content that will be successfully parsed.
    valid_content = textwrap.dedent('''
        class ValidClass:
            """Valid doc."""
            def valid_method(self):
                return "ok"
    ''').strip()
    new_ids = temp_store.index_code(file_path, valid_content)

    # After successful indexing, there should be multiple facts (AST-derived) and no fallback.
    after_facts = temp_store.list_facts(category="code")
    assert len(after_facts) > 1
    # Ensure the stale content-prefix fact is not present
    for fact in after_facts:
        assert content not in fact["content"]
    # Verify that the new facts are AST-derived (they will contain class/method etc.)
    assert any("ValidClass" in fact["content"] for fact in after_facts)
    assert any("valid_method" in fact["content"] for fact in after_facts)

    # Determine categories present (code and possibly code_structure)
    all_categories = {fact["category"] for fact in temp_store.list_facts()}
    assert "code" in all_categories
    code_structure_present = "code_structure" in all_categories

    # Verify that memory banks have been rebuilt for 'code' and 'code_structure' categories.
    if hrr.HAS_NUMPY:
        for cat in ["code", "code_structure"]:
            if cat in all_categories:
                bank = temp_store._conn.execute(
                    "SELECT fact_count, vector FROM memory_banks WHERE bank_name = ?",
                    (f"cat:{cat}",),
                ).fetchone()
                assert bank is not None, f"Memory bank missing for category {cat}"

                current_count = temp_store._conn.execute(
                    "SELECT COUNT(*) FROM facts WHERE category = ?",
                    (cat,),
                ).fetchone()[0]
                assert bank["fact_count"] == current_count, f"fact_count mismatch for {cat}"

                # Additionally, bank vector should match bundle of current HRR vectors
                current_vectors = [
                    hrr.bytes_to_phases(row["hrr_vector"])
                    for row in temp_store._conn.execute(
                        "SELECT hrr_vector FROM facts WHERE category = ? AND hrr_vector IS NOT NULL",
                        (cat,),
                    )
                ]
                if current_vectors:
                    assert hrr.similarity(
                        hrr.bytes_to_phases(bank["vector"]),
                        hrr.bundle(*current_vectors),
                    ) == pytest.approx(1.0), f"Bank vector mismatch for {cat}"
            else:
                bank = temp_store._conn.execute(
                    "SELECT 1 FROM memory_banks WHERE bank_name = ?",
                    (f"cat:{cat}",),
                ).fetchone()
                assert bank is None, f"Unexpected memory bank for category {cat}"



def test_a_category_over_capacity_still_accepts_facts(tmp_path):
    """add_fact raised from _rebuild_bank once a category passed dim/2 facts (2026-12-08..10)."""
    if not hrr.HAS_NUMPY:
        pytest.skip("numpy not installed")
    store = MemoryStore(tmp_path / "m.db", hrr_dim=8)
    for i in range(6):
        store.add_fact(f"[failure] attempt number {i} on module{i}", category="failure")
    assert store._conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 6
    assert store._conn.execute("SELECT COUNT(*) FROM memory_banks WHERE bank_name='cat:failure'").fetchone()[0] == 0


def test_retrieved_context_drops_repeats_and_the_doubled_tag():
    class _R:
        def search(self, q, limit):
            f = {"category": "failure", "trust_score": 0.4, "score": 0.5,
                 "content": "[failure] Fix div in calc.py: regression"}
            return [dict(f), dict(f), dict(f, content="[failure] Fix mul in calc.py: no-op")]

    im = IndexManager.__new__(IndexManager)
    im._retriever = _R()
    ctx = im.retrieve_relevant_context("Fix div")
    assert "[failure] [failure]" not in ctx
    assert ctx.count("Fix div") == 1 and "Fix mul" in ctx

def test_list_facts_respects_category_and_limit(temp_store):
    for i in range(3):
        temp_store.add_fact(f"alpha fact {i}", category="alpha")
    for i in range(5):
        temp_store.add_fact(f"beta fact {i}", category="beta")

    alpha = temp_store.list_facts(category="alpha")
    assert len(alpha) == 3
    assert all(f["category"] == "alpha" for f in alpha)

    limited = temp_store.list_facts(category="beta", limit=2)
    assert len(limited) == 2
    assert all(f["category"] == "beta" for f in limited)

    total_limited = temp_store.list_facts(limit=4)
    assert len(total_limited) == 4

def test_search_facts_respects_min_trust(temp_store):
    low_id = temp_store.add_fact("low trust fact", category="science")
    high_id = temp_store.add_fact("high trust fact", category="science")
    temp_store.update_fact(low_id, trust_delta=-0.4)
    temp_store.update_fact(high_id, trust_delta=0.4)

    visible = temp_store.search_facts("fact", category="science", min_trust=0.8)
    visible_ids = {r["fact_id"] for r in visible}
    assert high_id in visible_ids
    assert low_id not in visible_ids

def test_update_fact_trust_delta_changes_search_visibility(temp_store):
    fact_id = temp_store.add_fact("hidden gem", category="archive")

    before = temp_store.search_facts("gem", category="archive", min_trust=0.9)
    assert before == []

    temp_store.update_fact(fact_id, trust_delta=0.5)

    after = temp_store.search_facts("gem", category="archive", min_trust=0.9)
    assert len(after) == 1
    assert after[0]["fact_id"] == fact_id

def test_index_code_then_search_finds_code_content(temp_store):
    code = textwrap.dedent('''
        def calculate_total(price, tax_rate):
            """Calculate total with tax."""
            return price * (1 + tax_rate)
    ''').strip()

    fact_ids = temp_store.index_code("src/billing.py", code)
    assert len(fact_ids) > 0

    results = temp_store.search_facts("calculate_total", category="code")
    assert len(results) >= 1
    assert any("calculate_total" in r["content"] for r in results)
    assert any("src/billing.py" in r["tags"] for r in results)
