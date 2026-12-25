#!/usr/bin/env python3
"""Give Ouroboros a model that runs on this Mac, and score it on the bench.

    python3 tools/own_brain.py          # says what it will download and how large, asks, does it all
    python3 tools/own_brain.py plan     # only says it
    python3 tools/own_brain.py speed    # start the server and measure it, without the bench
    python3 tools/own_brain.py stop     # stop the server
    python3 tools/own_brain.py undo     # stop it and delete everything this installed

It reads the chip and memory itself and picks a model for them. Everything it
writes is in one folder outside your home (/Users/Shared/ouroboros-brain), which
the bench's sandbox needs and which makes undo one deletion. No sudo, no system
settings, no account, no key. The same command goes on after an interruption.

What the picks rest on: docs/OWN-BRAIN.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HF = "https://huggingface.co"
GITHUB = "https://api.github.com"
ENGINE_REPO, ENGINE_TAG = "ggml-org/llama.cpp", "b13636"  # the version the client path was tested on
ENGINE_ASSET = r"-bin-macos-arm64\.tar\.gz$"
UNSLOTH = ("unsloth/Qwen4-35B-A3B-GGUF", "85a51187d937d87d799be9a10fa30732ee31432c")
GSQ = ("ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF", "main")
MARK = ".ouroboros-brain"  # undo deletes only a folder that has this file
ALIAS = "ouroboros-local"  # not "qwen...": llm.py gives those names half the context
PORT = 8765
SPARE_GB = 6  # engine, Python packages, checkout, logs

COMMON = ["-c", "65536", "-np", "1", "-fa", "on", "-cram", "0", "--jinja", "--offline",
          "--lazy-mode", "on", "-ot", "per_layer_token_embd=CPU", "--reasoning-budget", "8192",
          "--temp", "1.0", "--top-p", "0.95", "--top-k", "20"]
KV4 = ["-ctk", "q4_0", "-ctv", "q4_0"]
# name -> least memory, files as (repo, pattern, GB expected), the server's options, speed others measured.
# The first file is the model; one marked "table" is its n-gram table, read from the SSD.
MODELS = {
    "paged-q4": {
        "memory": 16, "files": [(UNSLOTH, r"UD-IQ4_XS-00001-of-00002\.gguf$", 20.52),
                                (UNSLOTH, r"UD-IQ4_XS-00002-of-00002\.gguf$", 11.52)],
        "options": ["-ngl", "99", "--cpu-moe", "--no-repack", "--moe-cache-mib", "6000",
                    "--spec-type", "draft-mtp", "--spec-draft-n-max", "3"],
        "speed": "about 22 tokens/s on a 16 GB Mac at this context"},
    "gsq-q3": {
        "memory": 24, "files": [(GSQ, r"GSQ-RCO-IQ3_XXS-00001-of-00002\.gguf$", 15.54),
                                (UNSLOTH, r"UD-IQ3_XXS-00002-of-00002\.gguf$", 11.52, "table")],
        "options": ["-ngl", "all", "-ub", "256", "--fit", "off", *KV4],
        "speed": "about 30 tokens/s on a 24 GB M5 with a quant of similar size"},
    "q4-small": {
        "memory": 32, "files": [(UNSLOTH, r"UD-IQ4_XS-00001-of-00002\.gguf$", 20.52),
                                (UNSLOTH, r"UD-IQ4_XS-00002-of-00002\.gguf$", 11.52)],
        "options": ["-ngl", "all", *KV4, "--spec-type", "draft-mtp", "--spec-draft-n-max", "1"],
        "speed": "no measurement found for a 32 GB Mac; 30 to 45 tokens/s expected"},
    "q4": {
        "memory": 48, "files": [(UNSLOTH, r"UD-Q4_K_XL-00001-of-00002\.gguf$", 24.7),
                                (UNSLOTH, r"UD-Q4_K_XL-00002-of-00002\.gguf$", 11.52)],
        "options": ["-ngl", "all", "--spec-type", "draft-mtp", "--spec-draft-n-max", "2"],
        "speed": "about 50 tokens/s on an M4 Pro, 80 to 97 on an M5 Max"},
}


class Problem(Exception):
    """Something the owner has to know; printed without a traceback."""


def out(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


def machine() -> tuple[str, float]:
    """(chip, memory in GB) of this Mac."""
    if sys.platform != "darwin":
        raise Problem("this installs on a Mac; elsewhere only `plan --memory-gb N` works")
    chip = out(["sysctl", "-n", "machdep.cpu.brand_string"])
    if "Apple" not in chip:
        raise Problem(f"{chip}: only Macs with an Apple chip (M1 or newer) can run these models")
    return chip, int(out(["sysctl", "-n", "hw.memsize"])) / 2 ** 30


def pick(memory_gb: float) -> str:
    fits = [name for name, m in MODELS.items() if m["memory"] <= memory_gb + 0.5]
    if not fits:
        raise Problem(f"{memory_gb:.0f} GB of memory: no model that can do this work fits (16 GB is the least)")
    return max(fits, key=lambda name: MODELS[name]["memory"])


# --- downloads --------------------------------------------------------------

def curl(*args: str) -> list[str]:
    # curl, not urllib: python.org's Python for macOS has no certificates of its own.
    return ["curl", "-fL", "--retry", "5", "--connect-timeout", "20", *args]


def get_json(url: str):
    proc = subprocess.run(curl("-sS", "--max-time", "60", url), capture_output=True, text=True)
    if proc.returncode:
        raise Problem(f"cannot read {url}: {proc.stderr.strip()[-200:]}")
    return json.loads(proc.stdout)


def listing(name: str) -> list[dict]:
    """The exact files, sizes and checksums, as the hosts give them now. Downloads nothing large."""
    release = get_json(f"{GITHUB}/repos/{ENGINE_REPO}/releases/tags/{ENGINE_TAG}")
    engine = [a for a in release["assets"] if re.search(ENGINE_ASSET, a["name"])]
    if len(engine) != 1 or not (engine[0].get("digest") or "").startswith("sha256:"):
        raise Problem(f"llama.cpp {ENGINE_TAG} has no single macOS build with a checksum")
    files = [{"what": "engine", "name": engine[0]["name"], "size": engine[0]["size"],
              "sha256": engine[0]["digest"].split(":")[1], "url": engine[0]["browser_download_url"]}]
    trees = {}
    for (repo, rev), pattern, _, *role in MODELS[name]["files"]:
        if repo not in trees:
            # One page holds 1,000 entries, more than either repository has.
            trees[repo] = get_json(f"{HF}/api/models/{repo}/tree/{rev}?recursive=true")
        found = [f for f in trees[repo] if re.search(pattern, f["path"]) and f.get("lfs")]
        if len(found) != 1:
            raise Problem(f"{repo}: {len(found)} files match {pattern}; the repository has changed")
        path = found[0]["path"]
        files.append({"what": role[0] if role else "model", "name": path.rsplit("/", 1)[-1],
                      "size": found[0]["size"], "sha256": found[0]["lfs"]["oid"],
                      "url": f"{HF}/{repo}/resolve/{rev}/{path}"})
    return files


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            digest.update(chunk)
    return digest.hexdigest()


def download(item: dict, folder: Path) -> Path:
    """Fetch one file, going on where a cut-off download stopped. Kept only if its checksum is right."""
    folder.mkdir(parents=True, exist_ok=True)
    target, part = folder / item["name"], folder / (item["name"] + ".part")
    if target.exists():
        return target
    if not (part.exists() and part.stat().st_size == item["size"]):
        print(f"downloading {item['name']} ({item['size'] / 1e9:.2f} GB)", flush=True)
        if subprocess.run(curl("-C", "-", "--progress-bar", "-o", str(part), item["url"])).returncode:
            raise Problem(f"the download of {item['name']} stopped; run the same command to go on")
    print(f"checking {item['name']}", flush=True)
    if sha256(part) != item["sha256"]:
        part.unlink()
        raise Problem(f"{item['name']} does not have the checksum its host gives; deleted")
    part.rename(target)
    return target


# --- the server ---------------------------------------------------------------

def server_command(binary: Path, name: str, files: dict, folder: Path) -> list[str]:
    cmd = [str(binary), "-m", str(files["model"]), *COMMON, *MODELS[name]["options"],
           "--host", "127.0.0.1", "--port", str(PORT), "--alias", ALIAS, "--api-key-file", str(folder / "key")]
    return [*cmd, "--ple", str(files["table"])] if "table" in files else cmd


def running(folder: Path) -> int | None:
    """The server's pid, if the process with that number is still ours."""
    try:
        pid = int((folder / "server.pid").read_text())
        return pid if str(folder) in out(["ps", "-ww", "-p", str(pid), "-o", "args="]) else None
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None


