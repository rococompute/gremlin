"""Offline end-to-end CLI regression with a deterministic curl double."""
from pathlib import Path
import json
import os
import subprocess
import tempfile

project = Path(__file__).resolve().parents[1]
def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        curl = root / "curl"
        curl.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path("curl-called").touch()
args = sys.argv
assert sys.stdin.read() == 'header = "Authorization: Bearer test-key"\\n'
assert 'DEEPSEEK_API_KEY' not in os.environ
payload = json.loads(Path(args[args.index('--data-binary')+1][1:]).read_text())
assert payload['model'] == 'test-model'
messages = payload['messages']
turn = len([m for m in messages if m['role']=='assistant'])
if turn == 0:
    assert messages[-1]['content'] == 'fix "greeting"'
    reply = 'test -z "$DEEPSEEK_API_KEY" && echo hello > greeting && echo checked >&2; exit 7'
elif turn == 1:
    assert messages[-1]['content'] == 'exit 7; shell reset\\nchecked\\n', messages[-1]
    reply = 'cat greeting'
elif turn == 2:
    assert messages[-1]['content'] == 'exit 0\\nhello\\n'
    reply = '```bash\\ntouch unexpected\\n```'
else:
    raise RuntimeError('extra request')
assert payload['tools'][0]['function']['name'] == 'run_bash'
msg = {'content': None, 'tool_calls':[{
    'type':'function','id':'one','function':{'name':'run_bash','arguments':json.dumps({'command':reply})}}]}
if turn == 2: msg = {'content': reply}
Path(args[args.index('-o')+1]).write_text(json.dumps({'choices':[{'message':msg}]}))
print('200',end='')
""")
        curl.chmod(0o755)
        env = dict(os.environ, PATH=str(root) + ":" + os.environ["PATH"],
                   MINI_SOMA_PROVIDER="deepseek", DEEPSEEK_API_KEY="test-key", DEEPSEEK_MODEL="test-model")
        env.pop("KYKEON_DEEPSEEK_BROKER", None)
        for entry in (project / 'main.exe', project / 'scripts/chatgpt'):
            for trust, expected in (('untrusted', 'disabled in the native runner'),
                                    ('typo', 'must be trusted or untrusted')):
                blocked = subprocess.run([entry, 'fix "greeting"'], cwd=root,
                                         env=dict(env, MINI_SOMA_TRUST=trust, KYKEON=str(root)),
                                         capture_output=True, text=True, timeout=5)
                assert blocked.returncode != 0 and expected in blocked.stderr, blocked
                assert not (root / 'curl-called').exists()
        proc = subprocess.run([project / 'main.exe', 'fix "greeting"'], cwd=root, env=env,
                              capture_output=True, text=True, timeout=20)
        assert (proc.returncode, proc.stdout) == (0, "```bash\ntouch unexpected\n```\n"), (proc.stdout, proc.stderr)
        assert not (root/"unexpected").exists()
        assert (root/'greeting').read_text() == "hello\n"

if __name__ == "__main__":
    run()
