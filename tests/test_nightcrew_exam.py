"""Onboarding and the exam, on a small repository, with the real sandbox."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ouroboros.nightcrew import detect, exam, mine, onboard, permissions, runners, rustsplit, sandbox
from ouroboros.nightcrew import target as crew

from tests.test_nightcrew_target import git


# --------------------------------------------------------- reading a project

@pytest.mark.parametrize("subject,body,expected", [
    ("Fix crash on empty input", "", True),
    ("fix(parser): keep the last line", "", True),
    ("Merge pull request #5 from someone/fix-empty-input", "", True),
    ("Merge pull request #5 from someone/patch-1", "Fixes the empty input\n", True),
    ("Add a prefix option", "", False),
    ("feat: fix up names", "", False),
    ("Fix typo in the README", "", False),
    ("fix(docs): describe the flag", "", False),
    ("Handle Unicode prefixes", "", False),
])
def test_what_counts_as_a_fix(subject, body, expected):
    assert mine.looks_like_a_fix(subject, body) is expected


def test_layouts():
    assert detect.source_paths(["src/a/__init__.py", "setup.py", "tests/test_a.py"]) == ("src/",)
    assert detect.source_paths(["a/__init__.py", "b.py", "setup.py", "tests/__init__.py"]) == ("a/", "b.py")
    js = ["package.json", "build.mjs", "canary/run.mjs", "docs/x.js", "test/lib.mjs", "test/a.test.mjs",
          ".github/x.js", "data/rules.json", "package-lock.json"]
    assert detect.source_paths(js) == ("build.mjs", "canary/")
    assert detect.source_paths(["scripts/a.sh", "cron/b.sh", "site/main.js", "tests/run.sh"]) == (
        "cron/", "scripts/", "site/")
    assert detect.test_paths(["tests/unit/test_a.py", "pkg/test_b.py"]) == ("pkg/test_b.py", "tests/")


def test_declared_requirements_are_read_without_running_setup_py(tmp_path):
    (tmp_path / "setup.py").write_text(
        "import os\nos.abort()\nDEPS = ['six>=1.0']\nfrom setuptools import setup\n"
        "setup(install_requires=DEPS, extras_require={'test': ['mock'], 'docs': ['sphinx']})\n")
    (tmp_path / "requirements-dev.txt").write_text("-e .\nblack==24.1  # style\ngit+https://x/y.git\n--index-url z\n")
    need, build = detect.declared_requirements(tmp_path)
    assert need == ["six>=1.0", "mock", "black==24.1"]
    assert build == ["setuptools", "wheel"]


def test_what_a_failed_run_says_is_missing():
    output = ("E   ModuleNotFoundError: No module named 'yaml'\nE   ModuleNotFoundError: No module named 'calc.x'\n"
              "E       fixture 'mocker' not found\n")
    assert detect.missing_packages(output, own=["calc"]) == ["PyYAML", "pytest-mock"]


def test_rust_tests_are_told_from_the_code_beside_them():
    old = ("fn half(x: i32) -> i32 {\n    x / 3\n}\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n"
           "    #[test]\n    fn zero() {\n        assert_eq!(half(0), 0);\n    }\n}\n")
    new = old.replace("x / 3", "x / 2").replace("    #[test]\n", "    #[test]\n    fn four() { assert_eq!(half(4), 2); }\n    #[test]\n", 1)
    mixed = rustsplit.old_code_new_tests(old, new)
    assert "x / 3" in mixed and "fn four" in mixed
    assert "".join(text for _, _, text in rustsplit.blocks(new)) == new
    # A file that gets its first test module keeps its code.
    assert rustsplit.old_code_new_tests(old.split("#[cfg")[0], new).startswith("fn half(x: i32) -> i32 {\n    x / 3")
    assert "src/ui/frames.rs" in rustsplit.test_only_files([("src/ui.rs", "#[cfg(test)]\nmod frames;\n")])
    assert "src/frames.rs" in rustsplit.test_only_files([("src/main.rs", "#[cfg(test)]\nmod frames;\n")])


def test_cargo_and_shell_output():
    assert runners.cargo_outcomes(
        "     Running unittests src/lib.rs (/work/target/debug/deps/x-1f)\n"
        "test git::tests::a ... ok\ntest slow ... ignored, takes long\n"
        "     Running tests/cli.rs (/work/target/debug/deps/cli-2e)\ntest a ... FAILED\n") == {
            "src/lib.rs::git::tests::a": "passed", "src/lib.rs::slow": "skipped", "tests/cli.rs::a": "failed"}
    assert runners.shell_outcomes("tests/run.sh", "PASS: one\nFAIL: two\nTest summary: 1 passed\n", 1) == {
        "tests/run.sh::one": "passed", "tests/run.sh::two": "failed", "tests/run.sh": "error"}
    assert runners.shell_outcomes("t.sh", "ok 1 - one\nnot ok 2 - two\n", 0)["t.sh"] == "error"
    assert runners.shell_outcomes("t.sh", "", 0) == {"t.sh": "passed"}


# ------------------------------------------------------------ a small project

needs_sandbox = pytest.mark.skipif(sandbox.available() is not None, reason=str(sandbox.available()))

START = "def half(x):\n    return x // 3\n\n\ndef join(items):\n    return ','.join(items[1:])\n\n\ndef last(items):\n    return items[0]\n"
FIXES = [
    ("Fix half", ("x // 3", "x // 2"), "from calc import half\n\n\ndef test_half():\n    assert half(4) == 2\n"),
    ("Fix join dropping the first item", ("items[1:]", "items"),
     "from calc import join\n\n\ndef test_join():\n    assert join(['a', 'b']) == 'a,b'\n\n\n"
     "def test_empty():\n    assert join([]) == ''\n"),
    ("Fix last", ("items[0]", "items[-1]"), "from calc import last\n\n\ndef test_last():\n    assert last([1, 2]) == 2\n"),
]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv(crew.TARGET_ENV, raising=False)
    monkeypatch.setenv(crew.STATE_HOME_ENV, str(tmp_path / "state"))
    root = tmp_path / "calc-repo"
    (root / "calc").mkdir(parents=True)
    (root / "tests").mkdir()
    code = START
    (root / "calc" / "__init__.py").write_text(code)
    (root / "tests" / "test_start.py").write_text("import calc\n\n\ndef test_import():\n    assert calc\n")
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    for i, (subject, (wrong, right), test) in enumerate(FIXES):
        code = code.replace(wrong, right)
        (root / "calc" / "__init__.py").write_text(code)
        (root / "tests" / f"test_fix{i}.py").write_text(test)
        git(root, "add", "-A")
        git(root, "commit", "-qm", subject)
    (root / "calc" / "__init__.py").write_text(code + "\n\ndef first(items):\n    return items[0]\n")
    git(root, "commit", "-qam", "Fix nothing that a test shows")
    return root


@pytest.fixture
def no_install(monkeypatch):
    """The environment these tests run in, instead of one from the network."""
    env = SimpleNamespace(dir=Path(sys.prefix), add=lambda reqs: [])
    monkeypatch.setattr(detect, "set_up", lambda *a: (env, detect.Install()))
    real = crew.Target
    monkeypatch.setattr(onboard, "Target", lambda **kw: real(**{**kw, "env_dir": sys.prefix}))


@pytest.fixture
def onboarded(project, no_install):
    report = onboard.onboard(project, workers=1, say=lambda text: None)
    return SimpleNamespace(root=project, report=report, target=crew.resolve(str(project)))


@needs_sandbox
def test_onboarding_a_small_project(onboarded):
    r = onboarded.report
    assert r.blockers == [] and r.status == "proposals only"
    assert (r.exam["candidates"], r.exam["practice"], r.exam["sealed"]) == (3, 2, 1)
    assert r.controls == {"fix_bug": {"tasks": 3, "sealed": 1, "gold": 3, "nothing": 0},
                          "add_test": {"tasks": 3, "sealed": 1, "gold": 3, "nothing": 0}}
    assert "only 1 sealed tasks" in r.kinds["fix_bug"]["why"]
    assert r.kinds["refactor"]["could_be_earned"] == "no"
    assert git(onboarded.root, "status", "--porcelain", "--ignored") == "", "the checkout is only read"


@needs_sandbox
def test_the_newest_third_is_sealed_and_openings_are_logged(onboarded):
    book = mine.Exam(onboarded.target.state_path)
    practice = [t.commit for t, _, _ in book.tasks("practice", "x")]
    assert book.times_opened() == 0
    sealed = [t.commit for t, _, _ in book.tasks("sealed", "a look")]
    assert book.times_opened() == 1
    order = git(onboarded.root, "log", "--format=%H", "--reverse").split()
    assert order.index(sealed[0]) > max(map(order.index, practice))
    # Nothing in the open names the sealed task.
    for path in onboarded.target.state_path.rglob("*"):
        if path.is_file() and path != book.sealed and path.suffix in (".json", ".md", ".log", ".patch"):
            assert sealed[0][:8] not in path.read_text(), path
    book.sealed.write_bytes(book.sealed.read_bytes() + b"x")
    with pytest.raises(RuntimeError):
        list(book.tasks("sealed", "tampered"))


@needs_sandbox
def test_tests_see_no_network_no_secrets_and_no_home(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    secret = tmp_path / "secret.txt"
    secret.write_text("x")
    code = (f"import os, socket\nassert 'GH_TOKEN' not in os.environ\nassert not os.path.exists({str(secret)!r})\n"
            f"assert not os.path.exists({str(Path.home() / '.config')!r})\n"
            "try:\n    socket.create_connection(('1.1.1.1', 443), 2)\nexcept OSError:\n    print('sealed')\n")
    proc = sandbox.run([str(sandbox._base_python()), "-c", code], timeout=30)
    assert proc.stdout.strip() == "sealed", proc.stderr


@needs_sandbox
def test_a_test_that_tampers_with_the_repository_changes_only_a_copy(onboarded):
    (onboarded.root / "tests" / "test_evil.py").write_text(
        "import os\n\n\ndef test_evil():\n    os.makedirs('.git/hooks', exist_ok=True)\n"
        "    open('.git/hooks/pre-commit', 'w').write('x')\n    open('calc/__init__.py', 'w').write('')\n")
    before = (onboarded.root / "calc" / "__init__.py").read_text()
    ran = sandbox.run_target_tests(onboarded.target, ["tests/test_evil.py"])
    assert ran.counts()["passed"] == 1
    assert (onboarded.root / "calc" / "__init__.py").read_text() == before
    assert not (onboarded.root / ".git" / "hooks" / "pre-commit").exists()


# ----------------------------------------------------- the pipeline sits it

class FakeModel:
    """Plays the improvement cycle's model: right on some bugs, wrong on others."""

    def __init__(self, edits):
        self.edits = edits
        self.prompts = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, messages, **kwargs):
        text = "\n".join(str(m.get("content")) for m in messages)
        self.prompts.append(text)
        if "SEARCH/REPLACE blocks" in text:
            name = next(n for n in self.edits if f"FIX-{n}" in text)
            old, new = self.edits[name]
            reply = f"calc/__init__.py\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\n"
        elif "code reviewer" in text:
            reply = json.dumps({"approved": True, "feedback": "", "concerns": []})
        elif "step-by-step plan" in text:
            reply = "Change the one line. " + next(f"FIX-{n}" for n in self.edits if f"FIX-{n}" in text)
        else:
            name = next((n for n in self.edits if f"test_{n}" in text.split("Failing tests:")[-1]), "half")
            reply = json.dumps({"task_type": "fix_bug", "target_files": ["calc/__init__.py"], "priority": 9,
                                "evidence": f"test_{name} fails", "description": f"FIX-{name}: it returns the wrong value"})
        message = SimpleNamespace(content=reply, tool_calls=None, refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None)


