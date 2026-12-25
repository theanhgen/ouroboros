"""bench/local.py: a model on this machine, through run.py's real sandbox. Slow."""

import os
import subprocess
import sys

import pytest
from test_solver_e2e import APPROVE, FIX, TASK, common, is_review
from fake_model import FakeModel

pytestmark = pytest.mark.skipif(common.LINUX and not common.jail.available(), reason="needs bubblewrap")

CALL = {"calls": [["read_file", {"path": "src/app.py"}]]}


def local(model, *options):
    return subprocess.run([sys.executable, str(common.BENCH / "local.py"), "--url", model.base_url,
                           "--model", "ouroboros-local", *options], capture_output=True, text=True,
                          env={**os.environ, "BENCH_LLM_API_KEY": "sk-local"})


def pick(body, n):
    """The client check asks three questions, then the task follows."""
    if n < 3:
        return [{"text": "ready"}, CALL, {"text": '{"value_of_x": 1}'}][n]
    if is_review(body):
        return APPROVE
    return {"calls": [["edit", FIX]]}


def test_a_bug_is_fixed_by_a_local_model_without_touching_the_shared_quota():
    before = common.LEDGER.read_text() if common.LEDGER.exists() else ""
    with FakeModel(pick=pick) as model:
        proc = local(model, "--", "--task", TASK, "--no-row")
    assert proc.returncode == 0, proc.stdout + proc.stderr[-2000:]
    assert "sandbox holds" in proc.stdout and "RESOLVED" in proc.stdout, proc.stdout
    assert (common.LEDGER.read_text() if common.LEDGER.exists() else "") == before


def test_a_model_that_cannot_call_tools_is_not_benched():
    with FakeModel([{"text": "ready"}]) as model:
        proc = local(model, "--", "--task", TASK, "--no-row")
    assert proc.returncode == 1 and "tool call" in proc.stdout and "sandbox holds" not in proc.stdout


def test_a_server_elsewhere_is_refused():
    proc = subprocess.run([sys.executable, str(common.BENCH / "local.py"), "--url", "http://example.com/v1",
                           "--model", "m"], capture_output=True, text=True)
    assert proc.returncode == 2 and "this machine" in proc.stderr
