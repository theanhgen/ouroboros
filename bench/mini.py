"""The plain baseline: a model, a shell and nothing else.

The shape of mini-SWE-agent (one bash block per reply, linear history, no
tools, no gates), so the pipeline is compared with what the same model does on
the same bugs without it. Keep it plain: a fix that only this file needs
belongs in the pipeline, not here.
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

SYSTEM = """You fix bugs in a Python repository by running shell commands.

Every reply holds one short thought and exactly ONE command in a ```bash block:

```bash
sed -n 1,80p src/ouroboros/memory.py
```

Each command runs in a new shell in the repository root; nothing carries over but the files.
There is no network and no interactive program. Edit files with sed, a python heredoc or
cat <<'EOF'. When the bug is fixed and the tests pass, reply with exactly:

```bash
echo TASK_COMPLETE
```"""

RED = """Some tests of this repository fail because of a bug in src/ouroboros. Find the failing tests
(`python -m pytest -q -x --tb=short`), find the cause, and fix the code under src/ouroboros.
Do not edit the tests: they are right."""

GREEN = """This repository has a bug that no test covers yet:

{claim}

Find it, add a test under tests/ that fails because of it, and fix the code under src/ouroboros."""

BLOCK = re.compile(r"```(?:bash|sh|shell)?[ \t]*\n(.*?)\n?```", re.S)
OUTPUT_CAP = 10_000


def run_bash(command: str, repo: Path, env: dict, timeout: int = 180) -> str:
    try:
        proc = subprocess.run(["bash", "-c", command], cwd=repo, env=env, text=True, errors="replace",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, timeout=timeout)
        out, code = proc.stdout, proc.returncode
    except subprocess.TimeoutExpired:
        out, code = f"(killed after {timeout}s)", 124
    if len(out) > OUTPUT_CAP:
        half = OUTPUT_CAP // 2
        out = f"{out[:half]}\n... [{len(out) - OUTPUT_CAP} characters omitted] ...\n{out[-half:]}"
    return f"exit code {code}\n{out}"


def ask(client, model: str, messages: list):
    """One completion; a busy gateway is waited out, anything else is raised."""
    for attempt in range(5):
        try:
            return client.chat.completions.create(model=model, messages=messages, max_tokens=8000)
        except Exception as exc:
            busy = getattr(exc, "status_code", None) in (429, 500, 502, 503, 504)
            if not busy or "per-day" in str(exc) or attempt == 4:
                raise
            time.sleep(10 * 2 ** attempt)


def solve(client, model: str, repo: Path, env: dict, task: str, max_steps: int = 40,
          max_seconds: int = 1500) -> dict:
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    result = {"status": "out_of_steps", "steps": 0, "usage": usage}
    deadline = time.time() + max_seconds
    for step in range(1, max_steps + 1):
        if time.time() > deadline:
            result["status"] = "out_of_time"
            break
        resp = ask(client, model, messages)
        result["steps"] = step
        for key in usage:
            usage[key] += getattr(getattr(resp, "usage", None), key, 0) or 0
        text = (resp.choices[0].message.content or "") if resp.choices else ""
        print(f"--- step {step}\n{text}", flush=True)
        messages.append({"role": "assistant", "content": text or "(empty reply)"})
        blocks = BLOCK.findall(text)
        if len(blocks) != 1:
            messages.append({"role": "user", "content":
                             f"Your reply held {len(blocks)} ```bash blocks. Send exactly one."})
            continue
        if blocks[0].strip() == "echo TASK_COMPLETE":
            result["status"] = "success"
            break
        output = run_bash(blocks[0], repo, env)
        print(output, flush=True)
        messages.append({"role": "user", "content": output})
    return result
