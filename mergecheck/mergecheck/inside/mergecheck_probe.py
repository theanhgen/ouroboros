"""PYTEST_DONT_REWRITE. Runs inside the project's own test process. Standard library only, Python 3.8+.

The same tests are run against the old and the new code. Each changed function is
wrapped where it is defined, so every real call a test makes to it is seen. For the
first few distinct calls the process forks: the child runs the function on the real
input and on small variations of it, reports what came out, and exits. Forking means
the input never has to be saved and loaded (it may hold open databases, fakes or
closures), and nothing the child does can disturb the test.

In a child, anything that would write a file, start a program or open a connection is
stopped, and the attempt itself is what gets compared.
"""
from __future__ import annotations

import ast
import builtins
import functools
import hashlib
import importlib.machinery
import inspect
import io
import json
import os
import random
import re
import select
import signal
import sys
import threading
import time
import types
import warnings

CONFIG: dict = {}
OUT = None
MAIN_PID = -1
IN_CHILD = False
BUSY = False                  # the probe itself is running: do not record
CURRENT_TEST = ""
START = time.time()

STATE = {
    "replay_spent": 0.0,
    "calls": {},              # function id -> recorded calls
    "per_test": {},           # (test, function id) -> calls so far
    "seen_inputs": {},        # function id -> set of input hashes already replayed
    "pool": {},               # function id -> {param: [values]}
    "hits": {},               # test -> set of changed-line ids
    "reached": {},            # test -> set of function ids
    "fakes": {},              # test -> {fake name: sorted keyword names}
    "refused": {},            # test -> calls a faked function would not have taken
    "patched": {},            # test -> changed functions replaced by a fake
}
MOCK_ORIGINALS: dict = {}
OBS: list = []                # stack of observation windows


# ---------------------------------------------------------------- describing values

ADDRESS = re.compile(r"0x[0-9a-fA-F]{6,}")
STAMP = re.compile(r"\b20\d\d-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?")
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
MAX_TEXT = 1500


def _today():
    return time.strftime("%Y-%m-%d", time.gmtime(START))


def mask(text: str) -> str:
    if "0x" in text:
        text = ADDRESS.sub("0x..", text)
    if "20" in text:
        text = STAMP.sub(lambda m: "<now>" if m.group(0)[:7] == _today()[:7] else m.group(0), text)
        if _today() in text:
            text = text.replace(_today(), "<today>")
    if "-" in text and len(text) >= 36:
        text = UUID.sub("<uuid>", text)
    return text


def text_form(value: str):
    value = mask(value)
    if len(value) <= MAX_TEXT:
        return value
    digest = hashlib.sha1(value.encode("utf-8", "replace")).hexdigest()[:12]
    return value[:MAX_TEXT] + "<+%d chars %s>" % (len(value) - MAX_TEXT, digest)


class _Budget:
    __slots__ = ("left",)

    def __init__(self, left):
        self.left = left


def _is_mock(obj):
    mod = sys.modules.get("unittest.mock")
    return mod is not None and isinstance(obj, mod.NonCallableMock)