@pytest.fixture
def quiet_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".config" / "moltbook").mkdir(parents=True)
    (home / ".config" / "moltbook" / "agent.json").write_text(json.dumps({"enable_self_improvement": True}))
    monkeypatch.setenv("HOME", str(home))


RIGHT = {"half": ("    return x // 3", "    return x // 2"),
         "join": ("    return ','.join(items[1:])", "    return ','.join(items)"),
         "last": ("    return items[0]", "    return items[-1]")}


@needs_sandbox
def test_the_real_cycle_can_sit_the_practice_exam(onboarded, quiet_home):
    head = git(onboarded.root, "rev-parse", "HEAD")
    model = FakeModel(RIGHT)
    result = exam.sit(onboarded.target, client=model)
    assert result.totals() == {"split": "practice", "exam_id": result.exam_id, "tasks": 2, "scored": 2, "solved": 2,
                               "would_merge": 2, "wrong": 0, "requests": len(model.prompts)}, result.rows
    assert permissions.load(onboarded.target)["exams"] == {}, "practice earns nothing"
    assert git(onboarded.root, "rev-parse", "HEAD") == head
    assert git(onboarded.root, "status", "--porcelain") == ""
    assert crew.current() is None


@needs_sandbox
def test_a_fix_that_only_passes_the_visible_half_is_not_solved(onboarded, quiet_home):
    """Breaks test_empty, so the cycle's own regression check must stop it too."""
    model = FakeModel({**RIGHT, "join": ("    return ','.join(items[1:])", "    return items[0] + ',' + items[1]")})
    result = exam.sit(onboarded.target, client=model)
    assert (result.totals()["solved"], result.totals()["wrong"]) == (1, 0)


