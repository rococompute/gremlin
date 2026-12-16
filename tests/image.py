"""Boot the HVT and exercise the real broker protocol and the guest shell without a model key."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time

project = Path(__file__).resolve().parents[1]
gateway = os.environ.get("MINI_SOMA_GATEWAY", "192.168.105.1")
tools = Path(os.environ.get("SOLO5_BIN", Path.home() / ".opam/kykeon/bin"))
turns = []
errors = []
request_id = "1797396542-579f5c2b"

class Broker(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/v1/list":
            response = {"requests": []}
        elif self.path.startswith("/v1/wait?"):
            response = {"id": None}
            if getattr(self.server, "delayed_bid", False) and len(turns) == 1:
                self.server.wait_polls += 1
                if self.server.wait_polls == 1:
                    time.sleep(20)
                else:
                    response = {"id": request_id, "kind": "patch",
                                "seconds_left": 120, "prompt": "Prepare a bid"}
        elif self.path == f"/v1/checkout/{request_id}.tar":
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                tar.addfile(tarfile.TarInfo("checkout/task.txt"))
            return self.send_bytes(buf.getvalue())
        elif self.path == "/v1/status":
            response = {"status": "finished: every agent, as leader, found no more tasks" if len(turns) == (4 if getattr(self.server, "delayed_bid", False) else 2) else "task 1 [open]"}
        else:
            return self.send_error(404)
        self.send_bytes(json.dumps(response).encode())

    def send_bytes(self, data):
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def reply(self, history):
        if history[0]["content"] == "shell lifetime":
            blocks = [
                ("", "cd /tmp && export GREMLIN_TEST=retained && say_it() { echo \"$GREMLIN_TEST\"; }"),
                ("exit 0", "pwd; say_it; false"),
                ("exit 1\n/tmp\nretained\n", "false; echo after-failure; exit 7"),
                ("exit 7; shell reset\nafter-failure\n", 'pwd; echo "value=$GREMLIN_TEST"'),
                ("exit 0\n/home/agent\nvalue=\n", "cd /tmp; sleep 40"),
                ("time/output limit; shell reset", "pwd"),
                ("exit 0\n/home/agent\n", "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"),
            ]
            expected, action = blocks[len(turns)]
            if turns:
                assert history[-1]["content"].startswith(expected), history[-1]
            return f"```bash\n{action}\n```"
        if history[0]["content"] == "delayed bid":
            if not turns:
                return "```bash\nmarket-inbox wait 20\n```"
            if len(turns) == 1:
                assert "Prepare a bid" in history[-1]["content"], history[-1]
                return (f"```bash\nmarket-inbox checkout {request_id} /tmp/bid && "
                        "echo candidate > /tmp/bid/task.txt && "
                        "echo 'Fatal error: Not enough heap memory to reserve minor heaps'\n```")
            if len(turns) == 2:
                assert "market-inbox done ID" in history[-1]["content"], history[-1]
                return (f"```bash\nmarket-inbox diff {request_id} && "
                        f"market-inbox done {request_id} --title 'Candidate' 'local checker out of memory'\n```")
            assert len(turns) == 3 and "handed in" in history[-1]["content"], history[-1]
            return "```bash\necho COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n```"
        if history[0]["content"] == "resident":
            if turns:
                assert len(turns) == 1 and "Your market session is still active" in history[-1]["content"]
                assert "no request in" in history[-1]["content"]
            return "```bash\necho COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n```"
        if len(turns) == 0:
            assert history == [{"role": "user", "content": "repair greeting"}]
            answer = "```bash\nprintf 'hello-soma\\n' > greeting; echo checked >&2; exit 7\n```"
        elif len(turns) == 1:
            assert history[-1]["content"] == "exit 7; shell reset\nchecked\n", history[-1]
            answer = "```bash\nbash -c 'file /bin/bash' && /bin/bash -c 'cat greeting'\n```"
        elif len(turns) == 2:
            assert history[-1]["content"].splitlines() == [
                "exit 0", "/bin/bash: ELF 64-bit LSB executable, ARM aarch64 (kykeon builtin)", "hello-soma"
            ], history[-1]
            answer = "```bash\ngit status\n```"
        else:
            assert len(turns) == 3
            assert history[-1]["content"].startswith("exit 128\nfatal: not a git repository"), history[-1]
            answer = "```bash\necho COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n```"
        return answer

    def do_POST(self):
        try:
            if self.path == f"/v1/done/{request_id}":
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert "+candidate" in payload["diff"] and payload["note"] == "local checker out of memory"
                return self.send_bytes(b'{"ok":true}')
            chatgpt = self.path == "/chatgpt/codex/responses"
            assert chatgpt or self.path == "/deepseek/v1/messages"
            assert self.headers["Authorization"] == "Bearer test-cap"
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if chatgpt:
                assert data["instructions"] and data["model"] == "test-model"
                assert data["stream"] is True and data["store"] is False
                history = data["input"]
            else:
                assert data["system"] and data["model"] == "deepseek-flash"
                history = data["messages"]
            # Normalize provider-specific observations for the guest scenarios below.
            for i, item in enumerate(history):
                if item.get("type") == "function_call_output":
                    history[i] = {"role": "tool", "content": item["output"]}
                elif isinstance(item.get("content"), list) and item["content"][0]["type"] == "tool_result":
                    history[i] = {"role": "tool", "content": item["content"][0]["content"]}
            if getattr(self.server, "long_task", False):
                instruction = data["instructions"] if chatgpt else data["system"]
                if instruction.startswith("Maintain a concise factual handoff"):
                    assert "keep-marker-731" in history[0]["content"]
                    self.server.summaries += 1
                    answer = "keep-marker-731 is the saved identifier."
                else:
                    assert history[0]["content"] == "long task"
                    if self.server.summaries:
                        assert "keep-marker-731" in history[1]["content"]
                    self.server.actions += 1
                    if self.server.actions == 15:
                        answer = "```bash\necho COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n```"
                    else:
                        answer = "```bash\n: keep-marker-731 " + "x" * 5900 + "\n```"
            else:
                answer = self.reply(history)
            command = answer[8:-4] if answer.startswith("```bash\n") else None
            if command:
                assert data["tools"][0]["name"] == "run_bash"
            turns.append(answer)
            if chatgpt:
                message = {"type": "message", "role": "assistant",
                           "content": [{"type": "output_text", "text": answer}]}
                if command:
                    message = {"type":"function_call", "name":"run_bash", "call_id":"fixture",
                               "arguments":json.dumps({"command":command})}
                event = {"type": "response.completed", "response": {"status": "completed", "output": [message]}}
                body = ("event: response.completed\r\ndata: " + json.dumps(event) + "\r\n\r\n").encode()
                if history[0]["content"] == "resident" and len(turns) == 1:
                    delta = b'data: {"type":"response.output_text.delta","delta":"' + b"x" * 8192 + b'"}\r\n\r\n'
                    body = delta * 288 + body
            else:
                block = ({"type":"tool_use", "name":"run_bash", "id":"fixture", "input":{"command":command}}
                         if command else {"type":"text", "text":answer})
                body = json.dumps({"content":[block]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            errors.append(repr(e))
            self.send_error(500)

def boot(disk, port, cmd, expected=0, broker_env="MINI_SOMA_BROKER", model="test-model", dump="/home/agent/greeting", boot_args=()):
    argv = [tools / "solo5-vmnet", "--no-dns", f"--allow={gateway}/32:{port}", "--",
            tools / "solo5-hvt", "--mem=512", f"--block:rootfs={disk}", "--",
            project / "_build/gremlin-compact.hvt", "--console=raw", "--stdin-null",
            "--ipv4-only=true", "--timeout=60", "--cwd=/home/agent",
            f"--allow={gateway}:{port}", f"--env={broker_env}=http://{gateway}:{port}",
            f"--env=MINI_SOMA_OPENAI_MODEL={model}",
            f"--dump={dump}", *boot_args, "--cmd=" + cmd.replace(" ", "\\ ")]
    result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=80)
    if result.returncode != expected or f"agent exited with status {expected} " not in result.stdout:
        raise AssertionError(result.stdout + str(errors))
    return result.stdout

def main():
    with tempfile.TemporaryDirectory() as tmp, HTTPServer((gateway, 0), Broker) as broker:
        disk = Path(tmp) / "root.tar"
        shutil.copyfile(project / "_build/rootfs.tar", disk)
        with tarfile.open(disk, "a") as archive:
            paths = {name.removeprefix("./") for name in archive.getnames()}
            assert paths.isdisjoint({"bin/bash", "usr/bin/bash"}), "Bash payload shadows Kykeon's shell"
            contents = b"test-cap"
            info = tarfile.TarInfo("./etc/mini-soma.cap")
            info.size = len(contents)
            archive.addfile(info, io.BytesIO(contents))
            inbox = f"url http://{gateway}:{broker.server_port}\ntoken guest-fixture\n".encode()
            info = tarfile.TarInfo("./home/agent/.config/market/inbox")
            info.size = len(inbox)
            archive.addfile(info, io.BytesIO(inbox))
        threading.Thread(target=broker.serve_forever, daemon=True).start()
        try:
            port = broker.server_port
            version = boot(disk, port, "gremlin --version")
            assert "gremlin 0.1.0" in version and "0 system calls" in version
            blocked = boot(disk, port, "gremlin test", 1,
                           boot_args=["--env=MINI_SOMA_TRUST=untrusted"])
            assert "restricted gremlin guest profile" in blocked and not turns and not errors, blocked
            failure = boot(project / "_build/rootfs.tar", port, "gremlin test", 1)
            assert "mini-soma.cap" in failure and not turns
            for broker_env in ("KYKEON_DEEPSEEK_BROKER", "MINI_SOMA_BROKER"):
                turns.clear()
                log = boot(disk, port, "gremlin 'repair greeting'", broker_env=broker_env,
                           boot_args=["--env=GREMLIN_MARKET_TRANSCRIPT=1"])
                events = [json.loads(line.removeprefix("GREMLIN_EVENT ")) for line in log.partition("----- screen (final) -----")[0].splitlines()
                          if line.startswith("GREMLIN_EVENT ")]
                kinds = [event["kind"] for event in events]
                assert "submit" in kinds, kinds
                assert any(event["kind"] == "command" and "echo checked" in event["text"] for event in events)
                assert any(event["kind"] == "result" and event["text"].startswith("exit 7") for event in events)
                assert "Submitted." in log and "greeting (11 bytes) -----\nhello-soma\n" in log, log
                assert len(turns) == 4 and not errors, errors
            turns.clear()
            log = boot(disk, port, "gremlin resident", boot_args=["--env=AGORA_MARKET_RESIDENT=1"])
            assert "Submitted." in log and len(turns) == 2 and not errors, (log, errors)
            turns.clear()
            broker.delayed_bid = True
            broker.wait_polls = 0
            log = boot(disk, port, "gremlin 'delayed bid'", boot_args=[
                "--env=AGORA_MARKET_RESIDENT=1", "--env=AGORA_MARKET_SHARED_CI=1"])
            assert "Submitted." in log and broker.wait_polls == 2 and not errors, (log, errors)
            broker.delayed_bid = False
            turns.clear()
            log = boot(disk, port, "gremlin 'shell lifetime'")
            assert "Submitted." in log and len(turns) == 7 and not errors, (log, errors)
            broker.long_task = True
            broker.actions = broker.summaries = 0
            log = boot(disk, port, "gremlin 'long task'")
            assert "Submitted." in log and broker.actions == 15 and broker.summaries >= 2 and not errors, (log, errors)
        finally:
            broker.shutdown()
    print("HVT boot, broker turns, persistent shell state, exit/reset, market submission checks and repeated compaction passed")

if __name__ == "__main__":
    main()
