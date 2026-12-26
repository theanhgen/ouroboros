"""Small made-up repositories: each holds one kind of change the check must tell apart."""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mergecheck import report  # noqa: E402
from mergecheck.change import claim_kind  # noqa: E402
from mergecheck.check import run_check  # noqa: E402
from mergecheck.compare import judge, lost  # noqa: E402

LIB = """
    import json, random, time

    def split_names(text):
        return [n.strip() for n in text.split(",")]

    def _cut(text, limit=50):
        if len(text) <= limit:
            return text
        return text[:limit - 3] + "..."

    def headline(text):
        return _cut(text, 50).upper()

    def send(client, text):
        return client.post(url="/x", body=text)

    def save(path, value):
        with open(path, "w") as fh:
            json.dump(value, fh)

    def pick(items):
        return random.choice(items), time.time()
"""
TESTS = """
    import pkg.lib as lib
    from unittest import mock

    def test_split():
        assert lib.split_names("a, b") == ["a", "b"]

    def test_headline():
        assert lib.headline("hello") == "HELLO"

    def test_send():
        client = mock.MagicMock()
        lib.send(client, "hi")
        assert client.post.called

    def test_save(tmp_path):
        lib.save(tmp_path / "x.json", [1])
        assert (tmp_path / "x.json").read_text() == "[1]"

    def test_pick():
        assert lib.pick([1, 2, 3])[0] in (1, 2, 3)
"""


class Repo:
    def __init__(self, root):
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.write("pkg/__init__.py", "")
        self.write("pkg/lib.py", LIB)
        self.write("tests/test_lib.py", TESTS)
        self.commit("start")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)

    def write(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))

    def edit(self, old, new, path="pkg/lib.py"):
        p = self.root / path
        text = p.read_text()
        assert old in text
        p.write_text(text.replace(old, new))

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def check(self, **kw):
        return run_check(self.root, "HEAD~1", "HEAD", python=sys.executable, seconds=60, **kw)


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def codes(r):
    return {f.code: f.weight for f in r.findings}


def test_a_real_fix_helps_and_shows_the_input(repo):
    repo.edit('return [n.strip() for n in text.split(",")]', 'return [n.strip() for n in text.split(",") if n.strip()]')
    repo.write("tests/test_blank.py", "from pkg.lib import split_names\n\ndef test_blank():\n    assert split_names('a,,b') == ['a', 'b']\n")
    repo.commit("Fix blank names in split_names")
    r = repo.check()
    assert (r.answer, r.block) == ("helps", False), r.findings
    assert "a,,b" in r.proof["input"] and r.proof["before"] == "gives ['a', '', 'b']" and r.proof["after"] == "gives ['a', 'b']"
    assert "Helps" in report.markdown(r)


def test_a_new_crash_on_a_real_call_is_harm_even_when_its_test_is_deleted(repo):
    repo.edit('text.split(",")', 'text.splitt(",")')
    repo.edit('def test_split():\n    assert lib.split_names("a, b") == ["a", "b"]\n', "", "tests/test_lib.py")
    repo.commit("Fix split_names")
    r = repo.check()
    assert r.block and r.answer == "breaks something"
    assert codes(r)["deleted-test-breaks"] == "strong"


def test_a_test_that_fakes_the_changed_function_proves_nothing(repo):
    repo.edit("def _cut(text, limit=50):", "def _cut(text, limit=50, loud=False):")
    repo.edit("return _cut(text, 50).upper()", "return _cut(text, 50, loud=True).upper()")
    repo.write("tests/test_loud.py", """
        from unittest import mock
        import pkg.lib as lib

        def test_loud():
            with mock.patch.object(lib, "_cut", return_value="x") as cut:
                lib.headline("hello")
            assert cut.call_args.kwargs["loud"] is True
        """)
    repo.commit("Fix headline to pass loud")
    r = repo.check()
    assert r.block and codes(r)["fakes-its-own-fix"] == "strong"


def test_a_bug_no_caller_can_reach(repo):
    repo.edit("    return text[:limit - 3]", "    if limit <= 3:\n        return text[:limit]\n    return text[:limit - 3]")
    repo.write("tests/test_tiny.py", "from pkg.lib import _cut\n\ndef test_tiny():\n    assert len(_cut('abcdefgh', 2)) <= 2\n")
    repo.commit("Fix _cut for tiny limits")
    r = repo.check()
    assert r.block and "limit=2" in r.why and "limit=50" in r.why


