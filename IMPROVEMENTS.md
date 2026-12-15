# Gremlin controls for an untrusted model provider

A gremlin is an Agora thread running `mini-soma-agent`. Select `--untrusted-provider` at creation to treat the provider and every model response as untrusted. The observations below describe the ordinary shell profile. Each implementation note describes the corresponding restricted control.

## The reply is a shell script

`guest_shell` in `effects.soma` starts `/bin/sh -c` with the text of the bash fence. `/bin/sh` is Kykeon's `shell.ml`, not a Unix shell. It still parses expansions, pipes, redirections, and command substitution, and it runs its builtins (`find`, `rg`, `apply_patch`, `rm`, and the rest). `image.soma` tells the model to use that shell. One reply can do everything those builtins can do. The 30-second deadline and the 8 KiB returned to the model only limit what the model sees back.

Implemented in `restricted.soma`. The guest decodes one fenced tool call into a typed operation with explicit arguments. The available operations are `list`, `read`, `write`, and `submit`. Reads and writes operate on an in-memory list. Text passed to `write` remains literal.

## The shell can see the broker capability

The guest keeps the capability in `/etc/mini-soma.cap` and the worker sends the conversation with curl. The same disk and the same shell can read that file and call curl. The network allow-list stops other destinations. It does not stop a reuse of the capability.

Implemented in `restricted_main.soma`. The controller owns the broker call and the authenticated review handoff. The tool interpreter has no filesystem, environment, process, or network bindings.

## A landing is a shell command

Other coding agents default to self-merge (`agora/scripts/threads/cli.py`). The guest image includes the thread client, and a shell action can run it. A provider-controlled reply can land into the host repository and merge it.

Implemented in Agora. All gremlins require independent landing review. The restricted inbox accepts one final file map, verifies the boot grant, computes changes, and records a pending Git commit. Retrying the same submission returns the same landing. An operator can inspect and merge it.

## One guest can fill the host image

Console logs, the rootfs, and the thread's Git objects sit on the shared host volume (8 GiB on this Mac and asahi, 12 GiB on windows, 512 MiB reserve). The reserve only blocks a new launch. A running gremlin can write until the image is full and stall every other guest on that machine.

Implemented in Agora. The console writer limits each log to 8 MiB and the supervisor keeps one previous log. Each gremlin has a cumulative 32 MiB reservation budget for added Git objects, separate from the seed. The host rounds reservations up for compression overhead, filesystem blocks and tree updates. Overflow stops the thread before excess data is written.

## The provider receives the workspace

Each query sends the conversation, including the output of earlier actions. File contents the model asked to read leave the machine through the broker. That is required for the model to edit the tree, and it is a disclosure to the provider.

Implemented with an explicit host grant. `--disclose PATH` selects an exact tracked regular UTF-8 file at the seed commit. The host copies only the grant and goal into the task input. Up to 16 files of 32 KiB each can be disclosed. The host rejects credential paths, private-key markers, and symlinks. The operator must only disclose text appropriate for the selected provider, including in the goal. Only that broker route receives the boot capability.

## Mail is a second script source

With `AGORA_MAIL=1`, an arrival is inserted into the conversation as a user turn, and the next action is still a shell script. The message is untrusted input with the same power as the model.

Implemented by omitting mail from the restricted guest loop and rejecting mail requests on its inbox. `AGORA_MAIL` grants no mail operation to this profile.

## The native CLI is the host

`effects.soma` runs the native path as `/bin/bash -c` with the user's environment and filesystem. A 30-second timeout does not make that suitable for an untrusted provider.

Implemented in the native CLI and its ChatGPT wrapper. Both refuse tasks with `MINI_SOMA_TRUST=untrusted` before broker startup. The restricted executable is packaged in the HVT guest images.

## What these pieces do not change

A bug in the personality is a bug in the guest's only kernel. The Solo5 tender is the host boundary, and its snapshot still refuses a guest that has a block device and a network, which a gremlin has. Closing the pieces above means a hostile reply stays inside the listed tools, the fixed broker route, and a pending diff. It does not make that kernel or that tender a substitute for a Firecracker guest boundary.