def stop(folder: Path) -> None:
    pid = running(folder)
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(100):
            if not running(folder):
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
        print("server stopped")
    (folder / "server.pid").unlink(missing_ok=True)


def ask_server(folder: Path, path: str, body: dict | None = None, timeout: int = 1800) -> dict:
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode() if body else None,
                                 headers={"content-type": "application/json",
                                          "authorization": f"Bearer {(folder / 'key').read_text().strip()}"})
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def start(folder: Path, name: str, binary: Path, files: dict, drafts: bool = True) -> None:
    stop(folder)
    key = folder / "key"
    if not key.exists():
        key.touch(mode=0o600)
        key.write_text(secrets.token_hex(24) + "\n")
    cmd = server_command(binary, name, files, folder)
    if not drafts:
        at = cmd.index("--spec-type")
        cmd = cmd[:at] + cmd[at + 4:]
    with open(folder / "server.log", "w") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    (folder / "server.pid").write_text(str(proc.pid))
    print("loading the model", flush=True)
    for _ in range(600):
        if proc.poll() is not None:
            tail = (folder / "server.log").read_text(errors="replace")[-1500:]
            if "MTP" in tail and "--spec-type" in cmd:
                print("this file cannot draft ahead; going on without, at a lower speed")
                return start(folder, name, binary, files, drafts=False)
            raise Problem(f"the server stopped while loading ({folder / 'server.log'}):\n{tail}")
        try:
            # /v1/models needs the key, so another program on this port does not pass for ours.
            if any(m["id"] == ALIAS for m in ask_server(folder, "/v1/models", timeout=5)["data"]):
                ask_server(folder, "/health", timeout=5)
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)
    raise Problem(f"the model did not load within ten minutes; see {folder / 'server.log'}")


