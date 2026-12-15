"""Use real Kykeon tools to edit a fixed Soma app, then compile and boot the verified edit."""
import argparse
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
from http.server import HTTPServer

from image import Broker, boot, errors, gateway, project, turns

original = 'Require Import Sandbox.\nmain := print "before edit".\n'
updated = original.replace("before edit", "guest edit verified")
proof = 'Example greeting : main = print "guest edit verified". Proof. reflexivity. Qed.\n'
patch = """apply_patch <<'PATCH'
*** Begin Patch
*** Update File: main.soma
@@
-main := print "before edit".
+main := print "guest edit verified".
*** End Patch
PATCH"""


class AppBroker(Broker):
    def reply(self, history):
        last = history[-1]["content"]
        steps = []
        if self.server.use_checker:
            steps.append(("soma check main.soma", 1, ("main.exp", "Unable to unify")))
        if self.server.use_jj:
            steps.append(("git status", 1, ("Use `jj` not `git`: run `jj st`",)))
        steps.extend([
            ("find . -name main.soma && rg -n 'before edit' main.soma && cp main.soma main.orig",
             0, ('2:main := print "before edit".',)),
            (patch, 0, ("main.soma",)),
            ("jj status && jj diff --git main.soma" if self.server.use_jj else "diff -u main.orig main.soma",
             0 if self.server.use_jj else 1, ('+main := print "guest edit verified".',)),
        ])
        if self.server.use_checker:
            steps.append(("soma check main.soma", 0, ()))
        index = len(turns)
        if index:
            _, status, fragments = steps[index - 1]
            assert last.startswith(f"exit {status}\n") and all(part in last for part in fragments), last
        command = steps[index][0] if index < len(steps) else "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
        return "```bash\n" + command + "\n```"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jj", action="store_true", help="exercise Kykeon's pinned jj payload")
    parser.add_argument("--checker", action="store_true", help="verify a failing and a passing .exp proof inside the guest")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, HTTPServer((gateway, 0), AppBroker) as server:
        server.use_checker = options.checker
        server.use_jj = options.jj
        root = Path(tmp)
        disk = root / "root.tar"
        shutil.copyfile(project / "_build/rootfs.tar", disk)
        with tarfile.open(disk, "a") as archive:
            if options.jj:
                kykeon = Path(os.environ.get("KYKEON", project.parent / "kykeon"))
                jj = subprocess.check_output(["python3", kykeon / "scripts/jj-payload.py", "check"], text=True).strip()
                archive.add(jj, arcname="./usr/bin/jj")
            files = [("./etc/mini-soma.cap", b"test-cap"), ("./home/agent/main.soma", original.encode())]
            if options.checker:
                archive.add(project / "_build/soma-check-root", arcname=".")
                files.append(("./home/agent/main.exp", proof.encode()))
            for path, data in files:
                info = tarfile.TarInfo(path)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            log = boot(disk, server.server_port, "gremlin 'Update the greeting'", dump="/home/agent/main.soma",
                       boot_args=["--jj-init=/home/agent"] if options.jj else ())
        finally:
            server.shutdown()
            thread.join()
        if errors or len(turns) != 4 + 2 * options.checker + options.jj or "Submitted." not in log:
            raise RuntimeError(f"Guest edit failed: {errors}")
        match = re.search(r'dump /home/agent/main.soma \((\d+) bytes\) -----\n', log)
        if not match:
            raise RuntimeError("Guest did not export main.soma")
        source = log[match.end():].encode()[:int(match[1])]
        if source != updated.encode():
            raise RuntimeError("Guest output differs from the expected fixture")
        (root / "main.soma").write_bytes(source)
        if options.checker:
            (root / "main.exp").write_text(proof)
        compiler = os.environ.get("SOMA", project.parent / "soma/_build/install/default/bin/soma")
        switch = os.environ.get("SOMA_MIRAGE_SWITCH", "hvf")
        subprocess.run([compiler, "build", "main.soma"], cwd=root, check=True,
                       env=dict(os.environ, SOMA_MIRAGE_SWITCH=switch), timeout=600)
        result = subprocess.run(["opam", "exec", f"--switch={switch}", "--", "solo5-hvt", "--", "main.hvt"],
                                cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                check=True, timeout=30)
        if "guest edit verified" not in result.stdout.splitlines():
            raise RuntimeError(result.stdout)
        print("Guest patch, source export, Soma image build and application boot passed")


if __name__ == "__main__":
    main()
