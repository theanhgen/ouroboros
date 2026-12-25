"""A scripted stand-in for OpenRouter, for testing the harness and the solver.

Serves /v1/chat/completions. A script is a list of turns, one per request:
  {"text": "..."}                       a text reply
  {"calls": [["read", {...}], ...]}     native tool calls (arguments may be a raw string)
  {"status": 429, "error": "...", "headers": {...}}   a failed request
  {"body": {...}} or {"raw": "..."}     any body at all
with optional "finish" (finish_reason) and "say" next to calls. When the script
is over the last turn repeats. `requests` keeps every request body.

    python bench/fake_model.py script.json [port]
"""

from __future__ import annotations

import http.server
import json
import sys
import threading


class FakeModel:
    def __init__(self, turns: list | None = None, pick=None, port: int = 0):
        """`pick(body, n)` may choose the turn itself, e.g. by the task in the prompt."""
        self.turns, self.requests = list(turns or []), []
        self._pick = pick or (lambda body, n: self.turns[min(n, len(self.turns) - 1)])
        self._lock = threading.Lock()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                with outer._lock:
                    turn = outer._pick(body, len(outer.requests))
                    outer.requests.append(body)
                status, payload = render(turn, body)
                data = payload.encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                for name, value in (turn.get("headers") or {}).items():
                    self.send_header(name, value)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def render(turn: dict, body: dict) -> tuple[int, str]:
    if "raw" in turn:
        return turn.get("status", 200), turn["raw"]
    if "body" in turn:
        return turn.get("status", 200), json.dumps(turn["body"])
    if "error" in turn:
        return turn.get("status", 500), json.dumps({"error": {"message": turn["error"], "code": turn.get("status")}})
    message = {"role": "assistant", "content": turn.get("text", turn.get("say"))}
    calls = turn.get("calls")
    if calls:
        message["tool_calls"] = [
            {"id": f"call_{i}", "type": "function", "function": {
                "name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
            for i, (name, args) in enumerate(calls)]
    prompt = len(json.dumps(body.get("messages"))) // 4
    written = len(json.dumps(message)) // 4
    return 200, json.dumps({
        "id": "fake", "object": "chat.completion", "created": 0, "model": body.get("model"),
        "choices": [{"index": 0, "message": message,
                     "finish_reason": turn.get("finish", "tool_calls" if calls else "stop")}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": written, "total_tokens": prompt + written}})


if __name__ == "__main__":
    model = FakeModel(json.load(open(sys.argv[1])), port=int(sys.argv[2]) if len(sys.argv) > 2 else 18999)
    print(model.base_url, flush=True)
    threading.Event().wait()
