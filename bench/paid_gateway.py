"""The only way out for a scored agent: one model, a fixed request count, a hard dollar cap.

A small OpenAI-compatible server between the agent and OpenRouter. It runs
outside the sandbox and holds the key, so nothing the agent writes or runs can
reach the key, change the model, get more requests or spend past the allowance.

  - the model is pinned: whatever the client asks for is replaced, and fallback
    lists are dropped, so every arm of a comparison is scored on the same model;
  - each task has a request allowance; the next one is refused with 403
    exam_requests_spent. Refusals cost nothing and are not retried upstream;
  - each request is reserved against allowance.py before it is sent.

It listens on a unix socket (bound into a sandbox that has no network) or, for
bench/outer.py, on 127.0.0.1.
"""

from __future__ import annotations

import json
import os
import socketserver
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import allowance

UPSTREAM = os.environ.get("BENCH_PAID_BASE_URL") or "https://openrouter.ai/api/v1"
MAX_TOKENS = 8000           # reply cap per request; also what a reservation assumes
FORWARDED = {"messages", "tools", "tool_choice", "response_format", "temperature", "top_p", "stop",
             "seed", "parallel_tool_calls"}
RETRY = (408, 409, 425, 429, 500, 502, 503, 504)


class Price:
    """Dollars per token."""

    def __init__(self, prompt: float, completion: float):
        if not (prompt >= 0 and completion >= 0):
            raise ValueError("a price is missing or negative")
        self.prompt, self.completion = prompt, completion

    def most(self, body: dict, max_tokens: int) -> float:
        # A token is at least one byte, so this is never too low.
        return len(json.dumps(body).encode()) * self.prompt + max_tokens * self.completion


def fetch_price(model: str, base_url: str = UPSTREAM) -> Price:
    """The model's current price from OpenRouter's public list."""
    with urllib.request.urlopen(f"{base_url}/models", timeout=60) as r:
        for m in json.load(r)["data"]:
            if m["id"] == model:
                p = m["pricing"]
                return Price(float(p["prompt"]), float(p["completion"]))
    raise ValueError(f"{model} is not in {base_url}/models: no price, so no spending on it")


class Meter:
    """What one task (or one outer-loop step) used."""

    def __init__(self, source: str, requests: int):
        self.source, self.allowed = source, requests
        self.requests = self.prompt_tokens = self.completion_tokens = 0
        self.usd = 0.0
        self.refused = 0            # asked for more than the request allowance
        self.over_allowance = False  # stopped by money: the result is not a score
        self.upstream_errors = 0
        self.providers: dict[str, int] = {}
        self.lock = threading.Lock()

    def summary(self) -> dict:
        return {k: getattr(self, k) for k in ("requests", "prompt_tokens", "completion_tokens", "refused",
                                              "over_allowance", "upstream_errors", "providers")} | {
            "usd": round(self.usd, 6)}


def _post(url: str, key: str, body: dict, timeout: float = 600) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _handler(meter: Meter, model: str, key: str, price: Price, upstream: str, post, extra: dict, most: int):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def address_string(self):  # a unix socket has no client address
            return "agent"

        def log_message(self, *a):
            pass

        def reply(self, status: int, payload: dict) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def refuse(self, status: int, code: str, message: str) -> None:
            self.reply(status, {"error": {"message": f"{code}: {message}", "type": code, "code": code}})

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not self.path.rstrip("/").endswith("/chat/completions"):
                return self.refuse(404, "not_found", "only chat completions are served")
            try:
                asked = json.loads(raw)
                body = {k: v for k, v in asked.items() if k in FORWARDED}
                cap = asked.get("max_tokens") or asked.get("max_completion_tokens") or most
                body.update(model=model, max_tokens=max(1, min(int(cap), most)),
                            usage={"include": True}, **extra)
            except (ValueError, TypeError, AttributeError):
                return self.refuse(400, "bad_request", "not a chat completion request")
            with meter.lock:
                if meter.requests >= meter.allowed:
                    meter.refused += 1
                    return self.refuse(403, "exam_requests_spent", f"all {meter.allowed} requests are used")
                meter.requests += 1
            for attempt in range(4):
                try:
                    ticket = allowance.reserve(meter.source, price.most(body, body["max_tokens"]))
                except allowance.OverAllowance as exc:
                    with meter.lock:
                        meter.over_allowance = True
                    return self.refuse(403, "over_allowance", str(exc))
                try:
                    out = post(f"{upstream}/chat/completions", key, body)
                    break
                except urllib.error.HTTPError as exc:
                    allowance.settle(ticket, 0.0)  # an HTTP error is not billed
                    text = exc.read().decode("utf-8", "replace")[:500]
                    if exc.code not in RETRY or attempt == 3:
                        with meter.lock:
                            meter.upstream_errors += 1
                        return self.refuse(exc.code, "upstream", text)
                    time.sleep(2 ** attempt * 3)
                except Exception as exc:
                    # Lost mid-flight: it may have been billed. Keep the reservation.
                    with meter.lock:
                        meter.upstream_errors += 1
                        meter.usd += ticket[3]
                    return self.refuse(502, "upstream", type(exc).__name__)
            usage = out.get("usage") or {}
            p, c = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
            cost = usage.get("cost")
            if not isinstance(cost, (int, float)) or cost < 0:
                cost = p * price.prompt + c * price.completion if usage else ticket[3]
            allowance.settle(ticket, cost)
            with meter.lock:
                meter.prompt_tokens += p
                meter.completion_tokens += c
                meter.usd += cost
                prov = str(out.get("provider") or "?")
                meter.providers[prov] = meter.providers.get(prov, 0) + 1
            self.reply(200, out)

    return Handler


class _Unix(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        sock, _ = super().get_request()
        return sock, ("agent", 0)


class _Tcp(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


class Gateway:
    """with Gateway(meter, model, key, price, socket=path) as url: ..."""

    def __init__(self, meter: Meter, model: str, key: str, price: Price, *, socket: Path | None = None,
                 port: int = 0, upstream: str = UPSTREAM, post=_post, extra: dict | None = None,
                 max_tokens: int = MAX_TOKENS):
        handler = _handler(meter, model, key, price, upstream, post, extra or {}, max_tokens)
        if socket:
            self.server = _Unix(str(socket), handler)
            os.chmod(socket, 0o666)
            self.url = f"unix:{socket}"
        else:
            self.server = _Tcp(("127.0.0.1", port), handler)
            self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self) -> str:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.url

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
