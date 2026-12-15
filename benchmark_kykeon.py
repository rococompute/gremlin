"""Benchmark a prepared Linux agent in fresh Kykeon guests on Apple Silicon."""
import argparse
from contextlib import ExitStack
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time

here = Path(__file__).resolve().parent
work = "/home/agent/work"
task = "Fix greet.sh to print exactly hello-soma. Verify by running bash greet.sh."


def launch(command, tar, port, args):
    gw = args.gateway
    hvt = args.solo5 / "solo5-hvt"
    program = "/usr/bin/gremlin" if command == "--version" else "/bin/bash /verify.sh"
    guest_command = program + " " + command
    cli = [args.solo5 / "solo5-vmnet", "--no-dns", f"--allow={gw}/32:{port}", "--",
           hvt, "--mem=4096", f"--block:rootfs={tar}", "--", args.kykeon / "unikernel/dist/agent.hvt",
           f"--broker={gw}", f"--allow={gw}:{port}", f"--cwd={work}", "--console=raw",
           "--stdin-null", "--timeout=100", f"--dump={work}",
           f"--env=KYKEON_DEEPSEEK_BROKER=http://{gw}:{port}",
           "--cmd=" + guest_command.replace(" ", "\\ ")]
    if args.ipv4_only:
        cli.append("--ipv4-only=true")
    started = time.perf_counter()
    ready = exited = None
    output = []
    with subprocess.Popen(cli, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        for raw in child.stdout:
            now = time.perf_counter() - started
            line = raw.decode(errors="replace").rstrip()
            output.append(line)
            if ready is None and line == "gremlin 0.1.0":
                ready = now
            if "[application] agent exited with status 0 " in line:
                exited = now
        status = child.wait()
    total = time.perf_counter() - started
    if status or exited is None or (command == "--version" and ready is None):
        raise RuntimeError("\n".join(output[-50:]))
    result = dict(total_s=total, teardown_s=total-exited)
    if ready is not None:
        result["ready_s"] = ready
    else:
        text = "\n".join(output)
        match = re.search(r'dump /home/agent/work/greet.sh \((\d+) bytes\) -----\n', text)
        if not match or "Submitted." not in output or "FIXTURE_PASSED" not in output:
            raise RuntimeError("Missing final workspace or submission")
        script = text[match.end():].encode()[:int(match[1])]
        result["greet_sh"] = script.decode()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootfs", type=Path, default=here / "_build/linux-root")
    parser.add_argument("--kykeon", type=Path, default=here.parent / "kykeon")
    parser.add_argument("--solo5", type=Path, default=Path.home() / ".opam/kykeon/bin")
    parser.add_argument("--gateway", default="192.168.105.1")
    parser.add_argument("--ipv4-only", action="store_true", help="Disable IPv6 inside each Kykeon guest")
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--live", type=int, default=0, metavar="N")
    args = parser.parse_args()
    if not (args.rootfs / "usr/bin/gremlin").is_file():
        parser.error("Build the Linux overlay with scripts/build-guest or pass --rootfs")
    if args.live and not os.environ.get("DEEPSEEK_API_KEY"):
        parser.error("--live needs DEEPSEEK_API_KEY on the host")
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as resources:
        tmp = Path(tmp)
        with socket.socket() as probe:
            probe.bind((args.gateway, 0))
            port = probe.getsockname()[1]
        fixture = tmp / "fixture"
        fixture.mkdir()
        (fixture / "greet.sh").write_text("echo broken\n")
        checker = tmp / "verify.sh"
        checker.write_text('/usr/bin/gremlin "$1" && '
                           'actual=$(/bin/bash greet.sh) && [ "$actual" = hello-soma ] && echo FIXTURE_PASSED\n')
        extra = [f"{checker}=/verify.sh"]
        if args.live:
            cap = "mat_" + secrets.token_hex(24)
            capability = tmp / "cap"
            capability.write_text(cap)
            tokens = tmp / "tokens"
            tokens.write_text(cap + " deepseek\n")
            extra.append(f"{capability}=/etc/mini-soma.cap")
            broker = subprocess.Popen([sys.executable, args.kykeon / "broker/auth-broker.py",
                                       "--listen", f"{args.gateway}:{port}", "--tokens", tokens,
                                       "--subnet", str(ipaddress.ip_network(f"{args.gateway}/24", strict=False)), "--secrets", tmp / "secrets"],
                                      stderr=resources.enter_context((tmp / "broker.log").open("w")))
            resources.callback(broker.wait)
            resources.callback(broker.terminate)
            for _ in range(80):
                if broker.poll() is not None:
                    raise RuntimeError((tmp / "broker.log").read_text())
                try:
                    with socket.create_connection((args.gateway, port), .1):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError("Broker did not start")
        tar = tmp / "root.tar"
        subprocess.run([args.kykeon / "scripts/mkrootfs.sh", tar, f"{args.rootfs}=/",
                        f"{fixture}={work}", *extra], check=True, stdout=sys.stderr)
        if args.samples:
            launch("--version", tar, port, args)
        for _ in range(args.samples):
            print(json.dumps(launch("--version", tar, port, args)), flush=True)
        for _ in range(args.live):
            print(json.dumps(launch("'" + task + "'", tar, port, args)), flush=True)


if __name__ == "__main__":
    main()
