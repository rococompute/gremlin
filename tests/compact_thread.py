"""Boot a compact gremlin through Agora placement and exercise its thread client."""
import argparse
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

PROJECT = Path(__file__).resolve().parents[1]
KYKEON = PROJECT.parent / "kykeon"
AGORA = PROJECT.parent / "agora"


def check(host):
    gateway = os.environ.get("MINI_SOMA_GATEWAY", "192.168.105.1")
    registry = Path(os.environ.get("AGORA_HOME", Path.home() / ".agora"))
    network = Path(os.environ.get("SOLO5_BIN", Path.home() / ".opam/kykeon/bin")) / "solo5-vmnet"
    turns = []

    class Broker(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/done":
                assert self.headers["Authorization"] == "Bearer fixture-thread"
                assert turns == ["ask"] and payload == {"summary": "compact"}
                turns.append("done")
                data = b'{"state":"done"}'
            else:
                assert self.path == "/chatgpt/codex/responses"
                assert self.headers["Authorization"] == "Bearer fixture-model"
                if turns:
                    assert turns == ["ask", "done"]
                    assert "shell-ok" in payload["input"][-1]["content"]
                    command = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
                else:
                    command = "/usr/bin/thread done compact && echo shell-ok"
                turns.append("ask")
                message = {"type": "message", "role": "assistant", "content": [
                    {"type": "output_text", "text": f"```bash\n{command}\n```"}]}
                event = {"type": "response.completed", "response": {"status": "completed", "output": [message]}}
                data = ("data: " + json.dumps(event) + "\r\n\r\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with tempfile.TemporaryDirectory(dir=registry) as tmp, HTTPServer((gateway, 0), Broker) as broker:
        endpoint = f"{gateway}:{broker.server_port}"
        directory = Path(tmp)
        client = directory / "thread"
        subprocess.run(["python3", KYKEON / "scripts/thread/build.py", client], check=True)
        image = PROJECT / "_build/mini-soma-agent-compact.hvt"
        disk = directory / "rootfs.tar"
        shutil.copyfile(PROJECT / "_build/rootfs.tar", disk)
        with tarfile.open(disk, "a") as archive:
            archive.add(client, "usr/bin/thread")
            for name, value in [("etc/mini-soma.cap", "fixture-model"), ("etc/kykeon/thread", endpoint + " fixture-thread")]:
                entry = tarfile.TarInfo(name)
                data = value.encode()
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        with disk.open("ab") as output:
            output.write(bytes(-output.tell() % 32768))
        env = dict(os.environ, AGORA_HOME=str(registry), AGORA_REQUIRED_HOST=host,
                   KYKEON_THREAD_PROFILE="mini-soma-agent", KYKEON_THREAD_ARGV=json.dumps(["mini-soma-agent", "smoke"]),
                   KYKEON_THREAD_VARIANT=str(KYKEON / "scripts/thread/x86-image.py"), SOLO5_HVT_READONLY_BLOCK="rootfs")
        env.pop("KYKEON_AGENT_MEMORY_MIB", None)
        threading.Thread(target=broker.serve_forever, daemon=True).start()
        try:
            result = subprocess.run([
                network, "--no-dns", f"--allow={gateway}/32:{broker.server_port}", "--", AGORA / "scripts/compute-hvt",
                "--mem=512", f"--block:rootfs={disk}", "--block-sector-size:rootfs=32768", "--", image,
                f"--allow={endpoint}", f"--env=MINI_SOMA_BROKER=http://{endpoint}", "--ipv4-only=true",
                "--stdin-null", "--console=raw", "--timeout=60", "--cwd=/home/agent", r"--cmd=mini-soma-agent\ smoke",
            ], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
            assert result.returncode == 0 and "Submitted." in result.stdout and turns == ["ask", "done", "ask"], result.stdout
        finally:
            broker.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="registered Agora host ID")
    check(parser.parse_args().host)
