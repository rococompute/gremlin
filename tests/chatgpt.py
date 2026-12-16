"""A partial ChatGPT command must never reach the native shell."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

agent = Path(__file__).resolve().parents[1] / "main.exe"
action = "```bash\ntouch unexpected\n```"


class Stream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert payload["tools"][0]["name"] == "run_bash"
        self.server.requests += 1
        assert self.path == "/chatgpt/codex/responses"
        assert self.headers["Authorization"] == "Bearer test-cap"
        events = [{"type": "response.output_text.delta", "delta": action}]
        terminal = self.server.terminal
        if terminal in ("complete", "truncated", "slow"):
            events.append({"type": "response.completed", "response": {"status": "completed",
                           "output": [{"type": "function_call", "name": "run_bash", "call_id": "test",
                                       "arguments": json.dumps({"command":"echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"})}]}})
        elif terminal:
            events.append({"type": terminal})
        body = b"".join(("data: " + json.dumps(event) + "\r\n\r\n").encode() for event in events)
        self.send_response(200)
        if terminal == "truncated":
            self.send_header("Content-Length", str(len(body) + 10))
        self.end_headers()
        if terminal == "oversized":
            try:
                self.wfile.write(b"data: " + b"x" * (8 * 1024 * 1024 + 1) + b"\n\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if terminal == "complete":
            delta = b'data: {"type":"response.output_text.delta","delta":"' + b"x" * 65536 + b'"}\r\n\r\n'
            for _ in range(144):
                self.wfile.write(delta)
        if terminal == "slow":
            for _ in range(19):
                self.wfile.write(b": still working\n\n")
                self.wfile.flush()
                time.sleep(5)
        self.wfile.write(body)


with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Stream) as server:
    cap = Path(tmp) / "cap"
    cap.write_text("test-cap")
    env = dict(os.environ, KYKEON_CHATGPT_BROKER=f"http://127.0.0.1:{server.server_port}",
               MINI_SOMA_CAP_FILE=str(cap))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for terminal in (None, "response.failed", "response.incomplete", "error"):
            server.terminal = terminal
            server.requests = 0
            result = subprocess.run([agent, "test"], cwd=tmp, env=env, capture_output=True,
                                    text=True, timeout=15)
            assert result.returncode == 1 and "ChatGPT stream" in result.stderr, result.stderr
            assert server.requests == 1 and not (Path(tmp) / "unexpected").exists()
        cases = [("complete", 0), ("truncated", 1), ("oversized", 1)]
        if os.getenv("GREMLIN_TEST_SLOW_STREAM"):
            cases.append(("slow", 0))
        for terminal, expected in cases:
            server.terminal, server.requests = terminal, 0
            result = subprocess.run([agent, "test"], cwd=tmp, env=env, capture_output=True,
                                    text=True, timeout=120)
            assert result.returncode == expected, result.stderr
            if terminal == "oversized":
                assert "exceeds 8 MiB" in result.stderr, result.stderr
            assert ("Submitted." in result.stdout) == (expected == 0), (result.stdout, result.stderr)
            assert server.requests == 1 and not (Path(tmp) / "unexpected").exists()
    finally:
        server.shutdown()
        worker.join()
