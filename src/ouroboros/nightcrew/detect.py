"""Work out how to install and test a Python repository, without running it.

Declared dependencies are read, not executed: a setup.py is parsed for literal
lists. Then wheels only are downloaded (a wheel installs without running
anything), and the one step that runs the project's own code, its build, has
no network. What the declarations miss shows up as an import error when the
tests first run, and is added then, a few rounds at most.
"""

from __future__ import annotations

import ast
import configparser
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import sandbox
from .target import git

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    tomllib = None  # type: ignore[assignment]

_TEST_GROUP = re.compile(r"^(tests?|testing|dev|develop|development|ci)$", re.I)
_REQUIREMENT_FILES = re.compile(
    r"^(requirements|(test|tests|dev|testing)[-_]requirements|"
    r"requirements[-_](test|tests|testing|dev)|"
    r"requirements/(base|main|test|tests|testing|dev|ci))\.(txt|in)$", re.I)
_REQUIREMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[^\]]*\])?\s*([<>=!~(;].*)?$")

# Import name -> package, where the two differ.
_PACKAGE_FOR = {
    "yaml": "PyYAML", "attr": "attrs", "dateutil": "python-dateutil", "PIL": "Pillow",
    "bs4": "beautifulsoup4", "sklearn": "scikit-learn", "cv2": "opencv-python", "pkg_resources": "setuptools<81",
    "OpenSSL": "pyOpenSSL", "Crypto": "pycryptodome", "zmq": "pyzmq", "git": "GitPython",
    "dotenv": "python-dotenv", "jwt": "PyJWT", "docx": "python-docx", "google.protobuf": "protobuf",
}
# A pytest fixture or marker that only a plugin provides -> the plugin.
_PLUGIN_FOR = {
    "mocker": "pytest-mock", "benchmark": "pytest-benchmark", "httpbin": "pytest-httpbin",
    "httpserver": "pytest-httpserver", "requests_mock": "requests-mock", "snapshot": "syrupy",
    "freezer": "pytest-freezer", "aiohttp_client": "pytest-aiohttp", "subtests": "pytest-subtests",
    "testdir": "", "pytester": "", "httpx_mock": "pytest-httpx", "fs": "pyfakefs",
}
REPAIR_ROUNDS = 6

# Files at the top of a repository that are Python but not the project.
_TOOLING = {"setup.py", "conftest.py", "noxfile.py", "tasks.py", "fabfile.py", "docs.py", "release.py"}
_NOT_PACKAGES = {"tests", "test", "testing", "docs", "doc", "examples", "example", "tools", "scripts",
                 "benchmarks", "bench", "benchmark", "build", "dist", "ci"}


@dataclass
class Install:
    """What went into the environment, and what could not."""

    declared: List[str] = field(default_factory=list)
    build: List[str] = field(default_factory=list)
    guessed: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    project_installed: bool = False
    notes: List[str] = field(default_factory=list)
    generated: List[str] = field(default_factory=list)


# ------------------------------------------------------------------ layout

LANGUAGE = {".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
            ".ts": "TypeScript", ".tsx": "TypeScript", ".rs": "Rust", ".sh": "shell", ".swift": "Swift"}
_TEST_DIRS = ("tests", "test", "testing", "__tests__")
_JS_TEST = re.compile(r"(\.(test|spec)|_test)\.[cm]?[jt]sx?$|^test[-_].*\.[cm]?[jt]sx?$")


def is_js(path: str) -> bool:
    return LANGUAGE.get(Path(path).suffix) in ("JavaScript", "TypeScript")


def is_test_path(path: str) -> bool:
    parts = Path(path).parts
    name = parts[-1]
    return (any(p in _TEST_DIRS for p in parts[:-1]) or name.startswith("test_") or name.endswith("_test.py")
            or name in ("tests.py", "conftest.py") or bool(_JS_TEST.search(name)))


def is_shell_suite(path: str) -> bool:
    """A script that runs shell tests itself: tests/run.sh, tests/test_x.sh."""
    p = Path(path)
    return (p.suffix == ".sh" and len(p.parts) == 2 and p.parts[0] in _TEST_DIRS
            and (p.stem in ("run", "all", "runtests", "run_tests", "run-tests", "test") or p.stem.startswith("test")))


def is_test_module(path: str) -> bool:
    """A file a test runner starts from, as opposed to a helper beside it."""
    name = Path(path).name
    if is_js(path):
        return bool(_JS_TEST.search(name))
    if name.endswith(".rs"):
        return Path(path).parts[0] == "tests"
    return (name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py") or name == "tests.py")
            or is_shell_suite(path))


_NOT_SOURCE_DIRS = _TEST_DIRS + ("docs", "doc", "examples", "node_modules", "dist", "build", "target", "vendor")


def _any_source_paths(files: List[str]) -> Tuple[str, ...]:
    """Where a project that is not a Python package keeps its code.

    Top-level directories holding code, whole: the data and markup beside the
    code are part of what it does. Hidden directories, documents, manifests
    and lockfiles stay out, so nothing here covers CI or dependencies.
    """
    code = [f for f in files if Path(f).suffix in LANGUAGE and not is_test_path(f)]
    dirs = {f.split("/", 1)[0] for f in code if "/" in f}
    return tuple(sorted([f"{d}/" for d in dirs if not d.startswith(".") and d.lower() not in _NOT_SOURCE_DIRS]
                        + [f for f in code if "/" not in f and f not in _TOOLING]))


def source_paths(files: Iterable[str]) -> Tuple[str, ...]:
    """The project's own code in a file listing."""
    files = list(files)
    manifests = {"pyproject.toml", "setup.py", "setup.cfg"}
    if "package.json" in files or "Cargo.toml" in files or not (
            manifests & set(files) or any(f.count("/") == 1 and f.endswith("/__init__.py") for f in files)):
        return _any_source_paths(files)
    if any(f.startswith("src/") and f.endswith(".py") for f in files):
        return ("src/",)
    packages = sorted({f.split("/", 1)[0] for f in files if f.count("/") == 1 and f.endswith("/__init__.py")})
    packages = [p for p in packages if p.lower() not in _NOT_PACKAGES]
    modules = sorted(f for f in files if "/" not in f and f.endswith(".py")
                     and f not in _TOOLING and not is_test_path(f))
    return tuple(f"{p}/" for p in packages) + tuple(modules)


def test_paths(files: Iterable[str]) -> Tuple[str, ...]:
    """Directories (or files) holding tests, outermost only."""
    found: Set[str] = set()
    for f in files:
        if not is_test_module(f):
            continue
        parts = Path(f).parts
        for i, part in enumerate(parts[:-1]):
            if part in _TEST_DIRS:
                found.add("/".join(parts[: i + 1]) + "/")
                break
        else:
            found.add(f)
    return tuple(sorted(found))


def under(path: str, roots: Iterable[str]) -> bool:
    return any(path == r or (r.endswith("/") and path.startswith(r)) for r in roots)


# ------------------------------------------------------------ declarations

def _toml(path: Path) -> dict:
    if tomllib is None or not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _lines(text: str) -> List[str]:
    out = []
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if _REQUIREMENT.match(line):
            out.append(line)
    return out


def _setup_py_requirements(path: Path) -> List[str]:
    """Literal install_requires/tests_require/extras_require of a setup.py."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return []
    names: Dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            names[node.targets[0].id] = node.value

    def literal(node: ast.expr):
        if isinstance(node, ast.Name):
            node = names.get(node.id, node)
        try:
            return ast.literal_eval(node)
        except (ValueError, TypeError, SyntaxError):
            return None

    out: List[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "setup"):
            continue
        for kw in node.keywords:
            value = literal(kw.value)
            if kw.arg in ("install_requires", "tests_require"):
                out += [value] if isinstance(value, str) else list(value or [])
            elif kw.arg == "extras_require" and isinstance(value, dict):
                for group, reqs in value.items():
                    if _TEST_GROUP.match(str(group)):
                        out += [reqs] if isinstance(reqs, str) else list(reqs or [])
    return [r for r in out if isinstance(r, str)]


def declared_requirements(tree: Path) -> Tuple[List[str], List[str]]:
    """(needed to run and test, needed to build), as declared in the repository."""
    need: List[str] = []
    py = _toml(tree / "pyproject.toml")
    project = py.get("project", {})
    need += project.get("dependencies", [])
    for group, reqs in project.get("optional-dependencies", {}).items():
        if _TEST_GROUP.match(group):
            need += reqs
    groups = py.get("dependency-groups", {})

    def expand(name: str, seen: Tuple[str, ...] = ()) -> List[str]:
        out: List[str] = []
        for entry in groups.get(name, []):
            if isinstance(entry, str):
                out.append(entry)
            elif isinstance(entry, dict) and entry.get("include-group") not in (None, name, *seen):
                out += expand(entry["include-group"], (*seen, name))
        return out

    for group in groups:
        if _TEST_GROUP.match(group):
            need += expand(group)
    poetry = py.get("tool", {}).get("poetry", {})
    poetry_groups = [poetry.get("dependencies", {}), poetry.get("dev-dependencies", {})]
    poetry_groups += [g.get("dependencies", {}) for n, g in poetry.get("group", {}).items() if _TEST_GROUP.match(n)]
    # Poetry's own version syntax is not pip's; the newest version is a fair guess.
    need += [name for deps in poetry_groups for name in deps if name.lower() != "python"]
    hatch = py.get("tool", {}).get("hatch", {}).get("envs", {})
    for name in ("test", "tests", "hatch-test", "default"):
        need += [d for d in hatch.get(name, {}).get("dependencies", []) if isinstance(d, str)]

    cfg = configparser.ConfigParser(interpolation=None)
    try:
        cfg.read(tree / "setup.cfg", encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        pass
    if cfg.has_option("options", "install_requires"):
        need += _lines(cfg.get("options", "install_requires"))
    if cfg.has_section("options.extras_require"):
        for group, reqs in cfg.items("options.extras_require"):
            if _TEST_GROUP.match(group):
                need += _lines(reqs)
    need += _setup_py_requirements(tree / "setup.py")

    tox = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        tox.read(tree / "tox.ini", encoding="utf-8")
        if tox.has_option("testenv", "deps"):
            need += _lines(tox.get("testenv", "deps"))
    except (configparser.Error, UnicodeDecodeError):
        pass
    for path in sorted([*tree.glob("*.txt"), *tree.glob("requirements/*")]):
        if path.is_file() and _REQUIREMENT_FILES.match(path.relative_to(tree).as_posix()):
            need += _lines(path.read_text(encoding="utf-8", errors="replace"))

    build = list(py.get("build-system", {}).get("requires", []))
    if not build and (tree / "setup.py").is_file():
        build = ["setuptools", "wheel"]
    own = re.sub(r"[-_.]+", "-", str(project.get("name") or poetry.get("name") or "")).lower()
    need = [r for r in dict.fromkeys(s.strip() for s in need)
            if _REQUIREMENT.match(r) and re.sub(r"[-_.]+", "-", re.split(r"[\s\[<>=!~;(]", r)[0]).lower() != own]
    return need, build


# ------------------------------------------------------------- environment

class Environment:
    """A virtual environment in the target's state directory."""

    def __init__(self, env_dir: Path):
        self.dir = env_dir
        uv = shutil.which("uv")
        self.uv = Path(uv).resolve() if uv else None

    def create(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        # -m venv needs no network and runs only the standard library.
        proc = sandbox.run([str(sandbox._base_python()), "-m", "venv", "--clear", str(self.dir)],
                           write=[(self.dir, str(self.dir))], timeout=180)
        if proc.returncode:
            raise sandbox.SandboxError(f"could not create an environment: {proc.stderr.strip()[-300:]}")

    def _install(self, reqs: Sequence[str], timeout: int = 600) -> Tuple[bool, str]:
        read = []
        if self.uv:
            read = [(self.uv, "/opt/uv")]
            cmd = ["/opt/uv", "pip", "install", "--python", sandbox.python_in(self.dir), "--no-cache", "--compile-bytecode",
                   "--only-binary", ":all:", *reqs]
        else:
            cmd = [sandbox.python_in(self.dir), "-m", "pip", "install", "--no-cache-dir",
                   "--disable-pip-version-check", "--only-binary", ":all:", *reqs]
        try:
            proc = sandbox.run(cmd, write=[(self.dir, str(self.dir))], read=read, network=True, timeout=timeout)
        except Exception as exc:  # a hang on one package is a failed package
            return False, str(exc)[-300:]
        return proc.returncode == 0, (proc.stderr or proc.stdout)[-600:]

    def add(self, reqs: Sequence[str]) -> List[str]:
        """Install wheels. Returns the requirements that could not be."""
        reqs = list(reqs)
        if not reqs or self._install(reqs)[0]:
            return []
        return [r for r in reqs if not self._install([r])[0]]

    def install_project(self, tree: Path, version: str) -> Tuple[bool, str]:
        """Build and install the project. Its own code runs, so: no network."""
        proc = sandbox.run(
            [sandbox.python_in(self.dir), "-m", "pip", "install", "--no-deps", "--no-build-isolation",
             "--no-index", "--disable-pip-version-check", sandbox.REPO],
            write=[(self.dir, str(self.dir)), (tree, sandbox.REPO)],
            env={"SETUPTOOLS_SCM_PRETEND_VERSION": version, "PDM_BUILD_SCM_VERSION": version,
                 "PBR_VERSION": version, "PIP_NO_CACHE_DIR": "1"}, timeout=600)
        return proc.returncode == 0, (proc.stdout + proc.stderr)[-600:]

    def site_packages(self) -> Optional[Path]:
        return next(iter(self.dir.glob("lib/python*/site-packages")), None)


def version_of(root: Path) -> str:
    """The last tagged version, for builds that ask git for it."""
    tag = git(root, "describe", "--tags", "--abbrev=0", check=False).strip()
    match = re.search(r"\d+(\.\d+)+", tag)
    return match.group(0) if match else "0.0.1"


def _generated_files(env: Environment, files: Set[str], sources: Sequence[str]) -> Dict[str, Path]:
    """{repository path: installed file} the build wrote and git does not track."""
    site = env.site_packages()
    out: Dict[str, Path] = {}
    if site is None:
        return out
    prefix = "src/" if "src/" in sources else ""
    packages = {f[len(prefix):].split("/", 1)[0] for f in files
                if f.startswith(prefix) and f.endswith("/__init__.py")
                and f[len(prefix):].count("/") == 1 and under(f, sources)}
    for package in sorted(packages):
        for path in (site / package).rglob("*.py"):
            if path.is_symlink() or not path.resolve().is_relative_to((site / package).resolve()):
                continue  # written by the project's build: may point anywhere
            rel = prefix + path.relative_to(site).as_posix()
            if rel not in files:
                out[rel] = path
    return out


def missing_packages(output: str, own: Iterable[str] = ()) -> List[str]:
    """Packages a failed test run says it lacks, never the project's own."""
    out: List[str] = []
    skip = {*own, "tests", "test", "src", "conftest"}
    for name in re.findall(r"(?:ModuleNotFoundError|ImportError): No module named '([\w.]+)'", output):
        if name.split(".")[0] in skip:
            continue
        out.append(_PACKAGE_FOR.get(name) or _PACKAGE_FOR.get(name.split(".")[0]) or name.split(".")[0])
    for name in re.findall(r"fixture '(\w+)' not found", output):
        out.append(_PLUGIN_FOR.get(name, ""))
    if "async def functions are not natively supported" in output:
        out.append("pytest-asyncio")
    if re.search(r"Unknown config option: asyncio_mode|'asyncio' not found in `markers`", output):
        out.append("pytest-asyncio")
    if "Unknown pytest.mark.trio" in output:
        out.append("pytest-trio")
    if re.search(r"Unknown config option: timeout\b", output):
        out.append("pytest-timeout")
    return [p for p in dict.fromkeys(out) if p]


def set_up(root: Path, tree: Path, state_dir: Path, sources: Sequence[str]) -> Tuple[Environment, Install]:
    """Build the environment for a checkout. `tree` is a clean copy of its HEAD."""
    env = Environment(state_dir / "env")
    env.create()
    info = Install()
    need, build = declared_requirements(tree)
    info.declared, info.build = need, build
    info.failed += env.add(["pytest", *build])
    info.failed += env.add(need)

    build_tree = tree.parent / "build-tree"
    shutil.copytree(tree, build_tree, symlinks=True)
    if (tree / "pyproject.toml").is_file() or (tree / "setup.py").is_file():
        info.project_installed, tail = env.install_project(build_tree, version_of(root))
        if not info.project_installed:
            info.notes.append("the project itself did not install (tests import it from the checkout): "
                              + (tail.strip().splitlines() or ["no output"])[-1][:200])
    files = set(filter(None, git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0")))
    if info.project_installed:
        for rel, path in _generated_files(env, files, sources).items():
            dest = state_dir / "generated" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
            info.generated.append(rel)
    return env, info


def repair(env: Environment, info: Install, run, own: Iterable[str] = ()) -> sandbox.TestRun:
    """Run the tests, adding what they say is missing, until that stops helping."""
    result = run()
    tried: Set[str] = set()
    for _ in range(REPAIR_ROUNDS):
        wanted = [p for p in missing_packages(result.output, own) if p not in tried]
        if not wanted:
            break
        tried.update(wanted)
        failed = env.add(wanted)
        info.failed += [f"{p} (guessed from an error)" for p in failed]
        added = [p for p in wanted if p not in failed]
        if not added:
            break
        info.guessed += added
        result = run()
    return result