def swap_mb() -> float:
    found = re.search(r"used = ([\d.]+)M", out(["sysctl", "-n", "vm.swapusage"])) if sys.platform == "darwin" else None
    return float(found.group(1)) if found else 0.0


def speed(folder: Path) -> list[dict]:
    """Tokens per second, reading and writing, for a short question and for a full context."""
    source = "\n".join((REPO / "src" / "ouroboros" / f).read_text() for f in ("improvement.py", "llm.py"))
    rows, before = [], swap_mb()
    for label, text in (("short", ""), ("long", source[:110_000])):
        body = {"model": ALIAS, "max_tokens": 400, "messages": [
            {"role": "user", "content": text + "\n\nDescribe in detail how a hash table works."}]}
        reply = ask_server(folder, "/v1/chat/completions", body)
        t = reply["timings"]
        rows.append({"prompt": label, "prompt_tokens": t["prompt_n"], "reads_per_s": round(t["prompt_per_second"], 1),
                     "writes_per_s": round(t["predicted_per_second"], 1)})
        print(f"  {label:<6}{t['prompt_n']:>7} tokens in: reads {rows[-1]['reads_per_s']:.0f}/s, "
              f"writes {rows[-1]['writes_per_s']:.1f}/s", flush=True)
    swapped = swap_mb() - before
    if swapped > 500:
        print(f"  the Mac swapped {swapped:.0f} MB meanwhile: close other programs, or expect it to be slow")
    (folder / "speed.json").write_text(json.dumps(rows, indent=2))
    return rows


# --- the bench ----------------------------------------------------------------

