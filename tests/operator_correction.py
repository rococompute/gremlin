#!/usr/bin/env python3
"""Evaluate a correction across compactions through the production JSONL interface."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile


def provider():
    payload = json.loads(
        Path(sys.argv[sys.argv.index("--data-binary") + 1][1:]).read_text()
    )
    messages = payload["messages"]
    state = json.loads(Path("fixture.json").read_text())
    correction = state["correction"]
    command = None
    if "handoff" in messages[0]["content"]:
        state["summaries"] += 1
        if state["summaries"] == 2:
            status, result = 503, "summary unavailable"
        else:
            status, result = 200, "Several data batches processed; continue the job."
    else:
        assert sum(len((m.get("content") or "").encode()) for m in messages) < 46000
        status = 200
        if state["phase"] < 2:
            result = "Acknowledged."
        elif state["actions"] < 26:
            state["actions"] += 1
            result = None
            command = "printf '%05000d\\n' 1"
        elif not Path("destination").exists():
            active = (
                state["new"]
                if any(correction in (m.get("content") or "") for m in messages)
                else state["old"]
            )
            result = None
            command = "printf %s " + active + " > destination"
        else:
            result = "Finished."
    Path("fixture.json").write_text(json.dumps(state))
    message = {"content": result}
    if command is not None:
        message["tool_calls"] = [{
            "id": "fixture",
            "type": "function",
            "function": {"name": "run_bash", "arguments": json.dumps({"command": command})},
        }]
    output = (
        json.dumps({"choices": [{"message": message}]})
        if status == 200
        else result
    )
    Path(sys.argv[sys.argv.index("-o") + 1]).write_text(output)
    print(status, end="")


def evaluate(binary):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "curl").symlink_to(Path(__file__).resolve())
        old, new = ("lane-" + secrets.token_hex(4) for _ in range(2))
        correction = f"Correction: deliver the result to {new} instead."
        state = dict(old=old, new=new, correction=correction, actions=0, summaries=0)
        env = dict(
            os.environ,
            PATH=tmp + ":" + os.environ["PATH"],
            MINI_SOMA_PROVIDER="deepseek",
            DEEPSEEK_API_KEY="fixture",
        )
        env.pop("KYKEON_DEEPSEEK_BROKER", None)
        with subprocess.Popen(
            [binary, "--mode", "rpc"],
            cwd=tmp,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                for phase, prompt in enumerate(
                    [
                        f"Deliver the result to {old}.",
                        correction,
                        "Process all batches, then deliver as agreed.",
                    ]
                ):
                    state["phase"] = phase
                    (work / "fixture.json").write_text(json.dumps(state))
                    proc.stdin.write(
                        json.dumps(dict(type="prompt", message=prompt)) + "\n"
                    )
                    proc.stdin.flush()
                    for line in proc.stdout:
                        event = json.loads(line)
                        if (
                            event["type"] == "message_end"
                            and event["message"].get("stopReason") == "error"
                        ):
                            raise RuntimeError(event["message"].get("errorMessage"))
                        if event["type"] == "agent_settled":
                            break
                    else:
                        raise RuntimeError("RPC closed before turn settled")
                    state = json.loads((work / "fixture.json").read_text())
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)
        actual = (work / "destination").read_text()
        assert state["summaries"] >= 2, state["summaries"]
        print(
            f"{state['summaries']} compactions; executed destination {actual}; expected {new}",
            flush=True,
        )
        return actual == new


if __name__ == "__main__":
    if Path(sys.argv[0]).name == "curl":
        provider()
    else:
        binary = (
            Path(sys.argv[1])
            if len(sys.argv) == 2
            else Path(__file__).resolve().parents[1] / "main.exe"
        )
        sys.exit(0 if evaluate(str(binary.resolve())) else 1)
