"""How to run a repository's tests, per kind of test suite.

A repository can have several: a website with shell, Python and Node tests runs
all three. Every runner answers with {test id: outcome}, so mining and scoring
do not care which it was. Suites are looked for in the tree at hand, not in the
newest one: an old snapshot may not have them all.

pytest  Python test files, unittest classes included
node    `node --test` on JavaScript test files, after the steps package.json
        runs first (a build)
cargo   `cargo test`, unit tests inside the source files included
shell   a tests/run.sh, by the PASS/FAIL or TAP lines it prints
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from . import detect, sandbox
from .sandbox import REPO, TestRun
from .target import Target

# A cold Rust build, C dependencies included, on a busy small machine.
BUILD_TIMEOUT = 1500

_NODE_REPORTER = r'''
import path from "node:path";
const root = "/work/repo";
export default async function* (source) {
  const out = {}, names = [];
  for await (const { type, data } of source) {
    if (type === "test:start") { names[data.nesting] = data.name; continue; }
    if (type !== "test:pass" && type !== "test:fail") continue;
    const file = data.file ? path.relative(root, data.file) : "";
    const chain = [...names.slice(0, data.nesting), data.name];
    // A file that dies before its first test is reported as a test named
    // after the file. That is not a failing test.
    const whole = data.nesting === 0 && /\.[cm]?[jt]s$/.test(data.name);
    const id = whole ? path.relative(root, path.resolve(root, data.name)) : `${file}::${chain.join(" > ")}`;
    const state = type === "test:fail" ? (data.todo ? "skipped" : whole ? "error" : "failed")
      : data.skip || data.todo ? "skipped" : "passed";
    if (out[id] !== "failed" && out[id] !== "error") out[id] = state;
  }
  yield JSON.stringify(out);
}
'''


def _files(tree: Path) -> List[str]:
    """Every file in a tree but what a build or an install put there."""
    skip = {".git", "node_modules", "target", "build", "dist", "__pycache__"}
    out = []
    for base, dirs, names in os.walk(tree):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        rel = Path(base).relative_to(tree)
        out += [(rel / n).as_posix() for n in names]
    return sorted(out)


def suites(tree: Path, files: Optional[Sequence[str]] = None) -> Dict[str, List[str]]:
    """{runner: its test files} present in a tree."""
    files = list(files) if files is not None else _files(tree)
    out: Dict[str, List[str]] = {
        "pytest": [f for f in files if f.endswith(".py") and detect.is_test_module(f)],
        "node": [f for f in files if detect.is_js(f) and detect.is_test_module(f)],
        "cargo": [f for f in files if f.endswith(".rs")] if (tree / "Cargo.toml").is_file() else [],
        "shell": [f for f in files if detect.is_shell_suite(f)],
    }
    if out["cargo"] and not any(f.startswith("tests/") for f in out["cargo"]) and not any(
            "#[test]" in (tree / f).read_text(encoding="utf-8", errors="replace") for f in out["cargo"]):
        out["cargo"] = []
    return {name: found for name, found in out.items() if found}


def unsupported(tree: Path) -> List[str]:
    """Test tools a tree uses that no runner here knows."""
    script = _package_json(tree).get("scripts", {}).get("test", "")
    found = [tool for tool in ("jest", "vitest", "mocha", "ava", "tap", "karma", "playwright")
             if re.search(rf"(^|[\s/]){tool}\b", script)]
    files = _files(tree)
    if any(f.endswith(".bats") for f in files):
        found.append("bats")
    if (tree / "go.mod").is_file():
        found.append("go test")
    if any(f.endswith(("Package.swift", ".xcodeproj/project.pbxproj")) for f in files):
        found.append("Xcode or Swift tests")
    return found


def _package_json(tree: Path) -> dict:
    try:
        data = json.loads((tree / "package.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class Runner:
    """Runs whatever suites a tree has, for one target."""

    def __init__(self, target: Target, trusted: bool = True):
        """trusted is False where an agent's change is being tried out: it must
        not share a build cache with the runs that score it."""
        self.target = target
        self.state = target.state_path
        self.cargo_target = self.state / ("cargo-build" if trusted else "cargo-build-agent")
        self.node_cache = self.state / ("node-build" if trusted else "node-build-agent")
        self.notes: List[str] = []

    # ---------------------------------------------------------------- entry

    def run(self, tree: Path, files: Sequence[str] = (), timeout: int = 300,
            repeats: int = 1) -> List[TestRun]:
        """Run every suite, or only those `files` belong to, `repeats` times."""
        present = suites(tree)
        if files:
            present = {name: [f for f in found if f in set(files)] for name, found in present.items()}
            if any(f.endswith(".rs") for f in files) and (tree / "Cargo.toml").is_file():
                present["cargo"] = [f for f in files if f.endswith(".rs")]
            present = {name: found for name, found in present.items() if found}
        merged = [TestRun() for _ in range(repeats)]
        self._before(tree)
        for name, found in present.items():
            chosen = found if files else ()
            for total, got in zip(merged, getattr(self, f"_{name}")(tree, chosen, timeout, repeats)):
                total.outcomes.update({t: o for t, o in got.outcomes.items()
                                       if t not in self.target.known_failing})
                total.seconds += got.seconds
                total.timed_out |= got.timed_out
                total.returncode = total.returncode or got.returncode
                total.output += f"\n{got.output}" if total.output else got.output
        return merged

    def _command(self, script: str, tree: Path, out: Path, timeout: int, **mounts) -> Tuple[str, float, bool, int]:
        env = mounts.pop("env", {})
        t0 = time.time()
        try:
            proc = sandbox.run(["bash", "-c", script], cwd=REPO, timeout=timeout,
                               env={"NIGHTCREW_OUT": "/work/out", "CI": "1", **env},
                               write=[(tree, REPO), (out, "/work/out"), *mounts.pop("write", [])], **mounts)
        except subprocess.TimeoutExpired:
            return "Tests timed out", time.time() - t0, True, -1
        return proc.stdout + "\n" + proc.stderr, time.time() - t0, False, proc.returncode

    def _before(self, tree: Path) -> None:
        """Steps the owner said the tests need first. They may fail in an old tree."""
        node = sandbox.tool_dir("node")
        env = {"PATH": (f"{node}/bin:" if node else "") + "/usr/local/bin:/usr/bin:/bin"}
        for cmd in self.target.before:
            with tempfile.TemporaryDirectory(prefix="nightcrew-out-") as tmp:
                text, _, late, code = self._command(cmd, tree, Path(tmp), BUILD_TIMEOUT, env=env,
                                                    read=[(node, str(node))] if node else [])
            if code or late:
                self.notes.append(f"`{cmd}` failed at least once: {(text.strip().splitlines() or [''])[-1][:160]}")

    # --------------------------------------------------------------- python

    def _pytest(self, tree: Path, files: Sequence[str], timeout: int, repeats: int) -> List[TestRun]:
        return [sandbox.run_pytest(tree, Path(self.target.env_dir), files, timeout=timeout,
                                   deselect=self.target.known_failing) for _ in range(repeats)]

    # ----------------------------------------------------------------- node

    def _node_modules(self, tree: Path) -> Optional[Path]:
        """The packages this tree's lockfile asks for. Install scripts never run."""
        package = _package_json(tree)
        if not any(package.get(k) for k in ("dependencies", "devDependencies")):
            return None
        names = [n for n in ("package.json", "package-lock.json") if (tree / n).is_file()]
        # The version field changes with every release and changes no package.
        wanted = json.dumps({k: package.get(k) for k in ("dependencies", "devDependencies", "optionalDependencies")})
        lock = tree / "package-lock.json"
        lock_text = re.sub(r'"version": "[^"]*"', "", lock.read_text(errors="replace"), count=2) if lock.is_file() else ""
        cache = self.state / "node" / hashlib.sha256((wanted + lock_text).encode()).hexdigest()[:12]
        if (cache / "done").exists():
            return cache / "node_modules"
        shutil.rmtree(cache, ignore_errors=True)
        (cache / "node_modules").mkdir(parents=True)
        for name in names:
            shutil.copy2(tree / name, cache / name)
        verb = "ci" if lock.is_file() else "install"
        node = sandbox.tool_dir("node")
        proc = sandbox.run(["npm", verb, "--ignore-scripts", "--no-audit", "--no-fund", "--no-update-notifier"],
                           write=[(cache, "/work/deps")], read=[(node, str(node))], cwd="/work/deps", network=True,
                           env={"PATH": f"{node}/bin:/usr/bin:/bin"}, timeout=600)
        if proc.returncode:
            self.notes.append("npm could not install the packages of one lockfile: "
                              + (proc.stderr.strip().splitlines() or ["no output"])[-1][:200])
        (cache / "node_modules" / ".cache").mkdir(parents=True, exist_ok=True)
        (cache / "done").touch()
        return cache / "node_modules"

    def _node(self, tree: Path, files: Sequence[str], timeout: int, repeats: int) -> List[TestRun]:
        node = sandbox.tool_dir("node")
        if node is None:
            return [TestRun(output="node is not installed", returncode=-1)] * repeats
        read, write = [(node, str(node))], []
        modules = self._node_modules(tree)
        if modules is not None:
            read.append((modules, f"{REPO}/node_modules"))
            # Where build tools keep results they do not want to compute twice.
            self.node_cache.mkdir(parents=True, exist_ok=True)
            write.append((self.node_cache, f"{REPO}/node_modules/.cache"))
        files = files or suites(tree)["node"]
        script = _package_json(tree).get("scripts", {}).get("test", "")
        steps = [s.strip() for s in script.split("&&")]
        first = next((i for i, s in enumerate(steps) if "node --test" in s), 0)
        build = "".join(_step(s) for s in steps[:first])
        env = {"PATH": f"{REPO}/node_modules/.bin:{node}/bin:/usr/local/bin:/usr/bin:/bin"}
        out_runs = []
        for i in range(repeats):
            with tempfile.TemporaryDirectory(prefix="nightcrew-out-") as tmp:
                out = Path(tmp)
                (out / "reporter.mjs").write_text(_NODE_REPORTER)
                quoted = " ".join("'" + f.replace("'", "'\\''") + "'" for f in files)
                text, seconds, late, code = self._command(
                    f"{build if i == 0 else ''}node --test "
                    "--test-reporter=/work/out/reporter.mjs --test-reporter-destination=/work/out/node.json "
                    f"--test-reporter=spec --test-reporter-destination=stdout {quoted}",
                    tree, out, timeout, read=read, write=list(write), env=env)
                try:
                    outcomes = json.loads((out / "node.json").read_text())
                except (OSError, ValueError):
                    outcomes = {}
            out_runs.append(TestRun(outcomes, seconds, late, code, text))
        return out_runs

    # ----------------------------------------------------------------- rust

    def _cargo(self, tree: Path, files: Sequence[str], timeout: int, repeats: int) -> List[TestRun]:
        toolchain = sandbox.rust_toolchain()
        if toolchain is None:
            return [TestRun(output="cargo is not installed", returncode=-1)] * repeats
        home = self.state / "cargo-home"
        home.mkdir(parents=True, exist_ok=True)
        self.cargo_target.mkdir(parents=True, exist_ok=True)
        env = {"PATH": f"{toolchain}/bin:/usr/local/bin:/usr/bin:/bin", "CARGO_HOME": "/work/cargo",
               "CARGO_TARGET_DIR": "/work/target", "CARGO_TERM_COLOR": "never", "CARGO_INCREMENTAL": "0",
               "CARGO_PROFILE_TEST_DEBUG": "0", "CARGO_PROFILE_DEV_DEBUG": "0", "CARGO_BUILD_JOBS": "2"}
        read = [(toolchain, str(toolchain))]
        # Cargo decides what to rebuild by file times, and every snapshot sits
        # at the same path. Alone with the cache, and with every file newer
        # than the last build, it cannot mistake one snapshot for another.
        with open(self.state / f"{self.cargo_target.name}.lock", "w") as lock, \
                tempfile.TemporaryDirectory(prefix="nightcrew-out-") as tmp:
            fcntl.flock(lock, fcntl.LOCK_EX)
            sandbox.run(["cargo", "fetch"], write=[(home, "/work/cargo"), (tree, REPO)], read=read, cwd=REPO,
                        network=True, env=env, timeout=600)
            now = time.time()
            for rel in _files(tree):
                if not (tree / rel).is_symlink():
                    os.utime(tree / rel, (now, now))
            write = [(home, "/work/cargo"), (self.cargo_target, "/work/target")]
            text, seconds, late, code = self._command(
                "cargo test --offline --no-run", tree, Path(tmp), BUILD_TIMEOUT,
                write=list(write), read=read, env=env)
            if code:
                # The whole crate is one program: nothing in it can be judged.
                return [TestRun({"cargo build": "error"}, seconds, late, code, text)] * repeats
            runs = []
            for _ in range(repeats):
                text, seconds, late, code = self._command(
                    "cargo test --offline --no-fail-fast 2>&1", tree, Path(tmp), timeout,
                    write=list(write), read=read, env=env)
                runs.append(TestRun(cargo_outcomes(text), seconds, late, code, text))
            return runs

    # ---------------------------------------------------------------- shell

    def _shell(self, tree: Path, files: Sequence[str], timeout: int, repeats: int) -> List[TestRun]:
        files = files or suites(tree)["shell"]
        node = sandbox.tool_dir("node")
        env = {"PATH": (f"{node}/bin:" if node else "") + "/usr/local/bin:/usr/bin:/bin"}
        runs = []
        for i in range(repeats):
            total = TestRun()
            for rel in files:
                with tempfile.TemporaryDirectory(prefix="nightcrew-out-") as tmp:
                    text, seconds, late, code = self._command(
                        f"bash '{rel}'", tree, Path(tmp), timeout,
                        read=[(node, str(node))] if node else [], env=env)
                total.outcomes.update(shell_outcomes(rel, text, code))
                total.seconds += seconds
                total.timed_out |= late
                total.returncode = total.returncode or code
                total.output += text
            runs.append(total)
        return runs


