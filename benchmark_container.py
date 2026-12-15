"""Compare spawning in a running Apple Container with creating a fresh one."""
import argparse
import json
from pathlib import Path
import subprocess
import time
import uuid


def measure(command):
    start = time.perf_counter()
    ready = None
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        for line in child.stdout:
            if line.strip() == b"gremlin 0.1.0":
                ready = time.perf_counter() - start
        if child.wait() or ready is None:
            raise RuntimeError("Container did not report the agent version")
    return dict(ready_s=ready, total_s=time.perf_counter() - start)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootfs", type=Path, default=Path(__file__).resolve().parent / "_build/linux-root")
    parser.add_argument("--samples", type=int, default=7)
    args = parser.parse_args()
    directory = args.rootfs.resolve() / "usr/bin"
    if not (directory / "gremlin").is_file():
        parser.error("Build the overlay with scripts/build-guest first")
    name = "mini-soma-" + uuid.uuid4().hex[:10]
    run = ["container", "run", "--rm", "--memory", "4G", "-v", f"{directory}:/bench:ro"]
    image = "debian:trixie-slim"
    agent = ["/bench/gremlin", "--version"]
    subprocess.run([*run, "-d", "--name", name, image, "sleep", "600"], check=True,
                   stdout=subprocess.DEVNULL)
    try:
        for index in range(args.samples + 1):
            for kind, cmd in [("running", ["container", "exec", name]), ("fresh", [*run, image])]:
                result = measure([*cmd, *agent])
                if index:
                    print(json.dumps(dict(kind=kind, **result)), flush=True)
    finally:
        subprocess.run(["container", "stop", name], check=True, stdout=subprocess.DEVNULL)
