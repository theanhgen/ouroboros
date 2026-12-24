"""The one way out of the Linux jail: chat completions, to one gateway.

The jail has no network, so a test the agent wrote cannot fetch the fix from
GitHub or spend the key. The worker talks to 127.0.0.1 inside; `bridge` pipes
that to a unix socket in the run's shared dir; `Gateway`, outside, swaps the
worker's throwaway token for the real key and forwards the request.
"""

from __future__ import annotations

import http.server
import os
import secrets
import socket
import socketserver
import threading
import urllib.error
import urllib.request
from pathlib import Path

PORT = 18080
INNER_BASE_URL = f"http://127.0.0.1:{PORT}/v1"
_PASS_BACK = ("content-type", "retry-after", "x-ratelimit-limit", "x-ratelimit-remaining",
              "x-ratelimit-reset")


class Gateway:
    """Serves <sock> and forwards POST /v1/chat/completions to `base_url`."""

    def __init__(self, sock: Path, base_url: str, key: str, timeout: int = 290):
        self.token = "bench-" + secrets.token_hex(16)
        token = self.token

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 (http.server's name)
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                if self.headers.get("authorization") != f"Bearer {token}":
                    return self._reply(401, b'{"error": {"message": "bench gateway: wrong token"}}', {})
                if self.path != "/v1/chat/completions":
                    return self._reply(403, b'{"error": {"message": "bench gateway: path not allowed"}}', {})
                req = urllib.request.Request(
                    base_url.rstrip("/") + "/chat/completions", data=body, method="POST",
                    headers={"authorization": f"Bearer {key}", "content-type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        self._reply(resp.status, resp.read(), resp.headers)
                except urllib.error.HTTPError as exc:
                    self._reply(exc.code, exc.read(), exc.headers)
                except OSError as exc:
                    self._reply(504, ('{"error": {"message": "bench gateway: %s"}}'
                                      % type(exc).__name__).encode(), {})

            def _reply(self, status, body, headers):
                self.send_response(status)
                for name in _PASS_BACK:
                    if headers.get(name):
                        self.send_header(name, headers[name])
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def address_string(self):
                return "worker"

            def log_message(self, *args):
                pass

        class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True

        self._server = Server(str(sock), Handler)
        os.chmod(sock, 0o600)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def bridge(sock: str, port: int = PORT) -> None:
    """Inside the jail: 127.0.0.1:<port> -> the unix socket at `sock`."""
    listener = socket.create_server(("127.0.0.1", port))

    def pipe(src, dst):
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def accept():
        while True:
            conn, _ = listener.accept()
            up = socket.socket(socket.AF_UNIX)
            try:
                up.connect(sock)
            except OSError:
                conn.close()
                continue
            for a, b in ((conn, up), (up, conn)):
                threading.Thread(target=pipe, args=(a, b), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
