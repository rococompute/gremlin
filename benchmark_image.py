"""Benchmark the dedicated ChatGPT HVT. --live uses the host's ChatGPT allowance."""
import argparse
import io
import json
import os
from pathlib import Path
import runpy
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time

from tests.image import boot, gateway, project

task = "Fix the misspelling in greeting. Change helo to hello, preserve every other byte and check the file."
broken = b"project=mini-soma\nmessage=helo\n"
expected = broken.replace(b"helo", b"hello")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--live", type=int, default=0, metavar="N")
    parser.add_argument("--native", action="store_true", help="Run the same repair with the native CLI")
    args = parser.parse_args()
    if args.native:
        for _ in range(args.live):
            with tempfile.TemporaryDirectory() as tmp:
                greeting = Path(tmp) / "greeting"
                greeting.write_bytes(broken)
                start = time.perf_counter()
                proc = subprocess.run([project / "main.exe", task], cwd=tmp, text=True,
                                      capture_output=True, check=True, timeout=180)
                elapsed = time.perf_counter() - start
                assert proc.stdout.strip() == "Submitted." and greeting.read_bytes() == expected
                print(json.dumps(dict(mode="native-repair", seconds=elapsed)), flush=True)
        return
    kykeon = Path(os.environ.get("KYKEON", project.parent / "kykeon"))
    api = runpy.run_path(str(kykeon / "broker/auth-broker.py"))
    model = os.environ.get("MINI_SOMA_OPENAI_MODEL", "gpt-6.2-sol")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cap = secrets.token_urlsafe(32)
        tokens = root / "routes"
        tokens.write_text(f"{cap} chatgpt\n")
        disk = root / "prepared.tar"
        shutil.copyfile(project / "_build/rootfs.tar", disk)
        with tarfile.open(disk, "a") as archive:
            for path, data in [("./etc/mini-soma.cap", cap.encode()), ("./home/agent/greeting", broken)]:
                info = tarfile.TarInfo(path)
                info.size, info.mode = len(data), 0o600
                archive.addfile(info, io.BytesIO(data))
        with api["Server"]((gateway, 0), str(tokens), None) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                for mode, count in [("version", args.samples), ("repair", args.live)]:
                    for index in range(-1 if mode == "version" and count else 0, count):
                        fixture = root / "run.tar"
                        shutil.copyfile(disk, fixture)
                        cmd = "--version" if mode == "version" else f"'{task}'"
                        start = time.perf_counter()
                        log = boot(fixture, server.server_port, "gremlin " + cmd, model=model)
                        elapsed = time.perf_counter() - start
                        if mode == "repair":
                            marker = f"greeting ({len(expected)} bytes) -----\n"
                            assert "Submitted." in log and marker + expected.decode() in log
                        else:
                            assert "gremlin 0.1.0" in log
                        if index >= 0:
                            print(json.dumps(dict(mode=mode, seconds=elapsed)), flush=True)
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    main()