def describe(obj, depth=6, budget=None, seen=None):
    """A JSON-able description of a value, stable between two runs."""
    if budget is None:
        budget = _Budget(500)
    budget.left -= 1
    if budget.left < 0:
        return {"$": "cut"}
    if obj is None or obj is True or obj is False:
        return obj
    kind = type(obj)
    if kind is int:
        if abs(obj - START) < 86400 * 2 or abs(obj / 1000 - START) < 86400 * 2:
            return "<now>"
        return obj if abs(obj) < 10 ** 30 else {"$": "int", "v": hashlib.sha1(hex(obj).encode()).hexdigest()[:12]}
    if kind is float:
        if abs(obj - START) < 86400 * 2:
            return "<now>"
        return {"$": "float", "v": "%.12g" % obj}
    if kind is str:
        return text_form(obj)
    if kind in (bytes, bytearray):
        return {"$": kind.__name__, "v": text_form(bytes(obj[:4000]).decode("latin-1")), "n": len(obj)}
    if depth <= 0:
        return {"$": "deep", "t": kind.__name__}
    if seen is None:
        seen = set()
    if id(obj) in seen:
        return {"$": "cycle"}
    seen = seen | {id(obj)}

    def sub(x):
        return describe(x, depth - 1, budget, seen)

    try:
        if kind in (list, tuple):
            items = [sub(x) for x in obj[:60]]
            if len(obj) > 60:
                items.append({"$": "more", "n": len(obj) - 60})
            return items if kind is list else {"$": "tuple", "v": items}
        if kind in (set, frozenset):
            rows = [sub(x) for x in list(obj)[:200]]
            return {"$": kind.__name__, "v": sorted(rows, key=lambda r: json.dumps(r, sort_keys=True))}
        if isinstance(obj, dict):
            rows = [[sub(k), sub(v)] for k, v in list(dict.items(obj))[:60]]
            rows.sort(key=lambda r: json.dumps(r[0], sort_keys=True))
            out = {"$": "dict", "v": rows, "n": len(obj)}
            if kind is not dict:
                out["t"] = kind.__name__
            return out
        if _is_mock(obj):
            return {"$": "fake", "t": obj._extract_mock_name()}
        if isinstance(obj, BaseException):
            return {"$": "error", "t": kind.__name__, "v": text_form(str(obj))}
        if isinstance(obj, type):
            return {"$": "class", "t": obj.__qualname__}
        if isinstance(obj, (types.FunctionType, types.BuiltinFunctionType, types.MethodType, functools.partial)):
            return {"$": "function", "t": getattr(obj, "__qualname__", kind.__name__)}
        if isinstance(obj, types.ModuleType):
            return {"$": "module", "t": obj.__name__}
        if isinstance(obj, (types.GeneratorType, types.CoroutineType, types.AsyncGeneratorType)):
            return {"$": "generator"}
        if isinstance(obj, zip) or isinstance(obj, (map, filter, enumerate)) or module_of(kind) == "itertools":
            return {"$": "generator"}
        if isinstance(obj, os.PathLike):
            return {"$": "path", "v": text_form(str(os.fspath(obj)))}
        if isinstance(obj, io.IOBase):
            return {"$": "file", "v": text_form(str(getattr(obj, "name", "")))}
        if isinstance(obj, re.Pattern):
            return {"$": "regex", "v": text_form(str(obj.pattern)), "f": obj.flags}
        module = kind.__module__ or ""
        if module == "datetime" or module.startswith("numpy") or module in ("decimal", "fractions", "uuid"):
            return {"$": kind.__name__, "v": text_form(repr(obj))}
        if isinstance(obj, (int, float, str, bytes)):
            plain = {"$": "plain", "t": kind.__name__,
                     "v": text_form(repr(getattr(obj, "value", None) if hasattr(obj, "value") else
                                         (str.__str__(obj) if isinstance(obj, str) else int(obj) if isinstance(obj, int) else obj)))}
            return plain
        attrs = {}
        if isinstance(getattr(obj, "__dict__", None), dict):
            attrs.update(obj.__dict__)
        for cls in kind.__mro__:
            slots = cls.__dict__.get("__slots__", ())
            for name in ((slots,) if isinstance(slots, str) else slots):
                if isinstance(name, str) and name not in ("__weakref__", "__dict__"):
                    try:
                        attrs[name] = object.__getattribute__(obj, name)
                    except AttributeError:
                        pass
        rows = {str(k): sub(v) for k, v in sorted(attrs.items(), key=lambda kv: str(kv[0]))[:40]}
        out = {"$": "object", "t": kind.__qualname__, "v": rows}
        if isinstance(obj, (list, tuple, set, frozenset)):
            out["items"] = [sub(x) for x in list(obj)[:60]]
        elif not rows and kind.__repr__ is not object.__repr__:
            out["r"] = text_form(repr(obj))
        return out
    except Exception as exc:  # a value that cannot be looked at
        return {"$": "opaque", "t": kind.__name__, "e": type(exc).__name__}


def module_of(kind):
    return kind.__module__ or ""


def fingerprint(described) -> str:
    return hashlib.sha1(json.dumps(described, sort_keys=True, default=str).encode("utf-8", "replace")).hexdigest()[:16]


# ---------------------------------------------------------------- small variations

class Site:
    """One place inside an input that can be varied, and how to put a value there."""

    __slots__ = ("where", "value", "put")

    def __init__(self, where, value, put):
        self.where, self.value, self.put = where, value, put


def _attr_setter(obj, name):
    def put(value):
        object.__setattr__(obj, name, value)
    return put


def find_sites(root, put_root, where, out, depth=5, seen=None, limit=60):
    if len(out) >= limit:
        return
    kind = type(root)
    if root is None or kind in (str, bytes, int, float, bool):
        out.append(Site(where, root, put_root))
        return
    if seen is None:
        seen = set()
    if depth <= 0 or id(root) in seen:
        return
    seen.add(id(root))
    if kind is list:
        out.append(Site(where, root, put_root))
        for i, item in enumerate(root[:6]):
            find_sites(item, functools.partial(root.__setitem__, i), "%s[%d]" % (where, i), out, depth - 1, seen, limit)
    elif kind is tuple:
        out.append(Site(where, root, put_root))
        for i, item in enumerate(root[:6]):
            def put(value, i=i):
                put_root(root[:i] + (value,) + root[i + 1:])
            find_sites(item, put, "%s[%d]" % (where, i), out, depth - 1, seen, limit)
    elif kind is dict:
        out.append(Site(where, root, put_root))
        for key in list(root)[:12]:
            find_sites(root[key], functools.partial(root.__setitem__, key), "%s[%r]" % (where, key), out, depth - 1, seen, limit)
    elif kind in (set, frozenset):
        out.append(Site(where, root, put_root))
    elif _is_mock(root):
        d = root.__dict__
        for name in ("_mock_return_value", "_mock_side_effect"):
            value = d.get(name)
            if type(value).__name__ in ("list_iterator", "tuple_iterator"):
                value = list(value)
                d[name] = iter(value)

                def put(v, i, value=value, name=name):
                    value[i] = v
                for i, item in enumerate(value[:4]):
                    find_sites(item, functools.partial(lambda i, value, v: value.__setitem__(i, v), i, value),
                               "%s reply %d" % (where, i + 1), out, depth, seen, limit)
            elif value is not None and type(value).__name__ != "_SentinelObject" and not callable(value) or _is_mock(value):
                find_sites(value, functools.partial(d.__setitem__, name), "%s reply" % where, out, depth, seen, limit)
        for name, child in list((d.get("_mock_children") or {}).items())[:12]:
            if _is_mock(child):
                find_sites(child, lambda v: None, "%s.%s" % (where, name), out, depth, seen, limit)
        for name, value in list(d.items()):
            if not name.startswith(("_mock", "method_calls", "_spec")) and not callable(value):
                find_sites(value, functools.partial(d.__setitem__, name), "%s.%s" % (where, name), out, depth - 1, seen, limit)
    elif isinstance(root, (type, types.ModuleType, types.FunctionType, threading.Thread, io.IOBase)):
        return
    elif isinstance(getattr(root, "__dict__", None), dict) and (kind.__module__ or "") not in ("builtins", "sqlite3"):
        for name in list(root.__dict__)[:20]:
            find_sites(root.__dict__[name], _attr_setter(root, name), "%s.%s" % (where, name), out, depth - 2, seen, limit)