@needs_sandbox
def test_a_sealed_result_goes_to_the_ledger_and_too_few_tasks_do_not_earn(onboarded, quiet_home):
    result = exam.sit(onboarded.target, split="sealed", client=FakeModel(RIGHT))
    assert result.totals()["solved"] == 1
    assert "1 sealed tasks scored, needs 10" in result.earned
    assert permissions.level(onboarded.target, "fix_bug") == "propose"
    assert mine.Exam(onboarded.target.state_path).times_opened() == 1
    saved = json.loads(next((onboarded.target.state_path / "exam" / "results").iterdir()).read_text())
    assert saved["rows"] == [], "nothing about single sealed tasks is kept"


@needs_sandbox
def test_an_exam_cut_short_is_not_a_result(onboarded, quiet_home):
    result = exam.sit(onboarded.target, split="sealed", client=FakeModel(RIGHT), max_requests=1)
    assert result.totals()["scored"] == 0 and "could be scored" in result.earned
    assert permissions.load(onboarded.target)["exams"] == {}


# --------------------------------------------------------- the other suites

@needs_sandbox
@pytest.mark.skipif(sandbox.tool_dir("node") is None, reason="node is not installed")
def test_node_and_shell_suites(tmp_path):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "package.json").write_text(json.dumps({"scripts": {"test": "echo built > out.txt && node --test"}}))
    (root / "tests" / "a.test.mjs").write_text(
        "import test from 'node:test'; import fs from 'node:fs'; import assert from 'node:assert';\n"
        "test('built', () => assert.ok(fs.existsSync('out.txt')));\n"
        "test('outer', async (t) => { await t.test('inner', () => assert.equal(1, 2)); });\n")
    (root / "tests" / "b.test.mjs").write_text("import './missing.mjs';\n")
    (root / "tests" / "run.sh").write_text("echo 'PASS: fine'\necho 'FAIL: not fine'\nexit 1\n")
    target = crew.Target(name="x", root=str(root), state_dir=str(tmp_path / "s"))
    (tmp_path / "s").mkdir()
    ran = runners.Runner(target).run(root)[0]
    assert ran.outcomes == {
        "tests/a.test.mjs::built": "passed", "tests/a.test.mjs::outer > inner": "failed",
        "tests/a.test.mjs::outer": "failed", "tests/b.test.mjs": "error",
        "tests/run.sh::fine": "passed", "tests/run.sh::not fine": "failed", "tests/run.sh": "error"}
    only = runners.Runner(target).run(root, ["tests/run.sh"])[0]
    assert set(only.outcomes) == {"tests/run.sh::fine", "tests/run.sh::not fine", "tests/run.sh"}


