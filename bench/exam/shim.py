"""Runs one frozen version of Ouroboros on one exam task. Executed inside the sandbox.

Every version from February 2026 on has the same entry point,
improvement.run_improvement_cycle(client, state, config, model). All assume the
repository is their own: source in src/ouroboros, tests in tests/. The shim
changes only what follows from that assumption, the same way for every version:

  - "source files" are the task's focus files (focus.py) and "test files" its
    test modules, because whole foreign codebases do not fit a prompt;
  - edits are allowed under the project's own package, and the list of
    Ouroboros's own untouchable file names (config.py, ...) is emptied;
  - pytest, python and grep are wrappers that use the project's environment,
    test files and source directory;
  - git, GitHub and notification side effects are recorded, not performed;
  - completions go to the exam gateway, which pins the model. The versions are
    told "gpt-4o" because the older ones pick their OpenAI code path by that name.

Prompts, parsing, planning, review, retries and every decision stay the
version's own.
"""

import json
import logging
import os
import pkgutil
import socket
import sys
import threading
import time
import traceback
from pathlib import Path


def bridge(sock_path: str) -> int:
    """127.0.0.1:port -> the gateway's unix socket; the sandbox has no other way out."""
    server = socket.create_server(("127.0.0.1", 0))

    def pump(a, b):
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        finally:
            for s in (a, b):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def serve():
        while True:
            conn, _ = server.accept()
            up = socket.socket(socket.AF_UNIX)
            up.connect(sock_path)
            threading.Thread(target=pump, args=(conn, up), daemon=True).start()
            threading.Thread(target=pump, args=(up, conn), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return server.getsockname()[1]


def everywhere(old, new) -> None:
    """Replace a function in every ouroboros module that holds a reference to it."""
    for name, mod in list(sys.modules.items()):
        if name.startswith("ouroboros"):
            for attr, val in list(vars(mod).items()):
                if val is old:
                    setattr(mod, attr, new)


def main() -> int:
    spec = json.loads(Path(sys.argv[1]).read_text())
    out = Path(spec["out"])
    snap = Path.cwd()
    record = {"cycle_status": "none", "stubbed": []}
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    base_url = f"http://127.0.0.1:{bridge(spec['socket'])}/v1"
    # Some versions build a second client for the reviewer; these reach it too.
    for var in ("OPENAI_API_KEY", "LLM_API_KEY"):
        os.environ[var] = "exam"
    os.environ["OPENAI_BASE_URL"] = base_url
    sys.path.insert(0, spec["agent_src"])

    import ouroboros
    from ouroboros import codebase, config, git_ops, improvement
    assert Path(ouroboros.__file__).is_relative_to(spec["agent_src"])
    for info in pkgutil.iter_modules(ouroboros.__path__):
        if info.name in ("lessons", "policies", "self_modify", "metrics", "wiki", "system", "backends"):
            __import__(f"ouroboros.{info.name}")

    everywhere(codebase.list_source_files, lambda root=None: [snap / f for f in spec["focus"]])
    everywhere(codebase.get_test_files, lambda root=None: [snap / f for f in spec["test_files"]])
    for name, mod in list(sys.modules.items()):
        if name.startswith("ouroboros") and hasattr(mod, "IMMUTABLE_FILES"):
            mod.IMMUTABLE_FILES = frozenset()

    real_init = config.SafetyConfig.__init__
    fields = {"allowed_modification_paths": tuple(spec["roots"]), "forbidden_modification_paths": (),
              "enable_auto_merge": False, "reviewer_model": spec["asked_model"], "generator_model": None,
              "identify_model": None, "plan_model": None, "local_model": None,
              "identify_backend": "openai", "plan_backend": "openai", "generator_backend": "openai",
              "reviewer_backend": "openai", "reviewer_base_url": None, "reviewer_api_key": None,
              "enable_docker_sandbox": False}

    def init(self, *a, **kw):
        real_init(self, *a, **kw)
        for k, v in fields.items():
            if hasattr(self, k):
                object.__setattr__(self, k, v)

    config.SafetyConfig.__init__ = init

    def stub(name, value):
        old = getattr(git_ops, name, None)
        if old is None:
            return

        def fn(*a, **kw):
            record["stubbed"].append(name)
            return value
        everywhere(old, fn)
        setattr(git_ops, name, fn)

    for name, value in (("pull_latest", False), ("has_open_improvement_prs", False), ("create_branch", None),
                        ("commit_changes", None), ("push_branch", None), ("checkout_branch", None),
                        ("create_pr", "exam://pr"), ("auto_merge_pr", False), ("current_branch", "main"),
                        ("create_issue", "exam://issue")):
        stub(name, value)

    # The versions start pytest and helper scripts with sys.executable.
    sys.executable = str(Path(spec["bin"]) / "python")

    import openai
    client = openai.OpenAI(api_key="exam", base_url=base_url, max_retries=0, timeout=900)
    t0 = time.time()
    try:
        res = improvement.run_improvement_cycle(client, {}, config=config.SafetyConfig(), model=spec["asked_model"])
        if res is not None:
            record.update(cycle_status=res.status, details=str(getattr(res, "details", "") or "")[:1500],
                          task=res.task.description[:800], target_files=res.task.target_files,
                          changed_files=[c.file_path for c in res.changes or []])
        else:
            record["cycle_status"] = "idle"
    except Exception:
        record.update(cycle_status="crashed", details=traceback.format_exc()[-1500:])
    record["seconds"] = round(time.time() - t0, 1)
    (out / "record.json").write_text(json.dumps(record))
    return 0


if __name__ == "__main__":
    sys.exit(main())
