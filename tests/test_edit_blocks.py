"""SEARCH/REPLACE parsing: prose between blocks must not become a file path.

parse_edit_blocks takes a block's path from the last header line before it.
Prose the model writes between two blocks ("Now update the second
function.") used to overwrite that header, so the second edit targeted a
path that does not exist and generate_code burned its corrective retry on
it -- and still failed.
"""

from types import SimpleNamespace

from ouroboros.llm import generate_code, parse_edit_blocks

def _reply_with_prose_between_blocks() -> str:
    """Two edits to one file, with a prose sentence between the blocks."""
    return (
        "### src/app.py\n"
        "<<<<<<< SEARCH\n"
        "def old_a():\n"
        "    pass\n"
        "=======\n"
        "def new_a():\n"
        "    pass\n"
        ">>>>>>> REPLACE\n"
        "Now update the second function.\n"
        "<<<<<<< SEARCH\n"
        "def old_b():\n"
        "    pass\n"
        "=======\n"
        "def new_b():\n"
        "    pass\n"
        ">>>>>>> REPLACE\n"
    )

def test_prose_between_blocks_keeps_the_previous_path():
    blocks = parse_edit_blocks(_reply_with_prose_between_blocks())
    assert [path for path, _search, _replace in blocks] == [
        "src/app.py",
        "src/app.py",
    ]

class _FakeCompletions:
    def __init__(self, reply: str):
        self._reply = reply
        self.calls = 0

    def create(self, **_kwargs):
        self.calls += 1
        message = SimpleNamespace(content=self._reply)
        choice = SimpleNamespace(message=message, finish_reason="stop")
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=10)
        return SimpleNamespace(choices=[choice], usage=usage)

class _FakeChat:
    def __init__(self, completions):
        self.completions = completions

class _FakeClient:
    def __init__(self, reply: str):
        self.chat = _FakeChat(_FakeCompletions(reply))

def test_prose_between_blocks_applies_both_edits():
    client = _FakeClient(_reply_with_prose_between_blocks())
    files = {"src/app.py": "def old_a():\n    pass\n\n\ndef old_b():\n    pass\n"}
    errors: list = []
    changes, _usage = generate_code(
        client, "rename both functions", files, "none", on_error=errors.append
    )
    assert errors == []
    assert client.chat.completions.calls == 1
    assert changes == [
        {
            "file_path": "src/app.py",
            "new_content": "def new_a():\n    pass\n\n\ndef new_b():\n    pass\n",
            "description": "edit src/app.py",
        }
    ]

def test_header_after_prose_still_wins():
    reply = (
        "### src/a.py\n"
        "<<<<<<< SEARCH\n"
        "old_a()\n"
        "=======\n"
        "new_a()\n"
        ">>>>>>> REPLACE\n"
        "Now update the second file.\n"
        "### src/b.py\n"
        "<<<<<<< SEARCH\n"
        "old_b()\n"
        "=======\n"
        "new_b()\n"
        ">>>>>>> REPLACE\n"
    )
    blocks = parse_edit_blocks(reply)
    assert [path for path, _search, _replace in blocks] == ["src/a.py", "src/b.py"]