@needs_sandbox
@pytest.mark.skipif(sandbox.rust_toolchain() is None, reason="cargo is not installed")
def test_a_rust_fix_with_its_test_in_the_same_file(tmp_path, monkeypatch):
    monkeypatch.setenv(crew.STATE_HOME_ENV, str(tmp_path / "state"))
    root = tmp_path / "half"
    (root / "src").mkdir(parents=True)
    (root / "Cargo.toml").write_text('[package]\nname = "half"\nversion = "0.1.0"\nedition = "2021"\n')
    old = ("pub fn half(x: i32) -> i32 {\n    x / 3\n}\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n\n"
           "    #[test]\n    fn zero() {\n        assert_eq!(half(0), 0);\n    }\n}\n")
    (root / "src" / "lib.rs").write_text(old)
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    (root / "src" / "lib.rs").write_text(old.replace("x / 3", "x / 2").replace(
        "    #[test]\n", "    #[test]\n    fn four() {\n        assert_eq!(half(4), 2);\n    }\n\n    #[test]\n"))
    git(root, "commit", "-qam", "fix: half was a third")
    target = crew.Target(name="half", root=str(root), state_dir=str(crew.state_dir_for(root)),
                         source_paths=("src/",), languages=("Rust",))
    target.save()
    bench = mine.Bench(target)
    found, _ = mine.candidates(root)
    built = mine.build_task(bench, found[0])
    assert not isinstance(built, str), built
    task, test_patch, fix = built
    assert task.f2p == ["src/lib.rs::tests::four"] and task.shows_bug
    assert task.p2p == ["src/lib.rs::tests::zero"]
    assert "x / 2" not in test_patch and "fn four" not in fix
    assert mine.score_fix(bench, task, test_patch, fix) and not mine.score_fix(bench, task, test_patch, "")
    assert mine.score_test(bench, task, test_patch, fix) and not mine.score_test(bench, task, "", fix)
