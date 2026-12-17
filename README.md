# Gremlin

Gremlin is a general-purpose agent written in Soma. It can answer conversationally or call `run_bash(command)` to work in its persistent shell. ChatGPT and DeepSeek receive a structured tool definition. A shell example in an assistant message is displayed as text. An assistant answer completes a turn. Resident market agents check the market before concluding an assignment. The default budget is 100,000 action requests. Set `MINI_SOMA_TURNS` to a decimal count to override it. The reference workflow is [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent/tree/04d809c).

[image.soma](image.soma) is compiled into the ARM64 HVT and called directly by Kykeon's boot sequence. It holds the conversation, chooses when to query or execute, and handles submission. Guest actions run in Kykeon’s built-in `/bin/sh`. When the guest includes jj, `git status` suggests `jj st` and exits with status 1. The native CLI uses the host’s Bash. In the guest, both `bash` and `/bin/bash` invoke that same Kykeon shell. The disk contains curl, its dependencies, and a small [Soma I/O worker](helper.soma). The worker performs one operation at a time through a pair of guest files. The [provider and shell operations](effects.soma) are shared with the native CLI. The application uses typed library bindings and compiler-generated OCaml.

The shell-enabled Gremlin guest includes a small Soma implementation of `/usr/bin/awk`. It processes records from files or stdin, supports regex and flag-variable patterns, and implements integer flag assignments, `print`, `exit`, `sub(/regex/, "replacement")`, and `if (sub(...)) { ... }`. Fields such as `$1`, arithmetic, and `BEGIN`/`END` actions are outside this subset.

## Working context on long tasks

Before an action request, the controller checks the accumulated action and observation history. Above 32 KiB (content bytes plus 32 bytes per message), it keeps the original system instructions and assignment, asks the configured provider to summarize earlier work, and retains recent action/result pairs together. The recent-history target is 8 KiB. Oversized entries are excerpted at UTF-8 boundaries. Each subsequent handoff incorporates the previous summary. The summary request uses the same provider credentials as an action request and does not consume an action turn.

A failed or empty summary uses bounded transcript excerpts so the task can continue. Summaries enter working memory as context and never pass through the action interpreter. This memory lasts for the running task. A VM restart still requires a separate durable conversation mechanism. The 32 KiB threshold covers changing history only; allow additional model context for the standing instructions, the assignment, request framing and the reply.

Run `python3 tests/compaction.py` after a native build to exercise repeated compaction and summary failure with a deterministic local provider.

## Build and boot

On Apple Silicon use the sibling Soma compiler, the prepared sibling Kykeon unikernel source and its `kykeon` Solo5 opam switch, and Apple Container for the Linux tools. The native opam switch needs Dune, Yojson and Batteries. The image build uses Kykeon's generated runtime sources, vendored Mirage dependencies, and boot manifest. After updating Kykeon, run `make -C ../kykeon/unikernel soma-products` before rebuilding the HVT so the guest shell can launch the checker's executable script. Set `SOMA`, `SOMA_OCAML_SWITCH`, `KYKEON`, or `KYKEON_SWITCH` to select other installations.

```sh
container system start
./build
python3 tests/native.py
python3 tests/chatgpt.py
python3 tests/image.py
```

`./build native` builds just the CLI. `./build image` builds the HVT and its companion root disk. To boot the image and print its version from this directory:

```sh
solo5="$HOME/.opam/kykeon/bin"
"$solo5/solo5-vmnet" --no-dns --allow=192.168.105.1/32:1 -- \
  "$solo5/solo5-hvt" --mem=512 --block:rootfs=_build/rootfs.tar -- \
  _build/gremlin.hvt '--cmd=gremlin\ --version' \
  --ipv4-only=true --console=raw --stdin-null
```

[tests/image.py](tests/image.py) is a complete boot-and-task example. It adds a test capability to a temporary copy of the disk, starts a deterministic local broker, boots the HVT, checks the HTTP conversation, and inspects the edited file from the guest dump. It uses the vmnet gateway `192.168.105.1` by default, configurable with `MINI_SOMA_GATEWAY`. For DeepSeek use Kykeon's authenticated broker, put its scoped capability in the disk at `/etc/mini-soma.cap`, and pass its URL as `KYKEON_DEEPSEEK_BROKER` in the guest environment. Supply a task with the same command syntax as the test. The image uses the workspace selected by `--cwd`.

## Windows/WSL runner

On the coordinator, `./build x86_64` extracts the Soma CLI, compiles its amd64
Linux executable in a disposable build container and packages it with Bash and
curl into Kykeon's `build/x86_64/gremlin.tar`. The workload runs under
the x86 Solo5 kernel. Agora's thread launcher selects this disk for a Windows/WSL
runner and adds the workspace, thread CLI and broker capability for that launch.
The shared base image contains no run credentials. Build the compact kernels on a Linux x86_64 build host using the same Solo5 and
lwIP trees as Kykeon's networked agent kernel:

