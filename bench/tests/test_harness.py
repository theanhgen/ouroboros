"""Harness tests. Run explicitly: python -m pytest bench/tests (not in the main testpaths)."""

import http.server
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_tasks  # noqa: E402
import common  # noqa: E402
import gateway  # noqa: E402
import run  # noqa: E402

TASK = common.TASKS_DIR / "2026-09-25-3cc39930"


@pytest.fixture
def task():
    if not TASK.exists():
        pytest.skip("task set not built")
    return json.loads((TASK / "task.json").read_text())


def test_candidates_are_single_parent_fixes_touching_src_and_tests():
    cands = build_tasks.candidates(common.REPO)
    assert cands
    for c in cands:
        assert len(c["parent"].split()) == 1
        assert c["src"] and c["tests"]
        assert build_tasks.SUBJECT_RE.search(c["subject"])


def test_snapshot_has_no_history_and_no_agent_state(tmp_path, task):
    snap = tmp_path / "snap"
    common.materialize(common.REPO, task["parent"], snap, (TASK / "test.patch").read_text(),
                       init_git=True)
    for rel in common.STATE_PATHS:
        assert not (snap / rel).exists(), rel
    log = subprocess.run(["git", "log", "--oneline"], cwd=snap, capture_output=True, text=True).stdout
    assert len(log.splitlines()) == 1
    remotes = subprocess.run(["git", "remote"], cwd=snap, capture_output=True, text=True).stdout
    assert remotes.strip() == ""


def test_score_patch_carries_only_production_code(tmp_path, task):
    snap = tmp_path / "snap"
    common.materialize(common.REPO, task["parent"], snap, (TASK / "test.patch").read_text(),
                       init_git=True)
    (snap / "tests" / "conftest.py").write_text("def pytest_collection_modifyitems(items): pass\n")
    (snap / "conftest.py").write_text("# planted\n")
    (snap / "src" / "ouroboros" / "bench_marker.py").write_text("X = 1\n")
    patch = run.agent_src_patch(snap)
    assert "src/ouroboros/bench_marker.py" in patch
    assert "conftest" not in patch


def test_null_change_resolves_nothing_and_gold_resolves_all(tmp_path, task):
    snap = tmp_path / "snap"
    common.materialize(common.REPO, task["parent"], snap, (TASK / "test.patch").read_text())
    before = common.run_pytest(snap, task["test_files"], timeout=120)["outcomes"]
    assert not all(before.get(t) == "passed" for t in task["f2p"])
    common.apply_patch(snap, (TASK / "gold.patch").read_text())
    after = common.run_pytest(snap, task["test_files"], timeout=120)["outcomes"]
    assert all(after.get(t) == "passed" for t in task["f2p"] + task["p2p"])


def test_the_sandbox_holds():
    """Gold patches, $HOME, the history and the repository unreadable; no write
    outside the task dir; no network but the gateway."""
    if common.LINUX and not common.jail.available():
        pytest.skip("needs bubblewrap")
    found, wrong = run.probe_sandbox(network=False)
    assert not wrong, wrong
    assert found["read own snapshot"] == found["write own snapshot"] == "ALLOWED"
    assert found["network"].startswith("blocked")


def test_the_probe_notices_a_sandbox_that_does_not_hold(monkeypatch):
    monkeypatch.setattr(run, "sandbox_cmd", lambda cmd, *a, **kw: cmd)
    _, wrong = run.probe_sandbox(network=False)
    assert any(w.startswith("read gold patches: ALLOWED") for w in wrong)
    assert any(w.startswith("write repository: ALLOWED") for w in wrong)


def test_the_macos_profile_without_network_leaves_only_this_machine(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "LINUX", False)
    monkeypatch.setattr(run.common, "LINUX", False)
    profile = " ".join(run.sandbox_cmd(["true"], tmp_path, tmp_path, network=False))
    assert "(deny network*)" in profile and str(common.TASKS_DIR.resolve()) in profile
    assert str((common.REPO / "src").resolve()) in profile  # a shell must not read the fixes
    cycle = " ".join(run.sandbox_cmd(["true"], tmp_path, tmp_path, readable=(Path("x"),)))
    assert "(deny network*)" not in cycle and str((common.REPO / "src").resolve()) + '"' not in cycle


def ask(url, token, path="/chat/completions"):
    req = urllib.request.Request(url + path, data=b'{"model": "m", "messages": []}', method="POST",
                                 headers={"authorization": f"Bearer {token}", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def test_the_gateway_swaps_the_key_and_forwards_nothing_else(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    seen = []

    class Upstream(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen.append((self.path, self.headers["authorization"]))
            self.send_response(429)
            self.send_header("retry-after", "7")
            self.end_headers()
            self.wfile.write(b'{"error": "slow down"}')

        def log_message(self, *args):
            pass

    upstream = http.server.HTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    gate = gateway.Gateway(None, f"http://127.0.0.1:{upstream.server_port}/api/v1", "sk-real")
    try:
        assert ask(gate.inner_url, "sk-guess")[0] == 401
        assert ask(gate.inner_url, gate.token, "/models")[0] == 403
        assert not seen
        assert ask(gate.inner_url, gate.token) == (429, b'{"error": "slow down"}')
        assert seen == [("/api/v1/chat/completions", "Bearer sk-real")]
    finally:
        gate.close()
        upstream.shutdown()
