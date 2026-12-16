#!/usr/bin/env python3
"""Exercise repeated handoffs through the real native loop with a local provider double."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

AGENT = Path(__file__).resolve().parents[1] / "main.exe"
TASK = "Retain identifier alpha-314 while completing the assignment."
ACTIONS = 80


def respond():
    args = sys.argv
    payload = json.loads(Path(args[args.index("--data-binary") + 1][1:]).read_text())
    history = payload["messages"]
    checkpoint = Path("calls.json")
    actions, summaries = json.loads(checkpoint.read_text()) if checkpoint.exists() else [0, 0]
    assert len(json.dumps(history, ensure_ascii=False).encode()) < 45500
    if "handoff" in history[0]["content"]:
        assert len(history) == 2 and TASK in history[1]["content"]
        if summaries:
            assert "Earlier working context" in history[1]["content"]
        summaries += 1
        if summaries == 2:
            print("503", end="")
            Path(args[args.index("-o") + 1]).write_text("temporary summary failure")
            checkpoint.write_text(json.dumps([actions, summaries]))
            return
        answer = "Retain alpha-314. Continue. A summary is never an executable action."
    else:
        assert history[1]["content"] == TASK
        if summaries:
            assert history[2]["content"].startswith("Earlier working context")
            if summaries == 2:
                assert "Transcript excerpts:" in history[2]["content"]
        if actions:
            assert history[-1]["content"].startswith("exit 0")
            assert f"done-{actions}" in history[-1]["content"]
        actions += 1
        # Each result contains 6 KB of UTF-8 plus its final progress marker.
        op = (f"printf '%s\\n' \"$(printf '%03000d' 0 | sed 's/0/é/g')\" done-{actions}"
              if actions < ACTIONS else "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")
        if actions == 1:
            op = "mkdir checkout && cd checkout && export SESSION_MARKER=alpha && " + op
        elif actions < ACTIONS:
            op = 'test "$PWD" = "$HOME/checkout" && test "$SESSION_MARKER" = alpha && ' + op
        answer = None
    checkpoint.write_text(json.dumps([actions, summaries]))
    message = {"content": answer}
    if answer is None:
        assert payload["tools"][0]["function"]["name"] == "run_bash"
        message["tool_calls"] = [{"id": "test", "type": "function", "function": {
            "name": "run_bash", "arguments": json.dumps({"command": op})}}]
    Path(args[args.index("-o") + 1]).write_text(json.dumps({"choices": [{"message": message}]}))
    print("200", end="")


def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        curl = root / "curl"
        curl.symlink_to(Path(__file__).resolve())
        env = dict(os.environ, PATH=tmp + ":" + os.environ["PATH"], MINI_SOMA_PROVIDER="deepseek",
                   DEEPSEEK_API_KEY="test-key", MINI_SOMA_TURNS=str(ACTIONS))
        env.pop("KYKEON_DEEPSEEK_BROKER", None)
        result = subprocess.run([AGENT, TASK], cwd=root, env=env, capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, (result.stdout, result.stderr)
        actions, summaries = json.loads((root / "calls.json").read_text())
        assert actions == ACTIONS and summaries >= 8, (actions, summaries)
        print(f"{actions} action requests and {summaries} compactions, including one failed summary")


if __name__ == "__main__":
    if Path(sys.argv[0]).name == "curl":
        respond()
    else:
        run()