```sh
make -C kykeon/unikernel/x86_64 SOLO5="$SOLO5" LWIP="$LWIP" gremlin-kernels
```

Install both `gremlin.hvt` and `gremlin-offline.hvt` in the coordinator's
`kykeon/build/x86_64/` beside the gremlin disk. The launcher selects the
networked kernel when the guest needs a broker or thread inbox. Each compact
gremlin reserves 512 MiB on ARM64 or 384 MiB on x86_64. An explicit
`KYKEON_AGENT_MEMORY_MIB` overrides the reservation. Older installations
with only general-layout images retain their previous defaults.
The optional Soma checker overlay is available on ARM64.

Run `python3 tests/compact_thread.py HOST` from this repository to exercise a
registered host with a deterministic broker. The test boots the guest, issues a
shell command, calls the thread inbox with its separate credential, and waits
for submission.

## Developing a Soma unikernel application

Inside the guest, the agent can search a project with `find` and `rg`, edit it
with `apply_patch`, and review the result with `diff -u`. Each shell action
sees the files left by the preceding one.

Run `python3 tests/soma_app.py` after building the image to exercise the
application workflow without a model account. A local fixture directs the
agent to find and patch a `Require Import Sandbox` program, then review the
diff. The test exports the edited file, checks its exact contents, builds it
with the host Soma compiler and boots the resulting application under Solo5.
It checks the application's console output and exit status. Use `SOMA` and
`SOMA_MIRAGE_SWITCH` to select the host compiler and Mirage switch.

To check an application and its companion proofs during a turn, build the
optional Linux arm64 checker from the committed revision of the sibling Soma
checkout (override the checkout with `SOMA_SOURCE`). From this directory:

```sh
scripts/build-soma-tools
python3 tests/soma_app.py --checker
```

The guest runs `soma check main.soma`, sees the failing assertion in
`main.exp`, patches the application, and checks the same proof again.
The host handles final image linking and boot. To use the checker on a
project, point the launcher at the directory that contains its sources:

```sh
MINI_SOMA_CHECK=1 ../kykeon/scripts/agent.sh gremlin \
  --workspace-dir /path/to/app -- 'Run soma check main.soma and fix the failing proof.'
```

For disposable Agora/Market turns, set `MINI_SOMA_CHECK=1` in the
market worker's environment. Each gremlin guest then gets the
checker alongside its assigned workspace.

To give a market participant a versioned workspace, fetch Kykeon's pinned
Linux arm64 Jujutsu payload once, then set `KYKEON_JJ=1` in the environment
of the Kykeon launcher. Kykeon records the initial workspace as a commit so
the agent can inspect its own changes with `jj status` and `jj diff`.
Exercise that setup locally with the same application fixture:

```sh
python3 ../kykeon/scripts/jj-payload.py fetch
python3 tests/soma_app.py --checker --jj
```

## Native CLI

Sign in to Codex with your ChatGPT account on the host, then run:

```sh
./build native
agent="$PWD/gremlin"
cd /path/to/disposable-checkout
"$agent" 'Fix the failing test and run it.'
```

The native CLI refuses tasks when `MINI_SOMA_TRUST=untrusted`. Create a Gremlin thread for a restricted guest conversation:

```sh
id=$(agora thread new --agent gremlin --repo ./project --goal goal.md --untrusted-provider \
     --disclose src/example.soma --gremlin-provider deepseek --self-merge off)
agora thread start "$id"
agora thread pending "$id"
```

The default guest broker route is `chatgpt`. Each `--disclose` authorizes the provider to see and propose edits to one tracked text file. Omitting the option starts with an empty file list. The goal also reaches the provider. The host merges a completed edit by default. Create the thread with `--self-merge off` to require operator review.

The restricted guest never runs the model's text as code. Its replies are parsed as a fenced `tool` block with one verb per reply, all over the disclosed in-memory file list: `list`, `read NAME`, `write NAME` + replacement text, `find SUBSTRING`, `grep SUBSTRING`, `apply_patch` + a Codex-format patch (`*** Begin Patch` / `*** Update File: NAME` / `@@` hunks / `*** End Patch`), `check NAME` (runs the provisioned Soma checker on the workspace), `status` and `log` (jj, when provisioned), `diff`, and `submit`. Adding, deleting or moving files is refused. Unknown verbs and malformed blocks are refused, and only the host performs the repository update at submit.

