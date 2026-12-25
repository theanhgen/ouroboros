"""tools/own_brain.py against made-up download hosts and a made-up server.

What this cannot show: that the real files, engine and speeds are as expected on
a Mac. It shows that nothing is fetched unasked, that wrong bytes are refused,
that a cut-off download goes on, and that undo removes what was installed only.
"""

import hashlib
import http.server
import importlib.util
import json
import shutil
import tarfile
import threading
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "own_brain", Path(__file__).resolve().parents[1] / "tools" / "own_brain.py")
brain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brain)

pytestmark = pytest.mark.skipif(not shutil.which("curl") or not shutil.which("ps"), reason="needs curl and ps")

SERVER = '''#!/usr/bin/env python3
import http.server, json, sys
a = sys.argv
key = open(a[a.index("--api-key-file") + 1]).read().strip()
class H(http.server.BaseHTTPRequestHandler):
    def reply(self, body):
        ok = self.headers.get("authorization") == "Bearer " + key
        self.send_response(200 if ok else 401); self.end_headers(); self.wfile.write(json.dumps(body).encode())
    def do_GET(self): self.reply({"data": [{"id": a[a.index("--alias") + 1]}]})
    def do_POST(self):
        n = len(self.rfile.read(int(self.headers["content-length"])))
        self.reply({"timings": {"prompt_n": n // 4, "prompt_per_second": 400.0, "predicted_per_second": 25.0}})
    def log_message(self, *args): pass
http.server.HTTPServer(("127.0.0.1", int(a[a.index("--port") + 1])), H).serve_forever()
'''


@pytest.fixture
def hosts(tmp_path, monkeypatch):
    """Files as the hosts would serve them; `.asked` lists what was fetched."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "llama-server").write_text(SERVER)
    (src / "llama-server").chmod(0o755)
    with tarfile.open(tmp_path / "engine.tgz", "w:gz") as tar:
        tar.add(src / "llama-server", "llama-x/llama-server")
    blobs = {"/engine": (tmp_path / "engine.tgz").read_bytes()}
    parts = [f"UD-IQ4_XS/Q-UD-IQ4_XS-0000{i}-of-00002.gguf" for i in (1, 2)]
    for path in parts:
        blobs[f"/{brain.UNSLOTH[0]}/resolve/{brain.UNSLOTH[1]}/{path}"] = path.encode() * 5000
    asked, sha = [], lambda b: hashlib.sha256(b).hexdigest()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers.get("range")))
            base = f"http://127.0.0.1:{self.server.server_port}"
            if "/releases/tags/" in self.path:
                body = json.dumps({"assets": [{
                    "name": "llama-bin-macos-arm64.tar.gz", "size": len(blobs["/engine"]),
                    "digest": "sha256:" + sha(blobs["/engine"]), "browser_download_url": base + "/engine"}]}).encode()
            elif "/tree/" in self.path:
                body = json.dumps([{"path": p, "size": len(b), "lfs": {"oid": sha(b)}} for p, b in (
                    (p, blobs[f"/{brain.UNSLOTH[0]}/resolve/{brain.UNSLOTH[1]}/{p}"]) for p in parts)]).encode()
            else:
                body = blobs[self.path]
            begin = int((self.headers.get("range") or "bytes=0-")[6:-1])
            self.send_response(206 if begin else 200)
            if begin:
                self.send_header("content-range", f"bytes {begin}-{len(body) - 1}/{len(body)}")
            self.send_header("content-length", str(len(body) - begin))
            self.end_headers()
            self.wfile.write(body[begin:])

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    free = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    free.server_close()
    monkeypatch.setattr(brain, "PORT", free.server_port)
    monkeypatch.setattr(brain, "HF", url)
    monkeypatch.setattr(brain, "GITHUB", url)
    monkeypatch.setattr(brain, "SPARE_GB", 0)
    monkeypatch.setattr(brain, "machine", lambda: ("Apple M4", 16.0))
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    server.asked, server.blobs, server.folder = asked, blobs, tmp_path / "brain"
    yield server
    brain.stop(server.folder)
    server.shutdown()


def run(hosts, *args):
    return brain.main([*args, "--dir", str(hosts.folder)])


@pytest.mark.parametrize("memory, name", [(16, "paged-q4"), (18, "paged-q4"), (24, "gsq-q3"), (32, "q4-small"),
                                          (36, "q4-small"), (48, "q4"), (64, "q4"), (128, "q4")])
def test_the_memory_decides_the_model(memory, name):
    assert brain.pick(memory) == name


def test_too_little_memory_is_said():
    with pytest.raises(brain.Problem, match="16 GB is the least"):
        brain.pick(8)


def test_nothing_large_is_fetched_before_a_yes(hosts, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert run(hosts, "speed") == 1
    assert "UD-IQ4_XS-00001" in capsys.readouterr().out
    assert all("/tree/" in path or "/releases/" in path for path, _ in hosts.asked)
    assert not hosts.folder.exists()


def test_install_measure_stop_and_undo(hosts, capsys):
    assert run(hosts, "speed", "--yes") == 0
    assert "writes 25.0/s" in capsys.readouterr().out
    assert brain.running(hosts.folder) is None  # not left in memory
    fetched = len(hosts.asked)
    assert run(hosts, "speed", "--yes", "--keep-running") == 0
    assert len(hosts.asked) == fetched + 2  # the two listings again, no file
    assert brain.running(hosts.folder)
    assert run(hosts, "undo", "--yes") == 0
    assert not hosts.folder.exists()


def test_wrong_bytes_are_refused_and_a_cut_download_goes_on(hosts):
    path = next(p for p in hosts.blobs if "00001" in p)
    good = hosts.blobs[path]
    item = {"what": "model", "name": "m.gguf", "size": len(good), "url": brain.HF + path,
            "sha256": hashlib.sha256(good).hexdigest()}
    (hosts.folder).mkdir()
    (hosts.folder / "m.gguf.part").write_bytes(good[:1000])
    assert brain.download(item, hosts.folder).read_bytes() == good
    assert hosts.asked[-1][1] == "bytes=1000-"
    with pytest.raises(brain.Problem, match="checksum"):
        brain.download({**item, "name": "n.gguf", "sha256": "0" * 64}, hosts.folder)
    assert not list(hosts.folder.glob("n.gguf*"))


def test_undo_leaves_a_folder_it_did_not_make(hosts):
    hosts.folder.mkdir()
    (hosts.folder / "thesis.doc").touch()
    with pytest.raises(brain.Problem, match="left alone"):
        run(hosts, "undo", "--yes")
    with pytest.raises(brain.Problem, match="not this script's"):
        run(hosts, "speed", "--yes")
    assert (hosts.folder / "thesis.doc").exists()