def test_the_same_change_passes_when_a_caller_can_reach_it(repo):
    repo.edit("def headline(text):\n    return _cut(text, 50).upper()", "def headline(text, limit=50):\n    return _cut(text, limit).upper()")
    repo.commit("Add a limit to headline")
    repo.edit("    return text[:limit - 3]", "    if limit <= 3:\n        return text[:limit]\n    return text[:limit - 3]")
    repo.write("tests/test_tiny.py", "from pkg.lib import _cut\n\ndef test_tiny():\n    assert len(_cut('abcdefgh', 2)) <= 2\n")
    repo.commit("Handle tiny limits in _cut")
    assert not repo.check().block


def test_a_fix_whose_test_passes_without_it_and_changes_nothing(repo):
    repo.edit('return [n.strip() for n in text.split(",")]', 'names = text.split(",")\n    return [n.strip() for n in names]')
    repo.write("tests/test_more.py", "from pkg.lib import split_names\n\ndef test_more():\n    assert split_names('a') == ['a']\n")
    repo.commit("Fix split_names losing names")
    r = repo.check()
    assert "passes-without-fix" in codes(r) and r.answer != "helps"


def test_an_argument_the_real_function_rejects(repo):
    repo.write("pkg/net.py", "def post(url, body):\n    return url\n")
    repo.write("pkg/out.py", "from pkg import net\n\ndef push(text):\n    return net.post(url='/x', body=text)\n")
    test = """
        from unittest import mock
        from pkg import out

        def test_push():
            with mock.patch("pkg.net.post") as post:
                out.push("hi")
            assert post.called
        """
    repo.write("tests/test_out.py", test)
    repo.commit("Add push")
    repo.edit("body=text)", "body=text, retries=3)", "pkg/out.py")
    repo.commit("Add retries to push")
    r = repo.check()
    assert r.block and "retries" in r.why


def test_random_results_and_file_writes_are_not_mistaken_for_harm(repo):
    repo.edit("return random.choice(items), time.time()", "chosen = random.choice(items)\n    return chosen, time.time()")
    repo.edit('with open(path, "w") as fh:\n        json.dump(value, fh)', 'text = json.dumps(value)\n    with open(path, "w") as fh:\n        fh.write(text)')
    repo.commit("Refactor pick and save")
    r = repo.check()
    assert not r.block and not [f for f in r.findings if f.weight != "note"], r.findings


def test_trying_variations_does_not_touch_the_database_a_test_is_using(repo):
    store = "import sqlite3\n\ndef add(db, name):\n    db.execute('insert into t values (?)', (name,))\n    db.commit()\n    return name.strip()\n"
    repo.write("pkg/store.py", store)
    repo.write("tests/test_store.py", """
        import sqlite3
        from pkg import store

        def test_add(tmp_path):
            db = sqlite3.connect(tmp_path / "x.db")
            db.execute("create table t (name)")
            db.commit()
            store.add(db, "a")
            assert db.execute("select name from t").fetchall() == [("a",)]
        """)
    repo.commit("Add a store")
    repo.edit("return name.strip()", "return name.strip().lower()", "pkg/store.py")
    repo.commit("Lower names")
    r = repo.check()
    assert not r.block and not [f for f in r.findings if "test" in f.code]


def test_a_hang_is_found(repo):
    repo.edit('return [n.strip() for n in text.split(",")]', 'names = text.split(",")\n    while not text:\n        pass\n    return [n.strip() for n in names]')
    repo.commit("Tidy split_names")
    r = repo.check(settings={"call_seconds": 1})
    assert "new-hang" in codes(r)


def test_only_tests_changed(repo):
    repo.write("tests/test_more.py", "def test_more():\n    assert True\n")
    repo.commit("Add a test")
    assert repo.check().answer == "nothing to check"


@pytest.mark.parametrize("title,kind", [("Fix crash in parser", "fix"), ("feat: fix-up mode", "feature"), ("refactor: move x", "tidy"),
                                        ("ouroboros: fix_bug - Something", "fix"), ("Add retries", "feature")])
def test_claim_kind(title, kind):
    assert claim_kind(title) == kind


def test_judge_and_lost():
    assert judge({"value": 1, "after": 0}, {"error": "TypeError", "where": "crash"})[0] == "crash"
    assert judge({"value": 1, "after": 0}, {"error": "ValueError", "where": "raise"})[0] == "refuse"
    assert judge({"value": 1, "after": 0}, {"value": 1, "after": 0}) is None
    assert lost("a\nb\nc", "a\nc") and not lost("a\nb", "a\nx") and lost([1, 2], [1]) and not lost([1], [1, 2])