For DeepSeek, set `MINI_SOMA_PROVIDER=deepseek` and `DEEPSEEK_API_KEY`. `DEEPSEEK_MODEL` defaults to `deepseek-flash`. Bash inherits a minimal environment, executes with the invoking user's filesystem permissions, and uses the workspace as HOME. Commands share the working directory, variables, and functions across model turns. Each block returns its combined output and the final shell status. An explicit shell exit or a time/output limit resets the shell for the next action and reports the reset. The runner enforces a 30-second shell deadline, monitors the output file size, and returns up to 8 KiB of output per action. A submission records the model's decision to finish.

## Use your ChatGPT subscription

For a task without a configured broker, the native CLI starts a temporary loopback broker for this invocation. The broker
reads the host's Codex login for each request and accepts a random capability
scoped to its `chatgpt` route. It uses the Codex backend and the account's plan
limits. This is Kykeon's existing local integration. It depends on the Codex
backend protocol and file credential store. If the login expires, refresh it
with Codex. Set `KYKEON` for a different checkout or `MINI_SOMA_OPENAI_MODEL`
to select another model available to your account (default `gpt-6.2-sol`).

For the HVT, use the same boot setup as the DeepSeek example with a capability
bound to `chatgpt` in the broker's tokens file. Put only the capability in the
guest's `/etc/mini-soma.cap` and pass
`--env=MINI_SOMA_BROKER=http://GATEWAY:PORT` using the broker's VM-accessible
address and the matching network allow-list. The guest sends its conversation
through the broker and runs the shell action after receiving a completed reply.
Gremlin reads ChatGPT events incrementally, with an 8 MiB limit per event.
Model calls allow 20 seconds to connect and 10 minutes in total. Curl also
stops a transfer that stays below one byte per second for 90 seconds.
A native process using an existing broker can select its capability file with
`MINI_SOMA_CAP_FILE`. See [Kykeon's broker](https://github.com/rococompute/kykeon/tree/main/broker)
for route configuration.

## ChatGPT performance

Measured on an Apple M4 Pro running macOS 26.6.1 with the default model,
`gpt-6.2-sol`, on November 30, 2026. Each live run started with a fresh fixture.

| Task | Passed | Median wall time | Range |
|---|---:|---:|---:|
| Native Python clamp repair | 5/5 | 10.91 s | 8.63–14.34 s |
| Native greeting repair | 3/3 | 8.50 s | 8.40–9.93 s |
| Fresh HVT greeting repair | 3/3 | 33.17 s | 27.53–59.44 s |

The greeting task used identical input and instructions on both platforms. Each
result had to submit and match the expected file byte for byte. The native
clamp benchmark also checked test integrity and hidden boundary cases.
Model requests accounted for 97.3% of total native clamp wall time.

Median warm `--version` time through process exit was 2.57 ms
native (30 launches) and 116 ms for a fresh IPv4-only HVT (7 launches).
Native task timings include starting its private broker. HVT timings include
guest boot and launcher exit with a prepared disk and running host broker.
The guest and native environments have different shell tools, and model turns
vary between runs. [Raw samples](benchmarks/m4-pro-chatgpt.json).

```sh
python3 benchmark.py --live 5
python3 benchmark_image.py --native --live 3
python3 benchmark_image.py --live 3
```

## Kykeon unikernel vs Apple Container without model inference

On an Apple M4 Pro, gremlin completed the scripted task in **505 ms**
from a fresh Kykeon unikernel boot. mini-swe-agent took **1,238 ms** in a fresh
Apple Container and **330 ms** when the container was already running.
These end-to-end times include the work of each agent as well as its runtime.
For startup measurements using the same Linux executable in both environments,
see the [historical benchmarks](#historical-benchmarks).

| Agent and launch path | Median task time | Range |
|---|---:|---:|
| gremlin, fresh Solo5/HVF unikernel | 505 ms | 493–541 ms |
| mini-swe-agent, fresh Apple Container (`container run --rm`) | 1,238 ms | 1,219–1,289 ms |
| mini-swe-agent, running Apple Container (`container exec`) | 330 ms | 297–379 ms |

Each row covers 10 timed runs after one warm-up, with 4 GiB of guest memory.
Timing starts before the host launch command and ends when it exits. The
unikernel used a prepared root disk and IPv4-only networking. The container
used a cached image with mini-swe-agent 2.4.6 at `04d809c`. A local HTTP
fixture supplied four fixed replies. Each agent recovered from a malformed
reply, wrote a greeting file, read it back, and submitted. The harness checked
the file and submission on every run.

## Historical benchmarks

These measurements are from the earlier native executable and Linux agent running on stock Kykeon. The dedicated HVT has a different boot and execution path.

On an Apple M4 Pro running macOS 26.6.1, these measurements used prebuilt binaries and cached images. Kykeon used Solo5 HVF, a prepared 28 MiB rootfs and a fresh guest per observation. Apple Container used Debian trixie-slim. Both ran the same arm64 Linux executable with a 4 GiB memory setting. One warm-up per mode was excluded. Native startup is measured through process exit. Linux startup is measured through the first version line observed on the host.

| Launch path | Runs | Median to version | Median through launcher exit |
|---|---:|---:|---:|
| Native macOS process | 30 | — | 2.42 ms |
| Exec in a running Apple Container | 7 | 128 ms | 130 ms |
| Fresh Apple Container, including removal | 7 | 753 ms | 790 ms |
| Fresh Kykeon guest, prepared rootfs | 7 | 1.143 s | 1.169 s |

From Kykeon's guest-exit log line to the tender exiting took a median **24 ms**. Broker startup, image preparation, compilation and pulls are outside these timings. Apple Container uses a lightweight VM on macOS. Its times include the client and runtime.

| Live DeepSeek task | Verified | Median wall time | Range |
|---|---:|---:|---:|
| Native macOS, repair a Python clamp function | 5/5 | 3.83 s | 2.71–4.84 s |
| Fresh Kykeon guest, repair a shell greeting | 3/3 | 11.81 s | 7.61–20.18 s |

Native runs checked fixture integrity and evaluated hidden boundary cases in a fresh interpreter. Median cumulative model time was 3.73 s across a median of four calls. Each Kykeon run started from the original broken script, called DeepSeek through the existing Kykeon broker, and ran an independent shell check on the final file before VM shutdown. Only the scoped capability entered the guest. The fixtures and provider protocols differ, so use the version measurements for runtime comparisons. [Raw samples](benchmarks/m4-pro.json).

### IPv4-only Kykeon rerun

With `--ipv4-only`, seven fresh Kykeon guests printed the version in a median of **111 ms** (108–119 ms) and the launcher exited in **134 ms**. The median from guest exit to launcher exit was **23 ms**. A fresh Apple Container printed the version in **685 ms** and exited in **712 ms**. Exec in a running container took **127 ms** to output and **129 ms** through exit. Thirty native launches took a median of **2.43 ms** through exit.

All three IPv4-only Kykeon guests passed the live shell repair in **8.08 s** median (4.62–8.10 s). All five native Python repairs passed in **3.50 s** median (3.04–3.69 s). The IPv4 flag applies to Kykeon. The rerun used the original fixtures, warm-up procedure and Linux executable. [IPv4-only rerun samples](benchmarks/m4-pro-ipv4-only.json).

## Reproduce the historical benchmark paths

```sh
python3 benchmark.py                      # local startup only
MINI_SOMA_PROVIDER=deepseek python3 benchmark.py --live 5
container system start
SOMA=../soma/_build/install/default/bin/soma SOMA_OCAML_SWITCH=default scripts/build-guest
python3 benchmark_container.py
python3 benchmark_kykeon.py --live 3
python3 benchmark_kykeon.py --ipv4-only --live 3
```

The guest build uses Apple Container to compile Soma's extracted OCaml project for Linux arm64. The Kykeon benchmark needs the sibling Kykeon checkout, its built agent image, Solo5's vmnet/HVT tools, and the vmnet gateway. The benchmark CLI accepts alternate paths and a gateway address. Each live invocation creates a private temporary rootfs, starts its own broker, checks the edited guest workspace and tears both down.

## Browser checks

A browser-enabled Kykeon guest gets a paired Chromium instance and the BrowserScript
client. Gremlin can write a script and run it through its existing shell tool. For
example, when a running HTTP guest has been assigned as the browser preview:

```sh
cat > /tmp/check.bs <<EOF
open $BROWSER_PREVIEW_URL
wait text h1
print [location] [text h1]
EOF
endpoint=$(browser) && bs --endpoint "$endpoint" /tmp/check.bs
```

To test a self-contained HTML file directly, start the script with
`preview /tmp/page.html`. The preview supports form controls, keyboard input
and browser storage across reloads within the script. Use `open` with the app’s
served URL to verify the HTTP endpoint. Run `bs --help` for commands and queries.

## Kept chat over JSONL

Run `./gremlin --mode rpc` from the conversation's workspace. Send one JSON
object per line, for example `{"type":"prompt","id":"1","message":"Hello"}`.
Clients can request `get_state`, `get_messages`, and `abort`. Each completed
turn emits `agent_settled`. A stop ends the current turn at an operation boundary.
An already dispatched shell command may still complete.

Native RPC uses the selected provider and stores the transcript and compacted
model context in the workspace's private `.gremlin-sessions/` directory.
Starting a trusted Gremlin thread enables its chat relay. Use its C12 pane or
`agora thread rpc ID` to send follow-ups and read the conversation. An assignment
thread starts its goal on first connection from the guest and keeps its plan.
Market participants accept operator messages through their own market inbox. The host journals conversation state and the guest
performs model and shell operations under its existing grants.