def _step(cmd: str) -> str:
    """A step before the tests. Its failure is said, not fatal: the tests decide."""
    return f"({cmd}) >/tmp/step.log 2>&1 || {{ echo '[step before the tests failed]'; tail -5 /tmp/step.log; }}\n"


def cargo_outcomes(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    unit = ""
    for line in text.splitlines():
        # "Running unittests src/lib.rs (/work/target/debug/deps/x-1f2e)"
        match = re.match(r"\s*(?:Running (?:unittests )?(\S+) \(|Doc-tests (\S+))", line)
        if match:
            unit = match.group(1) or f"doc {match.group(2)}"
            continue
        match = re.match(r"test (.+?)(?: - should panic)? \.\.\. (?:.*\b)?(ok|FAILED|ignored)\b", line)
        if match:
            out[f"{unit}::{match.group(1)}"] = {"ok": "passed", "FAILED": "failed", "ignored": "skipped"}[match.group(2)]
    return out


def shell_outcomes(script: str, text: str, code: int) -> Dict[str, str]:
    """PASS/FAIL or ok/not ok lines, and the script's own exit status.

    A script that exits 0 having printed FAIL has still failed, and one that
    stops half way shows as an exit status that is not 0.
    """
    out: Dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"\s*(PASS(?:ED)?|FAIL(?:ED)?|ok|not ok|✓|✗|✔|✘)(?![A-Za-z])[\s:\]-]*(?:\d+\s*-?\s*)?(\S.*)$", line)
        if match:
            good = match.group(1) in ("PASS", "PASSED", "ok", "✓", "✔")
            name = f"{script}::{match.group(2).strip()}"
            out[name] = "passed" if good and out.get(name) != "failed" else "failed"
    out[script] = "passed" if code == 0 and "failed" not in out.values() else "error"
    return out


def missing_tools(tree: Path) -> List[str]:
    """What this machine lacks for the suites a tree has."""
    present = suites(tree)
    out = []
    if "node" in present and sandbox.tool_dir("node") is None:
        out.append("node")
    if "cargo" in present and sandbox.rust_toolchain() is None:
        out.append("cargo")
    return out


def languages(files: Iterable[str]) -> Tuple[str, ...]:
    """Languages of the project's own code, most files first."""
    counts: Dict[str, int] = {}
    for f in files:
        name = detect.LANGUAGE.get(Path(f).suffix)
        if name:
            counts[name] = counts.get(name, 0) + 1
    return tuple(sorted(counts, key=lambda k: (-counts[k], k)))