def variations(value, pool=()):
    """(plain name, new value) pairs; the type always stays the same."""
    kind = type(value)
    out = []
    if kind is str:
        half = len(value) // 2
        out = [("empty text", ""), ("the text twice", value + "\n" + value), ("only the first half", value[:half]),
               ("spaces around it", "  " + value + " \n"), ("accents and other scripts added", value[:half] + "é日本" + value[half:]),
               ("the text many times", (value + " ") * 40)]
        out += [("%r put in the middle" % t[:30], value[:half] + t + value[half:]) for t in CONFIG.get("strings", [])[:6]]
    elif kind is bytes:
        out = [("empty bytes", b""), ("the bytes twice", value + value), ("only the first half", value[:len(value) // 2])]
    elif kind is bool:
        out = [("the opposite", not value)]
    elif kind is int:
        near = [value + 1, value - 1, 0, 1, -1, 2, 3] + [n + d for n in CONFIG.get("ints", [])[:4] for d in (0, 1, -1)]
        out = [(str(n), n) for n in dict.fromkeys(near) if n != value and abs(n) < 10 ** 7]
    elif kind is float:
        out = [(str(n), n) for n in (0.0, 1.0, -value, value * 2 + 0.5) if n != value]
    elif kind in (list, tuple):
        if value:
            out = [("empty", kind()), ("every item twice", value + value), ("without the last item", value[:-1]),
                   ("in reverse order", value[::-1])]
    elif kind in (set, frozenset):
        if value:
            out = [("empty", kind())]
    elif kind is dict:
        if value:
            out = [("empty", {})]
            out += [("without %r" % (k,), {a: b for a, b in value.items() if a != k}) for k in list(value)[:6]]
    for other in pool:
        if type(other) is kind and kind in (str, int, float, bool, bytes) and other != value:
            out.append(("a value seen in another call", other))
    return out


def plan_variations(sites, pools, rng, count):
    """Round-robin over the sites so each gets a turn before any gets a second."""
    lanes = []
    for i, site in enumerate(sites):
        try:
            choices = list(range(len(variations(site.value, pools.get(site.where, ())))))
        except Exception:
            continue
        rng.shuffle(choices)
        if choices:
            lanes.append([(i, c) for c in choices])
    rng.shuffle(lanes)
    plan = []
    while lanes and len(plan) < count:
        for lane in list(lanes):
            plan.append(lane.pop())
            if not lane:
                lanes.remove(lane)
            if len(plan) >= count:
                break
    return plan


# ---------------------------------------------------------------- running a function once

class StoppedEffect(BaseException):
    pass


WRITES = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.link", "os.symlink", "os.truncate", "os.chmod",
          "os.chown", "shutil.rmtree", "shutil.move", "shutil.copyfile", "shutil.copytree"}
STARTS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.fork", "os.forkpty", "os.spawn"}
NET = {"socket.connect", "socket.sendto", "socket.getaddrinfo"}


def _audit(event, args):
    if not IN_CHILD or BUSY:
        return
    what = None
    if event == "open":
        path, mode, flags = (list(args) + [None] * 3)[:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
        if writing and path != os.devnull and not isinstance(path, int):
            what = "write " + mask(os.fsdecode(path) if isinstance(path, (str, bytes)) else str(path))
    elif event in WRITES:
        what = event.replace(".", " ") + " " + mask(str(args[0]) if args else "")
    elif event in STARTS:
        what = "start a program: " + mask(str(args[0])[:200] if args else "")
    elif event in NET:
        what = "network: " + mask(str(args[1:2])[:200])
    if what:
        if OBS:
            OBS[-1].append({"effect": what[:300]})
        raise StoppedEffect(what)


def observe(fn, args, kwargs, bound, is_coro=False, drain=False):
    """Call fn and describe everything that came out of it."""
    window: list = []
    OBS.append(window)
    result = {}
    value = None
    error = None
    try:
        value = fn(*args, **kwargs)
        if is_coro:
            import asyncio
            asyncio.events._set_running_loop(None)
            loop = asyncio.new_event_loop()
            value = loop.run_until_complete(value)
        elif drain and isinstance(value, types.GeneratorType):
            items = []
            for item in value:
                items.append(item)
                if len(items) >= 200:
                    break
            value = items
    except StoppedEffect as exc:
        result["stopped"] = str(exc)[:300]
    except BaseException as exc:  # noqa: BLE001 - every way out is an outcome
        error = exc
    finally:
        OBS.pop()
    if IN_CHILD and error is not None and (getattr(error, "errno", None) == 27 or type(error).__name__ == "OperationalError" and re.search(
            r"disk|readonly|locked", _message(error))):
        result["stopped"] = "write to an open file"
    elif error is not None:
        result["error"] = type(error).__name__
        result["message"] = text_form(_message(error))
        result["where"] = _raise_site(error)
    elif "stopped" not in result:
        result["value"] = describe(value)
    if window:
        result["sent"] = window[:20]
    result["after"] = describe(bound, depth=5, budget=_Budget(300))
    return result, value, error


def _message(exc):
    try:
        return str(exc)
    except Exception:
        return ""


def _raise_site(exc):
    """'raise' when the code chose to raise, else 'crash'."""
    tb = exc.__traceback__
    last = None
    while tb is not None:
        if "mergecheck_probe" not in tb.tb_frame.f_code.co_filename:
            last = tb
        tb = tb.tb_next
    if last is None:
        return "crash"
    try:
        import linecache
        line = linecache.getline(last.tb_frame.f_code.co_filename, last.tb_lineno).strip()
    except Exception:
        return "crash"
    inside = CONFIG.get("root", "") and last.tb_frame.f_code.co_filename.startswith(CONFIG["root"])
    return ("raise" if line.startswith(("raise", "assert")) else "crash") if inside else "library"


# ---------------------------------------------------------------- forking

def _child(work, writer):
    """In the forked child: run `work`, send its JSON, never return."""
    global IN_CHILD
    code = 0
    try:
        IN_CHILD = True
        # Time spent computing, not time on the clock: a busy machine must not look like a hang.
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGPROF, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_PROF, CONFIG.get("call_seconds", 2))
        try:
            import resource
            with open("/proc/self/statm") as fh:
                now = int(fh.read().split()[0]) * resource.getpagesize()
            resource.setrlimit(resource.RLIMIT_AS, (now + 2 ** 30, now + 2 ** 30))
            # Files already open (a database, say) are shared with the test. No write to a file may get through,
            # not even from C code that no audit hook sees.
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        except Exception:
            pass
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 1)
        os.dup2(null, 2)
        sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
        random.seed(0)
        if "numpy" in sys.modules:
            try:
                sys.modules["numpy"].random.seed(0)
            except Exception:
                pass
        sys.addaudithook(_audit)
        payload = work()
        printed = sys.stdout.getvalue() if isinstance(sys.stdout, io.StringIO) else ""
        if printed and isinstance(payload, dict) and "out" in payload:
            payload["out"]["printed"] = text_form(printed)
        data = json.dumps(payload, default=str).encode("utf-8", "replace")
        view = memoryview(data)
        while view:
            n = os.write(writer, view[:65536])
            view = view[n:]
    except BaseException as exc:  # noqa: BLE001
        code = 1
        try:
            os.write(writer, json.dumps({"broken": "%s: %s" % (type(exc).__name__, str(exc)[:200])}).encode())
        except BaseException:  # noqa: BLE001
            pass
    finally:
        os._exit(code)


def in_child(work, seconds):
    reader, writer = os.pipe()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "multi-threaded fork" is an error in some projects' settings
        pid = os.fork()
    if pid == 0:
        os.close(reader)
        _child(work, writer)
    os.close(writer)
    chunks, deadline, late = [], time.time() + seconds, False
    while True:
        left = deadline - time.time()
        if left <= 0:
            late = True
            break
        ready, _, _ = select.select([reader], [], [], left)
        if not ready:
            late = True
            break
        data = os.read(reader, 65536)
        if not data:
            break
        chunks.append(data)
    os.close(reader)
    if late:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    status = 0
    try:
        status = os.waitpid(pid, 0)[1]
    except OSError:
        pass
    if late:
        return {"broken": "waited too long"}
    if os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGPROF:
        return {"timeout": True}
    try:
        return json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except ValueError:
        return {"broken": "died"}


# ---------------------------------------------------------------- the wrapper

def _bind(sig, args, kwargs):
    if sig is not None:
        try:
            return dict(sig.bind(*args, **kwargs).arguments)
        except TypeError:
            pass
    return {"args": list(args), **kwargs}


def _put_arg(args, kwargs, sig, name):
    """A setter for one named argument inside the list/dict we will call with."""
    def put(value):
        if name in kwargs:
            kwargs[name] = value
            return
        params = list(sig.parameters) if sig is not None else []
        index = params.index(name) if name in params else None
        if index is not None and index < len(args) and sig.parameters[name].kind is not inspect.Parameter.VAR_POSITIONAL:
            args[index] = value
        else:
            kwargs[name] = value
    return put


def _sites(sig, args, kwargs):
    out: list = []
    for name, value in _bind(sig, args, kwargs).items():
        if sig is not None and name in sig.parameters and sig.parameters[name].kind in (
                inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        find_sites(value, _put_arg(args, kwargs, sig, name), name, out, depth=3 if name in ("self", "cls") else 5)
    return out


def replay(fid, fn, sig, args, kwargs, is_coro):
    """Original twice, then variations. Returns a list of {how, input, out}."""
    seconds = CONFIG.get("call_seconds", 2)

    def one(change=None, reply=None, called=None):
        def work():
            global REPLY_PLAN
            a, k = list(args), dict(kwargs)
            how, where, varied = "as recorded", "", None
            if called is not None:
                for name, value in called.items():
                    _put_arg(a, k, sig, name)(value)
                how = "as the project calls it"
            if change is not None:
                sites = _sites(sig, a, k)
                site = sites[change[0]]
                sort, value = variations(site.value, STATE["pool"].get(fid, {}).get(site.where, ()))[change[1]]
                how = sort if called is None else "as the project calls it, " + sort
                site.put(value)
                where = site.where
                varied = describe(value, 3, _Budget(60))
            REPLY_PLAN = reply
            REPLY_SEEN[:] = []
            bound = _bind(sig, a, k)
            shown = describe(bound, depth=5, budget=_Budget(300))
            out, _, _ = observe(fn, a, k, bound, is_coro=is_coro, drain=True)
            row = {"how": how, "where": where, "input": shown, "out": out, "replies": list(REPLY_SEEN)}
            if reply is not None:
                row["how"], row["where"] = REPLY_DONE.get("how", ""), REPLY_DONE.get("where", "")
                varied = REPLY_DONE.get("varied")
            row["varied"] = varied
            return row
        row = in_child(work, seconds * 6)
        if row.get("timeout") and change is None and reply is None and called is None:
            return {"how": "as recorded", "where": "", "input": None, "out": {"timeout": True}}
        plan = "%s %s" % (change or reply, called)
        if row.get("timeout"):
            # The child died before it could say what it was given; the plan is the same in both runs.
            return {"how": "variation " + plan, "where": "", "input": None, "out": {"timeout": True}, "plan": plan}
        row["plan"] = plan
        row["called"] = called is not None
        return row

    first = one()
    if "out" not in first:
        return []
    second = one()
    steady = "out" in second and fingerprint(first["out"]) == fingerprint(second["out"])
    first["steady"] = steady
    rows = [first]
    if not steady:
        return rows
    rng = random.Random(fid + fingerprint(first["input"]))
    count = CONFIG.get("variations", 16)
    try:
        sites = _sites(sig, list(args), dict(kwargs))
        plan = [("arg", p) for p in plan_variations(sites, STATE["pool"].get(fid, {}), rng, count)]
    except Exception:
        plan, sites = [], []
    # Vary what the fakes answered, too: that is the outside world in a test.
    replies = [(i, j) for i, n in enumerate(first.get("replies", [])[:4]) for j in range(min(n, 24))]
    replies.sort(key=lambda r: (r[1], r[0]))
    plan = [("reply", r) for r in replies[:count]] + plan
    # The same function with the fixed values its callers really pass: can the difference be reached from there?
    for values in CONFIG.get("called_with", {}).get(fid, [])[:3]:
        plan.append(("called", (None, values)))
        plan += [("called", (p, values)) for kind, p in list(plan) if kind == "arg" and sites[p[0]].where not in values]
    for kind, what in plan:
        if STATE["replay_spent"] > CONFIG.get("replay_seconds", 40):
            break
        began = time.time()
        row = one(change=what) if kind == "arg" else one(reply=what) if kind == "reply" else one(change=what[0], called=what[1])
        STATE["replay_spent"] += time.time() - began
        if "out" in row:
            rows.append(row)
    return rows


KNOWN: dict = {}
SAMPLES = {str: "some text, with 2 words", int: 3, float: 1.5, bool: True, bytes: b"bytes", list: [], dict: {}}


def never_called():
    """Changed functions no test reached, but that can be called without guessing: no arguments, or only plain typed ones."""
    for fid, fn in KNOWN.items():
        if fid not in CONFIG.get("changed", ()) or STATE["per_test"].get(("reached", fid)) or "." in fid.split("::")[1]:
            continue
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            continue
        args = {}
        for p in sig.parameters.values():
            if p.default is not p.empty or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
                continue
            kind = p.annotation if isinstance(p.annotation, type) else {t.__name__: t for t in SAMPLES}.get(str(p.annotation))
            if kind not in SAMPLES:
                break
            args[p.name] = SAMPLES[kind]
        else:
            rows = replay(fid, fn, sig, (), args, inspect.iscoroutinefunction(fn))
            if rows:
                yield fid, {"test": "(called directly)", "nth": 0, "input": rows[0]["input"], "replays": rows, "out": rows[0]["out"], "direct": True}


def wrap(fid, line=0):
    def decorate(fn):
        if not isinstance(fn, types.FunctionType) or CONFIG.get("light"):
            return fn
        KNOWN[fid] = fn
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            sig = None
        if inspect.isasyncgenfunction(fn):
            return fn
        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def wrapper(*args, **kwargs):
                begun = _begin(fid, fn, sig, args, kwargs, True)
                if begun is None:
                    return await fn(*args, **kwargs)
                OBS.append([])
                try:
                    value = await fn(*args, **kwargs)
                except BaseException as exc:  # noqa: BLE001
                    _end(begun, None, exc)
                    raise
                _end(begun, value, None)
                return value
        else:
            @functools.wraps(fn)
            def wrapper(*args, **kwargs):
                begun = _begin(fid, fn, sig, args, kwargs, False)
                if begun is None:
                    return fn(*args, **kwargs)
                OBS.append([])
                try:
                    value = fn(*args, **kwargs)
                except BaseException as exc:  # noqa: BLE001
                    _end(begun, None, exc)
                    raise
                _end(begun, value, None)
                return value
        wrapper.__mergecheck__ = fid
        if sig is not None:
            wrapper.__signature__ = sig         # for code that looks at arguments without following wrappers
        return wrapper
    return decorate


def _begin(fid, fn, sig, args, kwargs, is_coro):
    global BUSY
    if IN_CHILD or BUSY or os.getpid() != MAIN_PID or threading.current_thread() is not threading.main_thread():
        return None
    test = CURRENT_TEST
    STATE["reached"].setdefault(test, set()).add(fid)
    calls = STATE["calls"].setdefault(fid, [])
    nth = STATE["per_test"].get((test, fid), 0)
    STATE["per_test"][(test, fid)] = nth + 1
    STATE["per_test"][("reached", fid)] = True
    if not test or nth >= CONFIG.get("calls_per_test", 6) or len(calls) >= CONFIG.get("calls_per_function", 400):
        return None
    BUSY = True
    try:
        bound = _bind(sig, args, kwargs)
        shown = describe(bound, depth=5, budget=_Budget(300))
        record = {"test": test, "nth": nth, "input": shown, "replays": []}
        seen = STATE["seen_inputs"].setdefault(fid, set())
        mark = fingerprint(shown)
        wanted = CONFIG.get("inputs_per_function", 12)
        if (hasattr(os, "fork") and mark not in seen and len(seen) < wanted
                and STATE["replay_spent"] < CONFIG.get("replay_seconds", 40)):
            seen.add(mark)
            began = time.time()
            BUSY = False
            try:
                spent = STATE["replay_spent"]
                record["replays"] = replay(fid, fn, sig, args, kwargs, is_coro)
            except Exception as exc:  # noqa: BLE001
                record["replay_error"] = type(exc).__name__ + ": " + str(exc)[:200]
            STATE["replay_spent"] = spent + time.time() - began
            BUSY = True
        pool = STATE["pool"].setdefault(fid, {})
        for name, value in bound.items():
            if type(value) in (str, int, float, bool, bytes):
                values = pool.setdefault(name, [])
                if value not in values and len(values) < 6:
                    values.append(value)
        calls.append(record)
        return record, bound
    except Exception:
        return None
    finally:
        BUSY = False


def _end(begun, value, error):
    global BUSY
    record, bound = begun
    window = OBS.pop()
    BUSY = True
    try:
        out = {}
        if error is not None:
            out["error"], out["message"], out["where"] = type(error).__name__, text_form(_message(error)), _raise_site(error)
        else:
            out["value"] = describe(value)
        if window:
            out["sent"] = window[:20]
        out["after"] = describe(bound, depth=5, budget=_Budget(300))
        record["out"] = out
    except Exception:
        pass
    finally:
        BUSY = False


def hit(line_id):
    if not IN_CHILD:
        STATE["hits"].setdefault(CURRENT_TEST, set()).add(line_id)


class Missing:
    """Stands in, on the old code, for a name only the new code defines."""

    def __init__(self, name):
        self.__dict__["_mc_name"] = name

    def _refuse(self, *a, **k):
        raise AttributeError("mergecheck: the old code has no %r" % self.__dict__["_mc_name"])

    __call__ = __iter__ = __enter__ = __len__ = __eq__ = __getitem__ = __contains__ = __bool__ = _refuse
    __hash__ = object.__hash__

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        self._refuse()


# ---------------------------------------------------------------- fakes

REPLY_PLAN = None
REPLY_SEEN: list = []
REPLY_DONE: dict = {}


def _watch_mocks():
    import unittest.mock as um

    real_call = um.CallableMixin._mock_call

    def _mock_call(self, *args, **kwargs):
        global BUSY
        if BUSY or not (CURRENT_TEST or IN_CHILD) or os.getpid() != MAIN_PID and not IN_CHILD:
            return real_call(self, *args, **kwargs)
        BUSY = True
        try:
            name = self._extract_mock_name()
            if not IN_CHILD:
                loose = self.__dict__.get("_spec_signature") is None
                if loose:
                    row = STATE["fakes"].setdefault(CURRENT_TEST, {}).setdefault(name, set())
                    row.update(kwargs)
                original = MOCK_ORIGINALS.get(id(self))
                if original is not None:
                    try:
                        inspect.signature(original).bind(*args, **kwargs)
                    except TypeError as exc:
                        STATE["refused"].setdefault(CURRENT_TEST, []).append(
                            [getattr(original, "__qualname__", name), str(exc)[:200]])
                    except Exception:
                        pass
            if OBS and len(OBS[-1]) < 20:
                OBS[-1].append({"call": name, "args": describe(list(args), 4, _Budget(120)),
                                "kwargs": describe(dict(kwargs), 4, _Budget(120))})
        except Exception:
            pass
        finally:
            BUSY = False
        value = real_call(self, *args, **kwargs)
        if IN_CHILD:
            value = _vary_reply(value, name)
        return value

    um.CallableMixin._mock_call = _mock_call

    real_enter = um._patch.__enter__

    def __enter__(self):
        fake = real_enter(self)
        try:
            original = getattr(self, "temp_original", None)
            _note_patched(original)
            if callable(original) and _is_mock(fake) and not isinstance(original, type):
                MOCK_ORIGINALS[id(fake)] = inspect.unwrap(original)
                KEEP.append(fake)
        except Exception:
            pass
        return fake

    um._patch.__enter__ = __enter__


KEEP: list = []


def _note_patched(original):
    original = getattr(original, "__func__", original)
    fid = getattr(original, "__mergecheck__", None)
    if isinstance(fid, str) and CURRENT_TEST:
        STATE["patched"].setdefault(CURRENT_TEST, set()).add(fid)


def _vary_reply(value, name):
    index = len(REPLY_SEEN)
    if index >= 4:
        return value
    sites: list = []
    box = [value]
    try:
        find_sites(value, functools.partial(box.__setitem__, 0), "the answer of %s" % name, sites, limit=12)
        choices = [(s, v) for s in sites for v in variations(s.value)[:4]]
        # Longest text first, and everything said twice before anything else: replies that repeat or run on are common.
        choices.sort(key=lambda c: (c[1][0] not in ("the text twice", "every item twice"), -len(str(c[0].value))))
        REPLY_SEEN.append(len(choices))
        if REPLY_PLAN is not None and REPLY_PLAN[0] == index and REPLY_PLAN[1] < len(choices):
            site, (how, new) = choices[REPLY_PLAN[1]]
            site.put(new)
            REPLY_DONE.update(how=how, where=site.where, varied=describe(new, 3, _Budget(60)))
            return box[0]
    except Exception:
        if len(REPLY_SEEN) == index:
            REPLY_SEEN.append(0)
    return value


# ---------------------------------------------------------------- changing the source as it loads

class Rewriter(ast.NodeTransformer):
    def __init__(self, spec):
        self.functions = set(spec.get("functions", ()))
        self.lines = set(spec.get("lines", ()))
        self.label = spec["label"]
        self.stack: list = []

    def visit_ClassDef(self, node):
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()
        return node

    def _function(self, node):
        name = ".".join(self.stack + [node.name])
        self.stack.append(node.name)
        self.stack.append("<locals>")
        self.generic_visit(node)
        del self.stack[-2:]
        if self.lines:
            node.body = self._probe(node.body, keep_doc=True)
        if name in self.functions:
            deco = ast.Call(func=ast.Name(id="__mergecheck_wrap__", ctx=ast.Load()),
                            args=[ast.Constant(value=self.label + "::" + name)], keywords=[])
            ast.copy_location(deco, node)
            ast.fix_missing_locations(deco)
            node.decorator_list.append(deco)
        return node

    visit_FunctionDef = visit_AsyncFunctionDef = _function

    def _probe(self, body, keep_doc=False):
        out = []
        for i, stmt in enumerate(body):
            for field in ("body", "orelse", "finalbody"):
                inner = getattr(stmt, field, None)
                if isinstance(inner, list) and inner and not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    setattr(stmt, field, self._probe(inner))
            for handler in getattr(stmt, "handlers", ()):
                handler.body = self._probe(handler.body)
            for case in getattr(stmt, "cases", ()):
                case.body = self._probe(case.body)
            doc = keep_doc and i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
            blocks = [getattr(stmt, f, None) for f in ("body", "handlers", "cases")]
            first_inner = next((b[0] for b in blocks if isinstance(b, list) and b), None)
            end = stmt.end_lineno or stmt.lineno
            if first_inner is not None and hasattr(first_inner, "lineno"):
                end = max(stmt.lineno, first_inner.lineno - 1)
            touched = [n for n in range(stmt.lineno, end + 1) if n in self.lines]
            if touched and not doc:
                call = ast.Expr(value=ast.Call(func=ast.Name(id="__mergecheck_hit__", ctx=ast.Load()),
                                               args=[ast.Constant(value="%s:%d" % (self.label, touched[0]))], keywords=[]))
                ast.copy_location(call, stmt)
                ast.fix_missing_locations(call)
                out.append(call)
            out.append(stmt)
        return out


def _rewrite(source, path, spec):
    tree = ast.parse(source, path)
    tree = Rewriter(spec).visit(tree)
    for name in spec.get("missing", ()):
        extra = ast.parse("try:\n    %s\nexcept NameError:\n    %s = __mergecheck_missing__(%r)\n" % (name, name, name)).body
        for node in extra:
            for inner in ast.walk(node):
                if hasattr(inner, "lineno"):
                    inner.lineno = inner.end_lineno = 1
        tree.body.extend(extra)
    ast.fix_missing_locations(tree)
    return compile(tree, path, "exec", dont_inherit=True)


def install():
    global MAIN_PID
    try:
        with open(os.environ["MERGECHECK_CONFIG"], encoding="utf-8") as fh:
            CONFIG.update(json.load(fh))
    except OSError:
        return
    targets = {os.path.realpath(os.path.join(CONFIG["root"], rel)): dict(spec, label=rel)
               for rel, spec in CONFIG.get("targets", {}).items()}
    builtins.__mergecheck_wrap__ = wrap
    builtins.__mergecheck_hit__ = hit
    builtins.__mergecheck_missing__ = Missing
    real = importlib.machinery.SourceFileLoader.get_code

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        spec = targets.get(os.path.realpath(path))
        if spec is not None:
            try:
                return _rewrite(self.get_data(path), path, spec)
            except SyntaxError:
                pass
        return real(self, fullname)

    importlib.machinery.SourceFileLoader.get_code = get_code


# ---------------------------------------------------------------- pytest

def _emit(row):
    if OUT is not None and os.getpid() == MAIN_PID:
        OUT.write(json.dumps(row, default=str) + "\n")
        OUT.flush()


def pytest_configure(config):
    global MAIN_PID, OUT
    MAIN_PID = os.getpid()
    OUT = open(CONFIG["out"], "a", encoding="utf-8")
    if not CONFIG.get("light"):
        _watch_mocks()
        try:
            from _pytest.monkeypatch import MonkeyPatch
            real = MonkeyPatch.setattr

            def setattr_(self, target, name, *rest, **kw):
                try:
                    if not isinstance(target, str) and isinstance(name, str):
                        _note_patched(inspect.getattr_static(target, name, None))
                    elif isinstance(target, str):
                        from _pytest.monkeypatch import derive_importpath
                        attr, holder = derive_importpath(target, False)
                        _note_patched(getattr(holder, attr, None))
                except Exception:
                    pass
                return real(self, target, name, *rest, **kw)

            MonkeyPatch.setattr = setattr_
        except Exception:
            pass


def pytest_collectreport(report):
    if report.failed:
        _emit({"kind": "collect", "id": report.nodeid, "text": str(report.longrepr)[-1500:]})


def pytest_runtest_logstart(nodeid, location):
    global CURRENT_TEST
    CURRENT_TEST = nodeid


def pytest_runtest_logfinish(nodeid, location):
    global CURRENT_TEST
    MOCK_ORIGINALS.clear()
    del KEEP[:]
    row = {"kind": "touched", "id": nodeid,
           "hits": sorted(STATE["hits"].pop(nodeid, ())), "reached": sorted(STATE["reached"].pop(nodeid, ())),
           "patched": sorted(STATE["patched"].pop(nodeid, ())),
           "refused": STATE["refused"].pop(nodeid, []),
           "fakes": {k: sorted(v) for k, v in STATE["fakes"].pop(nodeid, {}).items()}}
    if any(row[k] for k in ("hits", "reached", "patched", "refused", "fakes")):
        _emit(row)
    CURRENT_TEST = ""


def _crash(report):
    crash = getattr(getattr(report, "longrepr", None), "reprcrash", None)
    return [getattr(crash, "path", ""), getattr(crash, "message", "") or str(getattr(report, "longrepr", ""))[-600:]]


def pytest_runtest_logreport(report):
    if report.when == "call" or report.outcome != "passed":
        path, message = _crash(report) if report.outcome == "failed" else ("", "")
        outcome = report.outcome
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if outcome == "skipped" else "xpassed"
        _emit({"kind": "test", "id": report.nodeid, "when": report.when, "outcome": outcome,
               "seconds": round(getattr(report, "duration", 0), 3), "path": path, "message": message[:1500]})


def pytest_sessionfinish(session, exitstatus):
    try:
        for fid, call in never_called():
            _emit(dict(call, kind="call", function=fid))
    except Exception:
        pass
    for fid, calls in STATE["calls"].items():
        for call in calls:
            _emit(dict(call, kind="call", function=fid))
    _emit({"kind": "end", "exit": int(exitstatus), "replay_seconds": round(STATE["replay_spent"], 1)})
