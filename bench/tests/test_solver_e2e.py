"""The solver and the plain loop through run.py itself: real snapshot, real
sandbox, real HTTP, a scripted model. What the actions fix, the bench must score.

Slow (minutes): each test runs the suite of a snapshot several times.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402
from fake_model import FakeModel  # noqa: E402

pytestmark = pytest.mark.skipif(common.LINUX and not common.jail.available(), reason="needs bubblewrap")

TASK = "2026-07-30-2f70e808"  # dev: bundle() of no vectors must raise ValueError
FILE = "src/ouroboros/holographic.py"
FIX = {"path": FILE, "old": '    """Superposition via circular mean of complex exponentials."""\n    _require_numpy()\n',
       "new": '    """Superposition via circular mean of complex exponentials."""\n    _require_numpy()\n'
              "    if not vectors:\n        raise ValueError('At least one vector must be provided to bundle')\n"}
FIX_TEXT = f"EDIT {FILE}\n<<<<<<< SEARCH\n{FIX['old']}=======\n{FIX['new']}>>>>>>> REPLACE\n"
APPROVE = {"text": json.dumps({"approved": True, "verdict": "approve", "feedback": "", "issues": []})}


def is_review(body):
    return "review" in str(body["messages"][0]["content"]).lower()[:400]


def bench(tmp_path, script, *options):
    """run.py on one task against `script`; (row, the solver's requests)."""
    solver = []

    def pick(body, n):
        if is_review(body):
            return APPROVE
        solver.append(body)
        return script[min(len(solver), len(script)) - 1]

    with FakeModel(pick=pick) as model:
        env = {**os.environ, "BENCH_LLM_API_KEY": "sk-real-key", "BENCH_LLM_BASE_URL": model.base_url,
               "BENCH_IMPROVEMENT_MODEL": "fake/solver:free", "BENCH_REVIEWER_MODEL": "fake/reviewer:free",
               "BENCH_LEDGER": str(tmp_path / "ledger.tsv")}
        proc = subprocess.run([sys.executable, str(common.BENCH / "run.py"), "--task", TASK, "--no-row",
                               "--max-requests", "40", *options], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr[-2000:]
    run_dir = common.RESULTS_DIR / proc.stdout.split(":")[0]
    row = json.loads((run_dir / "rows.json").read_text())[0]
    everything = "".join(p.read_text(errors="replace") for p in run_dir.glob("*") if p.is_file())
    assert "sk-real-key" not in everything
    assert int((tmp_path / "ledger.tsv").read_text().split("\t")[2]) == row["requests"]
    return row, solver


def test_the_solver_fixes_a_real_bug_through_a_bad_gateway(tmp_path):
    row, seen = bench(tmp_path, [
        {"status": 429, "error": "rate limited upstream", "headers": {"retry-after": "1"}},
        {"text": ""},
        {"calls": [["read", '{"path": "src/ouro']], "finish": "length"},
        {"calls": [["grep", {"pattern": "def bundle"}], ["read", {"path": FILE, "start": 55, "end": 75}],
                   ["python", {"code": "import os; print('gold', os.path.exists('bench'), os.environ.get('LLM_API_KEY'))"}]]},
        {"calls": [["edit", FIX]]},
    ], "--mode", "cycle", "--solver")
    assert row["resolved"] and row["cycle_status"] == "success", row
    assert row["solver"]["requests"] == 5 and row["requests"] <= 7
    looked = " ".join(str(m.get("content")) for m in seen[4]["messages"])
    assert "gold False None" in looked and "def bundle" in looked


def test_text_mode_fixes_it_too_when_the_model_has_no_tools(tmp_path):
    row, seen = bench(tmp_path, [{"status": 404, "error": "No endpoints found that support tool use"},
                                 {"text": FIX_TEXT}], "--mode", "cycle", "--solver")
    assert row["resolved"] and "tools" not in seen[1]


def test_a_solver_that_never_fixes_it_merges_nothing(tmp_path):
    row, _ = bench(tmp_path, [{"text": "I am not sure."}], "--mode", "cycle", "--solver")
    assert not row["resolved"] and not row["would_merge"] and row["requests"] <= 6
    assert "Solver stopped" in row["details"]


def test_the_live_case_proves_its_bug_first(tmp_path):
    test = ("import pytest\nfrom ouroboros import holographic\n\n\ndef test_bundle_of_nothing_is_refused():\n"
            "    with pytest.raises(ValueError):\n        holographic.bundle()\n")
    row, seen = bench(tmp_path, [
        {"text": json.dumps({"task_type": "fix_bug", "priority": 9, "target_files": [FILE], "evidence": "bundle()",
                             "description": "bundle() of no vectors must raise ValueError"})},
        {"calls": [["edit", FIX]]},
        {"calls": [["create", {"path": "tests/test_bundle_empty.py", "content": test}]]},
        {"calls": [["edit", FIX]]},
    ], "--mode", "cycle", "--solver", "--hide-tests")
    assert "source is locked" in str(seen[2]["messages"])
    assert row["solver"]["proved"] and row["resolved"], row


def test_the_plain_loop_is_scored_the_same_way(tmp_path):
    script = f"python3 - <<'E'\np = {FILE!r}\ns = open(p).read()\nopen(p, 'w').write(s.replace({FIX['old']!r}, {FIX['new']!r}))\nE"
    row, _ = bench(tmp_path, [{"text": f"Look.\n```bash\ngrep -n 'def bundle' {FILE}\n```"},
                              {"text": f"Fix.\n```bash\n{script}\n```"},
                              {"text": "```bash\necho TASK_COMPLETE\n```"}], "--mode", "mini")
    assert row["resolved"] and row["requests"] == 3, row
