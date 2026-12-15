"""Boot a mail-enabled mini agent with a local model and isolated Agora mailbox."""
import io
import json
from http.server import HTTPServer
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
from email import policy
from email.parser import BytesParser

import image

stack = image.project.parent
sys.path.insert(0, str(stack / "agora/scripts/threads"))
import pi_mail


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cfg = {"id": "demo", "agent": "mini-soma-agent", "createdAt": 1}
        runtime = root / "runtime/demo"
        runtime.mkdir(parents=True)
        (runtime / "thread.json").write_text(json.dumps(cfg))
        (root / "pi-mail.json").write_text(json.dumps({"mini@example.invalid": {
            "thread": "demo", "senders": {"fixture": "peer@example.invalid"}}}))

        def send(mid):
            msg = BytesParser(policy=policy.default).parsebytes(
                f"Subject: {mid}\nMessage-ID: <{mid}@example.invalid>\n\nMailbox fixture".encode())
            return pi_mail.submit(root, "fixture", "mini@example.invalid", msg,
                                  str(msg["Message-ID"]))["turn"]

        first = send("first")
        class Handler(image.Broker):
            def do_POST(self):
                if not self.path.startswith("/pi-mail/"):
                    return super().do_POST()
                try:
                    assert self.headers["Authorization"] == "Bearer local-thread"
                    op = self.path.rsplit("/", 1)[1]
                    data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    result = pi_mail.runtime(root, cfg, op, data)
                    if op == "notifications" and data == {"enabled": False}:
                        send("muted")
                    body = json.dumps(result).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception as exc:
                    image.errors.append(repr(exc))
                    self.send_error(500)

            def reply(self, history):
                text = history[-1]["content"]
                if not image.turns:
                    assert text.startswith("Incoming mail: ") and first in text, history
                    cmd = "agora mail notifications off"
                elif len(image.turns) == 1:
                    assert '"enabled":false' in text and 'Incoming mail:' not in text, history
                    cmd = "agora mail inbox"
                elif len(image.turns) == 2:
                    assert '"muted"' in text and 'Incoming mail:' not in text, history
                    cmd = "agora mail read " + first
                else:
                    assert 'Mailbox fixture' in text, history
                    cmd = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
                return "```bash\n" + cmd + "\n```"

        with HTTPServer((image.gateway, 0), Handler) as server:
            port = server.server_port
            client = root / "agora"
            subprocess.run([sys.executable, stack/"kykeon/scripts/thread/build.py", client], check=True)
            disk = root / "disk.tar"
            shutil.copyfile(image.project / "_build/rootfs.tar", disk)
            with tarfile.open(disk, "a") as tar:
                tar.add(client, "usr/bin/agora")
                for name, content in {"etc/mini-soma.cap": b"test-cap",
                        "etc/kykeon/thread": f"{image.gateway}:{port} local-thread".encode()}.items():
                    entry = tarfile.TarInfo(name)
                    entry.size = len(content)
                    tar.addfile(entry, io.BytesIO(content))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                log = image.boot(disk, port, "mini-soma-agent test", boot_args=["--env=AGORA_MAIL=1"])
                assert "Submitted." in log and len(image.turns) == 4 and not image.errors, image.errors
            finally:
                server.shutdown()
        assert pi_mail.runtime(root,cfg,"notifications",{}) == {"enabled": False}
        assert pi_mail.runtime(root,cfg,"arrival",{}) == {}
        print("Mini agent received the SMTP notice, muted later notices, and read its mailbox.")


if __name__ == "__main__":
    main()