def bench_python(folder: Path) -> Path:
    """An environment without ouroboros in it: that would hand the agent the fixes."""
    py = folder / "venv" / "bin" / "python"
    if subprocess.run([str(py), "-c", "import openai, pydantic, numpy, pytest, xdist"],
                      capture_output=True).returncode == 0 if py.exists() else False:
        return py
    base = next((c for c in ("python3.13", "python3.12", "python3.11", sys.executable) if shutil.which(c) and not
                 subprocess.run([c, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"]).returncode), None)
    if not base:
        raise Problem("the bench needs Python 3.11 or newer (python.org or `brew install python@3.13`)")
    print("setting up Python for the bench", flush=True)
    subprocess.run([base, "-m", "venv", "--clear", str(folder / "venv")], check=True)
    wanted = subprocess.run([base, "-c", "import tomllib; p = tomllib.load(open('pyproject.toml', 'rb'))['project']; "
                             "print('\\n'.join(p['dependencies'] + p['optional-dependencies']['test']))"],
                            cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                    *filter(None, wanted)], check=True)
    return py


def bench(folder: Path, options: list[str]) -> int:
    py, checkout = bench_python(folder), folder / "checkout"
    head = out(["git", "-C", str(REPO), "rev-parse", "HEAD"])
    if not checkout.exists():
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(REPO), str(checkout)], check=True)
    subprocess.run(["git", "-C", str(checkout), "fetch", "-q", str(REPO), head], check=True)
    subprocess.run(["git", "-C", str(checkout), "checkout", "-q", "--force", "--detach", head], check=True)
    results = checkout / "bench" / "results"
    ok = results / f"harness-ok-{head[:12]}"
    if not ok.exists():
        print("checking that known fixes score as fixes here (a few minutes, no model)", flush=True)
        gold = subprocess.run([str(py), "bench/run.py", "--mode", "gold", "--split", "smoke", "--no-row"],
                              cwd=checkout, capture_output=True, text=True)
        if gold.returncode or "RESOLVED" not in gold.stdout or "  unresolved" in gold.stdout:
            raise Problem(f"they do not, so no score would mean anything:\n{(gold.stdout + gold.stderr)[-1500:]}")
        ok.touch()
    print("the bench: one bug at a time; expect hours (Ctrl-C stops it)", flush=True)
    seen = set(results.iterdir())
    code = subprocess.run(
        [str(py), "bench/local.py", "--url", f"http://127.0.0.1:{PORT}/v1", "--model", ALIAS, "--", *options],
        cwd=checkout, env={**os.environ, "BENCH_LLM_API_KEY": (folder / "key").read_text().strip()}).returncode
    for run in sorted(p for p in set(results.iterdir()) - seen if p.is_dir()):
        shutil.copytree(run, REPO / "bench" / "results" / run.name)  # undo must not take the score with it
        print(f"results: {REPO / 'bench' / 'results' / run.name}")
    return code


# --- what the owner sees --------------------------------------------------------

def show_plan(chip: str, memory: float, name: str, files: list[dict] | None, folder: Path, options: list[str]) -> float:
    """Print it; returns the GB still to download."""
    free = shutil.disk_usage(next(p for p in (folder, *folder.parents) if p.exists())).free / 1e9
    print(f"This Mac: {chip}, {memory:.0f} GB of memory, {free:.0f} GB of disk free\n"
          f"Model:    Qwen4-35B-A3B (Apache-2.0), variant {name}; {MODELS[name]['speed']}\n\nTo download:")
    if files is None:  # `plan` where the hosts cannot be asked
        files = [{"name": re.sub(r"[\\$]", "", pattern), "size": gb * 1e9, "url": f"{HF}/{repo}"}
                 for (repo, _), pattern, gb, *_ in MODELS[name]["files"]]
        print("  (sizes from the survey; the hosts were not asked)")
    todo = 0.0
    for f in files:
        have = any((folder / d / f["name"]).exists() for d in ("models", "engine"))
        todo += 0 if have else f["size"] / 1e9
        print(f"  {f['size'] / 1e9:6.2f} GB  {f['name']}{'  (already here)' if have else ''}\n             {f['url']}")
    print(f"  {'':6}     Python packages for the bench, from PyPI (about 0.2 GB)\n"
          f"  {todo:6.2f} GB  still to download\n\n"
          f"Everything goes into {folder}. Then it starts the model on this Mac only\n"
          f"(127.0.0.1:{PORT}), measures its speed, and runs the bench ({' '.join(options)})\n"
          "in a sandbox without network. Nothing is sent anywhere. Afterwards the model is stopped.\n"
          "To remove it all: python3 tools/own_brain.py undo\n")
    if todo + SPARE_GB > free:
        raise Problem(f"not enough disk: {todo + SPARE_GB:.0f} GB needed, {free:.0f} GB free")
    return todo


def undo(folder: Path, yes: bool) -> int:
    if not folder.exists():
        print("nothing is installed")
        return 0
    if not (folder / MARK).exists():
        raise Problem(f"{folder} was not made by this script; left alone")
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
    if not yes and not agreed(f"Delete {folder} ({size / 1e9:.1f} GB)? Bench results in this checkout stay."):
        return 1
    stop(folder)
    shutil.rmtree(folder)
    print("removed")
    return 0


def agreed(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main(argv: list[str] | None = None) -> int:
    argv, options = list(sys.argv[1:] if argv is None else argv), ["--split", "dev"]
    if "--" in argv:
        argv, options = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="Options after -- go to bench/run.py, instead of --split dev.")
    ap.add_argument("action", nargs="?", default="go", choices=("go", "plan", "speed", "stop", "undo"))
    ap.add_argument("--model", choices=MODELS, help="instead of the pick for this Mac's memory")
    ap.add_argument("--memory-gb", type=float, help="plan: for a Mac with this much memory")
    ap.add_argument("--dir", type=Path, default=Path("/Users/Shared/ouroboros-brain"))
    ap.add_argument("--yes", action="store_true", help="do not ask")
    ap.add_argument("--keep-running", action="store_true", help="leave the model loaded at the end")
    args = ap.parse_args(argv)
    folder = args.dir.resolve()

    if args.action == "stop":
        stop(folder)
        return 0
    if args.action == "undo":
        return undo(folder, args.yes)
    if args.memory_gb and args.action != "plan":
        ap.error("--memory-gb only changes the plan; to force a model use --model")
    chip, memory = ("a Mac", args.memory_gb) if args.memory_gb else machine()
    name = args.model or pick(memory)
    if args.action == "plan":
        try:
            files = listing(name)
        except Problem as exc:
            print(f"({exc})\n")
            files = None
        show_plan(chip, memory, name, files, folder, options)
        return 0
    if folder.is_relative_to(Path.home().resolve()):
        raise Problem("--dir must be outside your home folder: the bench's sandbox cannot read there")
    if folder.exists() and any(folder.iterdir()) and not (folder / MARK).exists():
        raise Problem(f"{folder} exists and is not this script's; choose another with --dir")

    files = listing(name)
    show_plan(chip, memory, name, files, folder, options if args.action == "go" else ["not this time"])
    if not args.yes and not agreed("Go on?"):
        print("Nothing was downloaded.")
        return 1
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    (folder / MARK).touch()
    if shutil.which("caffeinate"):  # no sleep while this runs
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    paths: dict = {}
    for item in files:
        path = download(item, folder / ("engine" if item["what"] == "engine" else "models"))
        paths.setdefault(item["what"], path)  # the model is given by its first part
    unpacked = folder / "engine" / ENGINE_TAG
    if not unpacked.exists():
        half = unpacked.with_suffix(".half")
        shutil.rmtree(half, ignore_errors=True)
        half.mkdir()
        subprocess.run(["tar", "-xzf", str(paths["engine"]), "-C", str(half)], check=True)
        half.rename(unpacked)
    binary = next(unpacked.rglob("llama-server"), None)
    if binary is None:
        raise Problem("the engine's archive holds no llama-server")
    try:
        start(folder, name, binary, paths)
        print("speed:", flush=True)
        speed(folder)
        return bench(folder, options) if args.action == "go" else 0
    finally:
        if args.keep_running:
            print("the model stays loaded; stop it with: python3 tools/own_brain.py stop")
        else:
            stop(folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Problem as exc:
        print(f"\n{exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nstopped; the same command goes on", file=sys.stderr)
        sys.exit(130)
